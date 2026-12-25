"""Async httpx client for the Wayside Table API.

All bot → Wayside Table calls go through this module.
Auth: X-Bot-Key header (shared secret, must match Wayside Table's bot_api_key
app_setting).

Wayside Table base URL: QUESTBOARD_API_URL (e.g. https://questboard.example.com)
Nginx proxies /api to the FastAPI backend; use the root URL, not /api directly.
All bot endpoints are mounted at /api/bot/ in Wayside Table.
"""

import re
import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import unquote

import httpx
from pydantic import BaseModel

# ── Version contract ──────────────────────────────────────────────────────────
# BOT_CONTRACT_VERSION is the wire-contract version this bot build expects the
# backend to speak.  It MUST match the backend's BOT_CONTRACT_VERSION
# (webapp/backend/app/version.py) and be bumped on BOTH sides, in the same
# commit, whenever the bot API changes in a backwards-incompatible way.  The bot
# refuses to start on a mismatch (see main.py's startup handshake).
# 2 (D96): a session's summary arrives as null until a GM approves it, with
# SessionSummaryResponse.summary_status saying why.
BOT_CONTRACT_VERSION = 2

# The backend app_version this bot build was released alongside.  A differing
# backend app_version is only informational when the contract still matches; it
# never blocks startup.  Keep it equal to the backend's APP_VERSION
# (webapp/backend/app/version.py) — bump it in the release commit.  CI enforces
# this via scripts/check_version_sync.py, because it silently drifted across six
# releases when nothing did (#268).
BOT_EXPECTED_APP_VERSION = "5.4.0"


# ── Errors ────────────────────────────────────────────────────────────────────


class AudioAlreadySubmittedError(RuntimeError):
    """The session already has a transcript and the backend refused to replace it.

    Deliberately distinct from a transport failure. The GM's existing transcript,
    summary and curated highlights were preserved rather than overwritten (#397),
    so this needs a different message from "Wayside Table is unreachable" — and a
    different action, since retrying will not help.
    """


def _detail_of(resp) -> str:
    """Best-effort extraction of the API's ``detail`` string from a response."""
    try:
        detail = resp.json().get("detail")
    except Exception:
        return ""
    return detail if isinstance(detail, str) else ""


class QuestBoardApiError(httpx.HTTPStatusError):
    """An error response from the Wayside Table API, with the backend's own words.

    Every call in this module used to end in ``resp.raise_for_status()``, and
    every cog caught a bare ``Exception`` and printed "Could not reach Wayside
    Table right now" (#373). The backend was frequently saying something far
    more useful in the response body — "LLM endpoint not configured. Set it in
    Admin → AI models." is an instruction a GM can follow — and the bot threw
    it away and told the table the service was down instead.

    Subclasses ``httpx.HTTPStatusError`` on purpose: the startup handshake and
    the pre-existing ``except httpx.HTTPStatusError`` handlers keep working
    unchanged, while new code can catch this and read :attr:`detail`.
    """

    def __init__(self, response, detail: str = "") -> None:
        # A raise of the wrong shape must fail here, loudly, rather than three
        # layers away as misleading copy in a channel (#522). Passing a string
        # or a detail where the response belongs used to give status_code 0 and
        # an empty detail, which user_message_for renders as the generic "Could
        # not reach Wayside Table right now. Please try again shortly." — the bot
        # reporting an outage because the bot got its own arguments wrong.
        # VotingClosedError was raised that way during the #373 rebase, and the
        # only reason it was caught is that a test happened to cover that path.
        if not hasattr(response, "status_code"):
            raise TypeError(
                f"{type(self).__name__} takes the HTTP response as its first "
                f"argument, not {type(response).__name__}; the detail is the "
                "second."
            )
        self.status_code: int = response.status_code
        self.detail: str = detail or ""
        message = f"HTTP {self.status_code} from Wayside Table"
        if self.detail:
            message = f"{message}: {self.detail}"
        try:
            request = response.request
        except Exception:  # pragma: no cover - a response without a request
            request = None
        super().__init__(message, request=request, response=response)


#: What the bot says if Wayside Table refuses a vote without explaining itself.
#: The backend always sends a `detail` naming the confirmed time, so this is a
#: floor rather than the expected copy.
_VOTING_CLOSED_FALLBACK = "Voting on this session is closed."


class AmbiguousCampaignError(QuestBoardApiError):
    """The guild binds more than one campaign, and nothing said which (O9, #736).

    A subclass of :class:`QuestBoardApiError` so it carries ``detail`` like
    every other refusal, but a distinct type because the right response is
    not "try again" — it is to ask which campaign, with the picker
    ``bot/guilds/{id}/campaigns`` already fills in.
    """


class VotingClosedError(QuestBoardApiError):
    """Wayside Table refused the vote because the poll is no longer open (#371).

    A subclass of :class:`QuestBoardApiError` rather than a sibling, so it
    carries ``status_code`` and ``detail`` like every other API error and
    ``user_message_for`` renders it the same way — a 409's detail *is* the
    sentence to show. What earns it its own type is the caller's response:
    every other failure here ends in "try again in a minute", and that is
    exactly the wrong advice for a session that is already confirmed or
    cancelled. Catching it separately is what lets the bot remove the reaction
    and say why instead of offering a retry that cannot work.
    """


def _raise_for_status(resp) -> None:
    """``raise_for_status`` that keeps the body's ``detail`` instead of dropping it."""
    status_code = getattr(resp, "status_code", 0)
    if status_code < 400:
        return
    raise QuestBoardApiError(resp, _detail_of(resp))


#: What a cog says when it has nothing better. Kept here so the fallback and the
#: exception that may replace it live together.
API_UNREACHABLE = "I couldn't reach Wayside Table. Try again in a few minutes."


def user_message_for(exc: Exception, fallback: str = API_UNREACHABLE) -> str:
    """The message to show a Discord user for a failed API call.

    Shows the backend's ``detail`` when the backend is *answering* rather than
    failing — a 4xx (the request was wrong, and the response says how) or a 503
    (a dependency this feature needs is not configured or not available, which
    on this backend always carries actionable prose: "LLM endpoint not
    configured. Set it in Admin → AI models.").

    Everything else — a 500, or no response at all — gets *fallback*. A 500 is
    an unhandled bug whose detail is FastAPI's own "Internal Server Error", and
    a network failure has no detail to show; in both cases "try again shortly"
    is both true and the only thing the reader can act on.
    """
    if isinstance(exc, QuestBoardApiError) and exc.detail:
        if 400 <= exc.status_code < 500 or exc.status_code == 503:
            return exc.detail
    return fallback


# ── Response models ───────────────────────────────────────────────────────────


class BotMeta(BaseModel):
    """Returned by GET /api/bot/meta (added in Wayside Table v3.4.0)."""

    app_version: str
    bot_contract_version: int


class UpcomingSession(BaseModel):
    session_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    title: str | None
    confirmed_time: datetime
    webhook_url: str | None

    model_config = {"from_attributes": True}


class LinkedUser(BaseModel):
    user_id: uuid.UUID
    display_name: str
    discord_user_id: str

    model_config = {"from_attributes": True}


class TimeSlotVoteCounts(BaseModel):
    yes: int = 0
    maybe: int = 0
    no: int = 0


class TimeSlotItem(BaseModel):
    slot_id: uuid.UUID
    proposed_time: datetime
    vote_counts: TimeSlotVoteCounts


class SessionTimeslotsResponse(BaseModel):
    """Returned by GET /api/bot/sessions/{session_id}/timeslots (added in v0.2.0)."""

    session_id: uuid.UUID
    campaign_name: str
    game_system: str | None
    title: str | None = None
    description: str | None = None
    reminder_offsets_minutes: list[int] | None
    slots: list[TimeSlotItem]
    # "Session 14" (D86), for the recording posts' titles (lane 10). Additive:
    # an older backend omits it and the posts fall back to the title.
    number: int | None = None
    # The campaign's chime setting (#1502). Additive: on when a backend
    # doesn't say.
    recording_chime: bool = True


class RsvpCounts(BaseModel):
    yes: int = 0
    maybe: int = 0
    no: int = 0


class NextSessionResponse(BaseModel):
    """Returned by GET /api/bot/guilds/{guild_id}/next-session (added in v0.9.0)."""

    session_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    game_system: str | None
    # "Session 14" (D86). Additive: an older backend omits it.
    number: int | None = None
    title: str | None
    confirmed_time: datetime
    # "3 yes · 1 maybe · 1 no" (EX-002, #736). Additive: an older backend
    # omits it, and /next just shows When without Who's in.
    rsvp_counts: RsvpCounts | None = None


class GuildCampaignItem(BaseModel):
    """One campaign bound to this guild, from GET /api/bot/guilds/{id}/campaigns."""

    campaign_id: uuid.UUID
    name: str
    game_system: str | None = None


class GuildQuestItem(BaseModel):
    """One active, player-visible quest from GET /api/bot/guilds/{guild_id}/quests."""

    title: str
    status: str
    player_summary: str | None = None


class FeedbackCounts(BaseModel):
    accurate: int = 0
    issues: int = 0
    wrong: int = 0


class SessionSummaryResponse(BaseModel):
    """Returned by GET /api/bot/sessions/{session_id}/summary (added in v0.9.0),
    and by GET /api/bot/guilds/{guild_id}/sessions/by-number/{n} (#736)."""

    session_id: uuid.UUID
    campaign_name: str
    # "Session 14" (D86). Additive: an older backend omits it.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    summary: str | None
    session_notes: str | None
    # Always null from a contract-2 backend: the tally is the GM's (D96).
    feedback_counts: FeedbackCounts | None = None
    # "approved", "awaiting_approval" (a summary exists and no GM has approved
    # it, so `summary` is null), or None (there is no summary). D96.
    summary_status: str | None = None
    # Which guild owns this session, and where its notifications go (#399).
    # Both are needed to recover a recording the bot died in the middle of:
    # the raw capture files carry only the session and user ids, so the guild
    # is what makes a *nickname* resolvable (#344) and it is also what
    # POST /audio matches the session against, and the channel is what the
    # eventual session_summarised event is posted to.
    #
    # Optional so an older backend that omits them still parses; recovery then
    # declines rather than guessing, and the audio is left untouched on disk.
    guild_id: str | None = None
    notification_channel_id: str | None = None


class SessionListItem(BaseModel):
    """One item in the list returned by GET /api/bot/guilds/{guild_id}/sessions/list."""

    session_id: uuid.UUID
    # "Session 14" (D86). Additive: an older backend omits it.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    has_summary: bool


class RecordableSession(BaseModel):
    """One session `/record start` can attach to, for the argument's autocomplete.

    From GET /api/bot/guilds/{guild_id}/sessions/recordable (#393).
    """

    session_id: uuid.UUID
    # "Session 14" (D86). Additive: an older backend omits it.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    status: str


class RecordingStarted(BaseModel):
    """Returned by POST /api/bot/sessions/{session_id}/recording-started (#731).

    The session as it is once the recording has started it: ``in_progress``,
    with when it began (D116).
    """

    session_id: uuid.UUID
    status: str
    started_at: datetime | None


class SessionHistoryItem(BaseModel):
    """One item in the list returned by GET /api/bot/guilds/{guild_id}/sessions/history."""

    session_id: uuid.UUID
    title: str | None
    confirmed_time: datetime
    summary: str


class PlatformLinkResponse(BaseModel):
    """Returned by GET /api/bot/platform-links/{platform}/{id} (added in v0.2.0)."""

    user_id: uuid.UUID
    display_name: str


class LinkStatusResponse(BaseModel):
    """Returned by GET /api/bot/link-status/{token} (added in v0.2.0)."""

    linked: bool
    user_id: uuid.UUID | None = None
    #: pending | linked | expired | conflict (#392). ``linked`` alone could not
    #: tell "not clicked yet" apart from "refused because that Discord account
    #: belongs to another Wayside Table user", so the poller waited out the full
    #: window and then said the link had expired — which was false, and sent
    #: the player round a loop `/link` could never resolve. Defaults to
    #: ``pending`` so a backend that predates the field behaves as before.
    state: str = "pending"


class BotSettingsResponse(BaseModel):
    """Returned by GET /api/bot/settings (added in v0.2.0).

    Mirrors the shape Wayside Table returns from its whisper_config and
    llm_config app_settings rows. All fields are optional.
    """

    whisper_endpoint_url: str | None = None
    whisper_api_key: str | None = None
    llm_endpoint_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None


# ── Client ────────────────────────────────────────────────────────────────────


# An answer can wait for a slow model on the server, and a deferred command may
# be answered for 15 minutes. The other calls keep the client's 30 seconds.
ASK_TIMEOUT = httpx.Timeout(600.0, connect=10.0)


def _filename_of(disposition: str) -> str | None:
    """The name in a Content-Disposition header. One that isn't plain ASCII is
    sent only as ``filename*=utf-8''…`` (RFC 5987)."""
    encoded = re.search(r"filename\*\s*=\s*([\w-]+)'[^']*'([^;\s]+)", disposition, re.I)
    if encoded:
        try:
            return unquote(encoded[2], encoding=encoded[1]) or None
        except LookupError:  # a charset Python doesn't know
            pass
    plain = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;\s]+))', disposition, re.I)
    return (plain[1] or plain[2]) if plain else None


class QuestBoardClient:
    """Typed async client for all bot → Wayside Table API calls.

    Usage:
        client = QuestBoardClient(settings.questboard_api_url, settings.bot_api_key)
        # … use client methods …
        await client.close()

    Or as an async context manager:
        async with QuestBoardClient(...) as client:
            sessions = await client.get_upcoming_sessions()
    """

    def __init__(self, base_url: str, api_key: str) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-Bot-Key": api_key},
            timeout=30.0,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "QuestBoardClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    # ── Version handshake (Wayside Table v3.4.0) ────────────────────────────────

    async def get_meta(self) -> BotMeta:
        """Return the backend's app version and bot API contract version.

        Raises ``httpx.HTTPStatusError`` for error responses — in particular a
        404 signals a backend that predates the handshake endpoint, which the
        startup handshake treats as a soft, backwards-compatible warning.
        """
        resp = await self._http.get("/api/bot/meta")
        _raise_for_status(resp)
        return BotMeta.model_validate(resp.json())

    # ── Existing Wayside Table endpoints (available from Wayside Table v0.1.1) ─────

    async def get_upcoming_sessions(self) -> list[UpcomingSession]:
        """Return confirmed sessions in the next 7 days."""
        resp = await self._http.get("/api/bot/sessions/upcoming")
        _raise_for_status(resp)
        return [UpcomingSession.model_validate(s) for s in resp.json()]

    async def get_linked_users(self, campaign_id: uuid.UUID) -> list[LinkedUser]:
        """Return all campaign members who have a Discord platform link."""
        resp = await self._http.get(
            f"/api/bot/campaigns/{campaign_id}/linked-users"
        )
        _raise_for_status(resp)
        return [LinkedUser.model_validate(u) for u in resp.json()]

    async def put_vote(
        self,
        session_id: uuid.UUID,
        slot_id: uuid.UUID,
        discord_user_id: str,
        availability: Literal["yes", "maybe", "no"],
    ) -> dict:
        """Submit a vote on behalf of a Discord user.

        Raises :class:`VotingClosedError` on the backend's 409 — the poll is
        closed and the caller must say so rather than offering a retry (#371).
        """
        resp = await self._http.put(
            f"/api/bot/sessions/{session_id}/timeslots/{slot_id}/vote",
            json={"discord_user_id": discord_user_id, "availability": availability},
        )
        if resp.status_code == 409:
            raise VotingClosedError(resp, _detail_of(resp) or _VOTING_CLOSED_FALLBACK)
        _raise_for_status(resp)
        return resp.json()

    async def put_attendance(
        self,
        session_id: uuid.UUID,
        discord_user_id: str,
        attended: bool | None = None,
        rsvp: Literal["yes", "maybe", "no"] | None = None,
    ) -> dict:
        """Mark a Discord user's attendance and/or RSVP for a session.

        ``attended`` alone is the ✅/❌ shape this always sent. ``rsvp`` adds
        ❔ (EX-023, D50) without touching ``attended`` — see
        ``BotAttendanceRequest`` on the backend. At least one is given; the
        voting cog never calls this with neither.
        """
        body: dict = {}
        if attended is not None:
            body["attended"] = attended
        if rsvp is not None:
            body["rsvp"] = rsvp
        resp = await self._http.put(
            f"/api/bot/sessions/{session_id}/attendance/{discord_user_id}",
            json=body,
        )
        _raise_for_status(resp)
        return resp.json()

    async def withdraw_attendance(
        self,
        session_id: uuid.UUID,
        discord_user_id: str,
        answer: Literal["yes", "maybe", "no"],
    ) -> dict:
        """Take back a Discord user's RSVP if it is still *answer* (#1615).

        Returns ``{"withdrawn": bool}``. False means another answer stands.
        """
        resp = await self._http.delete(
            f"/api/bot/sessions/{session_id}/attendance/{discord_user_id}",
            params={"answer": answer},
        )
        _raise_for_status(resp)
        return resp.json()

    async def post_reveal_message(
        self,
        reveal_id: str,
        channel_id: str,
        message_id: int,
    ) -> None:
        """Store the Discord message a shelf reveal was posted as (O10).

        So Wayside Table knows what to delete when the GM takes the card back
        down (``revoke_reveal``). The same pattern as
        :meth:`post_summary_message_id`.
        """
        resp = await self._http.post(
            f"/api/bot/reveals/{reveal_id}/message",
            json={"channel_id": channel_id, "message_id": str(message_id)},
        )
        _raise_for_status(resp)

    async def post_reveal_dm_message(
        self,
        reveal_id: str,
        channel_id: str,
        message_id: int,
    ) -> None:
        """Record one DM a handout reveal was sent as (D157, #896).

        A handout DMed to a ``chosen`` audience may go to several people, one
        message per DM channel — called once per successful DM, alongside
        (not instead of) :meth:`post_reveal_message`'s single-post shape.
        Additive route: the contract version is unchanged.
        """
        resp = await self._http.post(
            f"/api/bot/reveals/{reveal_id}/dm-message",
            json={"channel_id": channel_id, "message_id": str(message_id)},
        )
        _raise_for_status(resp)

    async def post_delivery_status(
        self,
        campaign_id: uuid.UUID | str,
        *,
        state: Literal["ok", "failing"],
        reason: str | None = None,
        channel_id: str | None = None,
        event_type: str | None = None,
        message: str | None = None,
        timeout: float = 5.0,
    ) -> None:
        """Tell Wayside Table whether this campaign's channel is reachable (#369).

        Additive endpoint (Wayside Table v4.3.0) — the contract version is
        unchanged, so this is the one call that may legitimately 404 against a
        backend older than the bot. The caller treats any failure as "could not
        record" and logs it; nothing here retries.

        ``timeout`` is deliberately short and separate from the client's default
        30 s: this runs on the notification path, and a backend that has fallen
        over must not hold up delivery to the channels that still work.
        """
        resp = await self._http.post(
            f"/api/bot/campaigns/{campaign_id}/delivery-status",
            json={
                "state": state,
                "reason": reason,
                "channel_id": channel_id,
                "event_type": event_type,
                "message": message,
            },
            timeout=timeout,
        )
        # Same helper as every other call (#373): a 404 from a backend that
        # predates this endpoint should reach the log as "HTTP 404 from Wayside
        # Table", not as a bare status error with the reason discarded.
        _raise_for_status(resp)

    async def post_dm_status(
        self,
        discord_user_id: str,
        *,
        status: Literal["ok", "closed", "no_shared_server"],
        timeout: float = 5.0,
    ) -> None:
        """Tell Wayside Table what Discord did with the last DM to this person (#736).

        Additive route, like the delivery status — the contract version is
        unchanged — so it may 404 against an older backend; the caller logs.
        The same short timeout, for the same reason: this runs on the
        notification path.
        """
        resp = await self._http.post(
            f"/api/bot/users/discord/{discord_user_id}/dm-status",
            json={"status": status},
            timeout=timeout,
        )
        _raise_for_status(resp)

    async def post_audio_tracks(
        self,
        session_id: uuid.UUID,
        session_dir: str,
        guild_id: str,
        channel_id: str,
        duration_seconds: int = 0,
        uncaptured_member_ids: list[str] | None = None,
        t0_utc: float | None = None,
    ) -> dict:
        """Notify the backend that per-speaker WAVs have been written to the shared volume.

        *session_dir* is the path to the per-session directory on the shared
        audio_temp volume.  It contains one 16 kHz mono WAV per Discord user
        and a speakers.json mapping user IDs to display names.

        *uncaptured_member_ids* are Discord user IDs of members who were in the
        voice channel but produced no captured audio (#114); the backend uses
        them to propose attendance for silent-but-present members. Additive —
        omitting it leaves attendance proposals to captured speakers only.

        *t0_utc* is the recording's t0 on the wall clock (epoch seconds, taken
        beside the monotonic t0, #1382); the backend lines the Foundry play
        record up with it. Additive — omitted when unknown, and an older bot
        never sends it.

        The backend Celery task reads the WAVs, transcribes each speaker in
        parallel, merges an attributed transcript, and summarises.
        """
        body: dict = {
            "session_dir": session_dir,
            "guild_id": guild_id,
            "channel_id": channel_id,
            "duration_seconds": duration_seconds,
            "uncaptured_member_ids": list(uncaptured_member_ids or []),
        }
        if t0_utc is not None:
            body["t0_utc"] = t0_utc
        resp = await self._http.post(
            f"/api/bot/sessions/{session_id}/audio", json=body
        )
        if resp.status_code == 409:
            # The session already has a transcript and the backend refuses to
            # replace it (#397). A distinct exception so the cog can tell the GM
            # what actually happened — this is a deliberate refusal that
            # preserved their existing work, not an outage to retry.
            raise AudioAlreadySubmittedError(_detail_of(resp))
        _raise_for_status(resp)
        return resp.json()

    async def post_recording_test_audio(
        self,
        test_id: uuid.UUID,
        path: str,
        guild_id: str,
        duration_seconds: int,
        speakers: list[dict],
        silent: list[dict],
        stopped_early: bool = False,
        capture: dict | None = None,
    ) -> dict:
        """Hand a Test the bot run's WAVs to the backend (D124, #824).

        *path* is ``{audio_temp}/tests/{test_id}``, holding one WAV per
        speaker and a ``speakers.json`` exactly as a session's directory does.
        *speakers* are ``{discord_user_id, name, seconds}`` for each track
        written, and *silent* ``{discord_user_id, name}`` for each person in the
        channel who was never heard. *stopped_early* says it was stopped
        before its time was up, so nobody having spoken yet is not a failure.
        *capture* is whether the audio decoded (``damaged``,
        ``undecodable_ratio``, ``damaged_speakers``; #1492 follow-up), sent as
        ``heard.capture``: additive, and an older backend ignores it.
        Additive: a route of its own, so no
        contract bump. Raises :class:`QuestBoardApiError` on a refusal — 404
        when the GM has already closed the test.
        """
        resp = await self._http.post(
            f"/api/bot/recording-tests/{test_id}/audio",
            json={
                "path": path,
                "guild_id": guild_id,
                "duration_seconds": duration_seconds,
                "stopped_early": bool(stopped_early),
                "heard": {
                    "speakers": list(speakers),
                    "silent": list(silent),
                    **({"capture": dict(capture)} if capture is not None else {}),
                },
            },
        )
        _raise_for_status(resp)
        return resp.json()

    async def put_transcript_feedback(
        self,
        session_id: uuid.UUID,
        discord_user_id: str,
        rating: str,
    ) -> dict:
        """Upsert a party member's accuracy rating for a session's AI summary."""
        resp = await self._http.put(
            f"/api/bot/sessions/{session_id}/transcript-feedback",
            json={"discord_user_id": discord_user_id, "rating": rating},
        )
        _raise_for_status(resp)
        return resp.json()

    async def delete_transcript_feedback(
        self,
        session_id: uuid.UUID,
        discord_user_id: str,
    ) -> dict:
        """Remove a party member's accuracy rating (reaction removed)."""
        resp = await self._http.delete(
            f"/api/bot/sessions/{session_id}/transcript-feedback/{discord_user_id}"
        )
        _raise_for_status(resp)
        return resp.json()

    async def post_summary_message_id(
        self,
        session_id: uuid.UUID,
        message_id: int,
    ) -> None:
        """Store the Discord message ID of the session_summarised embed."""
        resp = await self._http.post(
            f"/api/bot/sessions/{session_id}/summary-message-id",
            json={"message_id": str(message_id)},
        )
        _raise_for_status(resp)

    async def ask_question(
        self,
        guild_id: str,
        question: str,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> dict:
        """Ask a Q&A question answered by the backend using session summaries.

        Returns {"answer": str, "sessions_searched": int,
        "lore_entries_searched": int, "truncated": bool, "sources": [...]}.

        ``truncated`` is absent on a backend older than #426; treat a missing
        value as False rather than indexing it. ``sources`` (O16, #736) is
        similarly absent on a backend that predates it. *channel_id* and
        *campaign_id* are O9's campaign resolution; raises
        :class:`AmbiguousCampaignError` on the backend's 409.
        """
        body: dict = {"question": question}
        if channel_id:
            body["channel_id"] = channel_id
        if campaign_id:
            body["campaign_id"] = str(campaign_id)
        resp = await self._http.post(
            f"/api/bot/guilds/{guild_id}/sessions/ask",
            json=body,
            timeout=ASK_TIMEOUT,
        )
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        return resp.json()

    # ── Endpoints added in Wayside Table v0.2.0 ─────────────────────────────────

    async def get_session_timeslots(
        self, session_id: uuid.UUID
    ) -> SessionTimeslotsResponse:
        """Return time slots with vote counts, campaign metadata, and reminder schedule."""
        resp = await self._http.get(f"/api/bot/sessions/{session_id}/timeslots")
        _raise_for_status(resp)
        return SessionTimeslotsResponse.model_validate(resp.json())

    async def get_platform_link(
        self, platform: str, platform_user_id: str
    ) -> PlatformLinkResponse | None:
        """Resolve a platform user ID to a Wayside Table user.

        Returns None if not linked (404 response).
        """
        resp = await self._http.get(
            f"/api/bot/platform-links/{platform}/{platform_user_id}"
        )
        if resp.status_code == 404:
            return None
        _raise_for_status(resp)
        return PlatformLinkResponse.model_validate(resp.json())

    async def get_link_status(self, token: str) -> LinkStatusResponse:
        """Check whether a linking token has been consumed.

        The token is deleted from Redis on first successful read (GETDEL).
        """
        resp = await self._http.get(f"/api/bot/link-status/{token}")
        _raise_for_status(resp)
        return LinkStatusResponse.model_validate(resp.json())

    async def get_bot_settings(self) -> BotSettingsResponse:
        """Return admin-configured Whisper/LLM settings from Wayside Table."""
        resp = await self._http.get("/api/bot/settings")
        _raise_for_status(resp)
        return BotSettingsResponse.model_validate(resp.json())

    # ── Endpoints added in Wayside Table v0.9.0 ─────────────────────────────────

    async def get_next_session(
        self,
        guild_id: str,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> NextSessionResponse | None:
        """Return the next confirmed session for the campaign linked to this guild.

        Returns None if no campaign has this guild_id or no upcoming session exists.
        *channel_id* and *campaign_id* pick which campaign a guild that binds
        more than one means (O9); raises :class:`AmbiguousCampaignError` on the
        backend's 409 when neither narrows it to one.
        """
        params = {}
        if channel_id:
            params["channel_id"] = channel_id
        if campaign_id:
            params["campaign_id"] = str(campaign_id)
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/next-session", params=params
        )
        if resp.status_code == 404:
            return None
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        return NextSessionResponse.model_validate(resp.json())

    async def get_session_by_number(
        self,
        guild_id: str,
        number: int,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> SessionSummaryResponse:
        """`/recap 13` (O9, #736): a session named by number, not UUID.

        Raises :class:`AmbiguousCampaignError` on the backend's 409, and
        :class:`QuestBoardApiError` (404) with a ready-made sentence when the
        campaign is known but has no session with that number.
        """
        params = {}
        if channel_id:
            params["channel_id"] = channel_id
        if campaign_id:
            params["campaign_id"] = str(campaign_id)
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/sessions/by-number/{number}",
            params=params,
        )
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        return SessionSummaryResponse.model_validate(resp.json())

    async def get_guild_quests(
        self,
        guild_id: str,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> list[GuildQuestItem]:
        """Return active, player-visible quests for the guild's campaign.

        *channel_id* and *campaign_id* are O9's campaign resolution; raises
        :class:`AmbiguousCampaignError` on the backend's 409.
        A guild with no linked campaign, or no visible active quests, yields an
        empty list — the caller shows a friendly "no active quests" message.
        """
        params = {}
        if channel_id:
            params["channel_id"] = channel_id
        if campaign_id:
            params["campaign_id"] = str(campaign_id)
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/quests", params=params
        )
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        return [GuildQuestItem.model_validate(q) for q in resp.json()]

    async def get_guild_campaigns(self, guild_id: str) -> list[GuildCampaignItem]:
        """Return the Wayside Table campaigns bound to this Discord guild.

        An empty list means no campaign names this server, which is what lets
        a cog say "no campaign is linked here" instead of "nothing is
        scheduled" (#373). Added in Wayside Table v4.3.0; an older backend 404s,
        which the callers treat as "cannot tell" rather than "none".
        """
        resp = await self._http.get(f"/api/bot/guilds/{guild_id}/campaigns")
        _raise_for_status(resp)
        return [GuildCampaignItem.model_validate(c) for c in resp.json()]

    async def get_guild_gms(self, guild_id: str) -> list[LinkedUser] | None:
        """Return the GMs of this guild's campaign(s) who have a verified Discord link.

        Returns None when no campaign is linked to the guild (404) — the caller
        must treat that as "GM identity could not be established", not as an
        empty GM list.
        """
        resp = await self._http.get(f"/api/bot/guilds/{guild_id}/gms")
        if resp.status_code == 404:
            return None
        _raise_for_status(resp)
        return [LinkedUser.model_validate(u) for u in resp.json()]

    async def get_session_summary(self, session_id: uuid.UUID) -> SessionSummaryResponse:
        """Return a session's metadata and stored summary/notes for the recap embed."""
        resp = await self._http.get(f"/api/bot/sessions/{session_id}/summary")
        _raise_for_status(resp)
        return SessionSummaryResponse.model_validate(resp.json())

    async def get_file(self, file_id: uuid.UUID) -> tuple[bytes, str] | None:
        """A handout's attachment (lane 8 PR 5, #734, §3.8, D61): the raw
        bytes and a filename, for posting to Discord or DMing.

        ``None`` for a 404 — a revoked or deleted handout, or a bad id — so
        the caller can say "that handout is no longer available" rather than
        treat it as a transient failure to retry. Additive: an older bot
        never calls this, so BOT_CONTRACT_VERSION stays unchanged.
        """
        resp = await self._http.get(f"/api/bot/files/{file_id}")
        if resp.status_code == 404:
            return None
        _raise_for_status(resp)
        disposition = resp.headers.get("content-disposition", "")
        return resp.content, _filename_of(disposition) or "handout"

    async def post_session_note(
        self, session_id: uuid.UUID, discord_user_id: str, note: str
    ) -> dict:
        """Append to a linked Discord user's own note on a session (the GM can read it)."""
        resp = await self._http.post(
            f"/api/bot/sessions/{session_id}/notes",
            json={"discord_user_id": discord_user_id, "note": note},
        )
        _raise_for_status(resp)
        return resp.json()

    # ── Endpoints added in Wayside Table v0.10.0 ────────────────────────────────

    async def get_session_list(
        self,
        guild_id: str,
        limit: int = 10,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> tuple[list[SessionListItem], int]:
        """Return the most recent completed sessions for the guild, and how
        many there are in all (all, not just summarised).

        The total (from ``X-Total-Count``, absent on an older backend and then
        just the number returned) is what lets `/history` say "… and six
        more" (EX-005) with a real count. *channel_id* and *campaign_id* are
        O9's campaign resolution; raises :class:`AmbiguousCampaignError` on
        the backend's 409.
        """
        params = {"limit": limit}
        if channel_id:
            params["channel_id"] = channel_id
        if campaign_id:
            params["campaign_id"] = str(campaign_id)
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/sessions/list",
            params=params,
        )
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        items = [SessionListItem.model_validate(item) for item in resp.json()]
        total = int(resp.headers.get("X-Total-Count", len(items)))
        return items, total

    async def get_recordable_sessions(
        self, guild_id: str, limit: int = 25
    ) -> list[RecordableSession]:
        """Return the guild's sessions a recording could attach to (#393).

        Confirmed sessions from the recent past onwards plus anything already
        in progress — what `/record start`'s autocomplete offers, so that the
        command stops requiring a UUID no other command could supply. Added in
        Wayside Table v4.3.0; an older backend 404s and the picker is simply
        empty, which is what the command did before.
        """
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/sessions/recordable",
            params={"limit": limit},
        )
        _raise_for_status(resp)
        return [RecordableSession.model_validate(item) for item in resp.json()]

    async def post_recording_started(
        self, session_id: uuid.UUID, guild_id: str, *, dry_run: bool = False
    ) -> RecordingStarted | None:
        """Tell Wayside Table a recording of this session is about to start (#731).

        The backend refuses (409, its own sentence in ``detail``) a session
        that is not confirmed or being played (D10), and makes a confirmed one
        live (D116). A session that is not this guild's is a 404 "Session not
        found", raised like any error.

        *dry_run* (#843) runs the same checks without flipping the session.
        The caller checks before joining voice, then calls again with
        *dry_run* False once it has actually joined voice and started capture
        — the flip used to happen on the first call, before the join, so a
        join that then failed left the session live with nothing recorded
        (D116). A dry run's ``RecordingStarted`` reports the session's
        current, unchanged status and start time.

        Returns None for a backend older than this endpoint, whose 404 is
        FastAPI's bare "Not Found" for a route it does not have: the caller
        records as it did before. Additive, so no contract bump.
        """
        params = {"dry_run": "true"} if dry_run else None
        resp = await self._http.post(
            f"/api/bot/sessions/{session_id}/recording-started",
            json={"guild_id": guild_id},
            params=params,
        )
        if resp.status_code == 404 and _detail_of(resp) == "Not Found":
            return None
        _raise_for_status(resp)
        return RecordingStarted.model_validate(resp.json())

    async def get_session_history(
        self,
        guild_id: str,
        limit: int = 10,
        channel_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
    ) -> list[SessionHistoryItem]:
        """Return the most recent completed sessions with summaries for the guild's campaign.

        Only sessions where a summary has been uploaded are returned. In a
        server with two campaigns, *channel_id* or *campaign_id* says which;
        raises :class:`AmbiguousCampaignError` when neither does (#1577).
        """
        params: dict[str, str | int] = {"limit": limit}
        if channel_id:
            params["channel_id"] = channel_id
        if campaign_id:
            params["campaign_id"] = str(campaign_id)
        resp = await self._http.get(
            f"/api/bot/guilds/{guild_id}/sessions/history",
            params=params,
        )
        if resp.status_code == 409:
            raise AmbiguousCampaignError(resp, _detail_of(resp))
        _raise_for_status(resp)
        return [SessionHistoryItem.model_validate(s) for s in resp.json()]

    async def delete_platform_link(self, discord_user_id: str) -> bool:
        """Remove the Discord platform link for a user.

        Returns True on success, False if the link did not exist (404).
        Raises httpx.HTTPStatusError for other error responses.
        """
        resp = await self._http.delete(
            f"/api/bot/platform-links/discord/{discord_user_id}"
        )
        if resp.status_code == 404:
            return False
        _raise_for_status(resp)
        return True

    async def post_linking_token(
        self, token: str, discord_user_id: str, discord_name: str = ""
    ) -> dict:
        """Register a one-time linking token in Wayside Table's Redis.

        The token is stored as discord_link:<token> with a 10-minute TTL.
        Wayside Table's /auth/link page names *discord_name* and asks the user to confirm, which
        consumes the token.
        """
        resp = await self._http.post(
            "/api/bot/linking-tokens",
            json={
                "token": token,
                "discord_user_id": discord_user_id,
                "discord_name": discord_name,
            },
        )
        _raise_for_status(resp)
        return resp.json()

    # ── /concern (O13, D160, #736) ────────────────────────────────────────────

    async def post_safety_submission(
        self,
        discord_user_id: str,
        text: str,
        *,
        guild_id: str | None = None,
        campaign_id: uuid.UUID | str | None = None,
        session_number: int | None = None,
    ) -> None:
        """Send a `/concern` to the GMs, anonymously (IS-211).

        What a player sends here reaches only the GMs, and Wayside Table never
        stores who sent it — see ``app.routers.safety.send_to_the_gms`` for
        the same web flow. *guild_id* is set when run in a server; a DM sends
        neither it nor *campaign_id* unless a prior campaign pick resolved
        one. Additive route, so no contract bump.
        """
        body: dict = {"discord_user_id": discord_user_id, "text": text}
        if guild_id:
            body["guild_id"] = guild_id
        if campaign_id:
            body["campaign_id"] = str(campaign_id)
        if session_number is not None:
            body["session_number"] = session_number
        resp = await self._http.post("/api/bot/safety/submissions", json=body)
        _raise_for_status(resp)
