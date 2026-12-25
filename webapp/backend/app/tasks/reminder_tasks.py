"""Celery reminder tasks for Quest Board sessions."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import logging
import re
import uuid

from celery.exceptions import Retry as CeleryRetry
import httpx  # noqa: F401 — used by process_audio's autoretry_for (#398)
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import bot_event_delivery_failed_total
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.models.session_series import SessionSeries
from app.notifications.discord import discord_backend
from app.notifications.email import email_backend
from app.retention import AUDIO_DELETION_WARNING_LEAD_DAYS
from app.services import (
    attendance_service,
    campaign_service,
    member_erasure,
    post_session_tasks as pst,
    wiki_links,
    wiki_text,
)
from app.services.bot_post_facts import played_facts, rsvp_facts, session_facts
from app.services.bot_pubsub import (
    publish_bot_event,
    session_url_extra,
    stamp_event_id,
)
from app.services.url_policy_service import is_discord_webhook_url, url_host
from app.tasks.celery_app import celery_app
from app.tasks.llm_task import LlmPolicy, llm_task, task_body
from app.services.session_label import display_title


def _named_by_number(post_extra: dict | None) -> str:
    """What a task queued with no title calls its session: "Session 14" from
    the number the post carries (D300). Callers send a title already; this is
    for one queued before they did."""
    number = (post_extra or {}).get("number")
    return f"Session {number}" if isinstance(number, int) else "Untitled session"


# The channel-wide backends: a campaign's own Discord webhook. Email is not one
# of them any more (#736, D153) — it had no recipient, so it mailed the
# server's own from-address. Session news reaches each member as a
# notification (``notification_service``), by email or DM per their settings.
_BACKENDS = [discord_backend]
logger = logging.getLogger(__name__)

_VOTE_NONRESPONDER_DELAY = timedelta(days=3)
# How long after that the nudge may still go out, when the poll was away.
_VOTE_NONRESPONDER_WINDOW = timedelta(days=1)

# Rolling window that materialize_session_series looks ahead by. Occurrences are
# created only up to today + this many days, so the task is cheap and re-runs
# safely as time advances.
SERIES_MATERIALIZE_WINDOW_DAYS = 28

# When a campaign that never chose its reminders sends them: 7 days, 24 hours
# and 1 hour before. Campaign settings shows the same three
# (``DEFAULT_REMINDERS`` in ``CampaignSettingsGeneral.jsx``).
DEFAULT_REMINDER_OFFSETS_MINUTES = [7 * 24 * 60, 24 * 60, 60]

# How many existing lore entries of one type a match prompt may compare against.
# At 800 chars each this is ~12k characters — bounded, where it previously grew
# with the wiki (#340). Ranked by relevance to the candidates rather than cut
# arbitrarily, because a dropped entry becomes a duplicate wiki page.
_LORE_MATCH_MAX_EXISTING = 60

# How many proper nouns to send an ASR provider that supports vocabulary bias
# but declares no limit of its own (#355). Nothing declares that today — the
# bundled Whisper adapter caps itself at 100 — so this only ever applies to a
# future adapter, and a bounded list is the right default for one whose limit
# nobody has measured yet.
_UNCAPPED_VOCABULARY_LIMIT = 200

# How long a microphone recording that has gone quiet still counts as running
# (#1726): long enough for a lost connection to come back.
_MIC_STILL_FED = timedelta(minutes=30)


def _archived_so_stays_quiet(campaign: Campaign, task_name: str, subject) -> bool:
    """True when *campaign* is archived, having logged why nothing was sent.

    The six callers are the whole of Quest Board's unprompted outbound traffic
    (#479) — the reminder poller, the at-risk warning, the three-day vote nudge,
    the vote that closes itself (#1592), the recap email and the attendance post. Everything else resolved through
    `get_live_campaign` keeps running on an archived campaign on purpose; see
    `campaign_service.campaign_accepts_outbound` for why that distinction is
    load-bearing rather than fussy.

    Logged at info, once per suppressed notification, because the failure this
    replaces is silence: an operator asked "why did the group stop getting
    reminders" needs the answer to be in the log, not inferrable from the
    absence of a line.
    """
    if campaign_service.campaign_accepts_outbound(campaign):
        return False
    logger.info(
        "%s: campaign %s is archived, suppressing outbound notification for %s",
        task_name,
        campaign.id,
        subject,
    )
    return True


async def resolve_asr_vocabulary(db, campaign_id, whisper_cfg, *, context: str = ""):
    """Return the campaign proper nouns to bias this transcription with (#355).

    The provider is resolved first so the *limit* comes from the adapter that
    will actually run: the bundled Whisper server takes 100 terms, in an
    ``initial_prompt`` or as ``hotwords`` (#577), and a managed provider with
    keyterms will declare its own. A provider that resolves to
    :attr:`VocabularyStyle.NONE` gets an empty tuple and the wiki is not queried
    at all — there is no point assembling a list nothing will read. That covers
    the operator who has set ``QB_ASR_VOCABULARY_STYLE=none`` as much as the
    server that cannot take one, which is what makes the control arm of a
    comparison genuinely free rather than merely inert.

    Kept out of ``process_audio`` so this decision can be tested against a real
    campaign without running a whole transcription.
    """
    from app.providers.asr import VocabularyStyle, resolve_capabilities
    from app.providers.registry import asr_provider_for
    from app.services.vocabulary_service import campaign_vocabulary

    # Resolved rather than read: the bundled server only accepts vocabulary
    # bias at all from v4.2.0 onward, and which build is behind the URL is
    # discovered from ``/health`` (#352). Reading the un-probed value here
    # would skip the wiki query for a server that would have used it.
    caps = await resolve_capabilities(asr_provider_for(whisper_cfg))

    vocabulary: tuple[str, ...] = ()
    if caps.vocabulary is not VocabularyStyle.NONE:
        vocabulary = tuple(
            await campaign_vocabulary(
                db,
                campaign_id,
                # A provider that declares no cap still gets a bounded list. An
                # unbounded prompt is not something to discover in production.
                limit=caps.max_vocabulary_terms or _UNCAPPED_VOCABULARY_LIMIT,
            )
        )

    # Counts only. The terms are the campaign's character and place names —
    # content the GM wrote, which does not belong in a log file.
    logger.info(
        "ASR vocabulary: %d term(s), provider=%s style=%s limit=%s%s",
        len(vocabulary),
        caps.name,
        caps.vocabulary.value,
        caps.max_vocabulary_terms,
        f" ({context})" if context else "",
    )
    return vocabulary


def resolve_asr_vocabulary_style(whisper_cfg) -> str | None:
    """Which vocabulary mechanism this run's transcription requests used (#577).

    A **read** of what discovery already learned, not a probe: call it after
    ``resolve_asr_vocabulary`` has warmed the per-endpoint cache and it is a
    dictionary lookup. The same idiom, and the same ordering requirement, as
    ``usage_service.resolve_asr_identity`` — ``provider.capabilities`` is
    pessimistic until something has asked.

    Returned as the enum's string rather than the enum, because it is on its way
    to a text column and to ``docs/API.md``: a build that grows a fourth style
    must not make an older reader of the stored value fail.

    ``None`` when there is no configured endpoint, or when resolving the
    provider raised — the same "unknown is not a blank string" the usage
    telemetry keeps. Never raises: this is provenance, and a provenance stamp
    must not be what fails a recording.
    """
    if whisper_cfg is None:
        return None
    try:
        from app.providers.registry import asr_provider_for

        provider = asr_provider_for(whisper_cfg)
        return provider.capabilities.vocabulary.value
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning("Could not record which ASR vocabulary style was used: %s", exc)
        return None


async def resolve_person_names(
    db, campaign_id, identities, *, context: str = ""
) -> frozenset[str] | None:
    """The names the hallucination filter must not treat as prompt echoes (#569).

    Returns the campaign's character, NPC and deity names, plus the characters the
    resolved speakers are playing tonight — or **None** when they could not be
    read at all.

    None is not an empty set, and the difference decides whether a rule runs. The
    prompt-echo rule drops a segment that is nothing but one of the terms this run
    sent to the ASR, *unless* the term names a person; with an empty allow-list it
    would happily delete "Wilhelmina?". So a caller that gets None disables the
    rule instead of running it without its exceptions, and the failure costs a
    handful of surviving hallucinations rather than somebody's line.

    Never raises, for the same reason ``resolve_asr_vocabulary`` does not: a query
    against the wiki must not be the thing that fails a recording. Kept out of
    ``process_audio`` so "which names are exempt" can be tested against a real
    campaign without running a whole transcription.
    """
    from app.services.vocabulary_service import campaign_person_names

    # From the tracks, so a character resolved for tonight's session is exempt
    # even if the row it came from has since been renamed. Free — the identities
    # are already in memory — and it is the only part of this that cannot fail.
    spoken = {name for ident in (identities or []) for name in (ident.characters or ())}
    try:
        names = await campaign_person_names(db, campaign_id)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning(
            "Could not resolve the person-name allow-list%s: %s — the "
            "hallucination filter will skip its prompt-echo rule for this run",
            f" ({context})" if context else "",
            exc,
        )
        return None
    return frozenset(spoken | names)


async def resolve_character_aliases(db, campaign_id, *, context: str = "") -> dict:
    """``{misspelling: real name}`` for this campaign's characters (#579).

    What ``audio_service.snap_names`` corrects the transcript with. Read from
    every character in the campaign rather than from tonight's speakers: players
    say each other's characters' names, and an absent player's character is one
    of the names most likely to be said and least likely to be transcribed
    right, because nobody on the call is introducing themselves as it.

    Never raises, for the same reason ``resolve_asr_vocabulary`` does not — a
    query against the campaign must not be the thing that fails a recording. An
    empty map on failure is a transcript with the names as Whisper heard them,
    which is what every release before this one produced.

    Kept out of ``process_audio`` so "which corrections apply" can be tested
    against a real campaign without running a whole transcription.
    """
    from app.services.vocabulary_service import campaign_character_aliases

    try:
        aliases = await campaign_character_aliases(db, campaign_id)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning(
            "Could not resolve the character alias map%s: %s — this session's "
            "transcript will keep whatever spelling the transcriber produced",
            f" ({context})" if context else "",
            exc,
        )
        return {}
    # Counts only. The aliases are the campaign's character names, spelled
    # wrong; a log file is not where the GM put them.
    logger.info(
        "Character name corrections for campaign %s: %d alias(es)%s",
        campaign_id,
        len(aliases),
        f" ({context})" if context else "",
    )
    return aliases


def lore_match_chunk_index(entry_type: str) -> int:
    """Return the synthetic lore_extract_cache chunk_index for an entry type.

    Negative so match rows stay distinguishable from real chunk rows (>= 0).
    The digest must be stable across interpreter processes — the builtin hash()
    is PYTHONHASHSEED-salted, so a worker restart mid-pipeline would orphan
    every checkpointed match row.
    """
    digest = hashlib.sha1(entry_type.encode()).hexdigest()
    return -(int(digest, 16) % 10_000 + 1)


def _send_calendar_invites(
    session_id: str,
    method: str,
    reason: str = "",
    withdrawn_from: tuple[datetime, datetime | None] | None = None,
) -> None:
    """Email opted-in campaign members a per-member iCalendar (iTIP) invite.

    ``method`` is ``"REQUEST"`` (session confirmed or rescheduled — called
    from send_session_confirmed) or ``"CANCEL"`` (called from
    send_session_cancelled). Issue #189. ``withdrawn_from`` is the start and
    end a ``CANCEL`` takes back when the session itself goes on without a time
    (withdraw_calendar_invites).

    Additive and best-effort: any failure (bad session_id, DB hiccup, SMTP
    down) is logged and swallowed rather than raised, so this step can never
    turn an otherwise-successful Discord/bot notification into a Celery
    retry, and can never break callers (e.g. tests) that invoke these tasks
    directly with a synthetic session_id.
    """
    try:
        _send_calendar_invites_impl(
            session_id, method, reason=reason, withdrawn_from=withdrawn_from
        )
    except Exception as exc:
        logger.warning(
            "Calendar invite dispatch failed (session=%s method=%s): %s",
            session_id,
            method,
            exc,
        )


def _send_calendar_invites_impl(
    session_id: str,
    method: str,
    reason: str = "",
    withdrawn_from: tuple[datetime, datetime | None] | None = None,
) -> None:
    import asyncio
    import uuid as _uuid

    from sqlalchemy import select as _select

    from app.database import task_session
    from app.models.campaign import CampaignMember
    from app.models.session import Session as _Session
    from app.models.user import User
    from app.services import calendar_service, reader_time, settings_service

    async def _build() -> list[dict]:
        session_uuid = _uuid.UUID(session_id)
        async with task_session() as db:
            session = await db.get(_Session, session_uuid)
            if session is None:
                return []
            if withdrawn_from is not None:
                if session.confirmed_time is not None:
                    # Confirmed again before this ran: that invite replaces the
                    # old one, and a withdrawal now would take it away.
                    return []
                # The old time, on a copy nothing will save.
                db.expunge(session)
                session.confirmed_time, session.end_time = withdrawn_from
            if session.confirmed_time is None:
                return []
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            if campaign is None:
                return []

            rows = await db.execute(
                _select(CampaignMember, User)
                .join(User, User.id == CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == campaign.id,
                    User.email.isnot(None),
                    User.calendar_invite_opt_in == True,  # noqa: E712
                )
            )
            # One invite per address, each with its reader's own time (#736).
            recipients: dict[str, User] = {}
            for _member, user in rows.all():
                if user.email:
                    recipients.setdefault(user.email, user)
            recipient_emails = sorted(recipients)
            if not recipient_emails:
                return []

            # Checked here via task_session()'s disposable per-call engine
            # (see #129 — task modules must never touch the pooled engine
            # email_backend._load_config() uses) so a campaign with opted-in
            # members but no SMTP config is a cheap no-op. The actual send
            # below still re-checks via email_backend.send_calendar_invite.
            cfg = await settings_service.get_smtp_config(db)
            if cfg is None or not cfg.from_address:
                return []
            organizer_email = cfg.from_address

            title = display_title(session)
            verb = "canceled" if method == "CANCEL" else "Confirmed"
            # The number in the subject (D86, O8): a mailbox with several
            # campaigns' worth of "Session Confirmed" lines needs it at a
            # glance as much as the calendar grid does.
            subject = f"[Quest Board] Session {session.number} {verb}: {title}"
            if withdrawn_from is not None:
                subject = (
                    f"[Quest Board] Session {session.number} is back to a vote: {title}"
                )
                heading = "🗳️ Back to a vote"
                action = (
                    "The GM is asking for a new time. This email removes the old "
                    "one from your calendar. Vote in Quest Board."
                )
            elif method == "CANCEL":
                heading = "❌ Session canceled"
                action = "The GM canceled this session. This email removes it from your calendar."
            else:
                heading = "📅 Calendar invite"
                # No reply-asking here (O8): the invite's own RSVP=FALSE says
                # the same thing to the calendar client. A "Yes" pressed in
                # Gmail or Outlook would go to Quest Board's own from-address,
                # which nothing reads.
                action = (
                    "Add this session to your calendar with the attached invite. "
                    "RSVP in Quest Board."
                )
            # HTML-escape the GM-controlled campaign name and session title
            # before interpolating them into the email body (they are free text).
            campaign_name_safe = html.escape(campaign.name)
            title_safe = html.escape(title)
            # The GM's reason, on a cancellation that has one (D101). Free text
            # too, so escaped like the rest.
            why = (
                f"<p><strong>Why:</strong> {html.escape(reason)}</p>"
                if method == "CANCEL" and reason
                else ""
            )
            session_url = f"{settings.app_url.rstrip('/')}/sessions/{session.id}"

            def html_body(reader: User, stop_url: str) -> str:
                # The reader's zone, else the campaign's, else UTC, with the
                # abbreviation (#736): it used to be UTC for everybody.
                when = html.escape(
                    reader_time.format_for_reader(
                        session.confirmed_time, reader, campaign
                    )
                )
                return (
                    f"<h2>{heading}</h2>"
                    f"<p><strong>Campaign:</strong> {campaign_name_safe}</p>"
                    f"<p><strong>Session:</strong> {title_safe}</p>"
                    f"<p><strong>When:</strong> {when}</p>"
                    f"{why}"
                    f"<p>{action}</p>"
                    f"<p><a href='{html.escape(session_url, quote=True)}'>"
                    f"Open it in Quest Board</a></p>"
                    f"<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board · "
                    f"<a href='{html.escape(stop_url, quote=True)}'>"
                    f"Change what you get</a>.</p>"
                )

            built = []
            for email in recipient_emails:
                stop_url = stop_url_for(recipients[email])
                built.append(
                    {
                        "to_address": email,
                        "organizer_email": organizer_email,
                        "subject": subject,
                        "html_body": html_body(recipients[email], stop_url),
                        "ics_text": calendar_service.build_itip_invite(
                            session,
                            campaign.name,
                            organizer_email=organizer_email,
                            attendee_email=email,
                            method=method,
                            reason=reason,
                        ),
                        "stop_url": stop_url,
                    }
                )
            return built

    from app.config import settings
    from app.services import email_tokens

    def stop_url_for(reader: User) -> str:
        token = email_tokens.make_stop_token(
            reader.id, email_tokens.CALENDAR_INVITES_WHAT
        )
        return f"{settings.app_url.rstrip('/')}/email/stop?t={token}"

    loop = asyncio.new_event_loop()
    try:
        invites = loop.run_until_complete(_build())
    finally:
        loop.close()

    for invite in invites:
        email_backend.send_calendar_invite(
            to_address=invite["to_address"],
            organizer_email=invite["organizer_email"],
            subject=invite["subject"],
            html_body=invite["html_body"],
            ics_text=invite["ics_text"],
            method=method,
            stop_url=invite["stop_url"],
        )


def _post_bot_notification(bot_url: str, bot_key: str, payload: dict) -> bool:
    """POST a notification directly to the bot when a bot URL is configured."""
    if not bot_url:
        return False

    import httpx

    response = httpx.post(
        f"{bot_url.rstrip('/')}/notify",
        json=payload,
        headers={"X-Bot-Key": bot_key},
        timeout=10,
    )
    response.raise_for_status()
    return True


def _campaign_is_in_trash(campaign_id: str) -> bool:
    """For the tasks that carry a campaign's details instead of loading it.

    A campaign that no longer exists, or an id that is not one, is not "in the
    trash": the caller goes on with what it was given.
    """
    import asyncio
    import uuid as _uuid

    from app.database import task_session

    try:
        campaign_uuid = _uuid.UUID(campaign_id)
    except ValueError:
        return False

    async def _run() -> bool:
        async with task_session() as db:
            campaign = await db.get(Campaign, campaign_uuid)
            return campaign is not None and campaign.deleted_at is not None

    return asyncio.run(_run())


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_confirmed",
)
def send_session_confirmed(
    self,
    session_id: str,
    campaign_name: str,
    session_title: str,
    confirmed_time_iso: str,
    webhook_url: str,
    *,
    guild_id: str = "",
    notification_channel_id: str = "",
    campaign_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Notify members immediately when a session is confirmed.

    If the campaign has a guild_id, the notification is published to the bot
    over Redis instead of routed to the webhook.

    ``post_extra`` is what the post needs beyond this task's own arguments —
    the session's number and the campaign's voice channel (lane 10,
    ``bot_post_facts``). A keyword with a default, so a task queued before
    lane 10 still runs, and its post simply has no number or Where.
    """
    try:
        confirmed_time = datetime.fromisoformat(confirmed_time_iso).replace(
            tzinfo=timezone.utc
        )
        title = session_title or _named_by_number(post_extra)

        # Deleted between the confirmation and this task (#1592). An archived
        # campaign still announces: a person confirmed this session by hand.
        if (guild_id or webhook_url) and _campaign_is_in_trash(campaign_id):
            logger.info(
                "send_session_confirmed: campaign is in the trash session=%s",
                session_id,
            )
            return

        # Published to the bot over Redis when the campaign has a guild_id;
        # otherwise (or on bot delivery failure) falls back to the webhook.
        # Unlike before, a successful bot publish no longer short-circuits the
        # whole task — the calendar-invite step below must still run, since
        # it's independent of Discord/bot configuration (issue #189).
        bot_notified = False
        if guild_id:
            try:
                publish_bot_event(
                    {
                        "event_type": "session_confirmed",
                        "session_id": session_id,
                        "campaign_id": campaign_id,
                        "guild_id": guild_id,
                        "channel_id": notification_channel_id,
                        "extra": {
                            **(post_extra or {}),
                            "confirmed_time": confirmed_time_iso,
                            "campaign_name": campaign_name,
                            **session_url_extra(session_id),
                        },
                    },
                )
                bot_notified = True
            except Exception as exc:
                import logging

                bot_event_delivery_failed_total.inc()
                logging.getLogger(__name__).warning(
                    "Bot notify (session_confirmed) failed, falling back to webhook: %s",
                    exc,
                )

        # The campaign's own webhook, if it has one. The email leg that used to
        # run here too is gone (#736): each member's confirmation is the
        # ``session_confirmed`` notification written beside this task.
        if not bot_notified and webhook_url:
            for backend in _BACKENDS:
                backend.send_confirmation(
                    campaign_name=campaign_name,
                    session_title=title,
                    confirmed_time=confirmed_time,
                    webhook_url=webhook_url,
                )

        # Per-member iCalendar (iTIP) invites to opted-in members — additive,
        # independent of the Discord/bot/webhook path above (issue #189).
        _send_calendar_invites(session_id, method="REQUEST")
    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_recap_email",
)
def send_recap_email(self, session_id: str) -> None:
    """Send a post-session recap email to opted-in attendees.

    Fired after the bot uploads a transcript via POST /api/bot/sessions/{id}/transcript.
    Only sends if:
      - The campaign has recap_email_enabled = True
      - The recipient user has recap_email_opt_in = True and has an email address
      - SMTP is configured
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.session import Session
        from app.models.session_attendance import SessionAttendance
        from app.models.user import User
        from app.services.settings_service import get_smtp_config
        from sqlalchemy import select

        loop = asyncio.new_event_loop()
        try:

            async def _fetch():
                async with task_session() as db:
                    session = await db.get(Session, session_id)
                    if session is None:
                        return None
                    # From here on the session exists, so every outcome is
                    # recordable against it (#380).
                    await pst.mark(db, session.id, pst.RECAP_EMAIL, pst.RUNNING)

                    async def _skip(reason: str):
                        await pst.mark(
                            db, session.id, pst.RECAP_EMAIL, pst.SKIPPED, reason
                        )
                        return None

                    campaign = await campaign_service.get_live_campaign(
                        db, session.campaign_id
                    )
                    if campaign is None or not campaign.recap_email_enabled:
                        return await _skip(
                            "Recap emails are turned off for this campaign."
                        )
                    if _archived_so_stays_quiet(
                        campaign, "send_recap_email", session_id
                    ):
                        return await _skip(
                            "The campaign is archived, so it sends nothing."
                        )
                    smtp_cfg = await get_smtp_config(db)
                    if smtp_cfg is None:
                        return await _skip(
                            "No mail server is configured for this instance."
                        )
                    # Attendees who opted in and have an email address.
                    #
                    # The opt-in is read through
                    # ``notification_settings_service`` rather than off
                    # ``users.recap_email_opt_in`` directly (#655): the
                    # (recaps, email) cell of the notification grid is now
                    # the one truth about who wants the write-up afterwards,
                    # and the column is its default. Everyone who had opted in
                    # before is still here — ``f5a6b7c8d9eb`` wrote them an
                    # explicit row, ``b8c9d0e1f2a3`` moved it into the
                    # ``recaps`` category D48 gives it, and the service falls
                    # back to the column anyway — so nobody's mail changes.
                    # What is new is that muting a campaign silences its recap
                    # too, which is what muting means.
                    att_result = await db.execute(
                        select(SessionAttendance, User)
                        .join(User, User.id == SessionAttendance.user_id)
                        .where(
                            attendance_service.was_there(session.id),
                            User.email.isnot(None),
                        )
                    )
                    attendees = {row.User.id: row.User for row in att_result}
                    from app.services import notification_settings_service

                    wants = await notification_settings_service.enabled_user_ids(
                        db, attendees.keys(), "recaps", "email"
                    )
                    wants = await notification_settings_service.filter_unmuted(
                        db, wants, session.campaign_id
                    )
                    recipients = [
                        (user.id, user.email)
                        for uid, user in attendees.items()
                        if uid in wants
                    ]
                    return {
                        "session_title": display_title(session),
                        "campaign_name": campaign.name,
                        "summary": session.summary or "",
                        "smtp_cfg": smtp_cfg,
                        "recipients": recipients,
                    }

            data = loop.run_until_complete(_fetch())
        finally:
            loop.close()

        if data and not data["recipients"]:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.SKIPPED,
                "Nobody on the attendance list has opted in to recap emails.",
            )
        if not data or not data["recipients"]:
            return

        from app.config import settings
        from app.services import email_tokens

        sent = 0
        refused: list[str] = []
        for user_id, to_email in data["recipients"]:
            stop_url = (
                f"{settings.app_url.rstrip('/')}/email/stop?t="
                f"{email_tokens.make_stop_token(user_id, email_tokens.stop_what('recaps'))}"
            )
            try:
                email_backend.send_recap(
                    to_address=to_email,
                    session_title=data["session_title"],
                    campaign_name=data["campaign_name"],
                    summary=data["summary"],
                    stop_url=stop_url,
                )
                sent += 1
            except Exception as exc:
                logger.warning("Recap email to %s failed: %s", to_email, exc)
                refused.append(type(exc).__name__)

        # #380 — "the mail server refused every address" used to be a log line
        # nobody reads and a party that never got its recap. Some-but-not-all
        # still counts as sent, with the shortfall recorded.
        if sent == 0:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.FAILED,
                f"The mail server refused every recipient ({refused[0]})."
                if refused
                else "The mail server refused every recipient.",
            )
        else:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.SUCCEEDED,
                f"Sent to {sent} of {sent + len(refused)} recipients."
                if refused
                else None,
                # "To four people" on the GM's checklist (SESS-4).
                sent=sent,
            )

    except Exception as exc:
        pst.mark_sync(
            session_id,
            pst.RECAP_EMAIL,
            pst.FAILED,
            f"{type(exc).__name__}: {exc}",
        )
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.generate_lore_proposals",
)
def generate_lore_proposals(self, session_id: str) -> None:
    """Generate bot lore proposals from a session summary/transcript.

    Routes to multi-pass (default) or single-pass based on the admin setting.
    Fired automatically after process_audio completes summarisation, and can
    also be triggered manually via POST /api/sessions/{id}/lore-proposals/generate.
    Stores status on the session so the frontend can poll without blocking.
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.session import LoreGenerationStatus, Session
        from app.services import lore_service, settings_service
        from app.services.settings_service import LORE_PIPELINE_SINGLE_PASS

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session is None:
                    logger.warning(
                        "generate_lore_proposals: session %s not found", session_id
                    )
                    return

                # A transcript in the bin is sent to no model (#680): the
                # run reads the summary alone, as it does for a session
                # whose transcript has gone.
                from app.retention import readable_transcript

                transcript = readable_transcript(session)
                if not (session.summary or transcript):
                    session.lore_generation_status = LoreGenerationStatus.failed
                    session.lore_generation_error = (
                        "No summary or transcript available."
                    )
                    await db.commit()
                    return

                pipeline_mode = await settings_service.get_lore_pipeline_mode(db)

                if pipeline_mode == LORE_PIPELINE_SINGLE_PASS:
                    # ── Single-pass (legacy) ──────────────────────────
                    try:
                        await lore_service.generate_session_lore_proposals(db, session)
                        if await _lore_run_cleared(db, session_id):
                            await lore_service.clear_pending_bot_proposals(
                                db, session.campaign_id, session.id
                            )
                            await db.commit()
                            return
                        session.lore_generation_status = LoreGenerationStatus.ready
                        session.lore_generation_error = None
                        await db.commit()
                        # Relationship proposals are NOT fired here (#286).
                        # This task only considers entries with
                        # proposed_by_bot == False, and everything just written
                        # is an unapproved proposal — firing now would run over
                        # a set that structurally excludes the new material.
                        # lore_service.approve_lore_proposal schedules it
                        # instead, debounced, when entries actually become canon.
                    except Exception as exc:
                        logger.error(
                            "generate_lore_proposals (single-pass) failed: session=%s error=%s",
                            session_id,
                            exc,
                        )
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = str(exc)
                        await db.commit()
                else:
                    # ── Multi-pass ────────────────────────────────────
                    # Clear any previous cache rows for this session.
                    from sqlalchemy import delete as _delete
                    from app.models.lore_extract_cache import LoreExtractCache

                    await db.execute(
                        _delete(LoreExtractCache).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id)
                        )
                    )
                    session.lore_generation_status = LoreGenerationStatus.extracting
                    session.lore_generation_error = None
                    # Sign of life, so a healthy run does not age into "stuck"
                    # and invite a duplicate (#416).
                    session.lore_generation_progress_at = datetime.now(timezone.utc)
                    await db.commit()

                    # Chunk on segment boundaries where the rows exist (#335).
                    #
                    # A chunk that starts mid-utterance hands the extractor half
                    # a sentence with no speaker attached, and one that ends
                    # mid-utterance truncates a statement so the extractor reads
                    # a claim nobody made. Since #335 the structure to avoid
                    # that exists — but only for sessions recorded after it, as
                    # the migration deliberately did not backfill. Sessions
                    # without rows fall back to the character-based chunker and
                    # behave exactly as they did before.
                    from sqlalchemy import select as _seg_select

                    from app.models.transcript_segment import TranscriptSegment

                    segment_rows = (
                        list(
                            (
                                await db.execute(
                                    _seg_select(TranscriptSegment).where(
                                        TranscriptSegment.session_id
                                        == _uuid.UUID(session_id)
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                        # The rows are the transcript too (#335), so a
                        # binned one's are not read either (#680).
                        if transcript is not None
                        else []
                    )
                    chunks = lore_service.chunk_transcript_for_extraction(
                        session.summary, transcript, segment_rows
                    )

                    if not chunks:
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = "No text to extract from."
                        await db.commit()
                        return

                    # Fire one extract task per chunk, then deduplicate.
                    from celery import group, chain

                    extract_group = group(
                        lore_chunk_extract.s(session_id, i, chunk)
                        for i, chunk in enumerate(chunks)
                    )
                    # Chain: all extracts → deduplicate (which fans out match tasks).
                    workflow = chain(
                        extract_group,
                        lore_deduplicate_extracts.si(session_id),
                    )
                    workflow.delay()
                    logger.info(
                        "generate_lore_proposals (multi-pass): session=%s queued %d chunk(s)",
                        session_id,
                        len(chunks),
                    )

        asyncio.run(_run())

    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.clear_wiki_suggestions",
)
def clear_wiki_suggestions(self, session_id: str) -> None:
    """Discard a session's unapproved wiki suggestions after its summary changes (#610).

    Fired by the non-first-time branch of the summary fan-out — a canonical-
    name pick or a GM hand-edit reran summarisation, which means whatever bot
    proposals are sitting in ``lore_generation_status`` were extracted from
    content that may no longer exist. Rather than let a GM approve a
    suggestion for a scene that got rewritten out from under it, this deletes
    the still-pending ones and resets the session's lore state to the same
    NULL it carries before "Suggest wiki updates" is ever pressed — which is
    what sends the session page's button back to offering a fresh run
    instead of showing "ready"/"failed" chrome for a run that no longer
    corresponds to the current summary.

    Approved entries (``proposed_by_bot == False``) are never touched — see
    ``lore_service.clear_pending_bot_proposals``, which this delegates the
    actual delete to.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from sqlalchemy import delete as _delete

        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import Session
        from app.services import lore_service

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session is None:
                    _logger.warning(
                        "clear_wiki_suggestions: session %s not found", session_id
                    )
                    return

                deleted = await lore_service.clear_pending_bot_proposals(
                    db, session.campaign_id, session.id
                )

                # What a run still going has read goes too, and with no status
                # it stops at its next step (``_lore_run_cleared``, #1696).
                await db.execute(
                    _delete(LoreExtractCache).where(
                        LoreExtractCache.session_id == session.id
                    )
                )
                session.lore_generation_status = None
                session.lore_generation_error = None
                session.lore_generation_progress_at = None
                await db.commit()

                _logger.info(
                    "clear_wiki_suggestions: session=%s cleared %d pending "
                    "proposal(s) and reset lore_generation_status",
                    session_id,
                    deleted,
                )

        asyncio.run(_run())

    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


# ── Multi-pass lore pipeline tasks ────────────────────────────────────────────


async def _lore_run_cleared(db, session_id: str) -> bool:
    """Whether the summary changed under this run and its suggestions were
    cleared (#1696): what it read is out of date, so it writes nothing.

    Holds the session's row until the next commit, so that a clear comes wholly
    before the step's write or wholly after it, and then removes it.
    """
    import uuid as _uuid

    from sqlalchemy import select

    from app.models.session import Session

    status = (
        await db.execute(
            select(Session.lore_generation_status)
            .where(Session.id == _uuid.UUID(session_id))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if status is None:
        logger.info("lore run: session=%s was cleared; stopping", session_id)
    return status is None


async def _mark_lore_generation_failed_async(session_id: str, message: str) -> None:
    """Move a session's lore generation to the terminal ``failed`` state."""
    import uuid as _uuid

    from app.database import task_session
    from app.models.session import LoreGenerationStatus, Session

    try:
        sid = _uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError):
        logger.error("_mark_lore_generation_failed: invalid session_id %r", session_id)
        return

    async with task_session() as db:
        session = await db.get(Session, sid)
        if session is None:
            return
        # Don't clobber a terminal state a later phase already reached. The
        # phases fan out, so a slow match task can fail after consolidate has
        # already written `ready` — marking that session failed would be a lie.
        if session.lore_generation_status in (
            LoreGenerationStatus.ready,
            LoreGenerationStatus.failed,
        ):
            return
        session.lore_generation_status = LoreGenerationStatus.failed
        session.lore_generation_error = message
        await db.commit()


def _mark_lore_generation_failed(session_id: str, message: str) -> None:
    """Sync wrapper for the Celery failure hook.

    Swallows everything and never re-raises — a failure handler that itself
    fails would leave the very state it exists to clean up.
    """
    import asyncio

    try:
        asyncio.run(_mark_lore_generation_failed_async(session_id, message))
    except Exception as exc:  # pragma: no cover — defensive
        logger.error(
            "could not mark lore generation failed for session %s: %s",
            session_id,
            type(exc).__name__,
        )


class LoreGenerationTask(celery_app.Task):
    """Base for the multi-pass lore tasks — never leave a session mid-flight.

    Each phase sets ``lore_generation_status`` to ``extracting`` or ``matching``
    before doing work, but nothing used to clear it when a task ran out of
    retries: Celery raised MaxRetriesExceededError, the task died, and the
    session sat in a non-terminal state forever, showing "generating…" in the UI
    with no error and no way to tell it had stopped (#287).

    ``on_failure`` fires once, after the final retry is exhausted, so this marks
    the session failed exactly when the pipeline has genuinely given up. Every
    task using this base takes ``session_id`` as its first positional argument.
    """

    def on_failure(self, exc, task_id, args, kwargs, einfo):  # noqa: D102
        session_id = args[0] if args else kwargs.get("session_id")
        if not session_id:
            return
        logger.error(
            "%s permanently failed for session %s: %s",
            self.name,
            session_id,
            type(exc).__name__,
        )
        _mark_lore_generation_failed(
            str(session_id), f"Lore generation failed: {type(exc).__name__}"
        )


#: What an AI service answers when it will answer the same again: a request it
#: cannot read, a key it rejects, a model it does not have, a prompt too large.
FINAL_REFUSALS = frozenset({400, 401, 402, 403, 404, 413, 422})


def _retry_unless_permanent(task, exc):
    """Retry transient failures; let permanent ones fail straight through.

    An unconfigured LLM will still be unconfigured after every backoff, so
    retrying it just delays the inevitable by minutes and makes the eventual
    failure look like a timeout rather than a configuration problem (#287).
    The same goes for a key the service rejects or a request it refuses (#1670).
    Raising here reaches ``on_failure``, which records a terminal status.

    ``exc`` can itself already be a ``celery.exceptions.Retry`` — the one
    ``lore_consolidate_proposals`` raises via ``self.retry()`` when match
    tasks are still running is an ``Exception`` subclass, so it lands in the
    same ``except Exception`` block this helper is called from. Calling
    ``task.retry()`` a second time here published a *second* retry message
    with the same countdown as the first, so two identical deliveries of the
    same retry ran concurrently and every write downstream of it — the wiki
    proposals themselves — happened twice (#609). ``Retry`` has already done
    its job by the time it reaches here, so let it straight through instead
    of retrying the retry.
    """
    from app.providers.errors import ProviderError
    from app.services.settings_service import LlmNotConfiguredError

    if isinstance(exc, CeleryRetry):
        raise exc
    if isinstance(exc, LlmNotConfiguredError):
        raise exc
    if isinstance(exc, ProviderError) and exc.status_code in FINAL_REFUSALS:
        raise exc
    raise task.retry(
        exc=exc, countdown=task.default_retry_delay * (2**task.request.retries)
    )


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_chunk_extract",
)
def lore_chunk_extract(
    self, session_id: str, chunk_index: int, chunk_text: str
) -> None:
    """Phase 2 — extract candidate lore entities from one transcript chunk.

    Saves results to lore_extract_cache so they survive worker restarts.

    A chunk the endpoint rejects as too large for its context window gets one
    retry (#613, #614): ``chunk_transcript_for_extraction`` sizes chunks by
    character count, which is only a proxy for the token count the endpoint
    itself enforces, and a diarized transcript's stamps and short disfluent
    fragments push the real token count above what that proxy assumed more
    often than ordinary prose would. On a
    ``llm_service.ContextWindowExceededError`` the ratio the endpoint just
    measured is recorded and *this chunk's own text* — not the whole
    session's — is re-chunked at the corrected size and tried again, once. If
    every re-chunked piece still fails, this re-raises rather than absorbing
    it into "found nothing": that is exactly what happened before #614 (a
    plain ``RuntimeError``, indistinguishable from any other call failure),
    and this task's existing retry/failure handling
    (``_retry_unless_permanent`` / ``LoreGenerationTask.on_failure``) is where
    a chunk that could not be read at all is supposed to end up.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import (
            audio_service,
            lore_service,
            pronoun_context,
            session_service,
            settings_service,
        )
        from app.services.llm_service import (
            ContextWindowExceededError,
            chars_for_token_budget,
            effective_prompt_budget_tokens,
            record_context_ratio,
            resolve_window,
        )

        async def _run():
            async with task_session() as db:
                import uuid as _campaign_uuid

                # This campaign's own LLM if it has one, the instance's
                # otherwise (#128).
                campaign_id = await session_service.get_campaign_id(
                    db, _campaign_uuid.UUID(session_id)
                )
                # Policy 1 (require it) — see settings_service's module docstring.
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=campaign_id
                )
                # Whose pronouns the extractor is told (#999): the players',
                # their characters', and those of the table's wiki pages this
                # chunk names. A description written here becomes a page.
                pronoun_notes = await pronoun_context.notes(
                    db,
                    campaign_id,
                    world_text=chunk_text,
                    context=f"session={session_id} chunk={chunk_index}",
                )
                try:
                    extracts = await audio_service.extract_lore_from_chunk(
                        chunk_text,
                        llm_cfg,
                        pronoun_notes=pronoun_notes,
                    )
                except ContextWindowExceededError as exc:
                    _logger.warning(
                        "lore_chunk_extract: chunk %d rejected as too large "
                        "for the endpoint's context window (session=%s, "
                        "estimated %d tokens; the endpoint counted %d against "
                        "a %d-token window) — recording the ratio and "
                        "re-chunking this piece once",
                        chunk_index,
                        session_id,
                        exc.estimated_tokens,
                        exc.n_prompt_tokens,
                        exc.n_ctx,
                    )
                    record_context_ratio(
                        llm_cfg.endpoint_url,
                        n_prompt_tokens=exc.n_prompt_tokens,
                        estimated_tokens=exc.estimated_tokens,
                    )
                    corrected_tokens = effective_prompt_budget_tokens(
                        resolve_window(llm_cfg.context_tokens), llm_cfg.endpoint_url
                    )
                    corrected_chars = chars_for_token_budget(corrected_tokens)
                    sub_chunks = lore_service.chunk_text(
                        chunk_text, corrected_chars
                    ) or [chunk_text]
                    extracts = []
                    sub_ok = False
                    for sub in sub_chunks:
                        try:
                            sub_extracts = await audio_service.extract_lore_from_chunk(
                                sub, llm_cfg, pronoun_notes=pronoun_notes
                            )
                        except Exception as retry_exc:  # noqa: BLE001
                            _logger.warning(
                                "lore_chunk_extract: retry after re-chunk "
                                "still failed for chunk %d (session=%s): %s",
                                chunk_index,
                                session_id,
                                type(retry_exc).__name__,
                            )
                            continue
                        sub_ok = True
                        extracts.extend(sub_extracts)
                    if not sub_ok:
                        # One retry, not a loop (#572's reasoning, applied
                        # here) — every re-chunked piece failed too, so this
                        # chunk is given up on exactly as it would have been
                        # before #614: re-raise into the task's existing
                        # retry/failure handling below.
                        raise
                import uuid as _uuid

                if await _lore_run_cleared(db, session_id):
                    return
                cache_row = LoreExtractCache(
                    session_id=_uuid.UUID(session_id),
                    chunk_index=chunk_index,
                    extracts=extracts,
                )
                db.add(cache_row)
                await db.commit()
                _logger.info(
                    "lore_chunk_extract: session=%s chunk=%d extracted %d candidates",
                    session_id,
                    chunk_index,
                    len(extracts),
                )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    max_retries=1,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.lore_deduplicate_extracts",
)
def lore_deduplicate_extracts(self, session_id: str) -> None:
    """Phase 3 — merge duplicate extracts, then fan out per-category match tasks.

    Reads all rows from lore_extract_cache for this session, deduplicates via
    LLM, groups by entry_type, and fires one lore_match_category task per type.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from sqlalchemy import select as _select
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session
        from app.services import audio_service, session_service, settings_service

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                if await _lore_run_cleared(db, session_id):
                    return
                await db.commit()  # let go of the row: the model takes a while
                # Load all cached extracts for this session.
                rows = await db.execute(
                    _select(LoreExtractCache)
                    .where(LoreExtractCache.session_id == _uuid.UUID(session_id))
                    .order_by(LoreExtractCache.chunk_index)
                )
                all_extracts: list[dict] = []
                for row in rows.scalars():
                    all_extracts.extend(row.extracts or [])

                if not all_extracts:
                    _logger.warning(
                        "lore_deduplicate_extracts: no extracts found for session=%s",
                        session_id,
                    )
                    session = await db.get(Session, _uuid.UUID(session_id))
                    if session:
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = (
                            "The model found nothing for the wiki in this transcript."
                        )
                        await db.commit()
                    return

                # This campaign's own LLM if it has one (#128).
                campaign_id = await session_service.get_campaign_id(
                    db, _uuid.UUID(session_id)
                )
                # Policy 1 (require it) — see settings_service's module docstring.
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=campaign_id
                )

                deduped = await audio_service.deduplicate_extracts(
                    all_extracts,
                    llm_cfg,
                )
                _logger.info(
                    "lore_deduplicate_extracts: session=%s %d→%d after dedup",
                    session_id,
                    len(all_extracts),
                    len(deduped),
                )

                # Group by entry_type and fire one match task per category.
                from collections import defaultdict

                by_type: dict[str, list[dict]] = defaultdict(list)
                for item in deduped:
                    by_type[item.get("entry_type", "concept")].append(item)

                if await _lore_run_cleared(db, session_id):
                    return
                session = await db.get(Session, _uuid.UUID(session_id))
                if session:
                    session.lore_generation_status = LoreGenerationStatus.matching
                    session.lore_generation_progress_at = datetime.now(timezone.utc)
                    await db.commit()

                expected_types = list(by_type.keys())
                for entry_type, candidates in by_type.items():
                    lore_match_category.delay(
                        session_id, entry_type, candidates, expected_types
                    )

                # The 60 s wait (lane 8 #734, the reminder deferral). Every
                # ``lore_match_category`` checks, once it has written its own
                # row, whether every expected type is now in — and if so fires
                # consolidation itself, at ``countdown=0``. This call is the
                # *backstop*: a match task that fails after writing its row
                # (or a worker that dies mid-check) would otherwise leave
                # consolidation stuck forever, so it still runs unconditionally.
                # #609's lock makes a double delivery of consolidate harmless.
                lore_consolidate_proposals.apply_async(
                    args=[session_id, expected_types],
                    countdown=60,  # give match tasks time to complete
                )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_match_category",
)
def lore_match_category(
    self,
    session_id: str,
    entry_type: str,
    candidates: list[dict],
    expected_types: list[str] | None = None,
) -> None:
    """Phase 4 — match candidates for one entry_type against existing approved lore.

    Writes matched proposals to lore_extract_cache under a stable negative
    chunk_index per type so consolidate can collect them in one query.

    ``expected_types`` (lane 8 #734, the 60 s wait): once this task's own row
    is written, if every other expected type's row is already in too, this
    fires ``lore_consolidate_proposals`` immediately (``countdown=0``) rather
    than waiting for the 60 s backstop. ``None`` (an older-shaped call) skips
    the check — the backstop still runs.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.lore_entry import LoreType
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import (
            audio_service,
            lore_service,
            pronoun_context,
            settings_service,
            wiki_audience,
        )

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                # Validate entry_type; fall back to concept if unknown.
                try:
                    lore_type = LoreType(entry_type)
                except ValueError:
                    lore_type = LoreType.concept

                session = await db.get(
                    __import__("app.models.session", fromlist=["Session"]).Session,
                    _uuid.UUID(session_id),
                )
                if session is None:
                    return

                # Fetch existing approved entries of this type.
                approved = await lore_service.list_lore_entries(db, session.campaign_id)
                same_type = [e for e in approved if e.entry_type == lore_type]
                existing_for_prompt = [
                    {
                        "id": str(e.id),
                        # An unidentified item by the name the table knows.
                        "title": wiki_audience.table_title(e),
                        "body": wiki_audience.table_text(e)[:800],
                        # The page's own pronouns, on its own entry (#999).
                        **pronoun_context.page_field(e),
                    }
                    for e in same_type
                ]

                # Bounded per entry but not in count, so 200 NPCs was ~45k
                # tokens of prompt (#340). Ranked against what we are actually
                # trying to match rather than truncated arbitrarily: dropping
                # the wrong entry here does not just cost context, it creates a
                # duplicate wiki page for someone who already exists.
                from app.services.llm_service import rank_by_word_overlap

                needle = " ".join(
                    f"{c.get('title') or ''} {c.get('description') or ''}"
                    for c in candidates
                    if isinstance(c, dict)
                )
                ranked = rank_by_word_overlap(
                    needle, existing_for_prompt, _LORE_MATCH_MAX_EXISTING
                )
                if len(ranked) < len(existing_for_prompt):
                    _logger.info(
                        "lore_match_category: session=%s type=%s comparing against "
                        "%d of %d existing entries (most relevant first)",
                        session_id,
                        entry_type,
                        len(ranked),
                        len(existing_for_prompt),
                    )
                existing_for_prompt = ranked

                # Policy 1 (require it) — see settings_service's module docstring.
                # The session is already loaded, so this campaign's own LLM
                # costs nothing extra to resolve against (#128).
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=session.campaign_id
                )

                # The bodies written here are wiki text about the fiction, and
                # there is no transcript in this prompt: the characters'
                # pronouns, and no player's (#999). A page's own ride on its
                # entry above.
                proposals = await audio_service.match_extracts_to_lore(
                    candidates,
                    existing_for_prompt,
                    llm_cfg,
                    pronoun_notes=await pronoun_context.notes(
                        db,
                        session.campaign_id,
                        players=False,
                        context=f"session={session_id} type={entry_type}",
                    ),
                )
                _logger.info(
                    "lore_match_category: session=%s type=%s %d candidates→%d proposals",
                    session_id,
                    entry_type,
                    len(candidates),
                    len(proposals),
                )

                if await _lore_run_cleared(db, session_id):
                    return
                type_index = lore_match_chunk_index(entry_type)
                # Delete any previous match result for this type (idempotent retry).
                from sqlalchemy import delete as _delete

                await db.execute(
                    _delete(LoreExtractCache).where(
                        LoreExtractCache.session_id == _uuid.UUID(session_id),
                        LoreExtractCache.chunk_index == type_index,
                    )
                )
                db.add(
                    LoreExtractCache(
                        session_id=_uuid.UUID(session_id),
                        chunk_index=type_index,
                        extracts=proposals,
                    )
                )
                await db.commit()

                # The 60 s wait: this row may be the last one expected. If so,
                # fire consolidation now instead of leaving it to the 60 s
                # backstop scheduled in lore_deduplicate_extracts.
                if expected_types:
                    from sqlalchemy import select as _select

                    expected_indices = {
                        lore_match_chunk_index(t) for t in expected_types
                    }
                    completed = await db.execute(
                        _select(LoreExtractCache.chunk_index).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id),
                            LoreExtractCache.chunk_index < 0,
                        )
                    )
                    completed_indices = {row[0] for row in completed}
                    if expected_indices <= completed_indices:
                        lore_consolidate_proposals.apply_async(
                            args=[session_id, expected_types],
                            countdown=0,
                        )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    # Raised from 3 (lane 8 #734): the fast path (lore_match_category firing
    # this at countdown=0 once every type is in) makes this only a backstop
    # now, so it can afford to wait longer for a slow local model before
    # giving up. 3 retries at 30/60/120 s gave up after about 4.5 minutes
    # total; 6 at 30/60/120/240/480/960 s gives about 31.5.
    max_retries=6,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_consolidate_proposals",
)
def lore_consolidate_proposals(
    self, session_id: str, expected_types: list[str]
) -> None:
    """Phase 5 — collect match results, write final proposals, update session status.

    Retries up to 3 times (with backoff) if not all match tasks have finished yet.

    Takes a row lock on the session before reading anything, and re-checks
    "already ready, nothing left in the cache" after acquiring it — see the
    comment at the top of ``_run`` for why (#609). Celery delivers at least
    once regardless of what ``_retry_unless_permanent`` does about the
    Retry-leak this task used to have, so the write has to be safe against a
    second delivery on its own.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from sqlalchemy import select as _select, delete as _delete, func as _func
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                # Locked for the rest of this delivery, not just the final
                # write. Celery's at-least-once delivery means a second copy
                # of this exact message can be in flight even after the
                # Retry-swallowing fix in _retry_unless_permanent — a plain
                # redelivery after a worker restart, say — so the lock is the
                # backstop rather than the only defence (#609). A second
                # delivery queues behind the first's transaction right here.
                session = await db.scalar(
                    _select(Session)
                    .where(Session.id == _uuid.UUID(session_id))
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if session is None or session.lore_generation_status is None:
                    return  # gone, or cleared since this run read the summary

                # By the time a second delivery gets the lock, the first may
                # already have written the proposals, deleted the cache rows,
                # and set the session to `ready`. That combination — ready and
                # nothing left in the cache — is exactly what this delivery
                # would otherwise produce a second time, so treat it as "the
                # twin already finished" rather than redoing the write.
                if session.lore_generation_status == LoreGenerationStatus.ready:
                    remaining = await db.scalar(
                        _select(_func.count())
                        .select_from(LoreExtractCache)
                        .where(LoreExtractCache.session_id == _uuid.UUID(session_id))
                    )
                    if not remaining:
                        _logger.info(
                            "lore_consolidate_proposals: session=%s already "
                            "consolidated by a concurrent delivery — nothing "
                            "left to write",
                            session_id,
                        )
                        return

                # Load all negative-index rows (match results).
                rows = await db.execute(
                    _select(LoreExtractCache).where(
                        LoreExtractCache.session_id == _uuid.UUID(session_id),
                        LoreExtractCache.chunk_index < 0,
                    )
                )
                match_rows = list(rows.scalars())
                completed_types = {r.chunk_index for r in match_rows}
                expected_indices = {lore_match_chunk_index(t) for t in expected_types}
                missing = expected_indices - completed_types
                if missing:
                    # Not all match tasks done yet — retry after backoff.
                    _logger.info(
                        "lore_consolidate_proposals: session=%s waiting for %d more match task(s)",
                        session_id,
                        len(missing),
                    )
                    raise self.retry(
                        countdown=30 * (2**self.request.retries),
                        exc=RuntimeError("Waiting for match tasks"),
                    )

                # Collect all proposals from match rows.
                all_proposals: list[dict] = []
                for row in match_rows:
                    all_proposals.extend(row.extracts or [])

                _logger.info(
                    "lore_consolidate_proposals: session=%s %d total proposals",
                    session_id,
                    len(all_proposals),
                )

                # Delegate to existing lore_service to validate, dedup, cap, and write.
                from app.services.lore_service import (
                    _prepare_lore_proposals,
                    list_lore_entries,
                    create_bot_lore_proposals,
                )

                approved_entries = await list_lore_entries(db, session.campaign_id)
                valid_proposals, proposal_stats = _prepare_lore_proposals(
                    all_proposals,
                    approved_entries,
                    session.id,
                )

                await create_bot_lore_proposals(
                    db,
                    campaign_id=session.campaign_id,
                    session_id=session.id,
                    proposals=valid_proposals,
                )
                # Saving them let go of the row, and a clear may have waited.
                if await _lore_run_cleared(db, session_id):
                    return

                # Clean up cache rows.
                await db.execute(
                    _delete(LoreExtractCache).where(
                        LoreExtractCache.session_id == _uuid.UUID(session_id)
                    )
                )

                session.lore_generation_status = LoreGenerationStatus.ready
                session.lore_generation_error = None
                await db.commit()

                _logger.info(
                    "lore_consolidate_proposals: session=%s done — %d proposals, %d existing, %d duplicate, %d over limit, %d invalid skipped",
                    session_id,
                    len(valid_proposals),
                    proposal_stats["skipped_existing"],
                    proposal_stats["skipped_duplicate"],
                    proposal_stats["skipped_over_limit"],
                    proposal_stats["skipped_invalid"],
                )

                # Relationship proposals are deliberately not fired here —
                # see the note on the single-pass branch above (#286).

        asyncio.run(_run())

    except self.MaxRetriesExceededError:

        async def _fail():
            from app.database import task_session
            from app.models.session import LoreGenerationStatus, Session
            import uuid as _uuid

            async with task_session() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session:
                    session.lore_generation_status = LoreGenerationStatus.failed
                    session.lore_generation_error = (
                        "Consolidation timed out waiting for match tasks."
                    )
                    await db.commit()

        asyncio.run(_fail())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_vote_notification",
)
def send_vote_notification(
    self,
    campaign_name: str,
    session_title: str,
    webhook_url: str,
    mode: str,
    voter_name: str | None = None,
    *,
    session_id: str = "",
    campaign_id: str = "",
    guild_id: str = "",
    notification_channel_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Post a vote notification to the campaign's webhook or bot.

    mode="each_vote" — sent after every individual vote cast.
    mode="all_voted"  — sent once when all campaign members have voted.
    If guild_id is set, publishes to the bot for a rich embed.
    ``post_extra``: the session's number (lane 10, ``bot_post_facts``).
    """
    import httpx

    title = session_title or _named_by_number(post_extra)

    if guild_id:
        try:
            publish_bot_event(
                {
                    "event_type": "vote_update",
                    "session_id": session_id,
                    "campaign_id": campaign_id,
                    "guild_id": guild_id,
                    "channel_id": notification_channel_id,
                    "extra": {
                        **(post_extra or {}),
                        "mode": mode,
                        "voter_name": voter_name,
                        "campaign_name": campaign_name,
                        **session_url_extra(session_id),
                    },
                },
            )
            return  # bot event published; skip webhook
        except Exception as exc:
            import logging

            bot_event_delivery_failed_total.inc()
            logging.getLogger(__name__).warning(
                "Bot notify (vote_update) failed, falling back to webhook: %s", exc
            )

    if mode == "all_voted":
        message = f"🗳️ All players have voted on **{title}** in **{campaign_name}**."
    else:
        voter = voter_name or "Someone"
        message = f"🗳️ **{voter}** voted on **{title}** in **{campaign_name}**."

    # Re-validate at send time: rows written before write-time validation
    # existed would otherwise make this an SSRF primitive.
    if not is_discord_webhook_url(webhook_url):
        logger.warning(
            "Skipping vote notification: non-Discord webhook host "
            "(campaign=%s campaign_id=%s host=%s)",
            campaign_name,
            campaign_id or "<unknown>",
            url_host(webhook_url),
        )
        return

    try:
        resp = httpx.post(webhook_url, json={"content": message}, timeout=10)
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_votes",
)
def poll_votes() -> None:
    """Close the votes whose time is up, and nudge people who haven't voted.

    Runs every minute via Celery Beat. Both used to be messages held in the
    broker until they came due, so a lost broker lost them for good (#1673).
    They now follow from the session's own row: ``vote_closes_at``, and
    ``voting_opened_at`` with ``vote_reminder_sent_at``.
    """
    import asyncio

    asyncio.run(_poll_votes_async())


async def _poll_votes_async() -> None:
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import SchedulingMode, Session, SessionStatus

    now = datetime.now(timezone.utc)
    open_vote = (
        Session.status == SessionStatus.proposed,
        Session.scheduling_mode == SchedulingMode.vote,
    )
    opened = func.coalesce(Session.voting_opened_at, Session.created_at)
    nudge_from = now - _VOTE_NONRESPONDER_DELAY
    async with task_session() as db:
        overdue = (
            await db.scalars(
                select(Session.id).where(*open_vote, Session.vote_closes_at <= now)
            )
        ).all()
        unanswered = (
            await db.scalars(
                select(Session.id)
                .join(Campaign, Campaign.id == Session.campaign_id)
                .where(
                    *open_vote,
                    Session.vote_reminder_sent_at.is_(None),
                    opened <= nudge_from,
                    opened > nudge_from - _VOTE_NONRESPONDER_WINDOW,
                    Campaign.deleted_at.is_(None),
                    Campaign.is_archived.is_(False),
                    Campaign.guild_id.is_not(None),
                    Campaign.notification_channel_id.is_not(None),
                )
            )
        ).all()

    # Closing first: a vote that has just closed needs no nudge.
    for session_ids, act in (
        (overdue, _auto_close_voting_async),
        (unanswered, _send_vote_nonresponders_reminder_async),
    ):
        for session_id in session_ids:
            try:
                await act(session_id)
            except Exception:
                logger.exception("poll_votes: skipped session=%s", session_id)


async def _auto_close_voting_async(session_id: uuid.UUID) -> None:
    """Close a time vote by confirming the time most people can make.

    Does nothing when the vote isn't due any more: the GM has confirmed or
    canceled the session, or started the vote again.
    """
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.notification import NotificationKind
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.timeslot import TimeSlot
    from app.models.vote import Availability, Vote
    from app.services import notification_service, session_service

    async with task_session() as db:
        # Locked, so a GM starting the vote again waits for this or is seen by it.
        session = await db.scalar(
            select(Session).where(Session.id == session_id).with_for_update(of=Session)
        )

        # Only act on vote-mode sessions still in proposed state
        if (
            session is None
            or session.status != SessionStatus.proposed
            or session.scheduling_mode != SchedulingMode.vote
        ):
            return
        if session.vote_closes_at is None or session.vote_closes_at > datetime.now(
            timezone.utc
        ):
            return

        # Confirming announces the session, so a campaign in the trash or the
        # archive keeps its vote open instead (#1592). The GM can still pick a
        # time by hand once the campaign is back.
        campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
        if campaign is None or _archived_so_stays_quiet(
            campaign, "auto_close_voting", session.id
        ):
            session.vote_closes_at = None
            await db.commit()
            return

        # Times still to come, earliest first: a tie goes to the earliest.
        slots = (
            await db.scalars(
                select(TimeSlot)
                .where(
                    TimeSlot.session_id == session.id,
                    TimeSlot.proposed_time > datetime.now(timezone.utc),
                )
                .order_by(TimeSlot.proposed_time)
            )
        ).all()

        # One grouped aggregate for all slots (O(1) queries) instead of a vote
        # query per slot (see #96). Score = 2·yes + 1·maybe; assemble in Python.
        scores: dict[uuid.UUID, int] = {slot.id: 0 for slot in slots}
        counts_result = await db.execute(
            select(Vote.time_slot_id, Vote.availability, func.count())
            .where(Vote.time_slot_id.in_(list(scores)))
            .group_by(Vote.time_slot_id, Vote.availability)
        )
        for time_slot_id, availability, count in counts_result.all():
            if availability == Availability.yes:
                scores[time_slot_id] += 2 * count
            elif availability == Availability.maybe:
                scores[time_slot_id] += 1 * count

        # Closed once, whatever comes of it: an undecided vote is the GM's now.
        session.vote_closes_at = None

        best_slot = max(slots, key=lambda slot: scores[slot.id], default=None)
        if best_slot is None or scores[best_slot.id] == 0:
            # Nobody is free: no time is better than another, so the vote stays
            # open and the GMs are told (D405).
            await notification_service.notify_campaign(
                db,
                kind=NotificationKind.vote_undecided,
                campaign_id=session.campaign_id,
                subject_type="session",
                subject_id=session.id,
                gm_only=True,
            )
            await db.commit()
            return

        try:
            await session_service.confirm_session(db, session, best_slot.id)
        except ValueError:
            pass  # Already handled or cancelled concurrently


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_completed",
)
def send_session_completed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
    attended: list[str] | None = None,
    absent: list[str] | None = None,
    post_extra: dict | None = None,
) -> None:
    """Notify the bot when a session auto-completes (transitions confirmed → completed).

    ``post_extra``: the session's number and, when it was recorded, its
    length as ``duration_s`` — "Played: Session 14 · 3 hours 40 minutes"
    (lane 10, EX-029).

    The bot uses this to prompt the GM to start a recording or post a
    "session complete" embed, and to check whether a transcript is still needed.
    attended and absent are display-name lists derived from session_attendance rows.
    """
    if not guild_id:
        return
    try:
        publish_bot_event(
            {
                "event_type": "session_completed",
                "session_id": session_id,
                "campaign_id": campaign_id,
                "guild_id": guild_id,
                "channel_id": notification_channel_id,
                "extra": {
                    **(post_extra or {}),
                    "campaign_name": campaign_name,
                    "attended": attended or [],
                    "absent": absent or [],
                    **session_url_extra(session_id),
                },
            },
        )
    except Exception as exc:
        bot_event_delivery_failed_total.inc()
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_session_reminders",
)
def poll_session_reminders() -> None:
    """Check for due reminders and deliver any that haven't been sent yet.

    Runs every minute via Celery Beat and is the only reminder delivery path.
    Uses the session_reminders_sent table as the idempotency record so reminders
    survive broker/worker restarts and are delivered exactly once per offset.

    For each scheduled session, checks every configured reminder offset. If
    it came due since the poll before this one (``poll_heartbeat``) and no row
    exists in session_reminders_sent for that (session_id, offset_minutes) pair,
    delivers the reminder and inserts the row atomically. After an outage, only
    the nearest of a session's missed reminders is sent (#1638).
    """
    import asyncio

    asyncio.run(_poll_session_reminders_async())


_RECAP_EXCERPT_MAX_CHARS = 1024
_RECAP_MAX_THREADS = 5


def _truncate_recap_excerpt(text: str, limit: int = _RECAP_EXCERPT_MAX_CHARS) -> str:
    """Truncate *text* to at most *limit* chars for a Discord embed field.

    Breaks on the last word boundary under the limit and appends an ellipsis
    marker if anything was cut, so the excerpt never ends mid-word.
    """
    if len(text) <= limit:
        return text
    ellipsis = "…"
    cut = text[: max(0, limit - len(ellipsis))]
    last_space = cut.rfind(" ")
    if last_space > 0:
        cut = cut[:last_space]
    return cut.rstrip() + ellipsis


async def _build_reminder_recap(db, campaign, upcoming_session_id) -> dict:
    """Assemble the "Previously on..." recap block for the FINAL pre-session
    reminder only (#110).

    Returns ``{}`` when there is nothing to show — no session summary cleared
    for Discord exists yet for this campaign. Never logs summary or thread
    text, counts only.

    "Cleared" is ``app.services.discord_summary``'s rule (D96): approved by a
    GM, or already posted to the channel before D96. This used to read the
    audio's status instead — ``trashed`` or ``approved`` — as a stand-in for
    approval, which stopped meaning approval once "bin it once transcribed"
    started trashing audio the moment processing finished: an unreviewed
    summary could open the next session's reminder.

    ``open_threads`` is filtered to table-audience quest pages only (lane 8
    PR 4, #734) — the reminder is posted to the players' Discord channel, so
    a GM-only quest must never be included here.
    """
    from sqlalchemy import select

    from app.models.session import Session
    from app.services import quest_service
    from app.services.discord_summary import summary_cleared_for_discord_sql

    recap: dict = {}

    excerpt_result = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign.id,
            Session.id != upcoming_session_id,
            summary_cleared_for_discord_sql(),
            Session.summary.is_not(None),
            Session.summary != "",
        )
        .order_by(
            Session.confirmed_time.desc().nulls_last(),
            Session.created_at.desc(),
        )
        .limit(1)
    )
    previous_session = excerpt_result.scalars().first()
    if previous_session is not None and previous_session.summary:
        recap["recap_excerpt"] = _truncate_recap_excerpt(
            wiki_links.plain_text(previous_session.summary)
        )

    open_threads = await quest_service.list_open_quest_titles(
        db, campaign.id, limit=_RECAP_MAX_THREADS
    )
    if open_threads:
        recap["open_threads"] = open_threads

    logger.info(
        "reminder_recap: campaign=%s has_excerpt=%s thread_count=%d",
        campaign.id,
        bool(recap.get("recap_excerpt")),
        len(open_threads),
    )

    return recap


async def _send_due_reminder(db, session_id, now, window_start, window_end) -> None:
    """Send one session the reminder that is due in the window, if one is.

    Raises only for something wrong with this session or its campaign; the
    poll contains that, so the sessions after it are still reminded (#1654).
    """
    from datetime import timedelta, timezone

    from sqlalchemy.exc import IntegrityError

    from app.models.notification import NotificationKind
    from app.models.session import Session
    from app.models.session_reminder_sent import SessionReminderSent
    from app.services import notification_service, poll_heartbeat
    from app.services.session_service import _effective_webhook

    session = await db.get(Session, session_id)
    if session is None:
        return
    campaign_id = session.campaign_id
    campaign = await campaign_service.get_live_campaign(db, campaign_id)
    if not campaign:
        return
    # Before the SessionReminderSent claim below, not after: an archived
    # campaign must not burn the marker, so a campaign un-archived while
    # a reminder is still inside its window still delivers it.
    if _archived_so_stays_quiet(campaign, "poll_session_reminders", session.id):
        return

    # Null is a campaign that never chose, and has the usual three. An
    # empty list is a GM who removed every one (#1638).
    offsets_minutes: list[int] = (
        DEFAULT_REMINDER_OFFSETS_MINUTES
        if campaign.reminder_offsets_minutes is None
        else campaign.reminder_offsets_minutes
    )
    if not offsets_minutes:
        return
    # The "Previously on..." recap (#110) is attached only to the FINAL
    # (smallest-offset) reminder, so players see it once, right before
    # the session — not on every reminder for the same session.
    final_offset_minutes = min(offsets_minutes)

    webhook_url = _effective_webhook(campaign) if not campaign.guild_id else None

    confirmed_time = (
        session.confirmed_time.replace(tzinfo=timezone.utc)
        if session.confirmed_time.tzinfo is None
        else session.confirmed_time.astimezone(timezone.utc)
    )

    due = sorted(
        offset
        for offset in set(offsets_minutes)
        if window_start <= confirmed_time - timedelta(minutes=offset) <= window_end
    )
    if not due:
        return

    # Claim each due reminder atomically. In savepoints, so a reminder
    # already sent (every poll after the first, inside the window)
    # undoes this insert and nothing else: ``db.rollback()`` here
    # expired every loaded row and the log line below then ended the
    # poll (#1115).
    claimed: list[int] = []
    for offset_minutes in due:
        try:
            async with db.begin_nested():
                db.add(
                    SessionReminderSent(
                        session_id=session_id,
                        offset_minutes=offset_minutes,
                    )
                )
                await db.flush()
        except IntegrityError:
            logger.info(
                "poll_session_reminders: already sent session=%s offset=%d min",
                session_id,
                offset_minutes,
            )
            continue
        claimed.append(offset_minutes)

    # Only the nearest is sent. Two are due at once after an outage, or
    # when they are minutes apart, and the further one then says
    # nothing the nearer one doesn't.
    offset_minutes = due[0]
    passed_over = [offset for offset in claimed if offset != offset_minutes]
    if passed_over:
        logger.info(
            "poll_session_reminders: session=%s offsets %s min not sent, "
            "a nearer reminder is due",
            session_id,
            passed_over,
        )
    if offset_minutes not in claimed:
        await db.commit()
        return

    # On time, the reminder says the time the GM chose. Late, after an
    # outage, it says what is really left.
    late = now - (confirmed_time - timedelta(minutes=offset_minutes))
    if late <= poll_heartbeat.USUAL_LOOK_BACK:
        hours_until = offset_minutes / 60
    else:
        minutes_left = (confirmed_time - now).total_seconds() / 60
        hours_until = max(1, round(minutes_left)) / 60
    session_id_str = str(session.id)
    confirmed_iso = confirmed_time.isoformat()
    title = display_title(session)

    # Only the FINAL (smallest-offset) reminder ever carries a recap,
    # and only when the campaign has opted in. For every other
    # offset this stays {}, so the published payload is unchanged.
    recap: dict = {}
    if offset_minutes == final_offset_minutes and campaign.recap_in_reminder:
        recap = await _build_reminder_recap(db, campaign, session.id)

    try:
        # Every member, by email or DM per their own settings —
        # and by email by default where the campaign has no
        # Discord channel (D153). Beside the channel post, never
        # instead of it. Only the last reminder before the session
        # goes in the bell; the earlier ones are delivered only.
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.session_reminder,
            campaign_id=campaign.id,
            subject_type="session",
            subject_id=session.id,
            in_bell=offset_minutes == final_offset_minutes,
        )
        if campaign.guild_id:
            # "Who's in" and Where (lane 10, EX-026), read before
            # the publish so a failure to read them is a failure
            # of the reminder's facts, never of the reminder.
            try:
                post_facts = {
                    **session_facts(session, campaign),
                    **await rsvp_facts(db, session.id, campaign.id),
                }
            except Exception as exc:
                logger.warning(
                    "poll_session_reminders: no RSVP line for session=%s: %s",
                    session.id,
                    exc,
                )
                post_facts = session_facts(session, campaign)
            try:
                publish_bot_event(
                    {
                        "event_type": "session_reminder",
                        "session_id": session_id_str,
                        "campaign_id": str(campaign.id),
                        "guild_id": campaign.guild_id,
                        "channel_id": campaign.notification_channel_id or "",
                        "extra": {
                            **post_facts,
                            "confirmed_time": confirmed_iso,
                            "hours_until": hours_until,
                            "campaign_name": campaign.name,
                            **recap,
                            **session_url_extra(session_id_str),
                        },
                    },
                )
            except Exception as exc:
                bot_event_delivery_failed_total.inc()
                logger.warning(
                    "poll_session_reminders: bot notify failed, falling back to webhook "
                    "(session=%s offset=%d min): %s",
                    session.id,
                    offset_minutes,
                    exc,
                )
                if webhook_url is None:
                    webhook_url = _effective_webhook(campaign)
                if webhook_url:
                    for backend in _BACKENDS:
                        backend.send_reminder(
                            campaign_name=campaign.name,
                            session_title=title,
                            confirmed_time=confirmed_time,
                            hours_until=hours_until,
                            webhook_url=webhook_url,
                        )
        elif webhook_url:
            for backend in _BACKENDS:
                backend.send_reminder(
                    campaign_name=campaign.name,
                    session_title=title,
                    confirmed_time=confirmed_time,
                    hours_until=hours_until,
                    webhook_url=webhook_url,
                )

        await db.commit()
        logger.info(
            "poll_session_reminders: delivered session=%s offset=%d min",
            session_id,
            offset_minutes,
        )
    except Exception as exc:
        # The whole transaction, which is this reminder's claim and
        # its notifications and nothing else (every reminder before
        # it was committed or left nothing behind): the claim goes,
        # so the next poll inside the window tries it again.
        await db.rollback()
        logger.error(
            "poll_session_reminders: failed to deliver session=%s offset=%d min: %s",
            session_id,
            offset_minutes,
            exc,
        )


async def _poll_session_reminders_async() -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select
    from sqlalchemy.exc import InterfaceError, OperationalError

    from app.database import task_session
    from app.models.session import Session, SessionStatus
    from app.services import poll_heartbeat

    now = datetime.now(timezone.utc)
    # Look ahead 30 seconds to tolerate beat scheduler drift, and back to the
    # last poll, so what came due while the scheduler was away is still sent.
    window_start = await poll_heartbeat.look_back_to(
        poll_heartbeat.SESSION_REMINDERS, now
    )
    window_end = now + timedelta(seconds=30)

    async with task_session() as db:
        # Fetch all scheduled sessions that have a confirmed_time in the
        # future: a reminder is never sent once its session has started,
        # however late the poll is.  in_progress is
        # included because a session rescheduled after it started keeps that
        # status while its confirmed_time moves back into the future.
        result = await db.execute(
            select(Session).where(
                Session.status.in_(
                    (SessionStatus.confirmed, SessionStatus.in_progress)
                ),
                Session.confirmed_time > now,
            )
        )
        # Ids, not the rows: a delivery that fails rolls the transaction back,
        # which expires every row this session has loaded, and reading an
        # expired row's column outside ``await`` raises MissingGreenlet and
        # ends the whole poll (#1115). Each session is read by id as its turn
        # comes: no query while the row is fresh, one after a rollback.
        session_ids = [row.id for row in result.scalars().all()]

        for session_id in session_ids:
            try:
                await _send_due_reminder(db, session_id, now, window_start, window_end)
            except (OperationalError, InterfaceError, OSError):
                # The database, not this session. The poll fails, so the next
                # one looks back to the last that finished.
                raise
            except Exception:
                await db.rollback()
                logger.exception(
                    "poll_session_reminders: skipped session=%s", session_id
                )

    await poll_heartbeat.finished(poll_heartbeat.SESSION_REMINDERS, now)


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_rsvp_nudges",
)
def poll_rsvp_nudges() -> None:
    """Nudge the people who have not answered, once, a campaign-set time before (D303).

    Runs every minute via Celery Beat. For each confirmed, upcoming session in
    a campaign whose ``rsvp_nudge_minutes`` is set (NULL is off), it sends the
    nudge when ``confirmed_time - rsvp_nudge_minutes`` came due since the poll
    before this one, so a session confirmed after that moment is not nudged
    late. The once-only marker and the 12-hour limit are claimed in
    ``rsvp_nudge_service.send_nudge``; this poll does not touch the scheduled
    reminders.
    """
    import asyncio

    asyncio.run(_poll_rsvp_nudges_async())


async def _poll_rsvp_nudges_async() -> None:
    from sqlalchemy import select

    from app.database import task_session
    from app.models.session import Session, SessionStatus
    from app.services import poll_heartbeat, rsvp_nudge_service

    now = datetime.now(timezone.utc)
    # The reminder poller's window: a little ahead for beat drift, and back to
    # the last poll.
    window_start = await poll_heartbeat.look_back_to(poll_heartbeat.RSVP_NUDGES, now)
    window_end = now + timedelta(seconds=30)

    async with task_session() as db:
        # Ids, and each session read by id as its turn comes (#1115).
        session_ids = [
            row.id
            for row in (
                await db.execute(
                    select(Session).where(
                        Session.status == SessionStatus.confirmed,
                        Session.confirmed_time > now,
                    )
                )
            )
            .scalars()
            .all()
        ]

        for session_id in session_ids:
            session = await db.get(Session, session_id)
            if session is None or session.confirmed_time is None:
                continue
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            if campaign is None or campaign.rsvp_nudge_minutes is None:
                continue
            if _archived_so_stays_quiet(campaign, "poll_rsvp_nudges", session.id):
                continue
            confirmed_time = (
                session.confirmed_time.replace(tzinfo=timezone.utc)
                if session.confirmed_time.tzinfo is None
                else session.confirmed_time.astimezone(timezone.utc)
            )
            eta = confirmed_time - timedelta(minutes=campaign.rsvp_nudge_minutes)
            if not (window_start <= eta <= window_end):
                continue
            try:
                result = await rsvp_nudge_service.send_nudge(
                    db, session, campaign, automatic=True, now=now
                )
            except rsvp_nudge_service.NudgeRefused as exc:
                logger.info(
                    "poll_rsvp_nudges: not sent for session=%s: %s", session_id, exc
                )
                continue
            except Exception as exc:
                await db.rollback()
                logger.error(
                    "poll_rsvp_nudges: failed for session=%s: %s", session_id, exc
                )
                continue
            if result is None:
                logger.info("poll_rsvp_nudges: already sent session=%s", session_id)
            else:
                logger.info(
                    "poll_rsvp_nudges: reminded %d by %s for session=%s",
                    result.reminded,
                    result.via,
                    session_id,
                )

    await poll_heartbeat.finished(poll_heartbeat.RSVP_NUDGES, now)


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_session_at_risk",
)
def poll_session_at_risk() -> None:
    """Warn GMs when a confirmed session's likely attendance is below quorum.

    Runs every 5 minutes via Celery Beat. For each confirmed, upcoming session
    on a campaign with a quorum set, evaluates likely attendance and — if the
    session is at risk and no marker exists for the current (session_id,
    confirmed_time) pair — tells the GMs once and records the marker. A
    reschedule changes confirmed_time, producing a new key that re-arms the
    warning once more.

    "Tells the GMs" is D151 (#736): a ``session_at_risk`` notification in each
    GM's bell, delivered by DM or email per their own settings, and a post in
    the campaign's channel **only** when no GM of the campaign can get it by
    DM. It used to be the channel post alone, which warned the whole table
    about something only a GM can act on and never warned the GM of a campaign
    without Discord — which is why this runs for campaigns with no guild too.
    """
    import asyncio

    asyncio.run(_poll_session_at_risk_async())


async def _poll_session_at_risk_async() -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from app.database import task_session
    from app.models.notification import NotificationKind
    from app.models.session import Session, SessionStatus
    from app.models.session_at_risk_notified import SessionAtRiskNotified
    from app.services import notification_service, notification_settings_service
    from app.services.availability_service import evaluate_session_at_risk

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        # Ids, and each session read by id as its turn comes, for the reason
        # given in ``_poll_session_reminders_async`` (#1115).
        session_ids = [
            row.id
            for row in (
                await db.execute(
                    select(Session).where(
                        Session.status == SessionStatus.confirmed,
                        Session.confirmed_time > now,
                    )
                )
            )
            .scalars()
            .all()
        ]

        for session_id in session_ids:
            session = await db.get(Session, session_id)
            if session is None:
                continue
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            # Only campaigns with a quorum configured can be at risk. With or
            # without Discord (D151): the GMs' bell is where it lands first.
            if not campaign or campaign.quorum_min_players is None:
                continue
            if _archived_so_stays_quiet(campaign, "poll_session_at_risk", session.id):
                continue

            at_risk, likely_attendance, quorum = await evaluate_session_at_risk(
                db, session
            )
            if not at_risk:
                continue

            confirmed_time = (
                session.confirmed_time.replace(tzinfo=timezone.utc)
                if session.confirmed_time.tzinfo is None
                else session.confirmed_time.astimezone(timezone.utc)
            )

            # Claim the (session_id, confirmed_time) marker atomically — an
            # existing row means this exact time was already warned about.
            # In a savepoint: "already warned" is what every poll after the
            # first finds, and it must undo this insert and nothing else.
            # ``db.rollback()`` here expired every loaded row, and the log
            # line below then ended the poll for every session after (#1115).
            try:
                async with db.begin_nested():
                    db.add(
                        SessionAtRiskNotified(
                            session_id=session_id,
                            confirmed_time=confirmed_time,
                        )
                    )
                    await db.flush()
            except IntegrityError:
                logger.info(
                    "poll_session_at_risk: already warned session=%s time=%s",
                    session_id,
                    confirmed_time.isoformat(),
                )
                continue

            try:
                await notification_service.notify_campaign(
                    db,
                    kind=NotificationKind.session_at_risk,
                    campaign_id=campaign.id,
                    subject_type="session",
                    subject_id=session.id,
                    gm_only=True,
                )
                # The whole table's channel only when no GM can be told
                # privately (D151).
                to_channel = bool(
                    campaign.guild_id
                ) and not await notification_settings_service.gms_reachable_by_dm(
                    db, campaign.id
                )
                if to_channel:
                    publish_bot_event(
                        {
                            "event_type": "session_at_risk",
                            "session_id": str(session.id),
                            "campaign_id": str(campaign.id),
                            "guild_id": campaign.guild_id,
                            "channel_id": campaign.notification_channel_id or "",
                            "extra": {
                                **session_facts(session, campaign),
                                "campaign_name": campaign.name,
                                "confirmed_time": confirmed_time.isoformat(),
                                "likely_attendance": likely_attendance,
                                "quorum": quorum,
                                **session_url_extra(session.id),
                            },
                        },
                    )
                await db.commit()
                logger.info(
                    "poll_session_at_risk: warned session=%s likely=%d quorum=%s "
                    "channel=%s",
                    session_id,
                    likely_attendance,
                    quorum,
                    to_channel,
                )
            except Exception as exc:
                # Roll back the marker so the warning re-arms on the next run.
                # This expires ``session`` and ``campaign``: nothing below
                # reads them, and the next session is read afresh (#1115).
                await db.rollback()
                bot_event_delivery_failed_total.inc()
                logger.error(
                    "poll_session_at_risk: failed to publish session=%s: %s",
                    session_id,
                    exc,
                )


@celery_app.task(
    name="app.tasks.reminder_tasks.close_line_of_the_night_votes",
)
def close_line_of_the_night_votes() -> None:
    """Close the line-of-the-night votes whose window has ended (#1191).

    Runs on a schedule (every 5 minutes via Celery Beat). A session in a
    campaign where the table votes, approved three or more days ago, whose vote
    has not been closed yet, gets ``line_vote_closed_at`` stamped (at the moment
    the window ended) and, if one highlight has strictly the most votes, that
    highlight stored as the line of the night. A tie or no votes stores nothing:
    the GM picks. Idempotent: a closed session is not selected again.
    """
    import asyncio

    asyncio.run(_close_line_of_the_night_votes_async())


async def _close_line_of_the_night_votes_async() -> int:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session
    from app.services import line_of_the_night as lotn

    now = datetime.now(timezone.utc)
    closed = 0
    async with task_session() as db:
        rows = (
            (
                await db.execute(
                    select(Session)
                    .join(Campaign, Campaign.id == Session.campaign_id)
                    .where(
                        Campaign.line_of_the_night_mode == "vote",
                        Campaign.deleted_at.is_(None),
                        Session.content_approved_at.is_not(None),
                        Session.content_approved_at <= now - lotn.VOTE_WINDOW,
                        Session.line_vote_closed_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in rows:
            await lotn.finalise(db, session, closed_at=lotn.closes_at(session))
            closed += 1
        await db.commit()
    return closed


@celery_app.task(
    name="app.tasks.reminder_tasks.auto_complete_sessions",
)
def auto_complete_sessions() -> None:
    """Advance session statuses based on the current time.

    Runs on a schedule (every 5 minutes via Celery Beat).

    Transitions:
    - confirmed  → in_progress  when confirmed_time has passed
    - in_progress → completed   when its time is up
                                (``session_clock.time_is_up``) and nothing is
                                still recording it

    A session its GM moved back from completed after its time was up is left
    alone (``auto_complete_skipped_at``, #1636).
    """
    import asyncio

    asyncio.run(_auto_complete_sessions_async())


async def _auto_complete_sessions_async() -> None:
    """Each session on its own (#1636): read again under a lock when its turn
    comes, and committed before the next, so one that fails, or that its GM is
    changing at that moment, holds up nobody else's."""
    from sqlalchemy import select

    from app.database import task_session
    from app.models.session import Session, SessionStatus

    now = datetime.now(timezone.utc)
    recording_now: dict[str, str | None] = {}

    async with task_session() as db:

        async def candidates(*where) -> list:
            return list(
                await db.scalars(
                    select(Session.id)
                    .where(Session.auto_complete_skipped_at.is_(None), *where)
                    .order_by(Session.confirmed_time)
                )
            )

        for step, ids in (
            (
                _start_by_the_clock,
                await candidates(
                    Session.status == SessionStatus.confirmed,
                    Session.confirmed_time < now,
                ),
            ),
            (_complete_by_the_clock, None),
        ):
            if ids is None:  # asked for now, so it includes the ones just started
                ids = await candidates(Session.status == SessionStatus.in_progress)
            for session_id in ids:
                try:
                    await step(db, session_id, now, recording_now)
                except Exception:  # noqa: BLE001 - the others still get their turn
                    logger.exception(
                        "auto_complete_sessions: %s failed session=%s",
                        step.__name__,
                        session_id,
                    )
                    if not db.is_active:
                        await db.rollback()


async def _locked_session(db, session_id):
    """The session as it is now, locked until the next commit."""
    from sqlalchemy import select

    from app.models.session import Session

    return await db.scalar(
        select(Session)
        .where(Session.id == session_id)
        .with_for_update(of=Session)
        .execution_options(populate_existing=True)
    )


async def _start_by_the_clock(db, session_id, now, recording_now) -> None:
    from app.models.session import SessionStatus
    from app.services import foundry_play, sheet_rest

    async with db.begin_nested():
        session = await _locked_session(db, session_id)
        if (
            session is None
            or session.status != SessionStatus.confirmed
            or session.auto_complete_skipped_at is not None
            or session.confirmed_time is None
            or session.confirmed_time >= now
        ):
            return
        session.status = SessionStatus.in_progress
        # D116: when it began. The confirmed time, not ``now`` — this runs
        # every five minutes, and the session was due at its time, not at
        # whichever minute the poller happened to notice.
        if session.started_at is None:
            session.started_at = session.confirmed_time
        # D209: hero points come back at the start of the session.
        await sheet_rest.session_started_safely(db, session.campaign_id, session.id)
    await db.commit()
    # The Foundry play record starts and stops capturing with the session
    # (#1382). Best effort: it never raises.
    await foundry_play.nudge(db, session.campaign_id)


async def _complete_by_the_clock(db, session_id, now, recording_now) -> None:
    from app.models.session import SessionStatus
    from app.services import (
        foundry_play,
        session_clock,
        session_feedback_service,
        shelf_service,
        turns_service,
    )

    async with db.begin_nested():
        session = await _locked_session(db, session_id)
        if (
            session is None
            or session.status != SessionStatus.in_progress
            or session.auto_complete_skipped_at is not None
            or not session_clock.time_is_up(session, now)
            or await _still_being_recorded(db, session, now, recording_now)
        ):
            return
        session.status = SessionStatus.completed
        await turns_service.clear(db, session)
        await shelf_service.harvest_notes_on_complete(db, session)
        # The star-and-wish ask, by email or DM to whoever wants it (D161).
        await session_feedback_service.notify_asked(db, session)
    await db.commit()
    await foundry_play.nudge(db, session.campaign_id)
    await _post_played(db, session)


async def _still_being_recorded(db, session, now, recording_now) -> bool:
    """The evening ran past its end: something is recording it still. Stopping
    the recording completes the session.

    A room recording fed from a microphone (#1726; one that went quiet doesn't
    hold it), or the bot's own in Discord (#1636). *recording_now* remembers
    each server's answer for the length of one poll.
    """
    from sqlalchemy import func, select

    from app.models.room_recording import RoomRecordingPart
    from app.services.bot_pubsub import get_cached_recording_status

    fed = await db.scalar(
        select(RoomRecordingPart.id)
        .where(
            RoomRecordingPart.session_id == session.id,
            RoomRecordingPart.kind == "mic",
            RoomRecordingPart.closed_at.is_(None),
            RoomRecordingPart.created_at
            + func.make_interval(
                0, 0, 0, 0, 0, 0, func.coalesce(RoomRecordingPart.seconds_received, 0.0)
            )
            > now - _MIC_STILL_FED,
        )
        .limit(1)
    )
    if fed is not None:
        return True

    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    guild_id = campaign.guild_id if campaign else None
    if not guild_id:
        return False
    if guild_id not in recording_now:
        try:
            status = await get_cached_recording_status(guild_id) or {}
        except Exception as exc:  # noqa: BLE001 - Redis down must not stop the clock
            logger.warning(
                "auto_complete_sessions: no recording status guild=%s: %s",
                guild_id,
                exc,
            )
            status = {}
        # A bot test carries no ``session_id``, so it holds nothing.
        recording_now[guild_id] = (
            status.get("session_id") if status.get("active") else None
        )
    return recording_now[guild_id] == str(session.id)


async def _post_played(db, session) -> None:
    """Tell the bot a session was completed by the clock, if there is one."""
    from sqlalchemy import select

    from app.models.session_attendance import SessionAttendance
    from app.models.user import User
    from app.services import session_feedback_service
    from app.services.settings_service import get_bot_api_key, get_bot_url

    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    # The status transitions are unconditional — an archived campaign's
    # sessions still complete, they just do it quietly.
    if (
        campaign is None
        or not campaign.guild_id
        or _archived_so_stays_quiet(campaign, "auto_complete_sessions", session.id)
    ):
        return
    att_rows = (
        await db.execute(
            select(SessionAttendance, User)
            .join(User, User.id == SessionAttendance.user_id)
            .where(SessionAttendance.session_id == session.id)
        )
    ).all()
    attended_names = [
        (u.display_name_override or u.display_name) for sa, u in att_rows if sa.attended
    ]
    absent_names = [
        (u.display_name_override or u.display_name)
        for sa, u in att_rows
        if not sa.attended and sa.attended_set_at
    ]

    send_session_completed.delay(
        session_id=str(session.id),
        campaign_id=str(campaign.id),
        campaign_name=campaign.name,
        session_title=display_title(session),
        guild_id=campaign.guild_id,
        notification_channel_id=campaign.notification_channel_id or "",
        bot_url=await get_bot_url(db),
        bot_key=await get_bot_api_key(db) or "",
        attended=attended_names,
        absent=absent_names,
        post_extra={
            **played_facts(session, campaign),
            # One star, one wish, asked in the channel too (#1255).
            **await session_feedback_service.discord_ask(db, session),
        },
    )


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_proposed",
)
def send_session_proposed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    slot_ids: list[str],
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Notify the bot when a vote-mode session is proposed.

    ``post_extra``: the session's number, and ``closes_at`` when the campaign
    closes votes itself (lane 10, EX-019: "Voting closes Thursday").
    """
    if not guild_id:
        return
    payload = {
        "event_type": "session_proposed",
        "session_id": session_id,
        "campaign_id": campaign_id,
        "guild_id": guild_id,
        "channel_id": notification_channel_id,
        "extra": {
            **(post_extra or {}),
            "slot_ids": slot_ids,
            "campaign_name": campaign_name,
            **session_url_extra(session_id),
        },
    }
    # Stamp the id up front so the HTTP fast path and the stream fallback carry
    # the SAME event_id — the bot dedupes if both happen to arrive (e.g. the
    # POST posts the embed but its response is slow, triggering the fallback).
    stamp_event_id(payload)
    try:
        try:
            if _post_bot_notification(bot_url, bot_key, payload):
                return
        except Exception as exc:
            logger.warning(
                "Bot HTTP notify (session_proposed) failed, falling back to Redis stream: %s",
                exc,
            )

        publish_bot_event(payload)
    except Exception as exc:
        bot_event_delivery_failed_total.inc()
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


async def _send_vote_nonresponders_reminder_async(session_id: uuid.UUID) -> bool:
    """Send the default-on three-day nudge to players who have not voted.

    Returns True when a reminder was sent. Returns False for no-op cases such as
    the session being confirmed/cancelled, being too new, or everyone having
    already voted.
    """
    from sqlalchemy import and_, select

    from app.database import task_session
    from app.models.campaign import CampaignMember, MemberRole
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.timeslot import TimeSlot
    from app.models.user import User
    from app.models.vote import Vote
    from app.services import session_clock
    from app.services.settings_service import get_bot_api_key, get_bot_url

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        session = await db.get(Session, session_id)
        if session is None:
            return False
        if session.vote_reminder_sent_at is not None:
            return False
        if (
            session.scheduling_mode != SchedulingMode.vote
            or session.status != SessionStatus.proposed
        ):
            return False

        # From when this vote opened, not when the session was made: a vote
        # started again gives people their three days again (#1636).
        if session_clock.vote_opened_at(session) > now - _VOTE_NONRESPONDER_DELAY:
            return False

        campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
        if campaign is None:
            return False
        # Returns before `vote_reminder_sent_at` is stamped, so un-archiving
        # inside the vote's life leaves the nudge still available to send.
        if _archived_so_stays_quiet(
            campaign, "send_vote_nonresponders_reminder", session.id
        ):
            return False

        voted_user_ids = set(
            (
                await db.execute(
                    select(Vote.user_id)
                    .join(TimeSlot, TimeSlot.id == Vote.time_slot_id)
                    .where(TimeSlot.session_id == session.id)
                    .distinct()
                )
            )
            .scalars()
            .all()
        )

        rows = (
            await db.execute(
                select(CampaignMember, User, PlatformLink)
                .join(User, User.id == CampaignMember.user_id)
                .outerjoin(
                    PlatformLink,
                    and_(
                        PlatformLink.user_id == CampaignMember.user_id,
                        PlatformLink.platform == PlatformType.discord,
                        PlatformLink.verified_at.is_not(None),
                    ),
                )
                .where(
                    CampaignMember.campaign_id == campaign.id,
                    CampaignMember.role == MemberRole.player,
                )
                .order_by(User.display_name)
            )
        ).all()

        nonresponders = [
            (member, user, link)
            for member, user, link in rows
            if member.user_id not in voted_user_ids
        ]
        if not nonresponders:
            session.vote_reminder_sent_at = now
            await db.commit()
            return False

        if not campaign.guild_id or not campaign.notification_channel_id:
            logger.info(
                "Skipping vote non-responder reminder for session %s: campaign is not bot-connected",
                session.id,
            )
            return False

        discord_user_ids = [
            link.platform_user_id
            for _, _, link in nonresponders
            if link is not None and link.platform_user_id
        ]
        unlinked_names = [
            user.effective_display_name
            for _, user, link in nonresponders
            if link is None
        ]
        payload = {
            "event_type": "session_vote_reminder",
            "session_id": str(session.id),
            "campaign_id": str(campaign.id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                # No title: the vote reminder pings, so its line holds no
                # person-written text (#1166 rule 1, #1184).
                **{
                    k: v
                    for k, v in session_facts(session, campaign).items()
                    if k != "title"
                },
                "campaign_name": campaign.name,
                "discord_user_ids": discord_user_ids,
                "unlinked_names": unlinked_names,
                "nonresponder_count": len(nonresponders),
                # Was built inline here and nowhere else (#391); now the same
                # helper every other notification uses.
                **session_url_extra(session.id),
            },
        }
        # Share one event_id across the HTTP fast path and the stream fallback
        # so the bot dedupes any double-delivery.
        stamp_event_id(payload)

        bot_url = await get_bot_url(db)
        bot_key = await get_bot_api_key(db) or ""

        try:
            try:
                if _post_bot_notification(bot_url, bot_key, payload):
                    session.vote_reminder_sent_at = now
                    await db.commit()
                    return True
            except Exception as exc:
                logger.warning(
                    "Bot HTTP notify (session_vote_reminder) failed, falling back to Redis stream: %s",
                    exc,
                )

            publish_bot_event(payload)
        except Exception:
            bot_event_delivery_failed_total.inc()
            await db.rollback()
            raise

        session.vote_reminder_sent_at = now
        await db.commit()
        return True


class _AsrShouldRequeue(Exception):
    """Come back later — this session has not failed (#356).

    Two causes, one response. Either every transcription slot on the configured
    endpoint is taken, or the provider itself answered 429; in both cases the
    recording is fine, the configuration is fine, and the only thing wrong is
    the moment. Retrying is the entire remedy.

    It exists as a type so that "wait your turn" can travel out of the async
    body and become a Celery retry in the sync one **without passing through the
    ``except Exception`` that turns a genuine failure into a red banner on the
    GM's session page**. A session that is queued must not look failed; that is
    the whole point, and a bare exception could not express it.

    ``countdown`` is the provider's own advice when it gave any (a 429's
    ``Retry-After``), and ``None`` when nobody has an opinion — in which case
    the caller picks a short jittered interval of its own.
    """

    def __init__(self, reason: str, *, countdown: float | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.countdown = countdown


@celery_app.task(
    bind=True,
    # Retry the transient ones only (#398).
    #
    # This was 0, on the reasoning that failures are surfaced to the admin panel
    # — true, and it still left a GM re-running a three-hour transcription by
    # hand because Whisper's connection dropped once. A network blip and a
    # malformed input are not the same event and should not have the same
    # outcome.
    #
    # So: retries are available, but `autoretry_for` is deliberately narrow.
    # Only transport-level errors qualify. Anything else — a bad path, an
    # unreadable WAV, a guard refusing to build a scrambled transcript — is
    # permanent, and retrying it three times just delays the honest failure the
    # admin panel is waiting to show.
    autoretry_for=(httpx.TransportError, TimeoutError, ConnectionError),
    retry_backoff=60,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=2,
    name="app.tasks.reminder_tasks.process_audio",
)
def process_audio(
    self,
    session_id_str: str,
    audio_dir_path: str,
    guild_id: str,
    channel_id: str,
    duration_seconds: int,
    replace_existing: bool = False,
    from_transcript: bool = False,
) -> None:
    """Transcribe and summarise per-speaker WAVs uploaded by the Discord bot.

    *audio_dir_path* points to the per-session directory on the shared
    audio_temp volume.  The directory contains one 16 kHz mono WAV per
    Discord user and a speakers.json mapping user IDs to display names.

    Each WAV is transcribed independently via Whisper (verbose_json), then
    all segments are merged into a single attributed transcript sorted by
    timestamp before summarisation.

    On success the transcript and summary are saved to the session and the
    campaign is told in Quest Board (the GMs have a transcript to review,
    everyone has a recap to read). On failure the error is stored and the GMs
    are told, in Quest Board. Neither posts to Discord (D96): the summary
    reaches the channel when a GM approves it. ``guild_id`` and ``channel_id``
    are therefore unused. They stay in the signature because a task queued by
    an older backend, still sitting in the broker across an upgrade, carries
    them positionally.

    The transcript is saved before the summary is written, so a run that is
    retried (by Celery, or by a worker picking up a lost one's job) starts at
    the summary rather than transcribing the recording again (#1607).
    *from_transcript* says the same for a GM's Try again: the run it follows
    had already saved its transcript.

    The session directory is NEVER deleted here — it stays until a GM approves it.
    """
    import asyncio
    import json as _json
    import logging
    import random

    from celery.exceptions import Retry as _CeleryRetry

    from app.services import provider_slots

    logger = logging.getLogger(__name__)

    async def _run() -> None:
        import uuid as _uuid

        from app.database import task_session
        from sqlalchemy import delete as _delete

        from app.models.session import AudioProcessingStatus, Session
        from app.models.session_transcript_version import (
            SOURCE_PIPELINE as TRANSCRIPT_SOURCE_PIPELINE,
        )
        from app.models.transcript_segment import TranscriptSegment
        from app.providers.errors import ProviderRateLimitError
        from app.providers.registry import asr_provider_for
        from app.services import transcript_versions
        from app.services.audio_path_service import validate_audio_path
        from app.services.audio_service import (
            TRANSCRIPT_COVERAGE_MIN,
            Track,
            check_tracks_cover_session,
            drop_silent_tracks,
            check_transcript_covers_session,
            drop_hallucinations,
            hallucination_drop_counts,
            hallucination_drops_by_speaker,
            merge_attributed_transcript,
            narrow_speakers_to_captured,
            order_segments,
            snap_names,
            transcribe_with_optional_vad,
        )
        from app.services.transcription_losses import TranscriptionLosses
        from app.services.speaker_service import (
            format_legend,
            resolve_speakers,
            resolved_speaker_name,
        )
        from app.services.game_system_service import resolve_system_prompt_context
        from app.services.settings_service import (
            get_llm_config,
            get_vad_config,
            get_whisper_config,
        )

        # ── Cost and usage telemetry: setup (#357) ────────────────────────────
        #
        # This task is the only place that knows all of it at once — how much
        # audio was submitted and how much survived VAD, which providers were
        # configured, how long each phase took, and whether the run succeeded —
        # and until now it computed most of those, logged some of them, and
        # threw them all away. One row is written at the end of both the success
        # and the failure paths.
        #
        # `datetime`/`timezone` are imported under aliases: the success path
        # below does its own `from datetime import datetime, timezone`, which
        # makes both plain names *locals of this function*, so using them up
        # here would raise UnboundLocalError.
        import time as _usage_time
        from datetime import datetime as _usage_datetime, timezone as _usage_tz

        from app.models.session_usage import (
            USAGE_STATUS_FAILED,
        )
        from app.services.audio_service import total_track_seconds
        from app.services.usage_meter import UsageMeter
        from app.services.usage_service import (
            record_session_usage,
            resolve_asr_identity,
            resolve_llm_identity,
        )

        usage_started_at = _usage_datetime.now(_usage_tz.utc)
        # One meter for the whole run. The LLM phases open scopes onto it; every
        # call underneath a scope is counted with no parameter threaded through
        # the pipeline to reach it — see app.services.usage_meter.
        usage_meter = UsageMeter()
        usage_asr_seconds = 0.0
        usage_audio_submitted = 0.0
        usage_audio_transcribed = 0.0
        # Who actually served this run, resolved rather than as configured
        # (#502). Filled in once the configs are read, below; None until then,
        # which is what a run that failed before reading them should record.
        usage_asr_provider: str | None = None
        usage_asr_model: str | None = None
        usage_asr_host: str | None = None
        usage_llm_provider: str | None = None
        usage_llm_model: str | None = None
        usage_llm_host: str | None = None

        async def _record_usage(status: str) -> None:
            """Write this run's usage row. Never raises — see usage_service."""
            await record_session_usage(
                db,
                session_id=session.id,
                campaign_id=session.campaign_id,
                started_at=usage_started_at,
                finished_at=_usage_datetime.now(_usage_tz.utc),
                status=status,
                # Which attempt this was. Retries are separate rows because each
                # one is separately paid for (#398 made this task retryable).
                retry_count=int(getattr(self.request, "retries", 0) or 0),
                audio_seconds_submitted=usage_audio_submitted,
                audio_seconds_transcribed=usage_audio_transcribed,
                # The resolved adapter, model and host — never the configured
                # provider string (#502). "Detect from the URL" is the default
                # in Admin → AI models, so the configured string is empty on
                # most deployments, and an empty ASR provider is read as the
                # bundled server: a run against Groq was filed as free compute.
                asr_provider=usage_asr_provider,
                asr_model=usage_asr_model,
                asr_endpoint_host=usage_asr_host,
                asr_seconds=usage_asr_seconds,
                meter=usage_meter,
                # Fallbacks only, for a run that died before its first LLM call:
                # the meter's own provider/model win where it recorded any. The
                # meter has always recorded ``capabilities.name``; these now
                # agree with it rather than reintroducing the configured string
                # on exactly the runs the meter could not answer for.
                llm_provider=usage_llm_provider,
                llm_model=usage_llm_model,
                llm_endpoint_host=usage_llm_host,
            )

        async with task_session() as db:
            session = await db.get(Session, _uuid.UUID(session_id_str))
            if session is None:
                logger.warning("process_audio: session %s not found", session_id_str)
                return

            # The GM's work is not ours to overwrite (#397, #425 sweep).
            #
            # This check used to live only in the bot-upload router, but there
            # are four ways into this task and the router guarded one of them.
            # Member erasure used to be able to ask for summaries to be
            # regenerated after scrubbing, which reached here directly and
            # would have silently replaced a *different* GM's edited summary —
            # the same loss the router was added to prevent, through a door it
            # did not cover. That option is gone (D94, #797): erasure never
            # touches a summary, so it never asks this task to replace one.
            #
            # So the rule lives with the write it protects. A caller that
            # genuinely means to replace existing content says so; retry and
            # admin reprocess do.
            # Only while the run is unfinished: a finished one delivered twice
            # must not write its summary over again.
            resume = (
                session.audio_processing_status == AudioProcessingStatus.processing
                and await transcript_saved_by_run(
                    db, session, from_transcript=from_transcript
                )
            )
            if (
                session.transcript_updated_at is not None
                and not replace_existing
                and not resume
            ):
                logger.warning(
                    "process_audio: session %s already has a transcript "
                    "(updated %s) and replace_existing was not set — refusing to "
                    "overwrite it",
                    session_id_str,
                    session.transcript_updated_at.isoformat(),
                )
                return

            # The transcript this run was started over: asked again before the
            # new one is saved.
            transcript_seen = session.transcript_updated_at

            # Everything from here can fail, and a failure must reach the
            # session and its GMs, so all of it is under the one handler (#1605).
            asr_lease = None
            try:
                # ── Path traversal guard ──────────────────────────────────────────────
                try:
                    session_dir = validate_audio_path(
                        audio_dir_path,
                        require_exists=True,
                        require_directory=True,
                    )
                except ValueError as exc:
                    logger.error("process_audio: unusable audio path: %s", exc)
                    raise RuntimeError(
                        "Quest Board can't find this recording's files."
                    ) from exc

                # ── Discover WAV tracks and speaker names ─────────────────────────────
                wav_files = sorted(session_dir.glob("*.wav"))
                if not wav_files:
                    logger.error("process_audio: no WAV files in %s", session_dir)
                    raise RuntimeError(
                        "This recording's folder has no audio files in it."
                    )

                speakers_file = session_dir / "speakers.json"
                if speakers_file.exists():
                    # discord_user_id (str) → display_name
                    try:
                        speakers: dict[str, str] = dict(
                            _json.loads(speakers_file.read_text())
                        )
                    except (OSError, ValueError, TypeError) as exc:
                        raise RuntimeError(
                            "Quest Board can't read this recording's list of speakers."
                        ) from exc
                else:
                    speakers = {}

                # Normalise so every discovered track has an entry. A WAV missing from
                # speakers.json previously fell through as a raw Discord snowflake in
                # the transcript, which the LLM would then read as a person's name and
                # merge into or guess at (#344).
                #
                # `or` alone is not enough, and 2114f42 fixed only the producer. It
                # catches a *missing* key; a snowflake **present as the value** is
                # truthy and walks straight through. That is not hypothetical: every
                # speakers.json the bot wrote before 2114f42 has exactly that shape, the
                # per-session audio directory is never deleted automatically, and
                # reprocess is one of four documented ways back into this task. So an
                # old recording reprocessed on a new backend would reproduce #344
                # verbatim. Checked symmetrically against the stem instead.
                speakers = {
                    wav.stem: resolved_speaker_name(speakers.get(wav.stem), wav.stem)
                    for wav in wav_files
                }

                campaign = await campaign_service.get_campaign_even_in_trash(
                    db, session.campaign_id
                )
                campaign_name = campaign.name if campaign else "Quest Board"
                game_system = (
                    await resolve_system_prompt_context(db, campaign)
                    if campaign
                    else None
                )

                # ── Resolve every track owner to a transcript identity (#329) ──────
                # Attribution is settled here, in code, before the model sees
                # anything: labels are derived from the Discord user id that owns
                # each file, are unique within the session, and the GM is always
                # GM. The prompt is no longer asked to rename anyone or to guess
                # which lines are NPCs speaking.
                identities = await resolve_speakers(
                    db, session.campaign_id, speakers, session_id=session.id
                )
                by_owner = {ident.owner_id: ident for ident in identities}
                speaker_legend = format_legend(identities)

                tracks = [
                    Track(path=wav, label=by_owner[wav.stem].label, owner_id=wav.stem)
                    for wav in wav_files
                ]

                logger.info(
                    "process_audio: session=%s speakers=%s",
                    session_id_str,
                    [(i.label, i.role) for i in identities],
                )

                # Fail before a byte reaches the GPU if the tracks cannot possibly
                # produce a correct transcript (#324).
                check_tracks_cover_session(tracks, duration_seconds)

                # A member erased from this session (#118, D94) stays erased when
                # the recording is run again (#1491): their track is not
                # transcribed, and their names leave the legend, so nothing they
                # said reaches the transcript, the summary, the events or the
                # highlights. Erasure deletes the track when it knows the member's
                # Discord account; this is the defence for when it did not, or for
                # a track put back by hand. Their erasure note stays.
                erased = await _erased_speakers(db, session)
                erased_owners = erased[0]
                if any(erased):
                    erased_tracks = [
                        t
                        for t in tracks
                        if _is_erased(by_owner.get(t.owner_id), *erased)
                    ]
                    if erased_tracks:
                        logger.info(
                            "process_audio: leaving out %d erased member track(s) "
                            "(session=%s)",
                            len(erased_tracks),
                            session_id_str,
                        )
                        # A recording that had not been handed over when they
                        # were erased still has their track (#1582). The
                        # account it is named after says it is theirs; a name
                        # alone is not enough to delete somebody's audio by.
                        member_erasure.delete_files(
                            t.path for t in erased_tracks if t.owner_id in erased_owners
                        )
                        gone = {t.owner_id for t in erased_tracks}
                        tracks = [t for t in tracks if t.owner_id not in gone]
                        speakers = narrow_speakers_to_captured(speakers, erased_tracks)
                        identities = [i for i in identities if i.owner_id not in gone]
                        by_owner = {i.owner_id: i for i in identities}
                        speaker_legend = format_legend(identities)
                    if not tracks:
                        raise RuntimeError(
                            "Every track in this recording belongs to a member whose "
                            "words were erased — there is nothing to transcribe."
                        )

                # A track with no speech in it must not be transcribed (#348).
                # Whisper hallucinates phantom text on silence and attribution is
                # per track, so it would be published under that speaker's name.
                # The bot already declines to upload these, but it cannot be the
                # only line of defence — this also catches an older recording, a
                # hand-placed directory, or a bot one version behind.
                tracks, silent_tracks = drop_silent_tracks(tracks)
                if silent_tracks:
                    logger.info(
                        "process_audio: skipping %d silent track(s) (session=%s): %s",
                        len(silent_tracks),
                        session_id_str,
                        ", ".join(t.label for t in silent_tracks),
                    )
                    # A dropped owner is no longer a captured speaker (#432). The
                    # necessary counterpart to merge_uncaptured_members below —
                    # see that pair's docstrings for why omitting this made #425's
                    # fix do nothing.
                    speakers = narrow_speakers_to_captured(speakers, silent_tracks)
                if not tracks:
                    raise RuntimeError(
                        "Every track in this recording is silent — there is nothing "
                        "to transcribe. Check that the bot could hear the channel."
                    )

                # Both sides resolved against this session's campaign (#128), so a
                # group that brought its own transcription and/or its own LLM pays
                # its own bill for its own recording. Each side falls back to the
                # instance default independently. Resolved here, before anything
                # downstream reads them, so provider slots, capability gaps and the
                # usage row all describe the providers this run actually used.
                whisper_cfg = await get_whisper_config(
                    db, campaign_id=session.campaign_id
                )
                llm_cfg = await get_llm_config(db, campaign_id=session.campaign_id)
                vad_cfg = await get_vad_config(db)

                # ── Usage telemetry: who is about to serve this (#502) ────────────
                #
                # Captured here, next to the configs, so the failure paths below
                # record it too — a run that dies in transcription has already been
                # billed for the transcription. Resolution is free: constructing an
                # adapter reads no network and touches no database.
                (
                    usage_asr_provider,
                    usage_asr_model,
                    usage_asr_host,
                ) = resolve_asr_identity(whisper_cfg)
                (
                    usage_llm_provider,
                    usage_llm_model,
                    usage_llm_host,
                ) = resolve_llm_identity(llm_cfg)

                # ── Wait for a turn on the transcriber (#356) ─────────────────────
                #
                # Sessions arrive in bursts — most groups play Friday or Saturday
                # evening — and the transcriber is the narrowest thing in the
                # pipeline: one model on one GPU for the bundled server, and a CPU
                # deployment is more serial still. Two workers against it do not go
                # twice as fast; they interleave, both get slower, and on a hosted
                # provider they collect 429s.
                #
                # So this is a queue, not a failure. With no slot free the worker
                # gives itself back to the pool on a short jittered countdown and
                # Celery gets on with other work meanwhile. Nobody needs their
                # recap inside thirty seconds; what they need is for it to arrive,
                # and for the wait to be visible while it has not — which is what
                # the qb:session_wait record the session page reads is for.
                #
                # Placed here rather than at the top of the task deliberately: which
                # slot to take is not knowable until the endpoint is read, and
                # everything above this line is local work. No provider request has
                # been made yet, so a re-queue costs a re-read of some WAV headers
                # and nothing at all on the wire.
                provider_slots.current_session_id.set(session_id_str)
                asr_caps = None
                if whisper_cfg is not None:
                    try:
                        # Read, deliberately not probed (#352). A session waiting
                        # for a slot must cost nothing on the wire — that is the
                        # whole of #356 — and probing here would put a ``/health``
                        # request in front of the decision *not* to make a request.
                        #
                        # The cost of reading the last known answer is at worst a
                        # cap of 1 on the first session a worker handles, which is
                        # both the pre-#352 behaviour and what the bundled server
                        # reports anyway. Erring low over-queues; erring high would
                        # overload the GPU this cap exists to protect.
                        asr_caps = asr_provider_for(whisper_cfg).capabilities
                    except Exception as exc:  # noqa: BLE001
                        # A provider name that does not resolve is a real
                        # misconfiguration, and the block below already reports it
                        # properly. Failing here instead would raise it outside the
                        # handler that marks the session failed, so the GM would get
                        # a spinner rather than the message.
                        logger.warning(
                            "process_audio: could not resolve the ASR provider for "
                            "session=%s (%s); running this one without a "
                            "concurrency cap",
                            session_id_str,
                            exc,
                        )
                if asr_caps is not None and not resume:
                    asr_lease = await provider_slots.acquire_now(
                        provider_slots.KIND_ASR,
                        asr_caps.name,
                        provider_slots.endpoint_host(whisper_cfg.endpoint_url),
                        limit=provider_slots.resolve_limit(
                            provider_slots.KIND_ASR, asr_caps.concurrency_limit
                        ),
                        ttl=provider_slots.ASR_LEASE_TTL_SECONDS,
                        renew_every=provider_slots.ASR_RENEW_SECONDS,
                        session_id=session_id_str,
                    )
                    if asr_lease is None:
                        raise _AsrShouldRequeue(
                            "every transcription slot is in use",
                        )

                if whisper_cfg is None:
                    raise RuntimeError(
                        "Whisper endpoint not configured. Set it in Admin → AI models."
                    )
                if llm_cfg is None:
                    raise RuntimeError(
                        "LLM endpoint not configured. Set it in Admin → AI models."
                    )

                async def _publish(**made) -> None:
                    await _summarise_and_publish(
                        db,
                        session,
                        campaign=campaign,
                        campaign_name=campaign_name,
                        game_system=game_system,
                        whisper_cfg=whisper_cfg,
                        llm_cfg=llm_cfg,
                        identities=identities,
                        speaker_legend=speaker_legend,
                        usage_meter=usage_meter,
                        record_usage=_record_usage,
                        session_dir=session_dir,
                        speakers=speakers,
                        silent_tracks=silent_tracks,
                        track_count=len(tracks),
                        first_time=True,
                        **made,
                    )

                if resume:
                    from app.retention import readable_transcript

                    # The transcript of this run is saved, with any edit a GM
                    # has made since, and without anyone erased since. Only the
                    # summary is left to write.
                    await db.refresh(session, ["transcript", "erasure_notes"])
                    logger.info(
                        "process_audio: session=%s already has this run's "
                        "transcript; writing the summary from it",
                        session_id_str,
                    )
                    found = await transcript_versions.latest_findings(db, session.id)
                    await _publish(
                        transcript=readable_transcript(session),
                        all_segments=await _saved_segments(db, session),
                        hallucination_drops=found.get("hallucinations"),
                        name_snaps=found.get("names"),
                        vocabulary_style=found.get("vocabulary_style"),
                        transcription_losses=found.get("losses"),
                        play=await _play_record(db, session),
                    )
                    return

                # When VAD is disabled this is byte-identical to the untrimmed
                # path (single /transcribe/session request).  When enabled, each
                # track is trimmed to its speech spans, transcribed per-span, and
                # every segment offset back onto the session timeline.
                # A GM who has told us what their table speaks beats any guess
                # from a three-second clip (#419). Unset means detect, which is
                # the default and must stay so — see language_service.
                configured_language = (
                    campaign.transcription_language if campaign is not None else None
                )
                logger.info(
                    "process_audio: transcription language %s (session=%s)",
                    f"pinned to {configured_language!r} by campaign setting"
                    if configured_language
                    else "will be detected from the audio",
                    session_id_str,
                )

                # ── Vocabulary bias (#355) ────────────────────────────────────
                # The campaign's own proper nouns, handed to the model before it
                # listens. A name the ASR never heard cannot be repaired
                # downstream — the summariser, the beat extractor and the wiki
                # proposer all read the transcript rather than the audio — so
                # this is the only point in the pipeline where "Quillfeather"
                # can stop becoming "quill feather".
                #
                # Computed here, per session, from the database as it stands
                # right now: a name added to the wiki last night is in the list
                # tonight, with no cache to invalidate.
                vocabulary = await resolve_asr_vocabulary(
                    db,
                    session.campaign_id,
                    whisper_cfg,
                    context=f"session={session_id_str}",
                )
                # Which mechanism that list is about to ride in on (#577), read
                # here rather than at the record below. Free either way — the
                # call above has just probed, so this is a cache read — but the
                # cache is *deliberately* dropped when a transcription request
                # fails, so a session with one bad span would otherwise record
                # the pessimistic "none" for an ASR phase that ran on prompts.
                # Same reasoning, same position, as the identity resolve below.
                vocabulary_style = resolve_asr_vocabulary_style(whisper_cfg)

                # ── Usage telemetry: which model, now that we have asked (#508)
                #
                # Resolved a second time on purpose. The bundled server takes no
                # model parameter — it loads one at startup and names it in
                # ``/health`` — so the only way to record which model
                # transcribed a session is to read what discovery learned, and
                # the first resolution above ran before anything had probed.
                # ``resolve_asr_vocabulary`` has just probed (cached per
                # endpoint), so this is a dictionary read rather than a second
                # request on the wire, and it happens *before* transcription so
                # that a run which dies mid-ASR still records what was serving
                # it. Nothing is overwritten with less: a managed adapter's
                # requested model is the same string either way.
                (
                    usage_asr_provider,
                    usage_asr_model,
                    usage_asr_host,
                ) = resolve_asr_identity(whisper_cfg)

                # ── Usage telemetry: the ASR phase (#357) ────────────────────
                _usage_asr_started = _usage_time.monotonic()
                losses = TranscriptionLosses()
                try:
                    (
                        all_segments,
                        original_s,
                        kept_s,
                    ) = await transcribe_with_optional_vad(
                        tracks,
                        whisper_cfg.endpoint_url,
                        whisper_cfg.api_key,
                        vad_cfg,
                        language=configured_language,
                        asr_provider=whisper_cfg.provider,
                        asr_model=whisper_cfg.model,
                        asr_campaign_address=whisper_cfg.campaign_address,
                        vocabulary=vocabulary,
                        losses=losses,
                    )
                except ProviderRateLimitError as exc:
                    # The same answer as a full slot, from the other direction
                    # (#356). Our own cap said there was room and the provider
                    # disagreed — which is exactly what a shared box, a gateway
                    # in front of it, or a managed endpoint's per-account limit
                    # looks like, none of which the declared figure can know.
                    #
                    # So it is a re-queue, not a failure: nothing is wrong with
                    # the recording and there is nothing for the GM to fix. The
                    # slot goes back in the `finally` below before the wait, so
                    # a session that would have been allowed through is not
                    # blocked behind one that was told to stop.
                    raise _AsrShouldRequeue(
                        "the transcription service returned 429",
                        countdown=exc.retry_after,
                    ) from exc
                finally:
                    # Handed back here, before summarisation, rather than at the
                    # end of the task (#356). What follows is a different
                    # provider with a different limit, and holding the
                    # transcriber through it would idle a GPU for the length of
                    # a summary — turning a cap meant to protect throughput into
                    # the thing that destroys it.
                    await provider_slots.release(asr_lease)
                    asr_lease = None
                usage_asr_seconds = _usage_time.monotonic() - _usage_asr_started
                if original_s is not None:
                    usage_audio_submitted = float(original_s)
                    usage_audio_transcribed = float(kept_s or 0.0)
                else:
                    # VAD off: nothing was trimmed, so the two are equal — and
                    # neither exists unless the tracks are measured, because the
                    # untrimmed path returns (segments, None, None). Without
                    # this, the deployments not running VAD would be the ones
                    # with no audio figure at all.
                    usage_audio_submitted = total_track_seconds(tracks)
                    usage_audio_transcribed = usage_audio_submitted
                # ─────────────────────────────────────────────────────────────
                if original_s is not None:
                    logger.info(
                        "process_audio: VAD trimmed %.1fh -> %.1fh of audio (session=%s)",
                        original_s / 3600.0,
                        (kept_s or 0.0) / 3600.0,
                        session_id_str,
                    )
                # No relabelling step here any more: segments already carry the
                # resolved label and the owning Discord id, set from the track
                # rather than from the transcription server's echo (#342).
                #
                # Deliberately ahead of the hallucination filter below (#569).
                # This guard asks "did transcription come back covering all of
                # the audio we sent it", and a hallucinated segment at 03:12:00
                # is genuine evidence that the transcriber *processed* the span at
                # 03:12:00 — which is the only thing being measured here. Judging
                # coverage on the filtered list instead would fail a session whose
                # last forty minutes are open mics and no speech, and this guard
                # raises: it would destroy a correct transcript that was already
                # paid for, which is precisely #431 and the mistake its docstring
                # is about. A shortfall the filter hides is reported below as a
                # log line instead, because it does not warrant that.
                check_transcript_covers_session(all_segments, duration_seconds, tracks)

                # ── Drop what Whisper wrote about silence (#569) ──────────────
                #
                # Here, immediately after the guard and before everything that
                # reads the segment list — the merged transcript, the stored rows,
                # beat evidence, highlights. One filtered set, decided once.
                #
                # `configured_language` is the campaign's pinned language, never
                # a detected one: the script rule deletes text, and #347 is what
                # a detected language is worth.
                people = await resolve_person_names(
                    db,
                    session.campaign_id,
                    identities,
                    context=f"session={session_id_str}",
                )
                # ``default`` because transcription returning nothing at all is a
                # different failure, reported by the empty-transcript check below
                # in its own words.
                unfiltered_end = max((s["end"] for s in all_segments), default=0.0)
                all_segments, hallucinations = drop_hallucinations(
                    all_segments,
                    language=configured_language,
                    # Unresolvable people means the prompt-echo rule runs without
                    # its exceptions, which is how it would drop a character's
                    # name. Disabled instead — see `resolve_person_names`.
                    vocabulary=vocabulary if people is not None else (),
                    people=people or (),
                )
                hallucination_drops = hallucination_drop_counts(hallucinations)
                if hallucinations:
                    # Counts only. The dropped text is what this module is not
                    # allowed to log even when it is keeping it.
                    logger.info(
                        "process_audio: hallucination filter dropped %d of %d "
                        "segment(s) (session=%s) by rule %s, by speaker %s",
                        len(hallucinations),
                        len(hallucinations) + len(all_segments),
                        session_id_str,
                        hallucination_drops,
                        hallucination_drops_by_speaker(hallucinations),
                    )
                if hallucinations and not all_segments:
                    # Every segment was an artefact, which is not a transcript.
                    # Said plainly here rather than left to the empty-transcript
                    # check below, because "the filter removed all of it" and
                    # "the model returned nothing" want different investigations.
                    raise RuntimeError(
                        "Every transcribed segment looked like a Whisper "
                        "hallucination on silence — there is no speech in this "
                        "recording to summarise."
                    )
                filtered_end = max((s["end"] for s in all_segments), default=0.0)
                if unfiltered_end and (
                    filtered_end < TRANSCRIPT_COVERAGE_MIN * unfiltered_end
                ):
                    # The tail of this recording transcribed to nothing but
                    # artefacts. Which is what a room left recording with the
                    # mics open looks like, and also what a transcriber that
                    # quietly gave up on the last hour looks like — so it is said
                    # out loud rather than raised, because only one of those is a
                    # fault and neither is worth destroying the transcript over.
                    logger.warning(
                        "process_audio: transcript ends at %.0fs but segments "
                        "reached %.0fs before filtering (session=%s) — the tail "
                        "of this recording produced hallucinations and no speech",
                        filtered_end,
                        unfiltered_end,
                        session_id_str,
                    )

                # ── Correct the names the transcriber got wrong (#579) ────────
                #
                # After the filter and before the merge, so one corrected set
                # reaches the transcript, the stored segment rows, beat evidence
                # and highlights.
                #
                # The order against the filter is not arbitrary. Snapping first
                # would hand the prompt-echo rule a one-word line reading
                # exactly like a term this run sent to the ASR — a corrected
                # "Viq?" is indistinguishable from a vocabulary echo — and the
                # rule would delete somebody's line. Correcting what survived is
                # the safe direction.
                aliases = await resolve_character_aliases(
                    db, session.campaign_id, context=f"session={session_id_str}"
                )
                all_segments, name_snaps = snap_names(all_segments, aliases)
                if name_snaps:
                    # How many, and how many names — never which. The names are
                    # the campaign's own content; they belong on the run record
                    # (where the speaker legend already is) and not in a log.
                    logger.info(
                        "process_audio: corrected %d name mention(s) across %d "
                        "character name(s) (session=%s)",
                        sum(name_snaps.values()),
                        len(name_snaps),
                        session_id_str,
                    )

                # ── The Foundry play record (#1382) ──────────────────────────
                # Public events only (D360: players read the summary). Typed
                # chat joins the transcript as its own lines (D358), after the
                # filter and the name snapping so neither touches what a person
                # typed, and with no track owner. Best-effort: a failure here
                # costs the play record's help, never the transcript.
                from app.services import play_evidence

                # Somebody may have been erased while this was being
                # transcribed (#1582). From here to the commit an erasure
                # waits, so it finds what this saves; one that finished first
                # is honoured now. Before the chat is read, so that is either
                # already cleared or cleared after.
                await member_erasure.lock(db, session.campaign_id)
                await db.refresh(session, ["erasure_notes"])
                erased = await _erased_speakers(db, session)
                gone = {
                    owner
                    for owner, identity in by_owner.items()
                    if _is_erased(identity, *erased)
                }
                if gone:
                    logger.info(
                        "process_audio: %d member(s) were erased while this was "
                        "being transcribed; leaving them out (session=%s)",
                        len(gone),
                        session_id_str,
                    )
                    all_segments = [
                        seg
                        for seg in all_segments
                        if str(seg.get("track_owner_id") or "") not in gone
                    ]
                    speakers = narrow_speakers_to_captured(
                        speakers, [t for t in tracks if t.owner_id in gone]
                    )
                    tracks = [t for t in tracks if t.owner_id not in gone]
                    silent_tracks = [t for t in silent_tracks if t.owner_id not in gone]
                    identities = [i for i in identities if i.owner_id not in gone]
                    by_owner = {i.owner_id: i for i in identities}
                    speaker_legend = format_legend(identities)
                    if not tracks:
                        raise RuntimeError(
                            "Every track in this recording belongs to a member whose "
                            "words were erased — there is nothing to transcribe."
                        )

                play = await _play_record(db, session)
                try:
                    typed_owners = await play_evidence.chat_owners(
                        db, session.campaign_id, play
                    )
                except Exception:  # noqa: BLE001 - unowned is the safe default
                    typed_owners = {}
                try:
                    typed_authors = await play_evidence.author_owners(
                        db, session.campaign_id, play
                    )
                except Exception:  # noqa: BLE001 - unowned is the safe default
                    typed_authors = {}
                typed = play_evidence.typed_chat_segments(
                    play, duration_seconds, typed_owners, typed_authors
                )
                if typed:
                    all_segments = [*all_segments, *typed]
                    logger.info(
                        "process_audio: %d typed chat line(s) joined the "
                        "transcript (session=%s)",
                        len(typed),
                        session_id_str,
                    )

                transcript = merge_attributed_transcript(all_segments)
                if not transcript.strip():
                    raise RuntimeError(
                        "Transcript was empty — audio may have contained no speech."
                    )

                # Persist the structured form alongside the text (#335). The
                # text column stays what the GM edits and the UI renders; these
                # rows are what erasure, highlight validation and per-speaker QA
                # query instead of re-parsing that text with a regex.
                #
                # Replaced wholesale on a reprocess, because they describe this
                # transcription run — unlike the transcript and summary, which
                # may carry GM edits and are guarded separately (#397).
                #
                # A fact suggestion names its quote's lines by ``seq`` (#1280),
                # and the new rows are numbered afresh, so the old links would
                # point at the wrong lines and a later erasure could miss them.
                # Its quote goes with the old lines; the run after this one
                # suggests again from the new.
                from app.services import fact_suggestions as _facts

                await _facts.forget_transcript(db, [session.id])
                await db.execute(
                    _delete(TranscriptSegment).where(
                        TranscriptSegment.session_id == session.id
                    )
                )
                for seq, seg in enumerate(order_segments(all_segments)):
                    db.add(
                        TranscriptSegment(
                            session_id=session.id,
                            seq=seq,
                            track_owner_id=str(seg.get("track_owner_id") or ""),
                            speaker_label=seg["speaker"],
                            start_seconds=float(seg["start"]),
                            end_seconds=float(seg.get("end", seg["start"])),
                            text=seg["text"],
                            # One shape for every provider (#352) — measured
                            # spans from a forced-alignment server, estimated
                            # ones from a server without it, each word saying
                            # which it is. ``None`` rather than ``[]`` when
                            # there are none, so a row from a provider that
                            # returned no words reads the same as a row written
                            # before the column existed: not recorded.
                            words=seg.get("words") or None,
                        )
                    )
                logger.info(
                    "process_audio: persisted %d transcript segment(s) (session=%s)",
                    len(all_segments),
                    session_id_str,
                )

                # Saved now, before the summary is attempted (#1607). The
                # transcription is the slow half and often the paid one: a
                # summary that fails must not cost it.
                saved_at = _usage_datetime.now(_usage_tz.utc)
                keep_theirs = (
                    await transcript_versions.landed_since(db, session, transcript_seen)
                    and not replace_existing
                )
                if not keep_theirs:
                    session.transcript = transcript
                    session.transcript_updated_at = saved_at
                    # A new transcript, so not the one that was in the bin.
                    session.transcript_trashed_at = None
                    session.transcript_deletion_warned_at = None
                # Write-once (#791): the retention clock starts when the
                # recording is first transcribed and a reprocess never
                # restarts it. It is how long we have held this recording,
                # not when its transcript was last rewritten.
                if session.audio_processed_at is None:
                    session.audio_processed_at = saved_at
                # Kept with the text, for a summary that has to be written from
                # it later (#1794).
                findings = {
                    "losses": losses.as_record(),
                    "hallucinations": hallucination_drops,
                    "names": name_snaps,
                    "vocabulary_style": vocabulary_style,
                }
                # A version (#1491): a reprocess keeps the old one as a version
                # the GM can put back, the last five of them. Its date is also
                # how a retry knows this run got this far.
                if keep_theirs:
                    # A GM wrote the transcript while this ran (#1608). Theirs
                    # stays and the summary is written from it; this one is
                    # kept as a version they can put back.
                    logger.warning(
                        "process_audio: session %s was given a transcript while "
                        "this run was transcribing; keeping that one",
                        session_id_str,
                    )
                    await transcript_versions.record_behind(
                        db,
                        session,
                        text=transcript,
                        source=TRANSCRIPT_SOURCE_PIPELINE,
                        created_at=saved_at,
                        findings=findings,
                    )
                    transcript = session.transcript
                else:
                    await transcript_versions.record(
                        db,
                        session,
                        source=TRANSCRIPT_SOURCE_PIPELINE,
                        created_at=saved_at,
                        findings=findings,
                    )
                await db.commit()

                await _publish(
                    transcript=transcript,
                    all_segments=all_segments,
                    hallucination_drops=hallucination_drops,
                    name_snaps=name_snaps,
                    vocabulary_style=vocabulary_style,
                    transcription_losses=losses.as_record(),
                    play=play,
                )

            except _AsrShouldRequeue:
                # Ahead of the generic handler on purpose, and now for two
                # reasons. "Come back later" is not a failure, so marking the
                # session `failed` would show the GM a red banner and a Retry
                # button for a queue that is already going to retry itself —
                # which is how one busy evening becomes two copies of every
                # recording. And the handler below writes a usage row (#357):
                # a re-queued run has consumed nothing — no transcription
                # completed, no LLM call was made — so a `failed` row for it
                # would be a charge for work that never happened, repeated
                # every twenty seconds for as long as the queue is full.
                #
                # The attempt that eventually runs writes the row for what it
                # actually cost, and `retry_count` on that row is where the
                # waiting shows up.
                raise
            except Exception as exc:
                error_msg = failure_message(exc)
                logger.error(
                    "process_audio failed: session=%s error=%s",
                    session_id_str,
                    error_msg,
                )
                # Whatever was half written goes with the failure. It also
                # clears a database error, after which nothing else could be
                # saved and the session would stay on "processing" (#1605).
                await db.rollback()
                session = await db.get(Session, _uuid.UUID(session_id_str))
                if session is None:
                    raise
                retrying = will_retry(self, exc)
                if not retrying:
                    session.audio_processing_status = AudioProcessingStatus.failed
                    session.audio_processing_error = error_msg

                # ── Usage telemetry: the row (#357) ──────────────────────────
                # A failed run still cost money. Transcription is the expensive
                # half and it completes long before most failures do, so
                # recording only successes would under-report exactly the
                # deployments that are having trouble — and a retry storm, the
                # most expensive thing this pipeline can do, would be invisible.
                await _record_usage(USAGE_STATUS_FAILED)
                # ─────────────────────────────────────────────────────────────

                await db.commit()

                # The GMs hear about it, in Quest Board; the channel does not
                # (D96). It used to be a notice to the whole table (#372), for
                # a problem only a GM can act on. Not while another attempt is
                # coming: the session is still processing until the last one.
                if not retrying:
                    await _notify_gms_processing_failed(db, session)
                raise
            finally:
                # A no-op on the ordinary path — the ASR phase released it
                # already — and the safety net for anything that failed between
                # taking the slot and reaching the transcriber. The lease would
                # expire on its own within five minutes, but five minutes of a
                # one-slot GPU is a whole session's delay for the next GM in
                # the queue.
                await provider_slots.release(asr_lease)

    try:
        asyncio.run(_run())
    except _AsrShouldRequeue as requeue:
        # Not a failure, and deliberately not reported as one: the session stays
        # `processing`, and the GM's page shows the queue position rather than
        # an error they could not act on anyway.
        #
        # The provider's own Retry-After wins when it sent one — it knows when
        # it will take us and we do not — bounded, because it is the one number
        # in this path chosen by somebody else's server.
        if requeue.countdown is not None:
            countdown = int(
                min(
                    max(requeue.countdown, 1),
                    provider_slots.ASR_RETRY_AFTER_MAX_SECONDS,
                )
            )
        else:
            countdown = random.randint(
                provider_slots.ASR_RETRY_MIN_SECONDS,
                provider_slots.ASR_RETRY_MAX_SECONDS,
            )
        logger.info(
            "process_audio: re-queuing session=%s in %ds (retry %s) — %s",
            session_id_str,
            countdown,
            self.request.retries + 1,
            requeue.reason,
        )
        # Flat and jittered, never exponential. Exponential backoff is the right
        # shape for a dependency that is failing and the wrong one for a
        # dependency that is merely busy: it reorders the burst so whoever
        # waited longest waits longest again, and it idles the transcriber while
        # every waiter sleeps. The jitter is what stops six workers re-checking
        # in lockstep forever.
        #
        # max_retries is raised for this call only, and shares Celery's retry
        # counter with the transport retries above — so a session that queued a
        # hundred times has spent that budget, and a genuine network error after
        # that fails outright rather than retrying twice more. That is a visible
        # failure with a re-run button, traded against the alternative: a burst
        # that gives up on its sixth session because the first five were still
        # running.
        try:
            raise self.retry(
                countdown=countdown,
                max_retries=provider_slots.ASR_QUEUE_MAX_RETRIES,
            )
        except _CeleryRetry:
            raise
        except Exception:
            # Out of retries. Roughly two hours of a queue that never opened,
            # which is not a busy Saturday — it is a transcriber that is not
            # coming back. Say so: leaving the session on `processing` forever
            # is the stuck state v4.1.0 spent a release closing.
            logger.error(
                "process_audio: gave up re-queuing session=%s after %s retries " "(%s)",
                session_id_str,
                self.request.retries,
                requeue.reason,
            )
            asyncio.run(_record_audio_queue_timeout(session_id_str, requeue.reason))
            raise


def will_retry(task, exc: Exception) -> bool:
    """Is Celery about to run *task* again because of *exc*?

    The recording tasks' ``autoretry_for`` and ``max_retries``, read back: a
    failure that is about to be retried is not one to show a GM yet (#1607).
    """
    import httpx

    return (
        isinstance(exc, (httpx.TransportError, TimeoutError, ConnectionError))
        and not task.request.called_directly
        and task.request.retries < task.max_retries
    )


def failure_message(exc: Exception) -> str:
    """What a failed recording tells its GMs about *exc*.

    A database error's own text quotes the statement and its values, which here
    are lines of the transcript, so it is never stored or shown.
    """
    from sqlalchemy.exc import SQLAlchemyError

    if isinstance(exc, SQLAlchemyError):
        return (
            "Quest Board couldn't save this recording's results. The recording "
            f"is safe. Try again. (Details: {type(exc).__name__})"
        )
    return str(exc)


async def transcript_saved_by_run(
    db, session, *, from_transcript: bool = False
) -> bool:
    """Did the current run of *session*'s audio get as far as its transcript?

    A run saves its transcript as a ``pipeline`` version before it writes the
    summary, so one dated since the run was queued is this run's own. The
    transcript's own date will not do: a GM's edit moves it. *from_transcript*
    is the caller's word for it, for a Try again, which restarts the clock.
    """
    if (
        not (getattr(session, "transcript", None) or "").strip()
        or getattr(session, "transcript_trashed_at", None) is not None
    ):
        return False
    if from_transcript:
        return True
    started = getattr(session, "audio_processing_started_at", None)
    if started is None:
        return False

    from sqlalchemy import select

    from app.models.session_transcript_version import (
        SOURCE_PIPELINE,
        SessionTranscriptVersion,
    )

    return (
        await db.scalar(
            select(SessionTranscriptVersion.id)
            .where(
                SessionTranscriptVersion.session_id == session.id,
                SessionTranscriptVersion.source == SOURCE_PIPELINE,
                SessionTranscriptVersion.created_at >= started,
            )
            .limit(1)
        )
    ) is not None


async def _saved_segments(db, session) -> list[dict]:
    """The stored transcript lines, in the shape the summary stage reads."""
    from sqlalchemy import select

    from app.models.transcript_segment import TranscriptSegment
    from app.services.room_recording import _line_dict

    rows = await db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.session_id == session.id)
        .order_by(TranscriptSegment.seq)
    )
    return [_line_dict(row) for row in rows]


async def _play_record(db, session):
    """The session's Foundry play record, or an empty one. Never raises."""
    import logging

    from app.services import play_evidence

    try:
        return await play_evidence.load(db, session)
    except Exception as exc:  # noqa: BLE001 - it only helps the summary
        logging.getLogger(__name__).warning(
            "process_audio: play record unavailable (session=%s): %s",
            session.id,
            type(exc).__name__,
        )
        return play_evidence.PlayEvidence()


async def _record_audio_queue_timeout(session_id_str: str, reason: str) -> None:
    """Mark a session failed after it never got onto the transcriber (#356).

    Deliberately worded as a capacity problem rather than a transcription one:
    nothing was wrong with the recording, and the operator — not the GM — is
    the one who can fix it. *reason* carries which wall it kept hitting, because
    "our cap was full" and "the service kept saying 429" point an admin at
    different settings.
    """
    import logging
    import uuid as _uuid

    from app.database import task_session
    from app.models.session import AudioProcessingStatus, Session
    from app.services import provider_slots

    message = (
        f"Waited for a turn on the transcription service and never got one "
        f"({reason}). It is either down or permanently saturated — ask your "
        f"admin to check it, then run this again. Nothing was lost; the "
        f"recording is still here."
    )
    try:
        async with task_session() as db:
            session = await db.get(Session, _uuid.UUID(session_id_str))
            # Another run may have finished, or the recording may have been
            # binned, while this one waited (#1605).
            if (
                session is None
                or session.audio_processing_status != AudioProcessingStatus.processing
            ):
                return
            session.audio_processing_status = AudioProcessingStatus.failed
            session.audio_processing_error = message
            await db.commit()
            # Same as the generic failure path: the GMs, in the app (D96).
            await _notify_gms_processing_failed(db, session)
        await provider_slots.clear_session_wait(session_id_str)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).error(
            "process_audio: could not record the queue timeout for session=%s: %s",
            session_id_str,
            exc,
        )


async def _summarise_and_publish(
    db,
    session,
    *,
    campaign,
    campaign_name,
    game_system,
    whisper_cfg,
    llm_cfg,
    transcript,
    all_segments,
    identities,
    speaker_legend,
    hallucination_drops,
    name_snaps,
    vocabulary_style,
    usage_meter,
    record_usage,
    play,
    session_dir,
    speakers,
    silent_tracks,
    track_count,
    first_time,
    attendance_user_ids=None,
    transcription_losses=None,
) -> None:
    """The summary stage of a recording, shared by both pipelines (#1541).

    ``process_audio`` (Discord) and ``summarise_session`` (a room recording,
    once its voices are named) both end here, so the summary, its run record,
    the highlights, the attendance proposals, the usage row, the notices and the
    fan-out cannot drift apart. Nothing in this body is specific to either: what
    differs is passed in.

    The transcript is already saved, by whoever made it, and is not written
    here: a GM may have edited it while the summary was being written.
    *attendance_user_ids*, when given, proposes attendance from those members
    rather than from Discord ids. Commits the session.
    """
    import json as _json
    import logging

    from app.models.session import AudioProcessingStatus
    from app.models.session_usage import USAGE_STATUS_SUCCEEDED
    from app.services import play_evidence
    from app.services.audio_service import (
        anchor_highlights,
        extract_highlights,
        merge_uncaptured_members,
        summarise,
    )
    from app.services.settings_service import (
        SUMMARISATION_MODE_BEATS,
        get_summarisation_mode,
    )
    from app.services.usage_meter import meter_scope

    logger = logging.getLogger(__name__)
    session_id_str = str(session.id)
    _record_usage = record_usage

    from app.services.audio_service import SummarisationRecord

    summarisation_record = SummarisationRecord(
        # Stamped before generation, from both sides of the
        # pipeline (#358). This is the only place that knows the
        # ASR config as well as the LLM one, so it is the only
        # place that can record "quote timings on this summary were
        # estimated" alongside "the schema was not enforced".
        # `summarise` tops up the LLM side for every other caller.
        capability_gaps=await _resolve_capability_gaps(whisper_cfg, llm_cfg),
        # What the filter took out of the transcript this summary is
        # about to be written from (#569). Seeded here because this
        # is the only caller that transcribes, and therefore the only
        # one for which the question has an answer.
        hallucination_drops=hallucination_drops,
        # And which names it had to correct on the way (#579), for
        # the same reason: a GM comparing a summary against their
        # memory of the session should be able to see that the
        # transcript behind it says "Viq" because 22 mentions were
        # snapped, not because the decoder ever got it right.
        name_snaps=name_snaps,
        # Which mechanism the campaign's names rode in on (#577),
        # captured above before a single request was made. The
        # point of the switch is a comparison, and a comparison
        # nobody can attribute afterwards is an anecdote: this is
        # what lets "were the names better this month?" be answered
        # from the runs rather than from someone's memory of when
        # they changed the setting.
        vocabulary_style=vocabulary_style,
        # The speech the transcript is missing (#1609).
        transcription_losses=transcription_losses,
    )
    # ── Whose pronouns the writer is told (#999) ─────────────────
    # The players', their characters' and those of the wiki's
    # people this transcript names, each kind labelled, read now
    # rather than stored: nothing of it is kept on the run, so a
    # change or a deleted account leaves no copy here. Never
    # raises — a recap without it is the recap every release
    # before this one wrote.
    from app.services import pronoun_context

    pronoun_notes = await pronoun_context.notes(
        db,
        session.campaign_id,
        world_text=transcript,
        identities=identities,
        context=f"session={session_id_str}",
    )
    # ── Usage telemetry: the LLM phase (#357) ────────────────────
    # Everything under this scope is counted — beat extraction, the
    # critic, every chunk of prose — without any of them knowing.
    truncations_before = usage_meter.prompt_truncations
    with meter_scope(usage_meter):
        summary = await summarise(
            transcript,
            campaign_name,
            game_system,
            llm_cfg,
            session.canonical_names or [],
            speaker_legend=speaker_legend,
            identities=identities,
            record=summarisation_record,
            # The one-release rollback lever (#334). Defaults to the
            # verified path; an operator has to choose otherwise.
            use_beats=(await get_summarisation_mode(db) == SUMMARISATION_MODE_BEATS),
            pronoun_notes=pronoun_notes,
            # Only when there is a record, so a session with no
            # Foundry play calls it exactly as before (#1382).
            **({"play": play} if play else {}),
        )
    # ─────────────────────────────────────────────────────────────
    # Did any summarisation call report reading far less than was
    # sent? Logged before; kept on the run now (#1187).
    summarisation_record.prompt_truncated = (
        usage_meter.prompt_truncations > truncations_before
    )

    # The events the summary was built from, kept (#332, #333).
    # They used to live for the length of this task and then not
    # exist, which meant a beat "flagged rather than dropped" was
    # flagged only into a log nobody reads.
    summarisation_run = await _persist_summarisation_run(
        db,
        session,
        record=summarisation_record,
        identities=identities,
        model=llm_cfg.model,
    )

    from app.models.session_summary_version import SOURCE_PIPELINE
    from app.services import summary_versions

    session.summary = summary
    # Every write of the summary is a version (IS-379), committed
    # with it below. A reprocess or a retry is a new one, not an
    # overwrite of the old: the GM can put the old one back.
    summary_versions.record(
        db,
        session,
        source=SOURCE_PIPELINE,
        run_id=(summarisation_run.id if summarisation_run is not None else None),
    )
    session.audio_processing_status = AudioProcessingStatus.ready
    session.audio_processing_error = None
    # Wiki-suggestion generation no longer starts here (#610) — it
    # used to be queued by this task's own fan-out call below, so
    # `pending` was set eagerly in the same transaction as the
    # transcript. Now nothing queues it until a GM approves the
    # session (or presses "Suggest wiki updates" manually), so
    # setting `pending` here would leave the session claiming
    # work that nobody will ever pick up — the exact #413 failure
    # shape, self-inflicted. Left at whatever it already was
    # (None on a first transcription).

    # ── Quote board / session highlights (#116) ───────────────────
    # Best-effort: a highlight failure must never fail audio
    # processing or change audio_processing_status. Idempotent on
    # reprocessing via delete-then-reinsert (so a retry never
    # duplicates rows). Never log quote/transcript text — counts only.
    try:
        from sqlalchemy import delete as _delete

        from app.models.session_highlight import (
            HighlightKind,
            SessionHighlight,
        )

        max_quotes = campaign.highlights_max_quotes if campaign is not None else 5
        # The run's second LLM phase, metered onto the same meter
        # (#357). A separate scope rather than one wrapping both,
        # because a stretch of database work sits between them and
        # counting it as LLM time would inflate the number a
        # self-hoster reads as GPU occupancy.
        with meter_scope(usage_meter):
            highlights_result = await extract_highlights(
                transcript,
                campaign_name,
                game_system,
                llm_cfg,
                max_quotes=max_quotes,
                # A key moment is a sentence about someone (#999).
                pronoun_notes=pronoun_notes,
                # Quotes within ten seconds of a bookmark go first
                # (D353).
                **({"bookmarks_s": play.bookmarks_s} if play.bookmarks_s else {}),
            )
        highlights = highlights_result.highlights
        if highlights_result.failed_windows:
            # A partial result (#614) — at least one window never
            # returned usable data, even after extract_highlights'
            # own retry. This is the case the empty-result guard
            # below does NOT cover and used to get wrong: on the
            # session that motivated this fix, one window of two
            # was rejected as too large for the endpoint's context
            # window, the retry also failed, and the *nonempty*
            # result that came back — real quotes, just only from
            # the other window — was written by the delete-then-
            # reinsert below as if it were the whole board. It
            # replaced a full, previously-good quote board with one
            # built from the last twenty minutes of the session,
            # and the delete had already destroyed the original by
            # the time anyone could tell. Skipping the replace here
            # keeps whatever was already stored instead.
            logger.warning(
                "process_audio: highlight extraction partially "
                "failed (session=%s): %d window(s) never returned "
                "usable data — keeping any existing highlights "
                "rather than replacing them with an incomplete "
                "board",
                session_id_str,
                highlights_result.failed_windows,
            )
        elif not highlights:
            # Extraction yielded nothing. Deliberately do NOT run the
            # delete below: extract_highlights returns [] both when
            # the model genuinely found nothing AND when the response
            # failed to parse (#279), so wiping here would destroy a
            # good set from an earlier successful run on every retry.
            # extract_highlights logs the parse-failure case at
            # WARNING, which distinguishes the two.
            logger.warning(
                "process_audio: extracted 0 highlights (session=%s) — "
                "keeping any existing highlights rather than clearing "
                "them; see preceding log line for whether this was a "
                "parse failure or a genuinely empty result",
                session_id_str,
            )
        else:
            # The quote text is verified; the speaker and timestamp
            # printed beside it on the quote board were not. Take
            # both from the utterance the words came from (#346).
            # Done here, not above, so that anchoring dropping every
            # quote is not mistaken for "extraction found nothing".
            highlights, anchoring = anchor_highlights(highlights, all_segments)
            # Anchoring may have moved a quote's stamp; the
            # bookmarked ones lead on the corrected one (D353).
            highlights = play_evidence.bookmarked_first(highlights, play.bookmarks_s)
            if anchoring.total:
                logger.info(
                    "process_audio: highlight anchoring (session=%s): %s",
                    session_id_str,
                    anchoring.summary,
                )

            # A quote of somebody erased since the transcript was saved (#1582).
            # Held until these rows are committed, so an erasure either has
            # been seen here or finds them.
            # In a savepoint: a database error here must not take the finished
            # summary with it (#1628).
            async with db.begin_nested():
                await member_erasure.lock(db, session.campaign_id)
                await db.refresh(session, ["erasure_notes"])
                highlights = await _without_erased_quotes(
                    db, session, highlights, all_segments, identities
                )

                # Delete-then-reinsert, but never over the GM's own work
                # (#397). The delete was previously by session_id alone,
                # so a reprocess destroyed hand-edited rows, approved
                # rows, and any highlight the GM had added manually —
                # silently, and with no way to get them back.
                await db.execute(
                    _delete(SessionHighlight).where(
                        SessionHighlight.session_id == session.id,
                        SessionHighlight.approved.is_(False),
                        SessionHighlight.edited_by_id.is_(None),
                    )
                )
                for h in highlights:
                    db.add(
                        SessionHighlight(
                            session_id=session.id,
                            campaign_id=session.campaign_id,
                            kind=HighlightKind(h["kind"]),
                            speaker=h.get("speaker"),
                            text=h["text"],
                            timestamp_ref=h.get("timestamp_ref"),
                            approved=False,
                        )
                    )
            logger.info(
                "process_audio: extracted %d highlights (session=%s)",
                len(highlights),
                session_id_str,
            )
    except Exception as hl_exc:
        logger.warning(
            "process_audio: highlight extraction failed (session=%s): %s",
            session_id_str,
            type(hl_exc).__name__,
        )

    # ── Attendance auto-fill from recording speakers (#114) ───────
    # Best-effort and mode-aware: propose (default) / auto_apply /
    # off, per campaign.attendance_autofill. Reads presence.json
    # (silent in-channel member IDs) from the session dir so a manual
    # reprocess still has it. Non-fatal — wrapped in a savepoint so a
    # failure never rolls back the transcript nor changes
    # audio_processing_status. Idempotent (delete-then-reinsert).
    # Never logs names/text — counts only.
    try:
        from app.services.attendance_service import (
            generate_attendance_proposals,
            generate_attendance_proposals_for_members,
        )

        presence_file = session_dir / "presence.json"
        if presence_file.exists():
            _presence = _json.loads(presence_file.read_text())
            uncaptured_member_ids = (
                [str(x) for x in _presence] if isinstance(_presence, list) else []
            )
        else:
            uncaptured_member_ids = []

        # A track the backend dropped for silence puts its owner in
        # the same state as one the bot declined to upload: present,
        # never captured. Only the bot's own drops reached this list
        # (#425).
        uncaptured_member_ids = merge_uncaptured_members(
            uncaptured_member_ids, silent_tracks
        )

        async with db.begin_nested():
            if attendance_user_ids is not None:
                att_counts = await generate_attendance_proposals_for_members(
                    db, session, campaign, attendance_user_ids
                )
            else:
                att_counts = await generate_attendance_proposals(
                    db,
                    session,
                    campaign,
                    speakers,
                    uncaptured_member_ids,
                )
        logger.info(
            "process_audio: attendance autofill (session=%s) %s",
            session_id_str,
            att_counts,
        )
    except Exception as att_exc:
        logger.warning(
            "process_audio: attendance autofill failed (session=%s): %s",
            session_id_str,
            type(att_exc).__name__,
        )

    # ── Retention: a documented no-op now (#119, #427, #834) ──────
    # Binning moved to the GM's approval — see
    # apply_post_processing_audio_retention's docstring. The call
    # stays so this pipeline stage is still visible here.
    await apply_post_processing_audio_retention(db, session, campaign, session_dir)

    # ── Usage telemetry: the row (#357) ──────────────────────────
    # Written inside the same transaction as the transcript, but in
    # its own savepoint, so a telemetry failure cannot take the
    # summary down with it.
    await _record_usage(USAGE_STATUS_SUCCEEDED)
    # ─────────────────────────────────────────────────────────────

    await db.commit()

    # The two in-app rows this moment produces (#655), written
    # after the commit that made them true. Different audiences and
    # different jobs: the GMs have a transcript to sign off, and
    # everyone has a recap to read. Best-effort — the transcript is
    # saved, and no notification is worth failing the task that
    # saved it.
    try:
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.transcript_ready,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
            gm_only=True,
        )
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.summary_ready,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "process_audio: could not record notifications for " "session=%s: %s",
            session_id_str,
            exc,
        )

    # Single fan-out point for "summary is now available": recap
    # email, storyline chapter, and title
    # suggestions. This is the initial transcription, so
    # first_time=True fires the once-only side effect (the recap
    # email) too. Wiki-suggestion generation is deliberately NOT
    # part of this call — see the comment above and #610.
    from app.services.summary_events import on_session_summary_available

    enqueue_failures = on_session_summary_available(
        session_id_str, str(session.campaign_id), first_time=first_time
    )

    # #380 — the four tasks with no status of their own get theirs
    # written here, at the moment they are handed to the broker, so
    # "queued" is visible before any of them starts and a refused
    # enqueue is visible instead of silent.
    await pst.record_fanout(
        db, session.id, first_time=first_time, failed=enqueue_failures
    )

    # Facts the session may have changed (#1280): its own task,
    # queued last and outside the fan-out, so that nothing about
    # it can fail or slow the summarisation that has just
    # finished. A broker that refuses it is logged and ignored;
    # the backfill finds the session later.
    try:
        from app.tasks.fact_tasks import suggest_fact_changes

        suggest_fact_changes.delay(session_id_str)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "process_audio: could not queue fact suggestions for " "session=%s: %s",
            session_id_str,
            exc,
        )

    # Nothing goes to Discord here (D96). The summary reaches the
    # campaign's channel when a GM approves it — the approve
    # endpoint is the first and only post — and until then the
    # table reads it in Quest Board. The GMs were told above, by
    # the transcript_ready row; Home's "Needs you" lists the same
    # summary until it is approved (`attention_service`).
    word_count = len(transcript.split())
    logger.info(
        "process_audio success: session=%s words=%d speakers=%d",
        session_id_str,
        word_count,
        track_count,
    )


async def _notify_gms_processing_failed(db, session) -> None:
    """Tell each GM of the campaign, in Quest Board, that a recording failed (D96).

    Both of ``process_audio``'s failure paths end here — a run that raised, and
    one that never got a turn on the transcriber (#356). Until D96 they
    published ``session_summarised`` with an ``error``, and the bot posted a
    "Summary Failed" notice to the campaign's channel (#372): to the whole
    table, about something only a GM can retry. Nothing goes to the channel
    now; since lane 10 (#736) this row is also what a GM's DM or email
    carries, per their own settings (D151).

    Called after the commit that marked the session failed, so the row is
    written about a failure that is already true. Best-effort: the failure is
    recorded on the session whatever happens here, and a notification is never
    worth masking the error that is about to be re-raised.
    """
    import logging

    try:
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.transcript_failed,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
            gm_only=True,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "process_audio: could not tell the GMs of a failure (session=%s): %s",
            getattr(session, "id", None),
            exc,
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_lore_entries",
)
def purge_trashed_lore_entries() -> None:
    """Permanently delete wiki entries whose grace period has elapsed (#408).

    Runs daily via Celery Beat. This is the only place a lore entry is actually
    removed, and the only place its version history goes with it. Its picture
    and attached files go from the disk once that has committed (#1598).
    """
    import asyncio

    asyncio.run(_purge_trashed_lore_entries_async())


async def _purge_trashed_lore_entries_async() -> dict[str, int]:
    import logging
    from datetime import datetime as _dt2, timezone as _tz2

    from app.database import task_session
    from app.models.lore_entry import LoreEntry
    from app.services import audit_service, stored_files, trash_service
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"considered": 0, "purged": 0}
    files = []

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        now = _dt2.now(_tz2.utc)

        ids, counts["considered"] = await trash_service.due_ids(
            db, LoreEntry, retention_days, now
        )
        due = []
        for entry_id in ids:
            entry = await trash_service.lock_if_due(
                db, LoreEntry, entry_id, retention_days, now
            )
            if entry is None:
                continue
            files += await stored_files.files_of_page(db, entry)
            # Hard delete: the FK cascade takes the version history with it,
            # which is the whole point of having waited.
            await db.delete(entry)
            due.append(entry)
        if not due:
            return counts
        counts["purged"] = len(due)

        await audit_service.log_event(
            db,
            event="lore.trash_purged",
            description=(
                f"Permanently deleted {len(due)} wiki entr"
                f"{'y' if len(due) == 1 else 'ies'} past the {retention_days}-day "
                "grace period"
            ),
            actor_id=None,
            context={
                "purged": len(due),
                "retention_days": retention_days,
                # Titles, so the audit entry says what went. After this commit
                # they are the only record those entries ever existed.
                "titles": sorted(e.title for e in due)[:50],
            },
        )
        await db.commit()
        # After the commit, like a purged map's: a delete that failed must not
        # have removed the files of a page that is still there.
        for f in files:
            stored_files.remove_from_disk(f)
        logger.info(
            "purge_trashed_lore_entries: purged=%d considered=%d retention_days=%d",
            counts["purged"],
            counts["considered"],
            retention_days,
        )
    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_maps",
)
def purge_trashed_maps() -> None:
    """Permanently delete maps and atlases whose grace period has elapsed
    (#1263), with their pictures and tiles on disk.

    Runs daily via Celery Beat, after the same grace the wiki bin keeps
    (``settings_service.get_trash_retention_days``).
    """
    import asyncio

    asyncio.run(_purge_trashed_maps_async())


async def _purge_trashed_maps_async() -> dict[str, int]:
    import logging
    from datetime import datetime as _dt3, timezone as _tz3

    from app.database import task_session
    from app.models.map import Atlas
    from app.services import audit_service, files_service, map_service
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"atlases": 0, "maps": 0}

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        rows, files = await map_service.purge_trashed(
            db, retention_days, _dt3.now(_tz3.utc)
        )
        if not rows:
            return counts
        atlases = [r for r in rows if isinstance(r, Atlas)]
        counts["atlases"] = len(atlases)
        counts["maps"] = len(files)
        await audit_service.log_event(
            db,
            event="map.trash_purged",
            description=(
                f"Permanently deleted {counts['atlases']} atlas(es) and "
                f"{counts['maps']} map(s) past the {retention_days}-day grace period"
            ),
            actor_id=None,
            context={
                "atlases": counts["atlases"],
                "maps": counts["maps"],
                "retention_days": retention_days,
                "names": sorted(r.name for r in rows)[:50],
            },
        )
        await db.commit()

    # Files go after the commit: a failed delete must not leave rows that
    # point at a picture already removed. A directory that stays is for the
    # orphan sweep.
    for campaign_id, map_id in files:
        files_service.remove_map_files(campaign_id, map_id)
    logger.info(
        "purge_trashed_maps: atlases=%d maps=%d retention_days=%d",
        counts["atlases"],
        counts["maps"],
        retention_days,
    )
    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_campaigns",
)
def purge_trashed_campaigns() -> None:
    """Permanently delete campaigns whose grace period has elapsed (#405).

    Runs daily via Celery Beat. This is the only place the cascade that used
    to sit behind a browser `confirm()` actually happens.
    """
    import asyncio

    asyncio.run(_purge_trashed_campaigns_async())


async def _purge_trashed_campaigns_async() -> dict[str, int]:
    """One campaign at a time, each saved before the next (#1588).

    Purging a large campaign takes a while. In one transaction, a campaign
    restored while an earlier one was going was purged anyway, and one failure
    undid them all.
    """
    import logging
    from datetime import datetime as _dt3, timezone as _tz3

    from app.database import task_session
    from app.models.campaign import Campaign as _Campaign
    from app.services import (
        audit_service,
        campaign_service,
        files_service,
        trash_service,
    )
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"considered": 0, "purged": 0}

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        now = _dt3.now(_tz3.utc)
        ids, counts["considered"] = await trash_service.due_ids(
            db, _Campaign, retention_days, now
        )
        await db.commit()

        for campaign_id in ids:
            try:
                campaign = await trash_service.lock_if_due(
                    db, _Campaign, campaign_id, retention_days, now
                )
                if campaign is None:
                    await db.rollback()
                    continue
                # The name first: after this commit the audit row is the only
                # record that the campaign, and every session, transcript and
                # wiki entry under it, ever existed.
                name = campaign.name
                await campaign_service.purge_campaign(db, campaign)
                await audit_service.log_event(
                    db,
                    event="campaign.trash_purged",
                    description=(
                        "Permanently deleted 1 campaign past the "
                        f"{retention_days}-day grace period"
                    ),
                    actor_id=None,
                    context={
                        "purged": 1,
                        "retention_days": retention_days,
                        "campaign_names": [name],
                    },
                )
                await db.commit()
            except Exception:
                await db.rollback()
                logger.exception(
                    "purge_trashed_campaigns: campaign=%s could not be purged; it "
                    "is tried again on the next run",
                    campaign_id,
                )
                continue
            counts["purged"] += 1
            # Files go only after the delete has committed: a purge that failed
            # must not have lost them. Nothing else removes them (#1075).
            try:
                files_service.remove_purged_campaign_media(campaign_id)
            except Exception:
                logger.exception(
                    "purge_trashed_campaigns: files of campaign=%s could not be "
                    "removed; the orphan sweep takes them",
                    campaign_id,
                )
        if ids:
            logger.info(
                "purge_trashed_campaigns: purged=%d considered=%d retention_days=%d",
                counts["purged"],
                counts["considered"],
                retention_days,
            )
    return counts


# ── Configurable retention enforcement (#119) ─────────────────────────────────


async def apply_post_processing_audio_retention(
    db, session, campaign, session_dir
) -> bool:
    """A documented no-op. Nothing bins audio here any more (#834).

    Called on the success path of ``process_audio`` once the transcript and
    summary are saved — the call is kept so a reader following that path still
    lands here, on the explanation of why it does nothing.

    ## History

    Until #427 this used to ``shutil.rmtree`` the per-speaker WAV directory the
    moment the transcript was written, on the reasoning that "there is nothing
    left to approve or reprocess". That reasoning is wrong in the case that
    matters: there is always something to reprocess, because *the pipeline
    changes*. It cost a real session — the Shifting Caverns audio was destroyed
    27 seconds after its transcript was written, an hour before the GM approved
    anything. #427 changed the mode to **trash on success** instead: mark
    ``audio_trashed_at`` and leave the bytes on disk for a grace period, rather
    than delete them outright.

    That was still wrong, just less destructively so. "Move it to the trash once approved" is
    what the setup wizard and the Privacy page have always told a self-hoster
    the default does, and trashing the moment ``process_audio`` succeeds —
    before any GM has read the summary — is not that: it broke reprocessing a
    disputed or wrong transcript before anyone had seen it, which is exactly
    what the recording architecture keeps audio around for.

    #834 moves the trigger to where the product always said it was: the GM's
    approval, ``POST /sessions/{id}/approve`` in ``app.routers.sessions``. This
    function therefore never trashes anything now, under any mode — a
    successfully transcribed recording stays ``ready`` until it is approved,
    however long that takes; the instance cap does not limit it (#1590).
    ``retain_days`` was never this function's concern: it always binned on the
    nightly sweep's own schedule, approval or not (see ``retention.
    audio_window_catches``), and #834 does not change that.

    Returns ``False``, always.
    """
    return False


# How long an unreferenced audio directory must sit before it is removed
# (#406). Generous on purpose: the cost of waiting a week is disk, and the cost
# of being wrong is a recording nobody can ever get back. It also has to clear
# any window in which a directory legitimately exists without a row pointing at
# it — the bot creates the directory before the backend records the path.
AUDIO_ORPHAN_GRACE_DAYS = 7


@celery_app.task(
    name="app.tasks.reminder_tasks.reconcile_audio_directories",
)
def reconcile_audio_directories() -> None:
    """Remove audio directories no session refers to any more (#406).

    Also a recording's leftover takes (#1590): a session whose audio was
    deleted, with an earlier take of it still on disk.

    Neither existing sweep can see these. The backend's retention passes
    iterate database rows, so a directory whose row is gone is invisible to
    them by construction; the bot's startup sweep deliberately skips anything
    marked handed-off, "regardless of age". A hard-deleted campaign therefore
    leaves its recordings on the volume forever.
    """
    import asyncio

    asyncio.run(_reconcile_audio_directories_async())


async def _reconcile_audio_directories_async(
    grace_days: int = AUDIO_ORPHAN_GRACE_DAYS,
) -> dict[str, int]:
    """Return counts of what was examined and removed. Separated for testing."""
    import logging
    import shutil
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.room_recording import RoomRecordingPart
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audio_files, audit_service
    from app.services.audio_path_service import get_audio_root

    logger = logging.getLogger(__name__)
    counts = {"examined": 0, "orphaned": 0, "removed": 0, "too_new": 0}

    root = get_audio_root()
    if not root.is_dir():
        return counts

    directories = [d for d in root.iterdir() if d.is_dir()]
    counts["examined"] = len(directories)
    if not directories:
        return counts

    async with task_session() as db:
        known = set((await db.execute(select(Session.id))).scalars().all())
        # Sessions whose audio is gone, and when it went: what is still on disk
        # from before then is a take the deletion missed (#1590). Not one with
        # room recording parts, whose directory those rows describe.
        deleted_at = dict(
            (
                await db.execute(
                    select(Session.id, Session.audio_deleted_at).where(
                        Session.audio_deleted_at.is_not(None),
                        Session.audio_file_path.is_(None),
                        Session.audio_processing_status
                        == AudioProcessingStatus.approved,
                        ~select(RoomRecordingPart.id)
                        .where(RoomRecordingPart.session_id == Session.id)
                        .exists(),
                    )
                )
            )
            .tuples()
            .all()
        )

        # The safety invariant, and the reason this task is written the way it
        # is. "Delete everything not in the database" deletes *everything* the
        # moment that set comes back empty — a failed query, a half-migrated
        # schema, a database pointed at the wrong host. #399 is the same shape:
        # a sweep whose premise ("the backend never received this") was simply
        # false, deleting real recordings with total confidence.
        #
        # An installation with directories on disk and no sessions at all is
        # not a state worth acting on automatically. Refuse and say so.
        if not known:
            logger.error(
                "reconcile_audio_directories: %d audio directories on disk but "
                "the sessions table is empty. Refusing to delete anything — "
                "this looks like a database problem, not %d orphans.",
                len(directories),
                len(directories),
            )
            return counts

        cutoff = datetime.now(timezone.utc) - timedelta(days=grace_days)
        removed_paths: list[str] = []

        for directory in directories:
            # The directory name is the session id the bot wrote it for, with
            # a suffix for a later take. Any other name was not created by this
            # pipeline, so it is not ours to delete.
            session_id = audio_files.session_id_of(directory.name)
            if session_id is None:
                logger.info(
                    "reconcile_audio_directories: ignoring non-session directory %s",
                    directory.name,
                )
                continue

            if session_id in known and session_id not in deleted_at:
                continue

            # mtime, not ctime: a directory being written to right now is
            # recent by either measure, but mtime also covers a long recording
            # whose directory was created hours before it finished.
            written = audio_files.last_written(directory)
            if session_id in known and written > deleted_at[session_id]:
                continue  # recorded since: a new recording, not a leftover

            counts["orphaned"] += 1
            if written > cutoff:
                counts["too_new"] += 1
                continue

            try:
                shutil.rmtree(directory, ignore_errors=False)
            except Exception as exc:
                logger.error(
                    "reconcile_audio_directories: could not remove %s: %s",
                    directory,
                    exc,
                )
                continue

            counts["removed"] += 1
            removed_paths.append(directory.name)

        if counts["removed"]:
            # Auditable, as the issue asks. Directory names only, which are
            # session ids and take numbers, not content.
            await audit_service.log_event(
                db,
                event="audio.orphans_reconciled",
                description=(
                    f"Removed {counts['removed']} audio directory(ies) no "
                    f"session refers to, unchanged for more than {grace_days} day(s)"
                ),
                context={"session_ids": removed_paths},
            )
            await db.commit()
            logger.info(
                "reconcile_audio_directories: removed %d orphan(s); %d still "
                "inside the %d-day grace",
                counts["removed"],
                counts["too_new"],
                grace_days,
            )

    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.process_recording_test",
)
def process_recording_test(test_id: str) -> None:
    """Transcribe and summarise one Test the bot run (D124, #824).

    The same pieces a session's recording goes through — the campaign's own
    transcription and summary models where it has them, the VAD trim, the
    hallucination filter, the attributed merge — then a short summary prompt.
    The audio is deleted the moment it is transcribed (D150).

    **Calls nothing that notifies**: no ``notify``, no bot event, no wiki
    suggestions, no highlights, no storyline. A test is not a session. No
    retries either: a test that fails has found what it was run to find, and
    the GM reads why. See ``app.services.recording_test_service``.
    """
    import asyncio

    from app.services import recording_test_service

    asyncio.run(recording_test_service.run_in_task(test_id))


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_recording_tests",
)
def sweep_recording_tests() -> None:
    """Settle lost tests and forget unkept results (D124, D150).

    A test the bot never handed over (it crashed mid-test: startup recovery
    ignores ``audio_temp/tests/`` on purpose) or whose worker was lost is marked
    ``failed``; an unkept run older than a day is deleted, for a page that was
    never closed; any finished run's leftover audio is removed.
    """
    import asyncio

    asyncio.run(_sweep_recording_tests_async())


async def _sweep_recording_tests_async() -> dict[str, int]:
    from app import database
    from app.services import recording_test_service

    async with database.task_session() as db:
        return await recording_test_service.sweep(db)


@celery_app.task(
    name="app.tasks.reminder_tasks.check_bot_event_stream",
)
def check_bot_event_stream() -> None:
    """Sample whether bot events are ageing out unread (#415).

    The gauge exists so an operator can size ``bot_events_maxlen`` from
    evidence instead of guessing, and a gauge nobody writes to reads as zero
    forever — which is indistinguishable from "no loss" and would be the more
    dangerous of the two answers.
    """
    import asyncio

    asyncio.run(_check_bot_event_stream_async())


async def _check_bot_event_stream_async() -> int | None:
    """Return the observed unread-trim count, or None when unknown."""
    import logging

    from app.metrics import bot_events_trimmed_unread_total
    from app.services.bot_pubsub import detect_unread_trim

    logger = logging.getLogger(__name__)
    trimmed = await detect_unread_trim()

    if trimmed is None:
        # Nothing to compare — no stream, no consumer group, or an empty
        # stream. Deliberately leaves the gauge alone rather than publishing a
        # reassuring zero it has not earned.
        return None

    bot_events_trimmed_unread_total.set(trimmed)
    if trimmed:
        logger.warning(
            "Bot event stream is trimming unread entries (~%d lost). The stream "
            "is the durable delivery path, so these are gone. Raise "
            "BOT_EVENTS_MAXLEN for this deployment's volume.",
            trimmed,
        )
    return trimmed


@celery_app.task(
    name="app.tasks.reminder_tasks.warn_before_audio_deletion",
)
def warn_before_audio_deletion() -> None:
    """Tell the GM before retention removes a recording for good (#402).

    Runs daily via Celery Beat. Idempotent per trip through the trash: the
    ``audio_deletion_warned_at`` marker stops a daily re-announcement, which
    would train a GM to ignore precisely the message they must not ignore.

    A transcript in the bin is warned about by the same task, on the same lead
    and to the same people (#680), with ``transcript_deletion_warned_at`` as
    its marker. A session whose recording and transcript are both due gets one
    warning that names both. Only the recording's warning can reach a Discord
    channel, as it always could; a transcript's is the GMs' bell (and whatever
    their own notification settings send on from it).
    """
    import asyncio

    asyncio.run(_warn_before_audio_deletion_async())


async def _warn_before_audio_deletion_async(
    lead_days: int = AUDIO_DELETION_WARNING_LEAD_DAYS,
) -> int:
    """Return the number of warnings sent, one per session. Separated for testing.

    One session at a time, saved before anything is posted (#1589). Nothing is
    deleted without its warning, so a session that can't be warned about must
    not stop the others from being warned: it is logged, and tried again
    tomorrow.
    """
    import logging
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import and_, or_, select

    from app.database import task_session
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audit_service, settings_service
    from app.services.bot_pubsub import publish_bot_event_async

    logger = logging.getLogger(__name__)
    sent = 0
    recordings_warned = 0
    transcripts_warned = 0

    async with task_session() as db:
        retention_days = await settings_service.get_audio_trash_retention_days(db)
        horizon = datetime.now(timezone.utc) + timedelta(days=lead_days)
        candidate_ids = (
            (
                await db.execute(
                    select(Session.id).where(
                        or_(
                            and_(
                                Session.audio_processing_status
                                == AudioProcessingStatus.trashed,
                                Session.audio_trashed_at.isnot(None),
                                Session.audio_deletion_warned_at.is_(None),
                                # With no files there is nothing to keep: the
                                # sweep only settles the row (#1590).
                                Session.audio_file_path.isnot(None),
                            ),
                            and_(
                                Session.transcript_trashed_at.isnot(None),
                                Session.transcript.isnot(None),
                                Session.transcript_deletion_warned_at.is_(None),
                            ),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )

        for session_id in candidate_ids:
            try:
                async with db.begin_nested():
                    warned = await _warn_about_session(
                        db, session_id, retention_days, horizon
                    )
                await db.commit()
            except Exception:
                await db.rollback()
                logger.exception(
                    "warn_before_audio_deletion: session=%s could not be warned "
                    "about; nothing of it is deleted, and it is tried again on "
                    "the next run",
                    session_id,
                )
                continue
            if warned is None:
                continue
            sent += 1
            recordings_warned += warned.recording
            transcripts_warned += warned.transcript
            if warned.channel_event is None:
                logger.info(
                    "warn_before_audio_deletion: session %s warned in the GMs' "
                    "bell, no channel post",
                    session_id,
                )
                continue
            try:
                await publish_bot_event_async(warned.channel_event)
            except Exception as exc:
                logger.warning(
                    "warn_before_audio_deletion: notify failed (session=%s): %s",
                    session_id,
                    exc,
                )

        if sent:
            await audit_service.log_event(
                db,
                event="audio.deletion_warned",
                description=(
                    f"Warned about {recordings_warned} recording(s) and "
                    f"{transcripts_warned} transcript(s) due for permanent "
                    f"deletion within {lead_days} day(s)"
                ),
            )
        await db.commit()

    return sent


@dataclass(frozen=True)
class _DeletionWarning:
    """What one session's warning covered, and its channel post if it has one."""

    recording: bool
    transcript: bool
    channel_event: dict | None


async def _warn_about_session(
    db, session_id, retention_days: int, horizon: datetime
) -> _DeletionWarning | None:
    """Warn the GMs about one session, or ``None`` when nothing of it is due.

    A recording and a transcript that are both due get one warning that names
    both (#680): the bell's sentence reads the two markers stamped here.
    """
    from app import retention as retention_rules
    from app.models.notification import NotificationKind
    from app.models.session import AudioProcessingStatus, Session
    from app.services import (
        notification_service,
        notification_settings_service,
        settings_service,
        trash_service,
    )

    # Locked, so a restore can't land between the check and the marker.
    session = await trash_service.lock_row(db, Session, session_id)
    if session is None:
        return None
    # Before anything is marked: what a campaign in the trash holds is neither
    # deleted nor warned about, and the one warning must still be there to send
    # once it is restored (#1589).
    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    if campaign is None:
        return None

    # Computed by the same helper the countdown uses, so what the GM is told
    # matches when the sweep actually fires (app/retention.py).
    audio_at = retention_rules.permanent_deletion_at(session, retention_days)
    recording = (
        session.audio_processing_status == AudioProcessingStatus.trashed
        and bool(session.audio_file_path)
        and session.audio_deletion_warned_at is None
        and audio_at is not None
        and audio_at <= horizon
    )

    # Only a transcript the sweep would really destroy: not one a run is in
    # flight on, and not one the campaign's window no longer reaches — the
    # sweep lets that one out of the bin instead, and "will be deleted soon"
    # about it would be untrue.
    transcript_at = retention_rules.transcript_permanent_deletion_at(
        session, retention_days
    )
    transcript = (
        session.transcript is not None
        and session.transcript_deletion_warned_at is None
        and transcript_at is not None
        and transcript_at <= horizon
        and not retention_rules.in_flight(session)
        and retention_rules.transcript_window_elapsed(
            session,
            await settings_service.get_effective_retention(db, campaign),
            retention_rules.retention_now(),
        )
    )
    if not recording and not transcript:
        return None

    # Saved before anything is published, not after. A publish that fails is
    # retried by the stream; a publish that succeeds while the marker write
    # fails would re-announce tomorrow, and the whole point of the marker is
    # that this message stays rare enough to be read.
    warned_at = datetime.now(timezone.utc)
    if recording:
        session.audio_deletion_warned_at = warned_at
    if transcript:
        session.transcript_deletion_warned_at = warned_at

    # The GMs' bell first, delivered by DM or email per their own settings
    # (D151, #736). With or without Discord.
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.audio_deletion_pending,
        campaign_id=campaign.id,
        subject_type="session",
        subject_id=session.id,
        gm_only=True,
    )

    # The channel only for a recording, and only when no GM can be told
    # privately (D151): it is the whole table, and only a GM can keep it.
    channel_event = None
    if (
        recording
        and campaign.guild_id
        and campaign.notification_channel_id
        and not await notification_settings_service.gms_reachable_by_dm(db, campaign.id)
    ):
        # Worked out again: a warning that goes out late moves the date.
        deletion_at = retention_rules.permanent_deletion_at(session, retention_days)
        channel_event = {
            "event_type": "audio_deletion_pending",
            "session_id": str(session.id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                **session_facts(session, campaign),
                "campaign_name": campaign.name,
                "deletion_at": deletion_at.isoformat(),
                # The failed case is the one where this audio is the only copy
                # of anything, so the bot can say so rather than making the GM
                # work it out.
                "processing_failed": bool(session.audio_processing_error),
                **session_url_extra(session.id),
            },
        }
    return _DeletionWarning(recording, transcript, channel_event)


@celery_app.task(
    name="app.tasks.reminder_tasks.enforce_retention",
)
def enforce_retention() -> None:
    """Enforce configured audio & transcript retention policies.

    Runs daily via Celery Beat. Idempotent and state-driven: rows already at
    their terminal state are skipped, so a re-run deletes nothing further and
    writes no duplicate audit entry. The only task that deletes trashed audio.
    """
    import asyncio

    asyncio.run(_enforce_retention_async())


# What the nightly retention sweep counts, for its audit entry and its log line.
_RETENTION_COUNTS = (
    "audio_dirs",
    # A stored path that is not ours, set aside instead of deleted (#1590).
    "audio_quarantined",
    # Trashed with no files to delete, or with no date to count from.
    "audio_settled",
    "audio_trashed",
    "transcripts_trashed",
    "transcripts_released",
    # Destroyed for good — the name it has always had here.
    "transcripts_cleared",
    "cache_rows",
)


async def _sweep_trashed_audio(db, campaign_id, now, trash_days) -> dict[str, int]:
    """Pass 1: delete one campaign's trashed recordings whose grace is over.

    Each row is locked and read again just before its files go (#1588), so
    audio an administrator restored a moment ago is left alone.
    """
    from sqlalchemy import select

    from app import retention as retention_rules
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audio_files, trash_service

    counted_as = {
        audio_files.Deletion.deleted: "audio_dirs",
        audio_files.Deletion.settled: "audio_settled",
        audio_files.Deletion.quarantined: "audio_quarantined",
    }
    done = dict.fromkeys(_RETENTION_COUNTS, 0)
    trashed_ids = (
        (
            await db.execute(
                select(Session.id).where(
                    Session.campaign_id == campaign_id,
                    Session.audio_processing_status == AudioProcessingStatus.trashed,
                )
            )
        )
        .scalars()
        .all()
    )
    for session_id in trashed_ids:
        session = await trash_service.lock_row(db, Session, session_id)
        if (
            session is None
            or session.audio_processing_status != AudioProcessingStatus.trashed
        ):
            continue
        if session.audio_file_path:
            if session.audio_trashed_at is None:
                # No date to count from, so its grace starts tonight. Without
                # one it would never end (#1590).
                session.audio_trashed_at = now
                done["audio_settled"] += 1
                continue
            if not retention_rules.audio_deletion_due(session, trash_days, now):
                continue
        outcome = await audio_files.delete_trashed(db, session)
        if outcome in counted_as:
            done[counted_as[outcome]] += 1
    return done


async def _sweep_retention_windows(
    db, campaign_id, policy, now, trash_days, logger
) -> dict[str, int]:
    """Passes 2 to 4: what one campaign's effective *policy* bins and destroys.

    Each row is locked and asked again before it is changed (#1588): a restore,
    an approval or a new run may have been saved since it was selected.
    """
    from sqlalchemy import delete, select

    from app import retention as retention_rules
    from app.models.lore_extract_cache import LoreExtractCache
    from app.models.session import AudioProcessingStatus, Session
    from app.models.transcript_segment import TranscriptSegment
    from app.services import audio_files, trash_service
    from app.services import room_recording as room_recording_service

    done = dict.fromkeys(_RETENTION_COUNTS, 0)

    async def policy_for(_campaign_id):
        return policy

    # ── 2 and 4: what the policy windows catch (#778) ─────────────────────────
    # Decided by `retention.select_retention_catch` and nothing else, the
    # same function the campaign's retention preview calls with the policy
    # a GM has typed — so the sentence a GM confirms before shortening a
    # window is this pass's own selection, not a second copy of it.
    #
    # Selected before pass 3, which only ever touches transcripts that are
    # already in the bin — which this selection never holds — so selecting
    # both sides here decides exactly what selecting each just before its own
    # loop would.
    catch = await retention_rules.select_retention_catch(
        db, now=now, policy_for=policy_for, campaign_id=campaign_id
    )

    # ── 2. Audio: policy-driven, anchored on first processing (#791) ──────
    # retain_days bins N days after processing REGARDLESS of approval state
    # (fixes never-approved hoarding). trash_after_approval reaches here
    # only for audio the approval endpoint did not already trash: an
    # already-approved recording (approved under another mode, or approved
    # since the sweep last ran) goes at once, with no window (#834); a
    # successfully transcribed recording nobody has approved yet stays until
    # the instance's limit in days, if it sets one (D414). A failed run
    # keeps the N-day window as a debug grace, so it can still be
    # reprocessed. retain_indefinitely never bins. Trashed audio is pass
    # 1's (#427); see `retention.audio_window_catches` for why.
    #
    # An in-person recording nobody finished is caught here as well (#1590).
    # It has no path yet, so it is given the one Finish would have: from then
    # on it is trashed audio like any other, with a warning and a grace.
    caught_audio = [session.id for session in catch.audio]
    caught_transcripts = [session.id for session in catch.transcripts]
    for session_id in caught_audio:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not await retention_rules.audio_is_caught(
            db, session, policy, now
        ):
            continue
        if not session.audio_file_path:
            session.recording_source = "room"
            session.audio_file_path = str(
                room_recording_service.session_dir(session.id)
            )
        # Trash, do not delete (#427). Every mode reaches deletion via the
        # trash and its grace, so a retention window expiring is never
        # itself destructive — pass 1 removes the bytes once the grace has
        # also elapsed. The effective lifetime of audio under retain_days
        # is therefore N days + the trash grace, which is the point: an
        # expiring window should give the GM a last chance to notice, not
        # delete the only copy on a Beat tick.
        session.audio_processing_status = AudioProcessingStatus.trashed
        audio_files.clear_trash_stamps(session)
        session.audio_trashed_at = now
        done["audio_trashed"] += 1
        logger.info(
            "Retention: window elapsed, audio moved to trash for "
            "session=%s (mode=%s, window=%dd, limit=%s)",
            session.id,
            policy["audio_mode"],
            policy["audio_days"],
            policy.get("audio_cap_days"),
        )

    # ── 3. Transcript: the bin's grace (#680) ─────────────────────────────
    # Every transcript already in the bin, before pass 4 adds tonight's.
    # Three outcomes, and the first two destroy nothing:
    #
    # - **Left alone** — a run is in flight on it (#791). A campaign in
    #   the trash never gets here (#405).
    # - **Let out** — its campaign's window no longer reaches it. The only
    #   way into this bin is the window, so a GM who shortened it by
    #   mistake and put it back gets every transcript back without having
    #   to restore them one by one, and nothing is destroyed under a
    #   policy that says to keep it. Audio has no such rule because audio
    #   reaches its bin by other roads as well (a GM's approval).
    # - **Destroyed** — the window still reaches it, the grace has passed and
    #   its GMs were warned (#1589). The same grace as audio's, `audio_trash_retention_days`.
    #   This is what pass 3 used to do on the first tick: NULL the text
    #   (the FTS tsvector clears with it), delete the structured rows, and
    #   purge the session's LoreExtractCache. Summaries, highlights and
    #   wiki entries are untouched.
    binned_ids = (
        (
            await db.execute(
                select(Session.id).where(
                    Session.campaign_id == campaign_id,
                    Session.transcript_trashed_at.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for session_id in binned_ids:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not retention_rules.transcript_in_bin(session):
            continue
        if retention_rules.in_flight(session):
            continue
        if not retention_rules.transcript_window_elapsed(session, policy, now):
            # Also the way out for a stamp with no transcript under it,
            # which nothing writes but which would otherwise sit for ever.
            session.transcript_trashed_at = None
            session.transcript_deletion_warned_at = None
            if session.transcript is not None:
                done["transcripts_released"] += 1
                logger.info(
                    "Retention: window no longer reaches it, transcript let "
                    "out of the bin for session=%s",
                    session.id,
                )
            continue
        if not retention_rules.transcript_deletion_due(session, trash_days, now):
            continue
        session.transcript = None
        session.transcript_trashed_at = None
        session.transcript_deletion_warned_at = None
        done["transcripts_cleared"] += 1
        # The structured rows hold the same words as the column (#335), so
        # clearing only the column would leave the transcript intact in the
        # place the pipeline actually reads from.
        await db.execute(
            delete(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
        )
        # And so do its versions (#1491): retention removes them with it.
        from app.services import transcript_versions as _transcript_versions

        await _transcript_versions.delete_all(db, session.id)
        # A room recording's voices hold words too (#1541): their clips' text
        # and the lines a "noise" voice put aside. And a file's own name can be
        # personal.
        await audio_files.forget_room_rows(db, session.id)
        result = await db.execute(
            delete(LoreExtractCache).where(LoreExtractCache.session_id == session.id)
        )
        done["cache_rows"] += result.rowcount or 0
        # Facts the session may have changed (#1280) quote the transcript:
        # the waiting ones go, the decided ones lose their quote.
        from app.services import fact_suggestions as _facts

        await _facts.forget_transcript(db, [session.id])
        logger.info(
            "Retention: bin grace elapsed, transcript deleted for session=%s",
            session.id,
        )

    # ── 4. Transcript: retain_months expiry ───────────────────────────────
    # Bin, do not destroy (#680) — what pass 2 does for audio, for the
    # same reason: a window expiring should give the GM a last chance to
    # notice, not delete the only record of what was said on a Beat tick.
    # The words stay where they are; the stamp is what every reader checks
    # (`retention.readable_transcript`). The effective lifetime of a
    # transcript under retain_months is therefore N months + the bin's
    # grace. `catch.transcripts` never holds one that is already in the
    # bin, so the grace is stamped once and is not restarted nightly.
    for session_id in caught_transcripts:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not retention_rules.transcript_window_catches(
            session, policy, now
        ):
            continue
        session.transcript_trashed_at = now
        session.transcript_deletion_warned_at = None
        done["transcripts_trashed"] += 1
        logger.info(
            "Retention: window elapsed, transcript moved to the bin for session=%s",
            session.id,
        )

    return done


async def _enforce_retention_async() -> None:
    """Run the sweep one campaign at a time, saving after each (#1587).

    It used to be one transaction over every campaign, so an error in one lost
    the whole night's work, every night, after files had already been deleted.
    Now a campaign that fails is logged, counted and left for the next run, and
    the others are finished. Deleting trashed files is saved on its own, before
    anything else can fail, so a row doesn't go on naming files that are gone.
    """
    import logging

    from sqlalchemy import select

    from app import retention as retention_rules
    from app.database import task_session
    from app.models.campaign import Campaign
    from app.services import audit_service
    from app.services.settings_service import (
        get_audio_trash_retention_days,
        get_effective_retention,
    )

    logger = logging.getLogger(__name__)
    # Read through the module, not imported by name, so a test can pin the
    # clock the preview reads for the sweep as well (#778).
    now = retention_rules.retention_now()
    totals = dict.fromkeys(_RETENTION_COUNTS, 0)
    failed = 0

    async with task_session() as db:
        trash_days = await get_audio_trash_retention_days(db)

        # A campaign in the trash can still be restored whole (#405), so
        # nothing may delete its audio or its transcripts while it waits. The
        # purge takes the campaign and everything under it in one go, or the
        # GM restores it intact.
        campaign_ids = (
            (await db.execute(select(Campaign.id).where(Campaign.deleted_at.is_(None))))
            .scalars()
            .all()
        )
        await db.commit()

        async def expired_files(campaign):
            return await _sweep_trashed_audio(db, campaign.id, now, trash_days)

        async def windows(campaign):
            policy = await get_effective_retention(db, campaign)
            return await _sweep_retention_windows(
                db, campaign.id, policy, now, trash_days, logger
            )

        for campaign_id in campaign_ids:
            for step in (expired_files, windows):
                try:
                    async with db.begin_nested():
                        # Read again each time: it may have gone to the trash
                        # while the campaigns before it were being swept.
                        campaign = await db.get(
                            Campaign, campaign_id, populate_existing=True
                        )
                        if campaign is None or campaign.deleted_at is not None:
                            break
                        done = await step(campaign)
                    await db.commit()
                except Exception:
                    await db.rollback()
                    failed += 1
                    logger.exception(
                        "Retention: campaign=%s could not be swept; it is tried "
                        "again on the next run",
                        campaign_id,
                    )
                    break
                for key, count in done.items():
                    totals[key] += count

        if not failed and not any(totals.values()):
            logger.info("enforce_retention: nothing to do")
            return

        # Single audit entry per run that changed anything — counts only,
        # never any transcript text. Trashing is recorded separately from
        # deleting: one is recoverable and the other is not, and an audit
        # log that conflates them cannot answer "when did we lose this".
        description = (
            f"Retention sweep deleted {totals['audio_dirs']} audio dir(s), moved "
            f"{totals['audio_trashed']} to trash, moved "
            f"{totals['transcripts_trashed']} transcript(s) to the bin, let "
            f"{totals['transcripts_released']} back out, deleted "
            f"{totals['transcripts_cleared']} transcript(s), purged "
            f"{totals['cache_rows']} lore-extract cache row(s)"
        )
        if totals["audio_quarantined"]:
            description += (
                f". {totals['audio_quarantined']} audio path(s) were not valid "
                "and were set aside"
            )
        if totals["audio_settled"]:
            description += (
                f". {totals['audio_settled']} trashed recording(s) with no files "
                "or no date were put right"
            )
        if failed:
            description += f". {failed} campaign(s) could not be swept"
        await audit_service.log_event(
            db,
            event="retention.enforced",
            description=description,
            context={**totals, "campaigns_failed": failed},
        )
        await db.commit()
        logger.info(
            "enforce_retention: %s campaigns_failed=%d",
            " ".join(f"{key}={count}" for key, count in totals.items()),
            failed,
        )


# ── Per-member erasure (#118) ─────────────────────────────────────────────────

import re as _re  # noqa: E402

# A merged-transcript line is "[HH:MM:SS] <speaker>: <text>" (see
# audio_service.render_transcript_line). We anchor the timestamp skeleton and
# then require the remainder to start with "<label>: " so only whole speaker
# labels match (never a substring of a longer name or of the text).
#
# Since #335 this is the *fallback*, not the primary mechanism: sessions with
# transcript rows are scrubbed by track owner, which cannot miss a speaker
# whose label has since changed. It still runs for sessions recorded before
# rows existed, and for a transcript a GM has hand-edited away from its rows.
#
# The bracket also matches the ``[HH:MM:SS-HH:MM:SS]`` overlap range
# audio_service renders for a line that overlapped a different track (#345) —
# group 1 is kept and re-emitted verbatim either way, so an overlap range
# survives a scrub unchanged.
_TRANSCRIPT_LINE_RE = _re.compile(
    r"^(\[\d{2}:\d{2}:\d{2}(?:-\d{2}:\d{2}:\d{2})?\]) (.*)$"
)
_ERASURE_MARKER = "[removed]"


async def _ambiguous_labels(
    db, campaign_id, member_user_id, labels: set[str]
) -> set[str]:
    """Which of *labels* could just as easily belong to somebody else (#407).

    Speaker labels are display names and character names. Nothing makes them
    unique — two players called Alex are an ordinary situation, not a corner
    case — and a name-matched erasure cannot tell their lines apart. Since the
    scrub is deliberately irreversible, guessing wrong destroys a staying
    member's transcript lines and quotes with nothing to restore from.

    Returns the labels that also belong to *another* current member of the same
    campaign, comparing case-insensitively and ignoring surrounding whitespace
    because that is how a person reading the two names would compare them.
    """
    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.user import User
    from app.services.erasure_labels import normal, spoken_names

    if not labels:
        return set()

    wanted = {label.strip().casefold() for label in labels if label and label.strip()}
    if not wanted:
        return set()

    others = list(
        (
            await db.execute(
                _select(CampaignMember, User)
                .join(User, User.id == CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.user_id != member_user_id,
                )
            )
        ).all()
    )

    taken: set[str] = set()
    for other_member, other_user in others:
        taken |= {
            normal(name)
            for name in spoken_names(other_user, other_member.character_names)
        }

    return {
        label
        for label in labels
        if label and label.strip().casefold() in (wanted & taken)
    }


@dataclass
class _SessionScrubPlan:
    """What erasing one member would do to one session's transcript.

    Worked out without changing anything (#778), so the count a GM confirms
    and the erase that follows are the same decision: ``plan_member_erasure``
    builds these, the count endpoint counts them, and ``run_member_erasure``
    applies exactly them.
    """

    session: object
    rows: list
    # Rows whose text becomes the erasure marker.
    redact: list = field(default_factory=list)
    # The blob is re-rendered from the redacted rows (it was a faithful view
    # of them) rather than scrubbed as text.
    rerender: bool = False
    # The scrubbed blob, when the text itself is what changes.
    new_transcript: str | None = None
    text_changed: bool = False
    # The labels that mean this member and nobody else in this session: what
    # its stored versions and put-aside lines may be matched by.
    labels: set = field(default_factory=set)
    # Labels that may be theirs here and may not: never matched, but words left
    # under one are a gap a person has to look at.
    undecided: set = field(default_factory=set)
    # Their own lines as rendered, each with its redacted form. How their words
    # are found under a label somebody else used in the same session.
    lines: dict = field(default_factory=dict)
    # Everybody else's lines as rendered.
    others_lines: set = field(default_factory=set)
    # Lines carry one of their names but came from another track — a Discord
    # account that changed. Not erased; reported by the erase (never by a
    # count, which must not write to the log on every look).
    owner_mismatch: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.redact) or self.text_changed


async def _load_transcript_rows(db, session) -> list:
    from sqlalchemy import select as _select

    from app.models.transcript_segment import TranscriptSegment

    return list(
        (
            await db.execute(
                _select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )


def _rendered(row, text: str | None = None) -> list[str]:
    """One row as it reads in a transcript: plain, and with an overlap range.

    Both, because a stored version may have been rendered when the lines around
    it were different, and the range depends on those.
    """
    from app.services.audio_service import render_transcript_line

    text = row.text if text is None else text
    return [
        render_transcript_line(row.start_seconds, row.speaker_label, text, end=end)
        for end in (None, row.end_seconds)
    ]


def _plan_session_scrub(session, rows, evidence) -> _SessionScrubPlan:
    """Decide how one session's record of a member is redacted.

    Pure: reads the session and its rows and changes neither.

    Prefers the structured rows (#335), which are attributed by the track the
    audio came from and so cannot miss a renamed speaker, nor take a line of
    somebody with the same name. Falls back to matching rendered lines by label
    for sessions recorded before rows existed, which are never backfilled, and
    for a transcript a GM has edited by hand. *evidence*
    (``erasure_labels.LabelEvidence``) says which labels may be matched (#1581).
    """
    from app.services.audio_service import render_transcript_from_rows
    from app.services.erasure_labels import normal

    mine = [
        row
        for row in rows
        if evidence.is_members(row.track_owner_id, row.speaker_label)
    ]
    others_lines = {
        line
        for row in rows
        if not evidence.is_members(row.track_owner_id, row.speaker_label)
        for line in _rendered(row)
    }
    lines = {
        line: redacted
        for row in mine
        for line, redacted in zip(_rendered(row), _rendered(row, _ERASURE_MARKER))
        if line not in others_lines
    }
    own_names = {normal(name) for name in evidence.names - evidence.ambiguous}
    plan = _SessionScrubPlan(
        session=session,
        rows=rows,
        # The timings of each word spell the words out too (#1583).
        redact=[row for row in mine if row.text != _ERASURE_MARKER or row.words],
        labels=evidence.usable(session.id),
        undecided=evidence.undecided(session.id),
        lines=lines,
        others_lines=others_lines,
        # Nothing here came from their track. Usually they simply were not in
        # this session, but a row carrying one of their names may mean the
        # audio was captured under a different Discord account, and erasing by
        # owner would silently miss it. Surface that instead of guessing:
        # matching the label anyway could destroy a different member's lines.
        owner_mismatch=bool(rows)
        and not mine
        and bool({normal(row.speaker_label) for row in rows} & own_names),
    )

    # Whether the blob is still a faithful view of the rows, or the GM has
    # edited it by hand since. Decided before anything is redacted.
    if rows and session.transcript == render_transcript_from_rows(rows):
        plan.rerender = bool(plan.redact)
        return plan

    # No rows, or edited by hand since: re-rendering would throw the edits
    # away, so the text they have instead is what gets scrubbed.
    plan.new_transcript, plan.text_changed = _scrub_transcript_for_labels(
        session.transcript, plan.labels, plan.lines
    )
    return plan


def _apply_session_scrub(plan: _SessionScrubPlan) -> None:
    """Carry out one planned scrub. Changes rows and the blob; nothing else."""
    from app.services.audio_service import render_transcript_from_rows

    for row in plan.redact:
        row.text = _ERASURE_MARKER
        row.words = None
    if plan.rerender:
        plan.session.transcript = render_transcript_from_rows(plan.rows)
    elif plan.text_changed:
        plan.session.transcript = plan.new_transcript


#: The context the erasure name hash is keyed under (#1491).
_ERASURE_NAME_CONTEXT = b"qb-erasure-name"


def erasure_name_hash(name: str) -> str:
    """A keyed hash of one name, for an erasure note to recognise it by (#1491).

    A real person's name is never saved (#1377), least of all in the record of
    their erasure, and a re-run only has to recognise a name, not read it. The
    name is normalised (trimmed, inner whitespace collapsed, casefolded) and
    HMAC-SHA256'd under a key derived from ``SECRET_KEY`` and a fixed context.
    Rotating ``SECRET_KEY`` makes older hashes stop matching; notes then fall
    back to the member's Discord id, which is kept as well. Handling a rotation
    is out of scope.
    """
    import hashlib
    import hmac

    from app.config import settings

    key = hmac.new(
        settings.secret_key.encode(), _ERASURE_NAME_CONTEXT, hashlib.sha256
    ).digest()
    normal = " ".join(str(name).split()).casefold()
    return hmac.new(key, normal.encode(), hashlib.sha256).hexdigest()


async def _erased_speakers(db, session) -> tuple[set[str], set[str], set[str]]:
    """Who was erased from *session*: their track owners, the keyed hashes of
    their names (#1491), and the hashes that only count for a track whose
    account nobody has linked.

    From the session's erasure notes (#118). A note written since #1491 carries
    the member's Discord id and the hashes of every name they spoke under, as
    they were at the erase, so it holds after the member has left. An older
    note has only their user id: the id is looked up, and their names are used
    (hashed here, never stored) only when no verified Discord link names their
    track, less any another member of the campaign shares (#407), so a name
    never leaves out someone else's track.
    """
    import uuid

    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.user import User
    from app.services.erasure_labels import spoken_names

    owners: set[str] = set()
    hashes: set[str] = set()
    unlinked_hashes: set[str] = set()
    # getattr: the pipeline's test seams drive it with a stand-in row.
    for note in getattr(session, "erasure_notes", None) or []:
        if not isinstance(note, dict):
            continue
        if note.get("discord_user_id"):
            owners.add(str(note["discord_user_id"]))
            owners.update(str(x) for x in note.get("earlier_discord_user_ids") or [])
            # The account settles whose track it is, where the track's account
            # is somebody's: a character can pass to another player, and their
            # track must not be left out for it (#1581). One nobody has linked
            # may be this member's other account.
            unlinked_hashes.update(
                str(x) for x in note.get("speaker_name_hashes") or [] if x
            )
        elif isinstance(note.get("speaker_name_hashes"), list):
            hashes.update(str(x) for x in note["speaker_name_hashes"] if x)
        member_id = note.get("member_user_id")
        # A note written since #1491 already says all of it.
        if not member_id or "speaker_name_hashes" in note or "discord_user_id" in note:
            continue
        try:
            member_uuid = uuid.UUID(str(member_id))
        except ValueError:
            continue
        linked = (
            await db.scalars(
                _select(PlatformLink.platform_user_id).where(
                    PlatformLink.user_id == member_uuid,
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.verified_at.is_not(None),
                )
            )
        ).all()
        owners.update(str(x) for x in linked)
        if linked:
            continue
        member = await db.scalar(
            _select(CampaignMember).where(
                CampaignMember.campaign_id == session.campaign_id,
                CampaignMember.user_id == member_uuid,
            )
        )
        names = spoken_names(
            await db.get(User, member_uuid),
            member.character_names if member is not None else (),
        )
        names -= await _ambiguous_labels(db, session.campaign_id, member_uuid, names)
        hashes |= {erasure_name_hash(n) for n in names}
    return owners, hashes, unlinked_hashes


def _is_erased(
    identity,
    owners: set[str],
    name_hashes: set[str],
    unlinked_hashes: set[str] = frozenset(),
) -> bool:
    """Whether a track's speaker is an erased member: by the account that owns
    the track, or by a name they were known under, compared by its keyed hash
    (the speaker legend's label, and the display and character names from
    ``speakers.json`` and the campaign)."""
    if identity is None:
        return False
    if identity.owner_id in owners:
        return True
    names = {identity.label, identity.display_name, identity.character_name}
    names.update(identity.characters or ())
    if identity.role == "unknown":
        name_hashes = name_hashes | unlinked_hashes
    return bool(name_hashes & {erasure_name_hash(n) for n in names if n})


async def _without_erased_quotes(db, session, highlights, segments, identities):
    """*highlights* less the quotes of anyone erased from *session* (#1582).

    Under whatever name each spoke in it: the label of a line or a track that
    is theirs, or a name the note recognises.
    """
    from app.services.erasure_labels import normal

    owners, hashes, unlinked = await _erased_speakers(db, session)
    # A room recording's voices are owned by the member, not a Discord account.
    for note in getattr(session, "erasure_notes", None) or []:
        if isinstance(note, dict) and note.get("member_user_id"):
            owners |= {note["member_user_id"], f"room:{note['member_user_id']}"}
    if not (owners or hashes or unlinked):
        return highlights
    names = {
        seg.get("speaker")
        for seg in segments
        if str(seg.get("track_owner_id") or "") in owners
    }
    for identity in identities:
        if _is_erased(identity, owners, hashes, unlinked):
            names |= {
                identity.label,
                identity.display_name,
                identity.character_name,
                *(identity.characters or ()),
            }
    names = {normal(name) for name in names if name}
    return [
        h
        for h in highlights
        if h["kind"] != "quote"
        or not h.get("speaker")
        or (
            normal(h["speaker"]) not in names
            and erasure_name_hash(h["speaker"]) not in hashes
        )
    ]


def _has_undecided_lines(text: str | None, scrub: _SessionScrubPlan) -> bool:
    """Whether *text* holds words that may be the member's and won't be erased.

    True when a line stands under a name they share with somebody and no
    transcript row says whose it is. Those are left for a person to look at.
    """
    if not text or not scrub.undecided:
        return False
    for line in text.split("\n"):
        m = _TRANSCRIPT_LINE_RE.match(line)
        if not m or line in scrub.others_lines or line in scrub.lines:
            continue
        for label in scrub.undecided:
            if (
                m.group(2).startswith(f"{label}: ")
                and m.group(2) != f"{label}: {_ERASURE_MARKER}"
            ):
                return True
    return False


def _scrub_transcript_for_labels(
    transcript: str | None, labels: set[str], lines: dict[str, str] | None = None
) -> tuple[str | None, bool]:
    """Redact every transcript line spoken by one of *labels*.

    For each line matching ``[HH:MM:SS] <label>: <text>`` where ``<label>`` is in
    *labels*, the ``<text>`` is replaced with ``[removed]`` while the
    ``[HH:MM:SS] <label>:`` prefix is preserved so the timeline stays readable.
    Lines for other speakers, and lines already redacted, are left byte-for-byte
    unchanged. *lines* maps whole lines known to be theirs to the redacted form,
    for a label that is not theirs alone (#1581).

    A line with no timestamp under one of theirs is the rest of what they said,
    where a GM broke it into paragraphs by hand, so it goes too (#1583).
    Returns ``(new_transcript, changed)``.
    """
    lines = lines or {}
    if not transcript or not (labels or lines):
        return transcript, False

    redacted = set(lines.values())
    theirs = False
    out_lines: list[str] = []
    for line in transcript.split("\n"):
        m = _TRANSCRIPT_LINE_RE.match(line)
        if m is None:
            if not (theirs and line.strip()):
                out_lines.append(line)
            continue
        new_line = lines.get(line, line)
        theirs = line in lines or line in redacted
        if not theirs:
            ts, rest = m.group(1), m.group(2)
            for label in labels:
                if rest.startswith(f"{label}: "):
                    new_line = f"{ts} {label}: {_ERASURE_MARKER}"
                    theirs = True
                    break
        out_lines.append(new_line)

    new_transcript = "\n".join(out_lines)
    changed = new_transcript != transcript

    return new_transcript, changed


@celery_app.task(
    name="app.tasks.reminder_tasks.erase_member_recordings",
    bind=True,
    max_retries=4,
    default_retry_delay=60,
)
def erase_member_recordings(
    self,
    campaign_id: str,
    member_user_id: str,
    # Accepted-but-ignored (D94, #797): a rolling deploy can leave a task queued
    # by the old router, which still serialises this positional argument. It
    # must stay in this position so an in-flight message unpickles cleanly;
    # nothing in this task reads it any more.
    regenerate_summaries: bool = False,
    actor_id: str | None = None,
    # The member's linked Foundry actor ids, read when the erase was asked for
    # (#1382): removing the member right after would delete their characters,
    # and with them the only way to find what they typed.
    foundry_actor_ids: list[str] | None = None,
    # And their linked Foundry user ids (#1427, D368), for the same reason.
    foundry_user_ids: list[str] | None = None,
    # And the names they spoke under and their Discord account (#1582). Gone
    # with the membership, or with the account.
    speaker_names: list[str] | None = None,
    discord_user_id: str | None = None,
) -> None:
    """Scrub a member's contributions from a campaign's recorded material.

    Enqueued by ``POST /campaigns/{id}/members/{member_id}/erase-recordings``.
    Opens its own session and delegates to :func:`run_member_erasure`, the
    testable core. Tried again if it fails; whoever asked is told how it ended,
    either way (#1582).
    """
    import asyncio
    import uuid as _uuid

    from app.database import task_session

    async def _run() -> None:
        async with task_session() as db:
            result = await run_member_erasure(
                db,
                _uuid.UUID(campaign_id),
                _uuid.UUID(member_user_id),
                actor_id=_uuid.UUID(actor_id) if actor_id else None,
                foundry_actor_ids=foundry_actor_ids,
                foundry_user_ids=foundry_user_ids,
                speaker_names=speaker_names,
                discord_user_id=discord_user_id,
            )
            await _tell(db, complete=not result["left_behind"])

    async def _tell(db, *, complete: bool) -> None:
        if actor_id:
            await member_erasure.tell_requester(
                db,
                campaign_id=_uuid.UUID(campaign_id),
                member_user_id=_uuid.UUID(member_user_id),
                requester_id=_uuid.UUID(actor_id),
                complete=complete,
            )

    async def _gave_up() -> None:
        from app.services import audit_service

        async with task_session() as db:
            await audit_service.log_event(
                db,
                event="member.recordings_erase_failed",
                description=(
                    f"Recordings could not be erased for member {member_user_id} "
                    f"in campaign {campaign_id}"
                ),
                actor_id=_uuid.UUID(actor_id) if actor_id else None,
                campaign_id=_uuid.UUID(campaign_id),
                target_type="user",
                target_id=member_user_id,
            )
            await db.commit()
            await _tell(db, complete=False)

    try:
        asyncio.run(_run())
    except Exception as exc:
        # The type only: a database error can quote what it was writing.
        logger.error("erase_member_recordings failed: %s", type(exc).__name__)
        if self.request.retries < self.max_retries:
            raise self.retry(
                exc=exc,
                countdown=self.default_retry_delay * (2**self.request.retries),
            )
        asyncio.run(_gave_up())
        raise


async def run_member_erasure(
    db,
    campaign_id,
    member_user_id,
    actor_id=None,
    foundry_actor_ids=None,
    foundry_user_ids=None,
    speaker_names=None,
    discord_user_id=None,
) -> dict:
    """Erase a member's contributions from a campaign's sessions.

    Split out from the Celery wrapper so tests can drive it against the per-test
    transactional session. Idempotent: a repeat run finds already-redacted lines,
    already-deleted WAVs/quotes/cache and makes no further change — and, when
    nothing changed, writes **no** audit entry. Never raises on a missing
    file/dir and never logs transcript or quote text.

    One at a time in a campaign, and never while a recording's transcript is
    being saved (:func:`app.services.member_erasure.lock`, #1582). The words go
    first, in one commit; then the files; then the notes and the audit entry
    say which files really went.

    Returns a counts dict:
    ``{sessions_scrubbed, wavs_deleted, wavs_not_deleted,
    nicknames_not_removed, cache_rows,
    quotes_deleted, quotes_withheld, sessions_to_review,
    sessions_from_another_account, recordings_not_ready,
    transcript_versions_scrubbed, changed, left_behind}`` (and the Foundry chat
    counts). ``left_behind`` is whether anything that is or may be theirs is
    still there.
    """
    import logging
    from datetime import datetime as _dt, timezone as _tz

    from sqlalchemy import delete as _delete

    from app.models.lore_extract_cache import LoreExtractCache
    from app.models.session_highlight import SessionHighlight
    from app.services import audit_service

    logger = logging.getLogger(__name__)
    await member_erasure.lock(db, campaign_id)

    # ── 1–3. Decide what goes: one plan, shared with the count (#778) ─────────
    # `plan_member_erasure` changes nothing; this applies exactly what it
    # decided. The count a GM reads in the confirmation is the same plan, so
    # "Ade's audio from 11 sessions" is this erase's own selection and cannot
    # drift from it.
    plan = await plan_member_erasure(
        db,
        campaign_id,
        member_user_id,
        names=speaker_names,
        discord_user_id=discord_user_id,
    )
    ambiguous = plan.ambiguous

    if ambiguous:
        logger.warning(
            "erase_member_recordings: %d label(s) for member %s are shared with "
            "another member of campaign %s and will not be used to match "
            "content: %s. Anything attributable by track owner is still erased "
            "exactly; the rest needs a human.",
            len(ambiguous),
            member_user_id,
            campaign_id,
            sorted(ambiguous),
        )

    scrubbed_ids: set = set()
    affected_ids: set = set()

    # ── 2. Transcript scrub (by track owner, falling back to labels) ──────────
    for scrub in plan.scrubs:
        if scrub.owner_mismatch:
            logger.warning(
                "erase_member_recordings: session %s has lines labelled for this "
                "member but owned by a different track; not erased by owner. "
                "Check whether their Discord account changed.",
                scrub.session.id,
            )
        if scrub.changed:
            _apply_session_scrub(scrub)
            # A suggestion quoting the erased lines goes with them (#1280).
            from app.services import fact_suggestions as _facts

            # Exactly the lines the scrub redacted, by whatever identity it
            # matched them (track owner or name): their ``seq``.
            await _facts.forget_speakers(
                db, scrub.session.id, seqs={r.seq for r in scrub.redact}
            )
            scrub.session.transcript_updated_at = _dt.now(_tz.utc)
            scrubbed_ids.add(scrub.session.id)
            affected_ids.add(scrub.session.id)

    # ── 2-room. A room recording's voices (#1541) ─────────────────────────────
    # What a "noise" voice put aside, and the clips of the member's voices.
    from app.services import room_recording as _room

    redacted_voices: dict = {}
    for scrub in plan.scrubs:
        redacted_voices[scrub.session.id] = {
            r.voice_number for r in scrub.redact if r.voice_number is not None
        }
    room_owners = {str(member_user_id), f"room:{member_user_id}"}
    if plan.discord_user_id:
        room_owners.add(str(plan.discord_user_id))
    for scrub in plan.scrubs:
        session = scrub.session
        if session.recording_source != "room":
            continue
        if await _room.scrub_voices(
            db,
            session.id,
            member_user_id=member_user_id,
            owners=room_owners,
            labels=scrub.labels,
            voice_numbers=redacted_voices.get(session.id, set()),
            marker=_ERASURE_MARKER,
        ):
            affected_ids.add(session.id)

    # ── 2a. Every stored version of every transcript (#1491, D94) ─────────────
    # A version is a whole earlier text, so one left alone would bring the
    # erased words back the moment a GM put it back. Scrubbed in place, in
    # every session (not only those whose current text changed: a GM may have
    # edited them out of the transcript and left them in a version), by the same
    # labels and lines as a hand-edited transcript. Then a session whose
    # transcript changed records it as an ``erasure`` version, unless the newest
    # version, scrubbed, already reads exactly that.
    from app.models.session_transcript_version import (
        SOURCE_ERASURE as _SOURCE_ERASURE,
    )
    from app.services import transcript_versions as _transcript_versions

    versions_scrubbed = 0
    # Sessions where words are left under a name shared with somebody, and
    # nothing says whose they are (#1581).
    review_ids: set = set()
    for scrub in plan.scrubs:
        in_versions = await _transcript_versions.scrub(
            db, scrub.session.id, scrub.labels, scrub.lines
        )
        if in_versions:
            versions_scrubbed += in_versions
            affected_ids.add(scrub.session.id)
        texts = [scrub.session.transcript] + [
            v.text
            for v in await _transcript_versions.list_for_session(db, scrub.session.id)
        ]
        if any(_has_undecided_lines(text, scrub) for text in texts):
            review_ids.add(scrub.session.id)
        if scrub.session.id in scrubbed_ids:
            newest = await _transcript_versions.showing(db, scrub.session.id)
            if newest is None or newest.text != (scrub.session.transcript or ""):
                await _transcript_versions.record(
                    db, scrub.session, source=_SOURCE_ERASURE
                )

    # ── 2b. What they typed in Foundry (#1382) ────────────────────────────────
    # The text of their chat events goes (their lines, any audience), found by
    # the Foundry actors their characters are linked to. Rolls are game data and
    # stay.
    chat_sessions = await _erase_foundry_chat(
        db, campaign_id, member_user_id, foundry_actor_ids, foundry_user_ids
    )
    chat_cleared = sum(chat_sessions.values())
    affected_ids |= set(chat_sessions)
    # Lines by a Foundry user who might be this member (an actor with two
    # owners) but cannot be told apart from another person: withheld, like the
    # quotes of an ambiguous name (#407), and counted for a human to review.
    chat_withheld = await _count_withheld_foundry_chat(
        db, campaign_id, member_user_id, foundry_actor_ids
    )

    # ── 3. Audio: the member's own track in any session dir, and the whole of
    # a room recording they're in (#1541). Found now, deleted after the commit.
    files = {session_id: [wav] for session_id, wav in plan.wavs.items()}
    for session_id, found in plan.room_files.items():
        files.setdefault(session_id, []).extend(found)

    # ── 4. Pipeline cache purge for scrubbed sessions ─────────────────────────
    cache_rows = 0
    if scrubbed_ids:
        res = await db.execute(
            _delete(LoreExtractCache).where(
                LoreExtractCache.session_id.in_(scrubbed_ids)
            )
        )
        cache_rows = res.rowcount or 0

    # ── 5. Delete the member's attributed quote highlights ────────────────────
    # A highlight records only a speaker *name* and its session, so a name
    # somebody else shares is genuinely undecidable here (#407). Those are
    # withheld rather than deleted: erasing a quote that might be the staying
    # member's is the irreversible mistake, and an un-erased quote is a gap
    # someone can still close by hand. The plan decided which is which.
    quotes_deleted = 0
    if plan.quote_ids:
        res = await db.execute(
            _delete(SessionHighlight).where(SessionHighlight.id.in_(plan.quote_ids))
        )
        quotes_deleted = res.rowcount or 0

    quotes_withheld = plan.quotes_withheld
    if quotes_withheld or review_ids:
        logger.warning(
            "erase_member_recordings: in campaign %s, %d quote highlight(s) and the "
            "transcripts of %d session(s) carry a name this member shares with "
            "somebody else and were NOT erased. Review them by hand: %s",
            campaign_id,
            quotes_withheld,
            len(review_ids),
            sorted(str(session_id) for session_id in review_ids),
        )

    changed_anything = (
        bool(affected_ids)
        or bool(files)
        or bool(plan.speaker_files)
        or quotes_deleted > 0
        or cache_rows > 0
        or chat_cleared > 0
        or versions_scrubbed > 0
    )

    # ── 6. The erasure note on each session it touches ────────────────────────
    # A session whose audio is about to go, or is still to be transcribed, has
    # a note without words until something is really taken out of it (#1582).
    erased_at = _dt.now(_tz.utc)

    def _note(scrub, *, removed: bool) -> None:
        member_erasure.add_note(
            scrub.session,
            member_user_id=member_user_id,
            erased_at=erased_at,
            discord_user_id=plan.discord_user_id,
            # Only the names that are theirs alone in this session (#1581).
            name_hashes=[erasure_name_hash(name) for name in scrub.labels],
            removed=removed,
        )

    for scrub in plan.scrubs:
        session_id = scrub.session.id
        if session_id in affected_ids:
            _note(scrub, removed=True)
        elif (
            session_id in files
            or session_id in plan.speaker_files
            or session_id in plan.pending_session_ids
        ):
            _note(scrub, removed=False)

    counts = {
        "sessions_scrubbed": len(scrubbed_ids),
        "wavs_deleted": 0,
        # Until they are gone, they are not (#1582).
        "wavs_not_deleted": sum(len(found) for found in files.values()),
        "nicknames_not_removed": len(plan.speaker_files),
        "cache_rows": cache_rows,
        "quotes_deleted": quotes_deleted,
        "foundry_chat_cleared": chat_cleared,
        "foundry_chat_withheld": chat_withheld,
        "transcript_versions_scrubbed": versions_scrubbed,
        # What could not be decided, so the erasure record says plainly that it
        # is incomplete rather than implying it finished (#407).
        "quotes_withheld": quotes_withheld,
        "sessions_to_review": len(review_ids),
        # Lines under their name from an account that isn't the one linked now.
        "sessions_from_another_account": sum(s.owner_mismatch for s in plan.scrubs),
        "recordings_not_ready": member_erasure.capture_tracks_left(
            plan.sessions,
            plan.pending_session_ids,
            member_user_id=member_user_id,
            account=plan.discord_user_id,
            others=await member_erasure.accounts_of_others(db, member_user_id),
        ),
    }

    def _left_behind() -> bool:
        return any(
            counts[key]
            for key in (
                "wavs_not_deleted",
                "nicknames_not_removed",
                "quotes_withheld",
                "sessions_to_review",
                "foundry_chat_withheld",
                "sessions_from_another_account",
                "recordings_not_ready",
            )
        )

    # ── 7. One audit entry, when something changed or something is left ───────
    # Whoever asked is sent to the audit log for what is left (#1582).
    entry = None
    if changed_anything or _left_behind():
        entry = await audit_service.log_event(
            db,
            event="member.recordings_erased",
            description=(
                f"Recordings {'scrubbed' if changed_anything else 'not erased'} "
                f"for member {member_user_id} in campaign {campaign_id}"
            ),
            actor_id=actor_id,
            campaign_id=campaign_id,
            target_type="user",
            target_id=str(member_user_id),
            context={**counts, "ambiguous_labels": sorted(ambiguous)},
        )
    else:
        logger.info(
            "erase_member_recordings: nothing to erase for member %s in campaign %s",
            member_user_id,
            campaign_id,
        )
    await db.commit()

    # ── 8. The files, once the words are gone for certain ─────────────────────
    # Deleted before the commit, a failure would leave the words and a record
    # of nothing. A file that will not go is said, not passed over (#1582).
    if files or plan.speaker_files:
        from app.services import audio_files as _audio_files

        cleared: set = set()
        counts["wavs_not_deleted"] = 0
        counts["nicknames_not_removed"] = sum(
            not member_erasure.forget_recorded_name(folder, str(plan.discord_user_id))
            for folder in plan.speaker_files.values()
        )
        for session_id, found in files.items():
            went, stayed = member_erasure.delete_files(found)
            counts["wavs_deleted"] += went
            counts["wavs_not_deleted"] += stayed
            if went:
                cleared.add(session_id)
        await member_erasure.lock(db, campaign_id)
        for scrub in plan.scrubs:
            if scrub.session.id in cleared:
                await db.refresh(scrub.session)
                _note(scrub, removed=True)
                if scrub.session.id in plan.room_files:
                    _audio_files.settle_erased_room(scrub.session)
        entry.context = {**counts, "ambiguous_labels": sorted(ambiguous)}
        await db.commit()

    return {
        **counts,
        "changed": changed_anything,
        "left_behind": _left_behind(),
    }


@dataclass
class MemberErasurePlan:
    """Everything erasing one member from one campaign would remove (#778).

    Built by :func:`plan_member_erasure` without changing anything. The erase
    applies it; ``GET …/members/{id}/recordings`` counts it. Two readers of
    one decision, so the number in the confirmation is the erase's own.
    """

    sessions: list
    ambiguous: set
    scrubs: list  # _SessionScrubPlan, one per session, in session order
    # session id → that session's WAV of this member, present on disk.
    wavs: dict
    # The quote highlights that go, and how many carry a name of theirs that
    # may be somebody else's, so stay (#407).
    quote_ids: list
    quotes_withheld: int
    # The member's verified Discord id, which names their audio track; None
    # without a verified link. Kept on the erasure note so a later run of the
    # recording can leave their track out (#1491).
    discord_user_id: str | None = None
    # Sessions with a recording still to be transcribed, which must leave them
    # out when it is (#1582).
    pending_session_ids: set = field(default_factory=set)
    # session id → every audio file of a room recording they are in. It is one
    # mixed track, so all of it goes, everybody's voices included (#1541).
    room_files: dict = field(default_factory=dict)
    # session id → the folder whose speakers.json has their server nickname.
    speaker_files: dict = field(default_factory=dict)

    @property
    def transcript_session_ids(self) -> set:
        return {s.session.id for s in self.scrubs if s.changed}

    @property
    def affected_session_ids(self) -> set:
        return (
            self.transcript_session_ids
            | set(self.wavs)
            | set(self.room_files)
            | set(self.speaker_files)
        )


async def member_speaker_identity(
    db, campaign_id, member_user_id
) -> tuple[set[str], str | None]:
    """The names a member's words are under in a campaign, and their verified
    Discord id.

    Every character they ever ran, not just the active one (#330). A player who
    swapped characters mid-campaign appears in older transcripts under the old
    name, and erasing only the current one would leave those lines attributed to
    a person who asked to be removed — the precise failure this routine exists
    to prevent.
    """
    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.user import User
    from app.services import erasure_labels

    member = await db.scalar(
        _select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == member_user_id,
        )
    )
    names = erasure_labels.spoken_names(
        await db.get(User, member_user_id),
        member.character_names if member is not None else (),
    )
    discord_user_id = await db.scalar(
        _select(PlatformLink.platform_user_id).where(
            PlatformLink.user_id == member_user_id,
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.is_not(None),
        )
    )
    return names, discord_user_id


async def plan_member_erasure(
    db, campaign_id, member_user_id, *, names=None, discord_user_id=None
) -> MemberErasurePlan:
    """Work out what erasing a member would remove, without removing anything.

    Reads the database and checks which WAVs exist on the audio volume; writes
    nothing and logs nothing, so it is safe to call from a GET.

    *names* and *discord_user_id* are what :func:`member_speaker_identity` said
    when the erase was asked for: the member may have been removed, or their
    account deleted, since (#1582).
    """
    from sqlalchemy import select as _select

    from app.models.session import Session
    from app.models.session_highlight import HighlightKind, SessionHighlight
    from app.services.audio_path_service import validate_audio_path

    # ── 1. Resolve the speaker labels this member appears under ────────────────
    # Their Discord id names their track. Without a verified link, now or when
    # the erase was asked for, audio is skipped; the words still go.
    labels, linked = await member_speaker_identity(db, campaign_id, member_user_id)
    labels |= {name for name in names or () if name}
    discord_user_id = linked or discord_user_id

    sessions = list(
        (await db.execute(_select(Session).where(Session.campaign_id == campaign_id)))
        .scalars()
        .all()
    )

    # A bot recording labels a track with the nickname it had in the Discord
    # server that night, which nothing else remembers (#1583).
    # A recording the bot has not handed over yet has no path, but its folder is
    # known (#1582).
    waiting = member_erasure.recordings_not_handed_over(sessions)
    audio_dirs: dict = {}
    speaker_files: dict = {}
    if discord_user_id:
        for session in sessions:
            try:
                audio_dir = validate_audio_path(
                    session.audio_file_path or str(waiting.get(session.id, ""))
                )
            except ValueError:
                continue
            if not audio_dir.is_dir():
                continue
            audio_dirs[session.id] = audio_dir
            nickname = member_erasure.recorded_name(audio_dir, str(discord_user_id))
            if nickname is not None:
                speaker_files[session.id] = audio_dir
            if nickname:
                labels.add(nickname)

    # ── 2. Transcript scrub (by track owner, falling back to labels) ──────────
    # Every row of every session first: whether a label is theirs alone depends
    # on who else was heard under it, in that session and in the campaign
    # (#407, #1581). It also learns what they were called at the time, which a
    # name lookup cannot know, so a nickname from two sessions ago still goes.
    from app.services import erasure_labels, room_recording as _room

    rows_of = {s.id: await _load_transcript_rows(db, s) for s in sessions}
    lines = {
        session_id: [(row.track_owner_id, row.speaker_label) for row in rows]
        for session_id, rows in rows_of.items()
    }
    voices_of: dict = {}
    for session in sessions:
        if session.recording_source == "room":
            voices_of[session.id] = await _room.list_voices(db, session.id)
            # What a "noise" voice put aside is no row, but says who spoke.
            for voice in voices_of[session.id]:
                lines[session.id] += [
                    (item.get("track_owner_id"), item.get("speaker_label"))
                    for item in voice.removed_lines or ()
                ]
    evidence = await erasure_labels.gather(
        db,
        campaign_id,
        member_user_id,
        discord_user_id=discord_user_id,
        names=labels,
        lines=lines,
    )
    scrubs = [
        _plan_session_scrub(session, rows_of[session.id], evidence)
        for session in sessions
    ]

    # ── 3. Audio: the member's per-speaker WAV in any session dir ─────────────
    # Only with a verified Discord link: the WAV is named after the account, so
    # without one there is no file that is theirs to find.
    # Capture tracks are left: the bot may be writing them.
    wavs: dict = {}
    for session_id, audio_dir in audio_dirs.items():
        wav = audio_dir / f"{discord_user_id}.wav"
        if wav.is_file():
            wavs[session_id] = wav

    # A room recording is one mixed track: their voice can't be cut out of it,
    # so the whole recording's audio goes, as their own track would for
    # Discord. The transcript stays, with their lines scrubbed.
    room_files: dict = {}
    for scrub in scrubs:
        session_id = scrub.session.id
        if session_id not in voices_of:
            continue
        if any(row.voice_number is not None for row in scrub.redact) or any(
            voice.user_id == member_user_id for voice in voices_of[session_id]
        ):
            found = _room.room_audio_files(session_id)
            if found:
                room_files[session_id] = found

    # ── 5. The quote highlights that go ───────────────────────────────────────
    # By name and session: under a name that is theirs alone there, and never
    # under one another current member goes by, even where the rows heard only
    # this member: a quote can have been written in by hand (#407).
    quote_ids: list = []
    quotes_withheld = 0
    plans = {scrub.session.id: scrub for scrub in scrubs}
    quotes = await db.execute(
        _select(
            SessionHighlight.id, SessionHighlight.session_id, SessionHighlight.speaker
        ).where(
            SessionHighlight.campaign_id == campaign_id,
            SessionHighlight.kind == HighlightKind.quote,
        )
    )
    # Compared as a person reads them: a quote can be typed in by hand (#1583).
    normal = erasure_labels.normal
    shared = {normal(label) for label in evidence.ambiguous}
    for quote_id, session_id, speaker in quotes:
        scrub = plans.get(session_id)
        if scrub is None or not normal(speaker):
            continue
        theirs = {normal(label) for label in scrub.labels}
        if normal(speaker) in theirs - shared:
            quote_ids.append(quote_id)
        elif normal(speaker) in theirs | {normal(x) for x in scrub.undecided}:
            quotes_withheld += 1

    return MemberErasurePlan(
        sessions=sessions,
        ambiguous=evidence.ambiguous,
        scrubs=scrubs,
        wavs=wavs,
        quote_ids=quote_ids,
        quotes_withheld=quotes_withheld,
        discord_user_id=discord_user_id,
        room_files=room_files,
        speaker_files=speaker_files,
        pending_session_ids=set(waiting)
        | {s.id for s in sessions if member_erasure.awaiting_transcript(s)},
    )


async def member_foundry_actor_ids(db, campaign_id, member_user_id) -> list[str]:
    """The Foundry actor ids of the characters linked to a member in a campaign
    (member sync, #8). Read by the erase endpoint when it queues the task."""
    from sqlalchemy import select as _select

    from app.models.campaign_character import CampaignCharacter

    return sorted(
        {
            str(i)
            for i in (
                await db.execute(
                    _select(CampaignCharacter.foundry_document_id).where(
                        CampaignCharacter.campaign_id == campaign_id,
                        CampaignCharacter.user_id == member_user_id,
                        CampaignCharacter.foundry_document_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
            if i
        }
    )


async def _member_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None, known_user_ids=None
) -> list:
    """The conditions that pick out the member's typed Foundry chat that has
    not been cleared yet: what the erase clears, and what the count counts.

    Matched by the actor ids of the characters linked to them in this campaign,
    read now and also as they were when the erase was asked for
    (*known_actor_ids*), so a member removed in between is still found.
    """
    from sqlalchemy import and_, func, literal, or_, true

    from app.models.foundry import FoundryEvent

    actor_ids = set(await member_foundry_actor_ids(db, campaign_id, member_user_id))
    actor_ids |= {str(i) for i in (known_actor_ids or []) if i}
    from app.services import foundry_members

    # Who typed it (D368). Three things find a member's chat:
    #  1. the member stamped on the event when it arrived (``author_member_id``),
    #     which a later relink never moves;
    #  2. for an event with no stamp, an author whose Foundry user is linked to
    #     the member now, or was when the erase was asked for (a user linked to
    #     a DIFFERENT member since is never taken for this one);
    #  3. the speaking actor being one of the member's characters, unless the
    #     author is known to be someone else.
    current = await foundry_members.user_members(db, campaign_id)
    theirs = {u for u, m in current.items() if m == member_user_id}
    theirs |= {
        str(i)
        for i in (known_user_ids or [])
        if i and current.get(str(i)) in (None, member_user_id)
    }
    others = {u for u, m in current.items() if m is not None and m != member_user_id}
    stamped = FoundryEvent.author_member_id == member_user_id
    unstamped = FoundryEvent.author_member_id.is_(None)
    match = stamped
    if theirs:
        match = or_(
            match, and_(unstamped, FoundryEvent.author_user_id.in_(sorted(theirs)))
        )
    if actor_ids:
        by_actor = FoundryEvent.actor_document_id.in_(sorted(actor_ids))
        not_another = or_(
            FoundryEvent.author_user_id.is_(None),
            FoundryEvent.author_user_id.not_in(sorted(others)) if others else true(),
        )
        match = or_(match, and_(by_actor, unstamped, not_another))
    text = func.coalesce(FoundryEvent.data["text"].astext, literal(""))
    return [
        FoundryEvent.campaign_id == campaign_id,
        FoundryEvent.kind == "chat",
        match,
        # What they are called in Foundry goes with what they typed (#1583).
        or_(text != _ERASURE_MARKER, FoundryEvent.user_name.is_not(None)),
    ]


async def _erase_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None, known_user_ids=None
) -> dict:
    """Clear the text of the member's typed Foundry chat, and their Foundry
    name on it (#1382, #1583).

    The summary carries both too, so it is reduced to the character and the
    marker. Returns ``{session_id: events cleared}``; an event already cleared
    is not counted again, so a repeat erase changes nothing.
    """
    import json as _json

    from sqlalchemy import case, cast, func, literal, update as _update
    from sqlalchemy.dialects.postgresql import JSONB

    from app.models.foundry import FoundryEvent

    mine = await _member_foundry_chat(
        db, campaign_id, member_user_id, known_actor_ids, known_user_ids
    )
    cleared = cast(literal(_json.dumps({"text": _ERASURE_MARKER})), JSONB)
    res = await db.execute(
        _update(FoundryEvent)
        .where(*mine)
        .values(
            user_name=None,
            summary=func.coalesce(FoundryEvent.actor_name, literal("Someone"))
            + literal(f": {_ERASURE_MARKER}"),
            data=FoundryEvent.data.op("||")(cleared),
            # The public form carries the same words (D366).
            public_summary=case(
                (FoundryEvent.public_summary.is_(None), None),
                else_=func.coalesce(FoundryEvent.public_actor_name, literal("Someone"))
                + literal(f": {_ERASURE_MARKER}"),
            ),
            public_data=case(
                (FoundryEvent.public_data.is_(None), None),
                else_=FoundryEvent.public_data.op("||")(cleared),
            ),
        )
        .returning(FoundryEvent.session_id)
        .execution_options(synchronize_session=False)
    )
    out: dict = {}
    for (session_id,) in res.all():
        out[session_id] = out.get(session_id, 0) + 1
    return out


async def _count_withheld_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None
) -> int:
    """How many chat lines were left because their author is only a candidate
    for this member (unlinked, owns the member's character along with someone
    else) and they were not spoken as the member's actor. Counts only; no name
    or text is read out."""
    from sqlalchemy import and_, func, literal, not_, select as _select

    from app.models.foundry import FoundryEvent
    from app.services import foundry_members

    candidates = await foundry_members.member_foundry_user_ids(
        db, campaign_id, member_user_id, ambiguous=True
    )
    if not candidates:
        return 0
    actor_ids = set(await member_foundry_actor_ids(db, campaign_id, member_user_id))
    actor_ids |= {str(i) for i in (known_actor_ids or []) if i}
    clauses = [
        FoundryEvent.campaign_id == campaign_id,
        FoundryEvent.kind == "chat",
        FoundryEvent.author_member_id.is_(None),
        FoundryEvent.author_user_id.in_(candidates),
        func.coalesce(FoundryEvent.data["text"].astext, literal("")) != _ERASURE_MARKER,
    ]
    if actor_ids:
        clauses.append(
            not_(
                and_(
                    FoundryEvent.actor_document_id.is_not(None),
                    FoundryEvent.actor_document_id.in_(sorted(actor_ids)),
                )
            )
        )
    return (
        await db.execute(
            _select(func.count()).select_from(FoundryEvent).where(*clauses)
        )
    ).scalar_one()


async def count_member_erasure(db, campaign_id, member_user_id) -> dict:
    """What the erase confirmation says it would do (#778, #1584, CA-203).

    Counted from :func:`plan_member_erasure` — the erase's own selection — so
    the numbers are the erase's, not an estimate beside it. ``sessions`` is
    every session it would change at all, and the other counts split that by
    what goes (one session can be in several). The last four are what it would
    leave: things under a name of theirs that may be somebody else's, for a
    person to look at, and recordings that aren't finished yet.
    """
    from sqlalchemy import func, select as _select

    from app.models.foundry import FoundryEvent
    from app.services import transcript_versions as _versions

    plan = await plan_member_erasure(db, campaign_id, member_user_id)
    transcripts = set(plan.transcript_session_ids)
    review = {s.session.id for s in plan.scrubs if s.owner_mismatch}
    for scrub in plan.scrubs:
        session_id = scrub.session.id
        texts = [v.text for v in await _versions.list_for_session(db, session_id)]
        if any(
            _scrub_transcript_for_labels(text, scrub.labels, scrub.lines)[1]
            for text in texts
        ):
            transcripts.add(session_id)
        if any(
            _has_undecided_lines(text, scrub)
            for text in (scrub.session.transcript, *texts)
        ):
            review.add(session_id)
    chat_rows = await db.execute(
        _select(FoundryEvent.session_id, func.count())
        .where(*await _member_foundry_chat(db, campaign_id, member_user_id))
        .group_by(FoundryEvent.session_id)
    )
    chat = {session_id: found for session_id, found in chat_rows}
    return {
        "sessions": len(plan.affected_session_ids | transcripts | set(chat)),
        "recordings": len(plan.wavs),
        "room_recordings": len(plan.room_files),
        "transcripts": len(transcripts),
        "quotes": len(plan.quote_ids),
        "foundry_chat": sum(chat.values()),
        "quotes_withheld": plan.quotes_withheld,
        "sessions_to_review": len(review),
        "foundry_chat_withheld": await _count_withheld_foundry_chat(
            db, campaign_id, member_user_id
        ),
        "recordings_not_ready": member_erasure.capture_tracks_left(
            plan.sessions,
            plan.pending_session_ids,
            member_user_id=member_user_id,
            account=plan.discord_user_id,
            others=await member_erasure.accounts_of_others(db, member_user_id),
        ),
    }


# ── Audit log pruning ────────────────────────────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.prune_audit_log",
)
def prune_audit_log() -> None:
    """Hard-delete audit_logs rows older than the configured retention window.

    Runs monthly via Celery Beat.  Reads the retention period from
    app_settings (key: audit_log_retention_years, default 2, clamped to 1-2).
    Idempotent — rows already outside the window on a prior run are simply
    absent, so a re-run deletes nothing further.  Deliberately does NOT write
    its own audit_logs entry, to avoid self-noise in the log it's pruning.
    """
    import asyncio

    asyncio.run(_prune_audit_log_async())


async def _prune_audit_log_async() -> None:
    from sqlalchemy import delete

    from app.database import task_session
    from app.models.audit_log import AuditLog
    from app.services.settings_service import get_audit_log_retention_years

    async with task_session() as db:
        retention_years = await get_audit_log_retention_years(db)
        cutoff = datetime.now(timezone.utc) - timedelta(days=365 * retention_years)

        result = await db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
        deleted_count = result.rowcount or 0
        await db.commit()
        logger.info(
            "prune_audit_log: permanently deleted %d audit log entries older than %d year(s)",
            deleted_count,
            retention_years,
        )


# ── GM Workbench generation-result retention (#138) ──────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.prune_generation_results",
)
def prune_generation_results() -> None:
    """Delete GM Workbench generation results past the retention window.

    Runs daily via Celery Beat. Deletes rows older than the retention cutoff
    (default 30 days) that nothing keeps — a run in a prep sheet or For later,
    or a sheet's plan, is kept for good (D39, see
    ``generation_result_service.delete_expired``). A names run nothing used is
    deleted after a day (``delete_unused_names_runs``, #1345). Idempotent: rows
    already outside the window on a prior run are gone, so a re-run deletes nothing
    further.
    """
    import asyncio

    asyncio.run(_prune_generation_results_async())


async def _prune_generation_results_async() -> None:
    from app.database import task_session
    from app.services import generation_result_service

    async with task_session() as db:
        deleted = await generation_result_service.delete_expired(db)
        logger.info(
            "prune_generation_results: deleted %d unpinned generation result(s) "
            "past the retention window (pinned rows kept)",
            deleted,
        )
        # A names run is looked at and dropped far more often than kept, so it
        # does not wait out the 30 days (#1345).
        unused = await generation_result_service.delete_unused_names_runs(db)
        logger.info(
            "prune_generation_results: deleted %d unused names run(s) older "
            "than a day",
            unused,
        )


@celery_app.task(name="app.tasks.reminder_tasks.expire_ownership_offers")
def expire_ownership_offers() -> None:
    """Resolve ownership offers (campaign and server) past their expiry (#1178).

    Runs every five minutes via Celery Beat. Reads no longer do this, so it is
    what records the expiry and notifies the offering owner. Idempotent.
    """
    import asyncio

    asyncio.run(_expire_ownership_offers_async())


async def _expire_ownership_offers_async() -> int:
    from app.database import task_session
    from app.services import ownership_service

    async with task_session() as db:
        n = await ownership_service.expire_due_offers(db)
    if n:
        logger.info("expire_ownership_offers: resolved %d stale offer(s)", n)
    return n


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_cancelled",
)
def send_session_cancelled(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
    reason: str = "",
    post_extra: dict | None = None,
    webhook_url: str = "",
) -> None:
    """Notify the bot when a session is cancelled, and email calendar
    cancellations to opted-in members (issue #189).

    ``post_extra``: the session's number, who cancelled it and when it was
    to be — "Dana cancelled Session 14, planned for …" (lane 10, EX-028).

    The bot notification only fires when the campaign has a guild_id; one
    without the bot gets the post on its own webhook instead, if it has one
    (#1635), as a confirmation does. The calendar step below fires
    unconditionally, since it's independent of Discord/bot configuration.

    ``reason`` is the GM's "why, for the people you are telling" (D101), empty
    when none was given. It is an additive ``extra.reason`` on the bot event —
    an older bot ignores it, and how Discord shows it is lane 10's — and a
    line in the email. A keyword with a default, so a task queued before this
    change still runs.
    """
    if guild_id:
        try:
            publish_bot_event(
                {
                    "event_type": "session_cancelled",
                    "session_id": session_id,
                    "campaign_id": campaign_id,
                    "guild_id": guild_id,
                    "channel_id": notification_channel_id,
                    "extra": {
                        **(post_extra or {}),
                        "campaign_name": campaign_name,
                        "reason": reason or None,
                        **session_url_extra(session_id),
                    },
                },
            )
        except Exception as exc:
            bot_event_delivery_failed_total.inc()
            raise self.retry(
                exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
            )

    elif webhook_url:
        was = (post_extra or {}).get("confirmed_time")
        for backend in _BACKENDS:
            backend.send_cancellation(
                campaign_name=campaign_name,
                session_title=session_title or _named_by_number(post_extra),
                confirmed_time=datetime.fromisoformat(was) if was else None,
                reason=reason,
                webhook_url=webhook_url,
            )

    _send_calendar_invites(session_id, method="CANCEL", reason=reason)


@celery_app.task(name="app.tasks.reminder_tasks.withdraw_calendar_invites")
def withdraw_calendar_invites(
    session_id: str, confirmed_time_iso: str, end_time_iso: str = ""
) -> None:
    """Take a session's old time out of members' calendars (#1635).

    For a confirmed session that went back to a vote. The session has no time
    any more, so the one the invites carried comes with the task.
    """
    _send_calendar_invites(
        session_id,
        method="CANCEL",
        withdrawn_from=(
            datetime.fromisoformat(confirmed_time_iso),
            datetime.fromisoformat(end_time_iso) if end_time_iso else None,
        ),
    )


# ── Scheduled database backup ──────────────────────────────────────────────────

#: What retention may prune: a glob to find candidates and the exact name this
#: task gives the files it writes (``%Y%m%dT%H%M%SZ``). Anything else in the
#: directory — ``make backup-now``'s ``questboard_manual_*.dump`` above all —
#: is not this task's to delete (#753).
_SCHEDULED_BACKUP_NAMES = (
    ("questboard_*.dump", _re.compile(r"^questboard_\d{8}T\d{6}Z\.dump$")),
    (
        "questboard_audio_*.tar.gz",
        _re.compile(r"^questboard_audio_\d{8}T\d{6}Z\.tar\.gz$"),
    ),
    (
        "questboard_media_*.tar.gz",
        _re.compile(r"^questboard_media_\d{8}T\d{6}Z\.tar\.gz$"),
    ),
)


@celery_app.task(
    name="app.tasks.reminder_tasks.run_scheduled_backup",
)
def run_scheduled_backup(force: bool = False) -> None:
    """Run a pg_dump backup if backups are enabled in admin settings.

    Runs at 03:00 UTC via Celery Beat.  Reads configuration from app_settings
    (key: backup_config).  Does nothing if backups are disabled unless
    force=True (used by the admin "Run now" button).
    """
    import asyncio

    asyncio.run(_run_backup_async(force=force))


async def _run_backup_async(*, force: bool = False) -> None:
    import logging
    from datetime import datetime, timezone
    from pathlib import Path

    from app.config import settings
    from app.database import task_session
    from app.models.backup_log import BackupLog, BackupStatus
    from app.services.backup_dump_service import (
        check_dump_client,
        clear_abandoned_partials,
        write_database_dump,
    )
    from app.services.backup_path_service import (
        get_backup_root,
        resolve_backup_destination,
    )
    from app.services.settings_service import (
        get_backup_config,
        scheduled_backups_are_on,
    )

    logger = logging.getLogger(__name__)

    async with task_session() as db:
        # The same default the admin page shows. Reading the stored row directly made "nothing saved yet"
        # mean off here while the page said on, so an instance nobody had
        # pressed Save on was never backed up (#1602).
        if not force and not await scheduled_backups_are_on(db):
            return

        # Committed before anything is written, so a run that is killed leaves
        # a row saying it started, for the watchdog to mark as failed, rather
        # than no trace of the night at all.
        log = BackupLog()
        db.add(log)
        await db.commit()

        try:
            config = await get_backup_config(db)
            dest_dir = resolve_backup_destination(config.destination_path)
            dest_dir.mkdir(parents=True, exist_ok=True)
            clear_abandoned_partials(dest_dir)

            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            filename = f"questboard_{timestamp}.dump"
            dest_path = dest_dir / filename

            await check_dump_client(db)
            # Ends the read transaction: a dump can take long enough that
            # holding one open would keep vacuum waiting.
            await db.commit()
            size = write_database_dump(dest_path)
            artefacts = [dest_path]
            # Where the dump is, recorded the moment it exists and never
            # overwritten (#753). A run that fails after this point — the audio
            # snapshot, or shipping — still leaves a readable dump on disk, and
            # the row should say where rather than make an operator hunt for it.
            log.destination = str(dest_path)
            await db.commit()

            # Snapshot the audio volume (#414). The dump cannot contain it —
            # the recordings are files, and only their metadata is in Postgres.
            if config.include_audio:
                from app.services.backup_offsite_service import snapshot_directory

                audio_archive = dest_dir / f"questboard_audio_{timestamp}.tar.gz"
                audio_size = snapshot_directory(
                    Path(settings.audio_temp_dir), audio_archive
                )
                if audio_size:
                    artefacts.append(audio_archive)
                    size += audio_size
                    # So a restore helper or the instance health check can find
                    # it without deriving the name from the dump's timestamp
                    # (#795, IS-396).
                    log.audio_archive_path = str(audio_archive)
                    await db.commit()

            # Snapshot the uploaded-media volume (#795, IS-396, A6). On by
            # default, unlike the audio snapshot above — see
            # settings_service.get_backup_config for why. A scene image or a
            # handout is product content someone put there on purpose, and
            # losing it silently to an unbacked-up volume is worse than the
            # disk this costs.
            if config.include_media:
                from app.services.backup_offsite_service import snapshot_directory

                media_archive = dest_dir / f"questboard_media_{timestamp}.tar.gz"
                # Not the uploads waiting to be imported (#1054): files in
                # transit, not media.
                media_size = snapshot_directory(
                    Path(settings.media_root),
                    media_archive,
                    leave_out=("private/.imports",),
                )
                if media_size:
                    artefacts.append(media_archive)
                    size += media_size
                    log.media_archive_path = str(media_archive)
                    await db.commit()

            # Enforce retention: keep only the N most recent backups. Applied
            # before shipping so a run that prunes then fails to ship still
            # leaves the local set consistent.
            #
            # Only files this task names are counted (#753). The glob alone
            # also matches `make backup-now`'s `questboard_manual_<ts>.dump`,
            # written to the same directory by default, and "manual" sorts
            # after every digit — so each manual dump counted as the *newest*
            # backup and pushed a scheduled one out. With as many manual dumps
            # as the retention count (one per upgrade, at the default of 5),
            # every run deleted the dump it had just written and recorded a
            # success for a file that no longer existed. Manual dumps are the
            # operator's, and this never deletes them. `max(1, …)` for the same
            # reason: a stored count of 0 would prune this run's own dump.
            keep = max(1, config.retention_count)
            kept_files: list[Path] = []
            for pattern, scheduled_name in _SCHEDULED_BACKUP_NAMES:
                existing = sorted(
                    p for p in dest_dir.glob(pattern) if scheduled_name.match(p.name)
                )
                for old in existing[: max(0, len(existing) - keep)]:
                    try:
                        old.resolve().relative_to(get_backup_root())
                    except ValueError as exc:
                        raise RuntimeError(
                            f"Refusing to delete backup outside root: {old}"
                        ) from exc
                    old.unlink(missing_ok=True)
                kept_files += [p for p in existing[-keep:] if p not in artefacts]

            # Ship off-host. A failure here fails the whole backup, even though
            # pg_dump succeeded: a dump that exists only on the machine it is
            # backing up is exactly the state #414 exists to stop recording as
            # a success. The local files are kept regardless, and every
            # kept file is offered each time, this run's first: a night the
            # remote was unreachable is made good by the next one. rclone
            # skips what is already there.
            #
            # The remote goes in its own column, beside the local path rather
            # than over it (#753): ship_to_remote returns the *redacted* spec,
            # which is right for a person to read and useless as a path, and
            # writing it into `destination` lost the dump's filename for every
            # instance that had done the job properly and shipped off-host.
            if config.remote:
                from app.services.backup_offsite_service import ship_to_remote

                log.remote_destination = ship_to_remote(
                    artefacts + kept_files,
                    config.remote,
                    config_path=settings.rclone_config_path or None,
                )

            log.status = BackupStatus.success
            log.completed_at = datetime.now(timezone.utc)
            log.size_bytes = size

        except Exception as exc:
            logger.error("run_scheduled_backup failed: %s", exc)
            # Whatever the row already recorded was committed as it happened;
            # this only clears a transaction the failure may have broken.
            await db.rollback()
            await db.refresh(log)
            log.status = BackupStatus.failed
            log.completed_at = datetime.now(timezone.utc)
            log.error_message = str(exc)

        await db.commit()
        logger.info("run_scheduled_backup: status=%s", log.status.value)
        # Someone who pressed "Back up now" is looking at the page. Nobody is
        # looking at three in the morning.
        if log.status == BackupStatus.failed and not force:
            await _tell_admins_a_backup_failed(db, [log.id])


async def _tell_admins_a_backup_failed(db, log_ids: list) -> None:
    """Put a failed scheduled backup in every administrator's bell (#1603).

    A failure used to be a row on a page nobody opens until they need a backup.
    Never raises: the row already says what happened.
    """
    import logging

    from sqlalchemy import select

    from app.models.notification import NotificationKind
    from app.models.user import User
    from app.services.notification_service import notify

    try:
        admins = list(
            await db.scalars(
                select(User.id).where(
                    User.is_admin.is_(True), User.is_system.is_(False)
                )
            )
        )
        for log_id in log_ids:
            await notify(
                db,
                kind=NotificationKind.backup_failed,
                subject_type="backup_log",
                subject_id=log_id,
                recipients=admins,
                campaign_id=None,
                actor_id=None,
            )
        await db.commit()
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not tell the administrators that a backup failed"
        )
        await db.rollback()


# Prose, explicitly. generate_structured_text defaults to json_mode=True with the
# lore-proposal system prompt, so calling it bare — as this task used to — asks a
# model for "plain prose only" while simultaneously instructing it to emit lore
# proposals as JSON. It obliged: entries came out with a summary of
# `{"proposals":[]}`. Harmless while only the manual regenerate button reached
# this task; not harmless once every approval does (#285).
_LORE_ENTRY_SUMMARY_SYSTEM_PROMPT = (
    "You are a campaign wiki editor. Write a 2-3 sentence summary of the entry "
    "you are given. Plain prose only — no headings, no bullet points, no JSON."
)


def _table_title(entry) -> str:
    from app.services import wiki_audience

    return wiki_audience.table_title(entry)


def _page_pronouns(entry) -> str:
    """The page's own pronouns as a paragraph of a prompt about that page,
    or ``""`` (#999)."""
    from app.services import pronoun_context

    line = pronoun_context.of_page(_table_title(entry), entry.pronouns)
    return f"{line}\n\n" if line else ""


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_lore_entry_summary",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def generate_lore_entry_summary(self, entry_id: str) -> None:
    """Generate a short LLM summary for a lore entry and store it on the record.

    Enqueued by ``lore_service.enqueue_lore_entry_summary`` whenever an entry's
    body becomes canon — on direct creation, on approval of a bot proposal, and
    on a body edit — plus manually via the regenerate-summary endpoint.

    Not fired when a bot proposal is first written: a proposal may never be
    approved, and summarising rejected proposals spends tokens on content that
    never becomes canon.
    """
    import asyncio

    asyncio.run(_generate_lore_entry_summary_async(entry_id))


@llm_task(
    task_name="generate_lore_entry_summary",
    subject="entry",
    loads=LoreEntry,
    llm=LlmPolicy.SKIP,
)
async def _generate_lore_entry_summary_async(db, entry, llm) -> None:
    # The one-line summary is shown in lists, previews and cards to everyone
    # who can see the page, so it is written from the table's view of the
    # text: never from a block (lane 8).
    text = wiki_text.table_view(entry.body).strip()
    if not text:
        return
    title = _table_title(entry)

    # Policy 3 (skip, with a warning) — optional enrichment nobody requested
    # directly. The entry keeps a NULL summary and can be filled in later;
    # failing the task would be noise. See settings_service's module docstring.
    llm_cfg = await llm()

    from app.services.audio_service import generate_structured_text

    entry_type_str = (
        entry.entry_type.value
        if hasattr(entry.entry_type, "value")
        else str(entry.entry_type)
    )
    prompt = (
        f"Write a 2-3 sentence summary of the following {entry_type_str} wiki entry "
        f"for a tabletop RPG campaign. Be concise and factual. "
        f"Do not include headings or bullet points — plain prose only.\n\n"
        # The summary is shown to everyone: an unidentified item is summarised
        # under the name the party knows it by (lane 8 PR 3, IS-122).
        f"Title: {title}\n\n"
        # The page's own pronouns, for the two sentences about its subject
        # (#999). Whoever reads this summary reads them on the page.
        f"{_page_pronouns(entry)}"
        f"{text}"
    )

    try:
        raw = await generate_structured_text(
            prompt,
            llm_cfg,
            system_prompt=_LORE_ENTRY_SUMMARY_SYSTEM_PROMPT,
            json_mode=False,
            # Half a sentence must not replace the summary there is (#1689).
            whole=True,
        )
        summary = raw.strip()
        from app.services import wiki_summary

        # The page may have changed while the model wrote (#1646): a line now
        # in a GM-only block, or an item hidden under another name, must not
        # come back in the summary. The edit queued its own rewrite.
        await db.refresh(
            entry,
            ["body", "title", "player_title", "identified_at"],
            with_for_update=True,
        )
        if (
            wiki_summary.table_reads(entry.body) != wiki_summary.table_reads(text)
            or _table_title(entry) != title
        ):
            await db.commit()
            logger.info(
                "generate_lore_entry_summary: entry %s changed meanwhile; "
                "its summary was not stored",
                entry.id,
            )
            return
        if summary:
            entry.summary = summary
            await db.commit()
            logger.info(
                "generate_lore_entry_summary: updated summary for entry %s",
                entry.id,
            )
    except Exception as exc:
        logger.error(
            "generate_lore_entry_summary: LLM call failed for entry %s: %s",
            entry.id,
            exc,
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_lore_entry_draft",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def generate_lore_entry_draft(self, draft_id: str, had_text: bool = False) -> None:
    """Run the LLM for a wiki entry draft (rephrase or merge) and update the row.

    The draft enters this task with status='generating'. The task runs either
    `rephrase_lore_entry_body` (for a plain rephrase, identified by
    source_proposal_id IS NULL) or `merge_lore_entry_body` (when seeded with
    a bot proposal as source), updates `current_body` with the LLM result,
    and flips status to 'ready'. On failure, status flips to 'failed' and
    `last_error` is populated; the GM can iterate or discard. With *had_text*
    the draft already had a finished text, so it goes back to 'ready' with
    `last_error` set (#1695).
    """
    import asyncio

    asyncio.run(_generate_lore_entry_draft_async(draft_id, had_text=had_text))


def _draft_view(draft) -> str:
    """What a model reads of a draft: the table's view of it (lane 8). A
    block the GM wrote in the review never reaches the model."""
    return wiki_text.render_for(draft.current_body, wiki_text.TABLE_VIEWER)


def _draft_merge(draft, output: str) -> str:
    """The model's rewrite, escaped, put back into the draft around any
    block the GM wrote in the review (``wiki_text.merge_edit``)."""
    return wiki_text.merge_edit(
        draft.current_body,
        wiki_text.escape_markers(output),
        wiki_text.TABLE_VIEWER,
        None,
        writer=wiki_text.GM_VIEWER,
    )


@task_body(task_name="generate_lore_entry_draft", subject="draft")
async def _generate_lore_entry_draft_async(db, draft_id, had_text=False) -> None:
    """Celery task body — opens its own session and delegates to the testable core."""
    await run_lore_entry_draft_generation(db, draft_id, had_text=had_text)


async def _draft_still_this_round(db, draft_id, round_no: int) -> bool:
    """Whether the draft still waits for this round's text; holds its row.

    False when another delivery has written it, and the GM may have edited it
    since, or when it was thrown away (#1694). Read past the loaded object,
    whose changes are not saved yet.
    """
    from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
    from sqlalchemy import select

    with db.no_autoflush:
        row = (
            await db.execute(
                select(LoreEntryDraft.status, LoreEntryDraft.iteration_count)
                .where(LoreEntryDraft.id == draft_id)
                .with_for_update()
            )
        ).first()
    return (
        row is not None
        and row.status == LoreDraftStatus.generating
        and (row.iteration_count or 0) == round_no
    )


async def run_lore_entry_draft_generation(db, draft_id, had_text=False) -> None:
    """Run the LLM for a draft on an open session.

    Split out from the Celery wrapper so tests can drive it with the per-test
    transactional session without having to patch the task's session factory.
    """
    import logging
    from app.models.lore_entry import LoreEntry
    from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
    from app.services import settings_service, wiki_audience
    from sqlalchemy import select

    logger = logging.getLogger(__name__)

    draft = await db.scalar(select(LoreEntryDraft).where(LoreEntryDraft.id == draft_id))
    if draft is None:
        logger.warning("generate_lore_entry_draft: draft %s not found", draft_id)
        return
    if draft.status != LoreDraftStatus.generating:
        # A second delivery of a message already dealt with (#1694).
        logger.info("generate_lore_entry_draft: draft %s is not waiting", draft_id)
        return
    round_no = draft.iteration_count or 0
    # Where a round that fails leaves it (#1695).
    after_failure = LoreDraftStatus.ready if had_text else LoreDraftStatus.failed

    # A draft belongs to a wiki entry, and the entry belongs to a campaign —
    # which is whose LLM this rewrite runs on (#128).
    campaign_id = await db.scalar(
        select(LoreEntry.campaign_id).where(LoreEntry.id == draft.lore_entry_id)
    )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None:
        draft.status = after_failure
        draft.last_error = "LLM is not configured. Configure it in Admin → AI models."
        await db.commit()
        return

    mode_value = draft.mode.value if hasattr(draft.mode, "value") else str(draft.mode)

    # What the model is called the page: an unidentified item by the name the
    # table knows it by (#993). ``draft.current_title`` stays the page's own,
    # because it is what an approval writes back.
    prompt_title = draft.current_title
    page = await db.scalar(select(LoreEntry).where(LoreEntry.id == draft.lore_entry_id))
    if page is not None and wiki_audience.is_unidentified(page):
        prompt_title = wiki_audience.table_title(page)
    # The page's own pronouns, for the prose written about its subject (#999):
    # the draft's if the review has set some, else the page's. One line beside
    # the title; nobody else's are in these prompts.
    prompt_pronouns = draft.current_pronouns or (
        page.pronouns if page is not None else None
    )

    try:
        if mode_value in ("expand_backstory", "generate_statblock"):
            # NPC/creature "flesh out" flows (#130). Both read the entry's
            # persisted body as context (not the possibly-mutated draft body) so
            # iteration regenerates cleanly instead of compounding appends.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            # Eager-load game_system_ref so resolve_system_prompt_context /
            # validate_entry_stats never trigger a lazy load in async context.
            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            # #137: resolve the rich system context (linked prompt_hint /
            # short_name, or the raw free-text for unlinked campaigns) instead of
            # interpolating the raw game_system column into the flesh-out prompts.
            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            base_body = wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)
            # The draft is now written from the page as it is here (#1648).
            base_version_id = entry.version_id

            if mode_value == "expand_backstory":
                from app.services.audio_service import expand_lore_entry_backstory

                new_body = await expand_lore_entry_backstory(
                    base_body,
                    prompt_title,
                    entry_type,
                    system_context,
                    draft.last_directive,
                    llm_cfg,
                    pronouns=prompt_pronouns,
                )
                draft.current_body = wiki_text.escape_markers(new_body)
            else:  # generate_statblock
                # Sheet-targeted path (#142; lane 11 PR 7): if the campaign's
                # creature sheet definition names draft fields, ask the LLM for
                # their `values` and stage them for the page's sheet (approving
                # writes the sheet). Otherwise fall back to #130's free-form
                # generator (current_stats stays NULL).
                from app.services import sheet_drafts

                fields = await sheet_drafts.for_campaign(db, campaign)

                if fields is not None:
                    from app.services.audio_service import (
                        generate_lore_entry_statblock_targeted,
                    )

                    result = await generate_lore_entry_statblock_targeted(
                        base_body,
                        prompt_title,
                        entry_type,
                        fields,
                        system_context,
                        draft.last_directive,
                        llm_cfg,
                    )
                else:
                    from app.services.audio_service import (
                        generate_lore_entry_statblock,
                    )

                    result = await generate_lore_entry_statblock(
                        base_body,
                        prompt_title,
                        entry_type,
                        system_context,
                        draft.last_directive,
                        llm_cfg,
                    )

                if "values" in result:
                    # The block lives on the sheet: the page's text is left
                    # as it is, and the values wait, gm-only by default, for
                    # the GM's approval to write the sheet.
                    draft.current_body = base_body
                    draft.current_sidebar_fields = None
                    draft.current_stats = fields.staged(result["values"], "gm")
                else:
                    # #130's free-form fallback: markdown appended to the text,
                    # loose rows stamped gm so they stay hidden until the GM
                    # changes it during review.
                    markdown = wiki_text.escape_markers(
                        result.get("markdown") or ""
                    ).strip()
                    draft.current_body = (
                        f"{base_body}\n\n{markdown}" if base_body else markdown
                    )
                    draft.current_sidebar_fields = [
                        {
                            "label": row.get("label", ""),
                            "value": row.get("value", ""),
                            "visibility": "gm",
                        }
                        for row in (result.get("sidebar_fields") or [])
                    ]
                    draft.current_stats = None
            draft.base_version_id = base_version_id
        elif mode_value == "convert_stats":
            # Conversion wizard (#145): MAP the entry's EXISTING free-form data
            # (body + loose sidebar_fields) into a schema-validated stats
            # envelope. Requires a linked system whose active schema covers this
            # entry type — this mode maps INTO a schema, so with no schema there
            # is nothing to map to; fail the draft with a clear error.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            # Lane 11 PR 7: maps INTO the campaign's creature sheet definition's
            # draft fields; with none (no linked system, the generic sheet)
            # there is nothing to map to.
            from app.services import sheet_drafts

            fields = await sheet_drafts.for_campaign(db, campaign)
            if fields is None or entry_type not in ("npc", "creature"):
                raise RuntimeError(
                    "Converting stats requires this campaign to be linked to a "
                    "game system whose stat block covers "
                    f"'{entry_type}' entries."
                )

            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            from app.services.audio_service import convert_lore_entry_stats

            result = await convert_lore_entry_stats(
                wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER),
                entry.sidebar_fields or [],
                prompt_title,
                entry_type,
                fields,
                system_context,
                draft.last_directive,
                llm_cfg,
            )
            # Stage the values, stamped from the target (the review notes never
            # reach them). The prose and loose sidebar_fields are left
            # UNCHANGED — approve writes ONLY the page's sheet (append-only).
            draft.current_stats = fields.staged(result["values"], "gm")
            # Review-only per-field provenance (not persisted to entry.stats).
            draft.current_stats_notes = result.get("notes") or []
        elif mode_value == "promote":
            # Shelf card → wiki entry (#247). Clean/merge the card's scratch
            # content into a polished body. The new material captured this session
            # rides in `last_directive` ("" for a pure clean-up: a lore card or a
            # freshly created stub). Reads the entry's persisted body as the base
            # (like the flesh-out flows) so iteration regenerates cleanly.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            from app.services.audio_service import promote_lore_entry_body

            base_version_id = entry.version_id
            draft.current_body = wiki_text.escape_markers(
                await promote_lore_entry_body(
                    wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER),
                    draft.last_directive or "",
                    prompt_title,
                    entry_type,
                    system_context,
                    llm_cfg,
                    pronouns=prompt_pronouns,
                )
            )
            draft.base_version_id = base_version_id
        elif mode_value == "merge" or draft.source_proposal_id is not None:
            # Merge case: pull the proposal's body and merge into target body.
            # (source_proposal_id fallback keeps pre-#130 in-flight merge drafts
            # working even though their `mode` defaulted to 'rephrase'.)
            proposal = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.source_proposal_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if proposal is None:
                raise RuntimeError("Source proposal no longer exists")
            from app.services.audio_service import merge_lore_entry_body

            merged = await merge_lore_entry_body(
                _draft_view(draft).strip(),
                wiki_text.escape_markers(proposal.body or "").strip(),
                prompt_title,
                llm_cfg,
                pronouns=prompt_pronouns,
                # A draft the GM reviews is a merge or a failure, never an
                # append that looks like one (#1195).
                fallback_append=False,
            )
            draft.current_body = _draft_merge(draft, merged)
        else:
            # Rephrase case: rewrite the current body, optionally with directives /
            # iteration feedback (`last_directive` carries both — directive on the
            # first pass, GM feedback on subsequent passes).
            from app.services.audio_service import rephrase_lore_entry_body

            is_first_pass = (draft.iteration_count or 0) == 0
            rewritten = await rephrase_lore_entry_body(
                _draft_view(draft),
                prompt_title,
                llm_cfg,
                directives=draft.last_directive if is_first_pass else None,
                feedback=draft.last_directive if not is_first_pass else None,
                pronouns=prompt_pronouns,
            )
            draft.current_body = _draft_merge(draft, rewritten)

        if not await _draft_still_this_round(db, draft_id, round_no):
            await db.rollback()
            logger.info("generate_lore_entry_draft: draft %s moved on", draft_id)
            return
        draft.status = LoreDraftStatus.ready
        draft.last_error = None
        await db.commit()
        logger.info("generate_lore_entry_draft: draft %s ready", draft_id)
    except Exception as exc:
        logger.error(
            "generate_lore_entry_draft: LLM call failed for draft %s: %s", draft_id, exc
        )
        # The LLM call raises before any draft mutation, so no rollback is
        # required — just record the failure on the draft we already loaded.
        if not await _draft_still_this_round(db, draft_id, round_no):
            await db.rollback()
            return
        draft.status = after_failure
        draft.last_error = str(exc)[:1000]
        await db.commit()


# ── GM Workbench async generation (#136) ──────────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.run_workbench_generation",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def run_workbench_generation(self, result_id: str) -> None:
    """Run an async GM Workbench tool for a pending GenerationResult row (#136).

    The row enters this task in ``pending`` state (created by the workbench
    generate endpoint). The task resolves the tool from the row's ``tool_id``,
    executes it through ``generation_service.run_tool``, and transitions the row
    to ``ready`` (with output) or ``failed`` (with an error) — the same shape the
    lore draft pipeline uses. Modeled on ``generate_lore_entry_draft``.
    """
    import asyncio

    asyncio.run(_run_workbench_generation_async(result_id))


@task_body(task_name="run_workbench_generation", subject="result")
async def _run_workbench_generation_async(db, result_id) -> None:
    """Celery task body — opens its own session and delegates to the testable core."""
    await run_workbench_generation_core(db, result_id)


async def run_workbench_generation_core(db, result_id) -> None:
    """Run a workbench tool for a GenerationResult on an open session.

    Split out from the Celery wrapper so tests can drive it with the per-test
    transactional session without patching the task's session factory (mirrors
    ``run_lore_entry_draft_generation``).
    """
    from app.models.generation_result import GENERATION_STATUS_READY
    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
    )

    row = await generation_result_service.get_result(db, result_id)
    if row is None:
        logger.warning("run_workbench_generation: result %s not found", result_id)
        return
    if row.status == GENERATION_STATUS_READY:
        # A second delivery of a message already dealt with (#1694).
        logger.info("run_workbench_generation: result %s is done", result_id)
        return

    tool = generation_service.get_tool(row.tool_id)
    if tool is None:
        await generation_result_service.mark_failed(
            db, result_id, error=f"Unknown workbench tool: {row.tool_id}"
        )
        return

    # The result row already knows whose campaign this generation is for (#128).
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=row.campaign_id)
    if llm_cfg is None:
        await generation_result_service.mark_failed(
            db,
            result_id,
            error="LLM endpoint not configured. Set it in Admin → AI models.",
        )
        return

    campaign = await generation_service.load_campaign(db, row.campaign_id)
    # When the tool read its inputs: a prep sheet's plan is dated by this, so
    # a change the GM makes while it drafts leaves it stale (lane 6, IS-329).
    started_at = datetime.now(timezone.utc)
    try:
        result = await generation_service.run_tool(
            db, tool, campaign, row.params or {}, llm_cfg
        )
    except Exception as exc:
        logger.warning(
            "run_workbench_generation: tool %s failed for result %s: %s",
            row.tool_id,
            result_id,
            type(exc).__name__,
        )
        await generation_result_service.mark_failed(
            db, result_id, error=str(exc)[:1000] or type(exc).__name__
        )
        return

    # The plan lands in its prep sheet here, on the worker, not in the browser
    # (lane 6, D38): a GM who closed the tab finds it on the sheet. Only if the
    # sheet still names this run, so a redraft replaces it cleanly — and in the
    # same commit that marks the run ready, because the sheet stops polling
    # once it reads the run as ready (#732).
    from app.services import prep_service

    if row.tool_id == prep_service.PLAN_TOOL_ID:
        await prep_service.land_plan(
            db,
            row.id,
            output=result.output,
            token_usage=result.token_usage,
            drafted_at=started_at,
        )
        return

    await generation_result_service.mark_ready(
        db, result_id, output=result.output, token_usage=result.token_usage
    )


@celery_app.task(
    name="app.tasks.reminder_tasks.propose_lore_relationships",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def propose_lore_relationships(self, campaign_id: str) -> None:
    """Propose lore relationships among a campaign's approved lore entries.

    Scheduled (debounced) by lore_service.schedule_relationship_proposals on
    proposal approval, not by pipeline generation — the task only considers
    entries with proposed_by_bot == False, and generation-time firing ran over
    a set that structurally excluded everything just produced (#286).

    The work is campaign-scoped: it reasons over every approved entry in the
    campaign, not entries tied to one session (#289). A hand-written entry
    with no linked_session_id is just as eligible as one that came out of a
    transcript.
    """
    import asyncio

    asyncio.run(_propose_lore_relationships_async(campaign_id))


@llm_task(
    task_name="propose_lore_relationships", subject="campaign", llm=LlmPolicy.SKIP
)
async def _propose_lore_relationships_async(db, campaign_id, llm) -> None:
    import uuid as _uuid

    from app.services import lore_service, wiki_audience
    from app.services.relationship_service import create_bot_relationship_proposals
    from app.models.lore_entry import LoreEntry
    from sqlalchemy import select

    # Policy 3 (skip, with a warning) — suggestions are enrichment on top of
    # already-approved lore; absent an LLM the wiki is simply unlinked.
    llm_cfg = await llm()

    # Load all approved lore entries for the campaign.
    entries = list(
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    LoreEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    if len(entries) < 2:
        logger.info(
            "propose_lore_relationships: campaign %s — fewer than 2 entries, skipping",
            campaign_id,
        )
        return

    # Entries approved during the debounce window. Campaign scoping removed
    # the single triggering session and with it the "[appeared this
    # session]" steer, which mattered: without one, a mature wiki is a flat
    # list with no reason to prefer any pair. Approval is the trigger, so
    # what was just approved is a better focus than the session ever was —
    # and it works for an NPC a GM typed in by hand, which the old flag
    # could not serve at all (#289).
    focus_ids = await lore_service.collect_relationship_focus(campaign_id)
    focused = [e for e in entries if e.id in focus_ids]
    if focused:
        logger.info(
            "propose_lore_relationships: campaign %s — %d of %d entries "
            "newly approved, prioritising pairs involving them",
            campaign_id,
            len(focused),
            len(entries),
        )

    entry_lines = [
        # An unidentified item by the name the table knows it by (#993).
        f"ID: {e.id}\nType: {e.entry_type.value}\nTitle: {wiki_audience.table_title(e)}"
        + (" [newly approved]" if e.id in focus_ids else "")
        for e in entries
    ]

    prompt = (
        f"Campaign: {campaign_id}\n\n"
        "The following are wiki entries for a tabletop RPG campaign.\n\n"
        + "\n\n".join(entry_lines)
        + (
            "\n\nEntries marked [newly approved] have just been added to the "
            "wiki. Prioritise pairs where at least one entry is newly approved."
            if focused
            else ""
        )
        + "\n\nPropose directed relationships between these entries where a real narrative "
        "connection exists (e.g. membership, location, ownership, alliance, opposition). "
        "Do not invent connections not implied by the entry types and titles.\n\n"
        "Return at most 12 high-signal relationship proposals. "
        "Return JSON only:\n"
        '{"proposals": [{"from_entry_id": "<uuid>", "to_entry_id": "<uuid>", '
        '"relation_label": "short label", "inverse_label": "optional inverse label or null"}]}'
    )

    from app.services.audio_service import (
        generate_structured_text,
        extract_json_object,
    )

    try:
        raw = await generate_structured_text(
            prompt,
            llm_cfg,
        )
        payload = extract_json_object(raw)
    except Exception as exc:
        logger.error(
            "propose_lore_relationships: LLM call failed for campaign %s: %s",
            campaign_id,
            exc,
        )
        return

    raw_proposals = payload.get("proposals")
    if not isinstance(raw_proposals, list):
        logger.warning(
            "propose_lore_relationships: campaign %s — no proposals array in response",
            campaign_id,
        )
        return

    entry_id_set = {str(e.id) for e in entries}
    valid_proposals = []
    for p in raw_proposals:
        if not isinstance(p, dict):
            continue
        from_id = str(p.get("from_entry_id") or "")
        to_id = str(p.get("to_entry_id") or "")
        label = (p.get("relation_label") or "").strip()
        inverse = (p.get("inverse_label") or "").strip() or None
        if not from_id or not to_id or not label:
            continue
        if from_id not in entry_id_set or to_id not in entry_id_set:
            continue
        if from_id == to_id:
            continue
        try:
            valid_proposals.append(
                {
                    "from_entry_id": _uuid.UUID(from_id),
                    "to_entry_id": _uuid.UUID(to_id),
                    "relation_label": label,
                    "inverse_label": inverse,
                }
            )
        except ValueError:
            continue

    created = await create_bot_relationship_proposals(
        db,
        campaign_id=campaign_id,
        # relationship_service never persists session_id (LoreRelationship
        # has no such column, and the parameter is otherwise unused) — this
        # pass is now campaign-scoped and does not have a single triggering
        # session to attribute it to. See #289.
        session_id=None,
        proposals=valid_proposals,
    )
    logger.info(
        "propose_lore_relationships: campaign %s — %d relationship proposals created",
        campaign_id,
        len(created),
    )


@celery_app.task(
    name="app.tasks.reminder_tasks.update_campaign_storyline",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def update_campaign_storyline(
    self, session_id: str, full_regenerate: bool = False, append: bool = False
) -> None:
    """Write the campaign story again from the session summaries.

    Runs by itself when a session has a new summary, and leaves a story a GM
    has edited alone. ``full_regenerate`` ("Rewrite it all") replaces that one
    too. ``append`` ("Add a chapter") adds the missing chapters after it (D406).
    """
    import asyncio

    try:
        asyncio.run(
            _update_campaign_storyline_async(
                session_id, full_regenerate=full_regenerate, append=append
            )
        )
    except Exception as exc:
        # #380 — the body marks its own running/skipped/succeeded transitions;
        # this catches everything that escapes it (including a retry giving up)
        # so a crashed rebuild is distinguishable from one that never started.
        pst.mark_sync(
            session_id,
            pst.CAMPAIGN_STORYLINE,
            pst.FAILED,
            f"{type(exc).__name__}: {exc}",
        )
        raise


_CHAPTER_BREAK = "\n\n---\n\n"
_CHAPTER_NUMBER = re.compile(r"^Chapter\s+(\d+)\s*[—–-]", re.IGNORECASE | re.MULTILINE)


def _story_chapter(number: int, s: Session) -> str:
    return f"Chapter {number} — {s.title or f'Session {number}'}\n\n{s.summary or ''}"


def _not_in_the_story(storyline, sessions: list[Session]) -> list[Session]:
    """The sessions played after the last one *storyline* covers, in order.

    A story with no such session was written by hand from the start, so only
    the newest session is new to it. A summary that is already in the text word
    for word is left out: stories written before D406 can name an earlier
    session than the last one they hold.
    """
    ids = [s.id for s in sessions]
    if storyline.last_updated_session_id in ids:
        later = sessions[ids.index(storyline.last_updated_session_id) + 1 :]
    else:
        later = sessions[-1:]
    body = storyline.body or ""
    return [s for s in later if s.summary.strip() not in body]


def _with_chapters(body: str, sessions: list[Session]) -> str:
    """*body* as it is, then one chapter for each of *sessions*."""
    last = max((int(n) for n in _CHAPTER_NUMBER.findall(body)), default=0)
    added = [_story_chapter(last + i, s) for i, s in enumerate(sessions, start=1)]
    return _CHAPTER_BREAK.join([body.rstrip(), *added] if body.strip() else added)


@task_body(task_name="update_campaign_storyline", subject="session", loads=Session)
async def _update_campaign_storyline_async(
    db, session, *, full_regenerate: bool = False, append: bool = False
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select
    from app.models.session import SessionStatus
    from app.models.campaign_storyline import CampaignStoryline

    campaign_id = session.campaign_id
    await pst.mark(db, session.id, pst.CAMPAIGN_STORYLINE, pst.RUNNING)

    # All summarised sessions for this campaign in chronological order.
    # Include confirmed — process_audio fires before auto_complete_sessions.
    completed_sessions = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status.in_(
                        [SessionStatus.completed, SessionStatus.confirmed]
                    ),
                    Session.summary.isnot(None),
                )
                .order_by(
                    Session.confirmed_time.nulls_last(),
                    Session.created_at,
                )
            )
        )
        .scalars()
        .all()
    )

    if not completed_sessions:
        logger.info(
            "update_campaign_storyline: no summarised sessions for campaign %s",
            campaign_id,
        )
        await pst.mark(
            db,
            session.id,
            pst.CAMPAIGN_STORYLINE,
            pst.SKIPPED,
            "No session in this campaign has a summary yet.",
        )
        return

    # Locked, so a GM's save lands before this or after it, never underneath.
    storyline = await db.scalar(
        select(CampaignStoryline)
        .where(CampaignStoryline.campaign_id == campaign_id)
        .with_for_update()
    )
    if storyline is None:
        storyline = CampaignStoryline(campaign_id=campaign_id)
        db.add(storyline)
        await db.flush()

    # #400 — a hand-written storyline is not ours to rebuild. This task fires
    # on every transcription, every summary edit and every canonical-name pick,
    # for any session in the campaign; before this check it overwrote the body
    # unconditionally, and there is no history table to recover from. An hour
    # of a GM's writing was one recorded session away from being gone.
    #
    # The explicit regenerate (full_regenerate=True) is the GM saying "rebuild
    # it anyway", so it proceeds and clears the mark. "Add a chapter" keeps
    # every word of theirs and writes after it (D406).
    edited = storyline.manually_edited_at is not None and not full_regenerate
    if edited and not append:
        logger.info(
            "update_campaign_storyline: campaign %s was hand-edited at %s — "
            "leaving it alone (regenerate explicitly to rebuild)",
            campaign_id,
            storyline.manually_edited_at,
        )
        await pst.mark(
            db,
            session.id,
            pst.CAMPAIGN_STORYLINE,
            pst.SKIPPED,
            "The storyline was edited by hand — regenerate it explicitly to "
            "rebuild.",
        )
        return

    if edited:
        # Still the GM's story, so the mark stays.
        storyline.body = _with_chapters(
            storyline.body or "", _not_in_the_story(storyline, completed_sessions)
        )
    else:
        storyline.body = _CHAPTER_BREAK.join(
            _story_chapter(i, s) for i, s in enumerate(completed_sessions, start=1)
        )
        storyline.manually_edited_at = None
    # The last session the story covers, not the one whose summary changed.
    storyline.last_updated_session_id = completed_sessions[-1].id
    storyline.generated_at = datetime.now(timezone.utc)
    await db.commit()
    await pst.mark(db, session.id, pst.CAMPAIGN_STORYLINE, pst.SUCCEEDED)
    logger.info(
        "update_campaign_storyline: campaign %s updated (%d chapters)",
        campaign_id,
        len(completed_sessions),
    )


# ── Campaign journal auto-entry (retired, D98) ────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_journal_entry",
    bind=True,
)
def generate_journal_entry(self, session_id: str) -> None:
    """Retired (D98): does nothing, and records nothing.

    It wrote a short public note from each approved summary under the GM's
    name. The journal it fed is gone (D47), and under D97 that note would read
    as a table note "last changed by Dana" that Dana never wrote — so it
    stopped. The summary fan-out no longer queues it; the entries already
    written became ordinary table notes in the upgrade.

    Kept registered so a message already on the broker when the upgrade lands
    is acknowledged rather than refused as an unknown task. A session's old
    ``journal_entry`` status in ``post_session_tasks`` is left as it was.
    """
    logger.info(
        "generate_journal_entry: retired (D98), nothing written for session %s",
        session_id,
    )


# ── Next-session title suggestions (#23) ──────────────────────────────────────

_SESSION_TITLE_SUGGESTION_COUNT = 3
# How many recent completed sessions' summaries feed the "campaign so far"
# context, and how much of each summary to keep — bounds prompt size.
_SESSION_TITLE_RECENT_SESSIONS = 3
_SESSION_TITLE_SUMMARY_WORD_CAP = 400
# The storyline is every chapter concatenated, so it has no natural ceiling.
# ~4000 chars is a generous slice of campaign arc for the purpose of naming one
# session, and keeps this prompt roughly the size the rest of it assumes.
_SESSION_TITLE_STORYLINE_CHARS = 4000


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_session_title_suggestions",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def generate_session_title_suggestions(
    self, campaign_id: str, session_id: str | None = None
) -> None:
    """Pre-generate thematic next-session title suggestions for a campaign.

    Triggered automatically after a GM approves a session transcript
    (approve_audio), and can also be triggered manually via
    POST /campaigns/{id}/session-title-suggestions/generate. Stores the
    result on the campaign so the session-create form can read it instantly
    (GET /campaigns/{id}/session-title-suggestions) with no LLM wait.

    No-ops silently if the LLM is not configured. Safe to call at any time —
    idempotent in the sense that it always replaces the stored suggestion set
    with the latest generation attempt.

    ``session_id`` is optional and carries no work: it names the session whose
    summary triggered this run, so the run can report its status there (#380).
    The manual "regenerate" endpoint omits it — a GM who just pressed the
    button is already watching the result, and there is no session the run
    belongs to.
    """
    import asyncio

    try:
        asyncio.run(
            _generate_session_title_suggestions_async(
                campaign_id, session_id=session_id
            )
        )
    except Exception as exc:
        if session_id:
            pst.mark_sync(
                session_id,
                pst.TITLE_SUGGESTIONS,
                pst.FAILED,
                f"{type(exc).__name__}: {exc}",
            )
        raise


@llm_task(
    task_name="generate_session_title_suggestions",
    subject="campaign",
    loads=Campaign,
    llm=LlmPolicy.SKIP,
    # Logged at INFO rather than the SKIP default of WARNING — this task
    # fires on a schedule, not on user action, so an install with no LLM
    # configured would otherwise warn forever instead of just once per run.
    skip_level=logging.INFO,
)
async def _generate_session_title_suggestions_async(
    db, campaign, llm, *, session_id: str | None = None
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.campaign_storyline import CampaignStoryline
    from app.models.session import SessionStatus

    async def _mark(status: str, detail: str | None = None) -> None:
        """No-op when this run has no session to report against (#380)."""
        if session_id:
            await pst.mark(db, session_id, pst.TITLE_SUGGESTIONS, status, detail)

    await _mark(pst.RUNNING)

    # Policy 3 (skip, with a warning) — suggestions are a convenience; the
    # GM can always title a session by hand. See settings_service's module
    # docstring.
    #
    # Re-raised, never swallowed: llm_task catches its own sentinel here to
    # apply the SKIP policy.
    try:
        llm_cfg = await llm()
    except Exception:
        await _mark(
            pst.SKIPPED,
            "No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )
        raise

    # Bounded "campaign so far" context: identity, the living storyline
    # (if any), and the last few completed sessions' summaries — each
    # truncated so the prompt stays well within context limits.
    context_parts = [f"Campaign: {campaign.name}"]
    if campaign.game_system:
        context_parts.append(f"System: {campaign.game_system}")
    if campaign.description:
        context_parts.append(f"Description: {campaign.description}")

    storyline = await db.scalar(
        select(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign.id)
    )
    if storyline is not None and storyline.body:
        # The storyline is the concatenation of every session's chapter, so
        # it grows without limit — roughly 35k tokens by session 50, in a
        # prompt whose comment claimed everything here was truncated (#340).
        # Middle-out, because for a *next session* title the most recent
        # chapters matter most and the opening establishes the premise.
        from app.services.llm_service import truncate_keeping_ends

        context_parts.append(
            "Campaign storyline so far:\n"
            + truncate_keeping_ends(storyline.body, _SESSION_TITLE_STORYLINE_CHARS)
        )

    recent_sessions = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign.id,
                    # Include confirmed — process_audio fires before
                    # auto_complete_sessions, so a just-summarised session
                    # is often still 'confirmed' rather than 'completed'.
                    Session.status.in_(
                        [SessionStatus.completed, SessionStatus.confirmed]
                    ),
                    Session.summary.isnot(None),
                )
                .order_by(
                    Session.confirmed_time.desc().nulls_last(),
                    Session.created_at.desc(),
                )
                .limit(_SESSION_TITLE_RECENT_SESSIONS)
            )
        )
        .scalars()
        .all()
    )
    for s in recent_sessions:
        words = (s.summary or "").split()
        excerpt = " ".join(words[:_SESSION_TITLE_SUMMARY_WORD_CAP])
        title = display_title(s)
        context_parts.append(f"Recent session — {title}:\n{excerpt}")

    context = "\n\n".join(context_parts)

    try:
        from app.services import pronoun_context
        from app.services.audio_service import generate_session_titles

        # The characters', and the wiki's people the context names (#1378).
        # No player is in this text, so none is listed. Never raises.
        title_pronouns = await pronoun_context.notes(
            db,
            campaign.id,
            players=False,
            world_text=context,
            context=f"title suggestions campaign={campaign.id}",
        )
        suggestions = await generate_session_titles(
            context,
            llm_cfg,
            count=_SESSION_TITLE_SUGGESTION_COUNT,
            pronoun_notes=title_pronouns,
        )
    except Exception as exc:
        # Return early without writing anything on failure — a transient
        # LLM timeout must not overwrite a previously-good suggestion set
        # (or its generated_at) with an empty one.
        logger.error(
            "generate_session_title_suggestions: generation failed for "
            "campaign %s: %s",
            campaign.id,
            type(exc).__name__,
        )
        await _mark(pst.FAILED, f"The AI call failed: {type(exc).__name__}")
        return

    campaign.next_session_title_suggestions = suggestions
    campaign.next_session_title_suggestions_generated_at = datetime.now(timezone.utc)
    await db.commit()
    await _mark(pst.SUCCEEDED)
    logger.info(
        "generate_session_title_suggestions: campaign %s — %d suggestions " "generated",
        campaign.id,
        len(suggestions),
    )


# ── Startup backfill (retired, D98) ───────────────────────────────────────────


@celery_app.task(name="app.tasks.reminder_tasks.backfill_journal_entries")
def backfill_journal_entries() -> None:
    """Retired with the journal entry (D98): does nothing.

    It queued ``generate_journal_entry`` for every summarised session without
    a public note. Kept registered so a message already on the broker is
    acknowledged rather than refused as an unknown task.
    """
    logger.info("backfill_journal_entries: retired (D98), nothing to do")


@celery_app.task(
    name="app.tasks.reminder_tasks.materialize_session_series",
)
def materialize_session_series() -> None:
    """Materialize concrete confirmed sessions for active recurring series (#98).

    Runs hourly via Celery Beat. Each active series is expanded over a rolling
    28-day window and its occurrences inserted with ON CONFLICT DO NOTHING, so
    overlapping or re-run executions can never create duplicate sessions for the
    same (series, occurrence date).
    """
    import asyncio

    asyncio.run(_materialize_session_series_async())


async def _materialize_one_series(
    db: AsyncSession,
    series: SessionSeries,
    campaign: Campaign,
    reached: tuple[datetime | None, date | None],
    now: datetime,
) -> int:
    """Create the sessions one series is missing; return how many were made.

    *reached* is how far the series has got: its latest session's time and its
    latest occurrence date.
    """
    from sqlalchemy import select, text
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.models.campaign import CampaignMember, MemberRole
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.session_series import SessionSeriesSkip
    from app.services.series_service import (
        compute_occurrence_times,
        iter_series_occurrences,
        local_day,
        materialize_floor,
    )
    from app.services.session_numbering import allocate_session_number

    # sessions.created_by is NOT NULL, but series.created_by is SET NULL
    # when the creator deletes their account. Rather than let the group's
    # recurring game silently stop, fall back to a current GM of the
    # campaign; only skip if the campaign somehow has no GM at all.
    creator_id = series.created_by
    if creator_id is None:
        creator_id = (
            await db.execute(
                select(CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == series.campaign_id,
                    CampaignMember.role == MemberRole.gm,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if creator_id is None:
            logger.warning(
                "materialize_session_series: skipping series=%s "
                "(creator deleted and campaign has no GM)",
                series.id,
            )
            return 0
    tz_name = campaign.timezone
    # Today where the campaign plays. By the server's UTC date an evening game
    # in New York lost that evening's session once midnight had passed in
    # London (#1637).
    today = local_day(now, tz_name)
    window_end = today + timedelta(days=SERIES_MATERIALIZE_WINDOW_DAYS)
    # Rolling window: never materialize before today or the series start.
    window_start = max(series.start_date, today)
    floor = materialize_floor(series, tz_name, *reached)
    # What this series has already made in the window. Asked first
    # because an occurrence now takes a number from the campaign's
    # counter (#760), and letting ON CONFLICT discover the duplicate
    # would burn one per existing occurrence on every hourly run.
    existing = set(
        (
            await db.execute(
                select(Session.series_occurrence_date).where(
                    Session.series_id == series.id,
                    Session.series_occurrence_date >= window_start,
                )
            )
        ).scalars()
    )

    # Dates the series must not fill: ones a GM deleted outright
    # (D298), and days one of its own sessions already stands on
    # because it was moved there (D299). The session standing there
    # *is* that day's occurrence, whatever occurrence date it holds; a
    # second one beside it is the duplicate #1156 was filed over. A
    # cancelled session does not hold its day.
    skipped_dates = set(
        (
            await db.execute(
                select(SessionSeriesSkip.occurrence_date).where(
                    SessionSeriesSkip.series_id == series.id
                )
            )
        ).scalars()
    )
    standing_days = {
        local_day(when, tz_name)
        for when in (
            await db.execute(
                select(Session.confirmed_time).where(
                    Session.series_id == series.id,
                    Session.confirmed_time.is_not(None),
                    Session.status != SessionStatus.cancelled,
                )
            )
        ).scalars()
    }

    inserted = 0
    for _ordinal, occ_date in iter_series_occurrences(series, window_end):
        if occ_date < window_start or occ_date in existing:
            continue
        if occ_date in skipped_dates or occ_date in standing_days:
            continue
        if floor is not None and datetime.combine(occ_date, series.time_of_day) < floor:
            continue
        confirmed, end = compute_occurrence_times(
            occ_date,
            series.time_of_day,
            tz_name,
            series.default_duration_minutes,
        )
        # A Core INSERT, so the ORM's numbering hook never sees it: the
        # number is claimed here. ON CONFLICT DO NOTHING still guards a
        # concurrent run that inserts the same occurrence between the
        # check above and this statement; that race throws away the
        # number just claimed, which D86 allows — the sequence may have
        # gaps, it may never repeat or move.
        number = await allocate_session_number(db, series.campaign_id)
        stmt = (
            pg_insert(Session)
            .values(
                campaign_id=series.campaign_id,
                number=number,
                series_id=series.id,
                series_occurrence_date=occ_date,
                status=SessionStatus.confirmed,
                scheduling_mode=SchedulingMode.direct,
                confirmed_time=confirmed,
                end_time=end,
                title=series.title_template,
                created_by=creator_id,
            )
            .on_conflict_do_nothing(
                index_elements=["series_id", "series_occurrence_date"],
                index_where=text("series_id IS NOT NULL"),
            )
        )
        result = await db.execute(stmt)
        inserted += result.rowcount or 0
    return inserted


async def _materialize_session_series_async() -> None:
    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session
    from app.models.session_series import SessionSeries

    now = datetime.now(timezone.utc)

    async with task_session() as db:
        # Joined to the campaign rather than selecting series alone, because
        # this is the root of #479: an archived campaign with an active series
        # kept minting confirmed sessions 28 days out, every hour, and the
        # reminder poller then correctly reminded everybody about them. The
        # series is not deactivated — un-archiving resumes materialisation from
        # the current window with nothing to backfill, because the window is
        # rolling and ON CONFLICT DO NOTHING makes a re-run free.
        #
        # The campaign is filtered in Python, not in the WHERE clause, so the
        # skip can be counted and logged; an operator asking why a group's
        # recurring game stopped appearing gets an answer from the task's own
        # log rather than from reading this function.
        rows = (
            await db.execute(
                select(SessionSeries, Campaign)
                .join(Campaign, Campaign.id == SessionSeries.campaign_id)
                .where(SessionSeries.active.is_(True))
            )
        ).all()

        # How far each series has got (#804): its latest session's time and
        # its latest occurrence date, in one grouped read. A new occurrence
        # must sit at least half an interval past that, so a date a move
        # vacated — behind sessions the walk pushed on — is never filled in
        # again. See ``series_service.materialize_floor``.
        reached = {
            row.series_id: (row.latest_time, row.latest_occurrence)
            for row in await db.execute(
                select(
                    Session.series_id,
                    func.max(Session.confirmed_time).label("latest_time"),
                    func.max(Session.series_occurrence_date).label("latest_occurrence"),
                )
                .where(Session.series_id.in_([s.id for s, _ in rows]))
                .group_by(Session.series_id)
            )
        }

        inserted = 0
        skipped = 0
        failed = 0
        # Ids, and each row read by id as its turn comes: a savepoint that is
        # rolled back can expire the rows behind it (#1115).
        for series_id, campaign_id in [(s.id, c.id) for s, c in rows]:
            series = await db.get(SessionSeries, series_id)
            campaign = await db.get(Campaign, campaign_id)
            if series is None or campaign is None:
                continue
            # Trashed as well as archived: a campaign on its way to permanent
            # deletion (#405) has even less business growing new sessions, and
            # the previous code would have materialised into it happily — the
            # `get_live_campaign` call below it only ever fed the timezone.
            if campaign.deleted_at is not None or campaign.is_archived:
                skipped += 1
                continue
            # Each in its own savepoint: one series that cannot be worked out
            # used to end the run, and no campaign's games were made (#1637).
            try:
                async with db.begin_nested():
                    inserted += await _materialize_one_series(
                        db,
                        series,
                        campaign,
                        reached.get(series_id, (None, None)),
                        now,
                    )
            except Exception:
                failed += 1
                logger.exception(
                    "materialize_session_series: series=%s could not be made",
                    series_id,
                )

        await db.commit()
        logger.info(
            "materialize_session_series: inserted %d occurrence(s) across %d series",
            inserted,
            len(rows) - skipped - failed,
        )
        if skipped:
            logger.info(
                "materialize_session_series: skipped %d active series in archived "
                "or trashed campaigns",
                skipped,
            )


# The worker used to queue ``backfill_journal_entries`` as it started. The
# journal entry stopped (D98), so nothing is queued at start any more.


async def _resolve_capability_gaps(whisper_cfg, llm_cfg) -> list[dict] | None:
    """Both sides' declared gaps, for stamping on the run about to be made (#358).

    Returns ``None`` — "not recorded" — rather than ``[]`` if resolution fails,
    because an empty list is a positive claim that the configuration had no
    gaps, and a stored provider name this build does not know is not evidence of
    that. Never raises: a summary must not be lost over its provenance.

    Async since #352, because the ASR side is discovered from the endpoint
    rather than declared. The probe is cached and the transcription that just
    finished warmed it, so in practice this costs nothing — but it must not
    depend on having been called after ASR, because the value it stamps is read
    back months later as a record of what the configuration could do.
    """
    from app.providers.asr import resolve_capabilities
    from app.providers.registry import llm_provider_for, asr_provider_for
    from app.services.capability_service import (
        derive_capability_gaps,
        gaps_as_dicts,
    )

    try:
        asr = await resolve_capabilities(asr_provider_for(whisper_cfg))
        llm = llm_provider_for(llm_cfg).capabilities
        return gaps_as_dicts(
            derive_capability_gaps(asr=asr, llm=llm, llm_config=llm_cfg)
        )
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        logger.warning("process_audio: could not resolve capability gaps: %s", exc)
        return None


async def _persist_summarisation_run(
    db,
    session,
    *,
    record,
    identities,
    model: str,
):
    """Store the events a summary was built from, the verdict on each, and
    whether the model ran out of budget before finishing the prose (#338).

    Returns the run, or None when none was recorded — the summary version
    process_audio writes names it (IS-379).

    Best-effort by design: a failure here must not fail audio processing. The
    summary is the thing the GM asked for, and losing it because a provenance
    write failed would trade a small gap for a large one. Logged loudly instead.

    Runs are appended, never replaced. A session can be summarised more than
    once — retry, admin reprocess, an erasure regenerate — and two runs over the
    same audio genuinely differ (#423), so overwriting would destroy the record
    of what an earlier summary was actually built from, at exactly the moment a
    GM is trying to compare.
    """
    # Every run gets a row.
    #
    # This used to skip a run with no beats, reasoning that an empty row "later
    # reads as a run that found no events". That was true when the only columns
    # were counts — an empty row was genuinely ambiguous between "the prose
    # fallback ran" and "beats were extracted and all of them failed".
    #
    # `used_beats` removes the ambiguity (#333), and once it does, skipping is
    # strictly worse: the prose fallback is the case where chronology and
    # attribution were *trusted rather than checked*, which is the exact thing
    # this milestone exists to eliminate — and it was the one case that left no
    # trace. "Validation results recorded per session so accuracy can be tracked
    # over time" cannot mean anything if the sessions that skipped validation
    # are invisible.
    if record is None:
        return None

    from app.models.session_beat import SessionBeat, SummarisationRun

    try:
        # A savepoint, not a bare try/except (#332). Catching the exception is
        # not enough to keep the promise this function's docstring makes: a
        # `flush()` that raises leaves the AsyncSession needing a rollback, and
        # swallowing the error does not clear that. The next `commit()` — the one
        # at the end of process_audio that writes the transcript and the summary
        # — would then raise PendingRollbackError, so a failure to record
        # *provenance* would destroy the artifact the GM actually asked for.
        # Exactly backwards, and the attendance block a few hundred lines below
        # already had this right.
        async with db.begin_nested():
            run = SummarisationRun(
                session_id=session.id,
                model=model or None,
                # Stored as it was used, not as it would be recomputed. A member's
                # active character can change (#330), so re-deriving this later
                # would describe the session with names nobody used at the time.
                speaker_legend=[
                    {
                        "owner_id": ident.owner_id,
                        "label": ident.label,
                        "role": ident.role,
                        "display_name": ident.display_name,
                        "characters": list(ident.characters),
                    }
                    for ident in (identities or [])
                ],
                beats_extracted=len(record.validations),
                beats_valid=sum(1 for v in record.validations if v.ok),
                extraction_passes=record.extraction_passes or 1,
                # The prose stopped at the model's output cap somewhere in this run
                # (#338). Orthogonal to the beat counts: the events can be complete
                # and verified while the summary written from them is still cut off.
                truncated=bool(record.truncated),
                # All three were computed on every run and then discarded (#332,
                # #333, #334). Without them a GM reading their summary cannot
                # tell a verified run from a trusted one, and nobody can tell
                # whether the milestone's checks are actually running.
                used_beats=bool(record.used_beats),
                unsupported_sentences=int(record.unsupported_sentences or 0),
                schema_degraded=bool(record.schema_degraded),
                # Stamped on the record before generation started (#358), so
                # this describes the configuration that wrote the summary
                # rather than the one in force whenever it is next read.
                capability_gaps=record.capability_gaps,
                # What the hallucination filter took out of the transcript this
                # summary was written from (#569), per rule. None from any caller
                # that did not transcribe — a re-summarisation reads a transcript
                # that was already filtered on the run that produced it, and
                # writing 0 there would claim a measurement nobody made.
                hallucination_drops=record.hallucination_drops,
                transcription_losses=record.transcription_losses,
                # Which character names the transcript had to be corrected to,
                # and how often (#579). None from any caller that did not
                # transcribe, for the same reason as the line above: a
                # re-summarisation reads a transcript that was corrected on the
                # run that produced it, and `{}` there would claim this run
                # looked and found nothing.
                name_snaps=record.name_snaps,
                # Which windows the summariser never returned anything for
                # (#572). None from a run that did not take the beats path at
                # all — there were no windows for it to lose — and `[]` from one
                # where every window was read.
                windows_failed=record.windows_failed,
                # How many beats dedupe collapsed (#588). None from a run that
                # never extracted beats, where `0` would claim dedupe ran.
                beats_collapsed=record.beats_collapsed,
                # The summary ended on a bare "What's next?" and the heading was
                # removed (#595) — the prompt did not hold for this model.
                hook_dropped=bool(record.hook_dropped),
                # Which mechanism biased this run's transcription (#577). None
                # from any caller that did not transcribe, for the same reason:
                # the style in force today says nothing about the transcript a
                # re-summarisation is reading.
                vocabulary_style=record.vocabulary_style,
                # How many windows the transcript was read in, and whether a
                # truncated prompt was detected (#1187). What the session page
                # says about the summary comes from these, not from the
                # capability gaps, which describe what could have gone wrong.
                windows_read=record.windows_read,
                prompt_truncated=record.prompt_truncated,
            )
            db.add(run)
            await db.flush()

            for result in record.validations:
                beat = result.beat
                db.add(
                    SessionBeat(
                        run_id=run.id,
                        t_start=float(beat.t_start),
                        t_end=float(beat.t_end),
                        actors=list(beat.actors),
                        kind=beat.kind,
                        summary=beat.summary,
                        evidence_seconds=[int(e) for e in beat.evidence],
                        narrated=bool(beat.narrated),
                        # The validator's own words. Empty means it passed.
                        problems=list(result.problems),
                        # What it corrected so the beat *could* pass — a
                        # re-anchored time range, mostly (#333).
                        repairs=list(result.repairs),
                    )
                )
            await db.flush()
        logger.info(
            "process_audio: recorded %d beat(s), %d verified, from %d pass(es)%s",
            run.beats_extracted,
            run.beats_valid,
            run.extraction_passes,
            " — the summary prose was truncated at the output cap"
            if run.truncated
            else "",
        )
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        logger.warning(
            "process_audio: could not record the summarisation run for %s: %s",
            session.id,
            exc,
        )
        return None
    return run


# ── Summary recompose (#424) ──────────────────────────────────────────────────


@celery_app.task(name="app.tasks.reminder_tasks.recompose_session_summary")
def recompose_session_summary(
    session_id: str,
    source_run_id: str,
    corrections: list,
    corrected_by_id: str | None,
    requested_at: str,
    expected_latest_run_id: str | None = None,
    pending_correction_ids: list | None = None,
) -> None:
    """Compose a session's summary again from a run's beats, as a GM corrected
    them (#424). Queued by ``POST .../summarisation-runs/{run_id}/recompose``.

    Compose only — no extraction, no transcription — so this is one to a few
    prose calls, not a pipeline. No automatic retry: a failure is recorded on
    the session and shown to the GM, whose corrections are still saved (D31),
    and a silent second attempt would spend another compose on the same fault.
    Everything else is in ``summary_recompose_service.run_recompose``.

    *pending_correction_ids* is new with D31 and optional, so a message queued
    by the release before it still runs.
    """
    import asyncio

    asyncio.run(
        _recompose_session_summary_async(
            session_id,
            source_run_id,
            corrections,
            corrected_by_id,
            requested_at,
            expected_latest_run_id,
            pending_correction_ids,
        )
    )


async def _recompose_session_summary_async(
    session_id: str,
    source_run_id: str,
    corrections: list,
    corrected_by_id: str | None,
    requested_at: str,
    expected_latest_run_id: str | None = None,
    pending_correction_ids: list | None = None,
) -> None:
    """The task body, separated so a test can await it on its own session."""
    import uuid as _uuid
    from datetime import datetime as _datetime

    from app.database import task_session
    from app.services import summary_recompose_service

    async with task_session() as db:
        await summary_recompose_service.run_recompose(
            db,
            session_id=_uuid.UUID(session_id),
            source_run_id=_uuid.UUID(source_run_id),
            corrections=list(corrections or []),
            corrected_by_id=_uuid.UUID(corrected_by_id) if corrected_by_id else None,
            requested_at=_datetime.fromisoformat(requested_at),
            expected_latest_run_id=(
                _uuid.UUID(expected_latest_run_id) if expected_latest_run_id else None
            ),
            pending_correction_ids=[
                _uuid.UUID(str(row_id)) for row_id in pending_correction_ids or []
            ],
        )


# ── Stuck-task watchdog (#398) ────────────────────────────────────────────────
#
# Four independent pipelines share one failure shape: a row is flipped to an
# in-progress state, the worker dies, and nothing ever flips it back. Every
# retry path in the product — the GM's button, the admin console's — requires a
# terminal `failed` state and 409s on an in-progress one, so the only exit was
# a support engineer running UPDATE by hand.
#
# `task_acks_late` (celery_app.py) makes the broker redeliver what a dying
# worker was holding, which fixes the common case. This is the backstop for
# everything it cannot: a task whose row was written but whose message was
# never redelivered, a poison job that exhausted its time limit, a crash
# between the status write and the enqueue.
#
# It only ever moves a row from in-progress to `failed`. That is deliberately
# the least destructive thing that unblocks a user: `failed` is what the
# existing retry buttons already act on, so this needs no new UI and destroys
# nothing. It does not delete, roll back, or re-run anything.

# Rows in an in-progress state older than this are presumed lost. Well above
# any legitimate run — the longest real pipeline is a full-length transcription
# bounded by the 6h task time limit, and a session has one at a time (#1608) —
# so this fires only on genuine stalls.
STUCK_TASK_THRESHOLD_HOURS = 8


@celery_app.task(
    name="app.tasks.reminder_tasks.unstick_lost_tasks",
)
def unstick_lost_tasks() -> None:
    """Flip rows stranded in an in-progress state to `failed` (#398).

    Runs hourly via Celery Beat. Idempotent and state-driven: a row already
    terminal is skipped, so a re-run changes nothing and writes no duplicate
    audit entry.
    """
    import asyncio

    asyncio.run(_unstick_lost_tasks_async())


async def _unstick_lost_tasks_async(
    threshold_hours: int = STUCK_TASK_THRESHOLD_HOURS,
) -> dict[str, int]:
    """Return a per-pipeline count of rows unstuck. Separated for testing."""
    import logging
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.backup_log import BackupLog, BackupStatus
    from app.models.generation_result import (
        GENERATION_STATUS_FAILED,
        GENERATION_STATUS_PENDING,
        GenerationResult,
    )
    from app.models.lore_entry_draft import LoreEntryDraft, LoreDraftStatus
    from app.models.session import (
        AudioProcessingStatus,
        LoreGenerationStatus,
        Session,
    )
    from app.services import audit_service
    from app.services import summary_recompose_service as recompose

    logger = logging.getLogger(__name__)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=threshold_hours)
    counts = {
        "audio": 0,
        "lore": 0,
        "draft": 0,
        "workbench": 0,
        "map": 0,
        "import": 0,
        "backup": 0,
        "recompose": 0,
    }

    # The message every unstuck row carries. It says what happened and what to
    # do, because this text is what a GM actually sees on the session.
    reason = (
        "Processing did not finish: the worker was lost (restarted, killed, or "
        "timed out), or the job never reached it. Nothing was deleted. Retry to "
        "run it again."
    )

    # ── Campaign imports the worker never finished (#1054) ────────────────────
    # An import is a job the worker reads. One whose upload stopped arriving,
    # that waited too long for a worker, or whose worker was lost while
    # reading it, is ended here in words, and its upload removed; so is any
    # upload left with no job. It has bounds of its own, shorter than the
    # cutoff where they can be, because a place in the import limits is held
    # until the job ends. In a session of its own: it commits before it
    # removes a file (``app.services.import_jobs.sweep``).
    from app.services import import_jobs

    # And on its own account: whatever goes wrong in it (the database, a
    # file) is logged, and the audio, lore, drafts, Workbench runs and maps
    # below are still looked at this hour.
    try:
        async with task_session() as import_db:
            counts["import"] = (await import_jobs.sweep(import_db))["failed"]
    except Exception:  # noqa: BLE001 — the next hour's sweep comes to it
        logger.exception("unstick_lost_tasks: the import sweep failed")

    # Each on its own account, as the import sweep is: a row one of them can't
    # save must not leave the others' stuck for another hour (#1697).
    async def _audio(db) -> int:
        released = 0
        # ── Audio ─────────────────────────────────────────────────────────────
        stuck_audio = (
            (
                await db.execute(
                    select(Session).where(
                        Session.audio_processing_status
                        == AudioProcessingStatus.processing,
                        # When the run started, not when the row was last
                        # touched: an edit to the session's title must not
                        # postpone this (#1605).
                        func.coalesce(
                            Session.audio_processing_started_at, Session.updated_at
                        )
                        < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in stuck_audio:
            session.audio_processing_status = AudioProcessingStatus.failed
            session.audio_processing_error = reason
            stuck_recordings.append(session.id)
            released += 1
        return released

    async def _lore(db) -> int:
        released = 0
        # ── Lore generation ───────────────────────────────────────────────────
        stuck_lore = (
            (
                await db.execute(
                    select(Session).where(
                        Session.lore_generation_status.in_(
                            [
                                LoreGenerationStatus.pending,
                                LoreGenerationStatus.extracting,
                                LoreGenerationStatus.matching,
                            ]
                        ),
                        Session.updated_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in stuck_lore:
            session.lore_generation_status = LoreGenerationStatus.failed
            session.lore_generation_error = reason
            released += 1
        return released

    async def _draft(db) -> int:
        released = 0
        # ── Wiki drafts ───────────────────────────────────────────────────────
        stuck_drafts = (
            (
                await db.execute(
                    select(LoreEntryDraft).where(
                        LoreEntryDraft.status == LoreDraftStatus.generating,
                        LoreEntryDraft.updated_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for draft in stuck_drafts:
            draft.status = LoreDraftStatus.failed
            draft.last_error = reason
            released += 1
        return released

    async def _workbench(db) -> int:
        released = 0
        # ── Workbench generations ─────────────────────────────────────────────
        stuck_generations = (
            (
                await db.execute(
                    select(GenerationResult).where(
                        GenerationResult.status == GENERATION_STATUS_PENDING,
                        GenerationResult.created_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for result in stuck_generations:
            result.status = GENERATION_STATUS_FAILED
            result.error = reason
            released += 1
        return released

    async def _map(db) -> int:
        released = 0
        # ── Maps whose picture check was never run (#991 part 2, #1078) ───────
        # An import, and a GM's upload (#1074), commit the map as "cutting"
        # and then ask the worker to check the picture. If the process dies
        # between the two, or the task is lost, the map says "cutting" for
        # good, with a file waiting that nothing will read. A file left since
        # the cutoff is still waiting its turn and is let be; one older than
        # the cutoff is lost. A map with no picture is failed (an import, or a
        # first upload); a map that **had** a picture — a replacement upload
        # whose task was lost — keeps it, its tiles intact, and is put back to
        # "ready" (#1078 fix 3). The same threshold as the rest, not a shorter
        # one: 200 maps wait their turn one at a time.
        #
        # An import's maps are taken in turn by one task (#1077), which
        # writes its place to a file at every step. While that file is newer
        # than the cutoff the walk is alive and its maps are waiting their
        # turn, however long ago they were made; once it is older, the task
        # was lost, its maps are failed here and the file removed. In
        # between, a walk that has been quiet for a quarter of an hour is
        # queued again: if its task was lost (the worker was killed outright
        # with it in hand) the maps left are done within the hour rather
        # than failed at the eighth, and if it was not, the second finds the
        # first at work, or nothing left, and returns.
        from app.enqueue import enqueue
        from app.models.map import Map
        from app.tasks.map_tiles import (
            clear_stuck_upload,
            cut_map_tiles,
            cut_was_lost,
            drop_stale_import_walks,
            fail_lost_imported_map,
            picture_still_waiting,
            restore_imported_maps,
            stalled_import_walks,
        )

        stuck_maps = (
            (
                await db.execute(
                    select(Map).where(
                        Map.tiles_status == "cutting",
                        Map.created_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for stuck_map in stuck_maps:
            if picture_still_waiting(stuck_map, cutoff):
                continue
            if stuck_map.image_path is None:
                fail_lost_imported_map(stuck_map)
                released += 1
            elif clear_stuck_upload(stuck_map):
                released += 1
            elif cut_was_lost(stuck_map, cutoff):
                # Cutting again is harmless if the first is somehow at work:
                # they take turns, and the second writes the same tiles.
                try:
                    await enqueue(cut_map_tiles, str(stuck_map.id))
                    released += 1
                except Exception:  # noqa: BLE001 — the next sweep asks again
                    logger.warning(
                        "unstick_lost_tasks: could not queue the tiles of map %s",
                        stuck_map.id,
                    )
        for stalled in stalled_import_walks(cutoff):
            try:
                await enqueue(restore_imported_maps, stalled)
                logger.warning(
                    "unstick_lost_tasks: queued the walk of campaign %s's "
                    "imported maps again",
                    stalled,
                )
            except Exception:  # noqa: BLE001 — the next sweep asks again
                logger.warning(
                    "unstick_lost_tasks: could not queue the walk of campaign "
                    "%s's imported maps",
                    stalled,
                )
        drop_stale_import_walks(cutoff)
        return released

    async def _backup(db) -> int:
        released = 0
        # ── Backups whose worker was lost (#1603) ─────────────────────────────
        stuck_backups = (
            await db.scalars(
                select(BackupLog).where(
                    BackupLog.status == BackupStatus.pending,
                    BackupLog.started_at < cutoff,
                )
            )
        ).all()
        for stuck_backup in stuck_backups:
            stuck_backup.status = BackupStatus.failed
            lost_backups.append(stuck_backup.id)
            stuck_backup.completed_at = datetime.now(timezone.utc)
            stuck_backup.error_message = (
                "The backup did not finish: the worker was restarted or killed "
                "while it ran."
            )
            released += 1
        return released

    async def _recompose(db) -> int:
        # ── Summaries being regenerated (#1697) ───────────────────────────────
        released = 0
        for session in await db.scalars(
            select(Session).where(
                Session.summary_recompose_status == recompose.STATUS_PENDING,
                Session.summary_recompose_requested_at < cutoff,
            )
        ):
            recompose.mark_failed(session, reason)
            released += 1
        return released

    stuck_recordings: list = []
    lost_backups: list = []
    for name, sweep in {
        "audio": _audio,
        "lore": _lore,
        "draft": _draft,
        "workbench": _workbench,
        "map": _map,
        "backup": _backup,
        "recompose": _recompose,
    }.items():
        try:
            async with task_session() as db:
                released = await sweep(db)
                await db.commit()
            counts[name] = released
        except Exception:  # noqa: BLE001 — the next hour's sweep comes to it
            logger.exception("unstick_lost_tasks: the %s sweep failed", name)

    async with task_session() as db:
        total = sum(counts.values())
        if total:
            # Auditable, as the issue asks: counts only, never user content.
            await audit_service.log_event(
                db,
                event="tasks.unstuck",
                description=(
                    f"Watchdog released {total} row(s) stranded in an in-progress "
                    f"state for more than {threshold_hours}h: "
                    f"{counts['audio']} audio, {counts['lore']} lore, "
                    f"{counts['draft']} draft, {counts['workbench']} workbench, "
                    f"{counts['map']} map, {counts['import']} import, "
                    f"{counts['backup']} backup, "
                    f"{counts['recompose']} regenerated summary"
                ),
                context={"threshold_hours": threshold_hours, **counts},
            )
            await db.commit()
            logger.warning(
                "unstick_lost_tasks: released %d stranded row(s) %s", total, counts
            )
            if counts["backup"]:
                await _tell_admins_a_backup_failed(db, lost_backups)
            # As any other failed recording: the GMs hear about it (#1605).
            for session_id in stuck_recordings if counts["audio"] else []:
                session = await db.get(Session, session_id)
                if session is not None:
                    await _notify_gms_processing_failed(db, session)
        else:
            logger.info("unstick_lost_tasks: nothing stranded")

    return counts


# ── Orphan campaign media sweep (#1075) ──────────────────────────────────────

#: A directory is left alone unless nothing in it has changed for this long.
#: An import makes its campaign's directory before the row is committed, and a
#: killed one leaves it behind, so "no row" alone cannot tell the two apart.
#: Everything that can still be writing is far shorter: an upload stalls out at
#: 120 s (UPLOAD_STALL_SECONDS) and only a couple run at once, an import's maps
#: are walked within about 3 hours (the walk gives up after that), and the
#: hourly watchdog drops walk state at 8 hours (STUCK_TASK_THRESHOLD_HOURS).
#: A day is past all of them, so by then an import has landed (and the row
#: exists) or died.
ORPHAN_MEDIA_MIN_AGE_HOURS = 24


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_stale_sheet_creations",
)
def purge_stale_sheet_creations() -> None:
    """Delete character creations idle for 30 days (Q7, #1206). Runs daily
    via Celery Beat; the creations list only hides them. Idempotent."""
    import asyncio

    asyncio.run(_purge_stale_sheet_creations_async())


async def _purge_stale_sheet_creations_async() -> int:
    """Separated for testing. Returns the number deleted."""
    import logging

    from app.database import task_session
    from app.services import sheet_creation

    async with task_session() as db:
        removed = await sheet_creation.purge_all_stale(db)
        await db.commit()
    if removed:
        logging.getLogger(__name__).info(
            "purge_stale_sheet_creations: removed %d", removed
        )
    return removed


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_legacy_lore_images",
)
def sweep_legacy_lore_images() -> None:
    """Move pictures stored publicly before #894 into the private store and
    point their ``image_url`` at the authorised route (#1206). Runs daily via
    Celery Beat. Idempotent: a second run finds nothing to do."""
    import asyncio

    asyncio.run(_sweep_legacy_lore_images_async())


async def _sweep_legacy_lore_images_async() -> dict[str, int]:
    """Separated for testing. Returns ``moved`` (files) and ``rewritten``
    (image_url values)."""
    import logging

    from sqlalchemy import select

    from app.config import settings
    from app.database import task_session
    from app.models.lore_entry import LoreEntry
    from app.services import image_service

    totals = {"moved": 0, "rewritten": 0}
    prefix = settings.media_url.rstrip("/") + "/campaigns/"
    async with task_session() as db:
        entries = (
            (
                await db.execute(
                    select(LoreEntry).where(LoreEntry.image_url.startswith(prefix))
                )
            )
            .scalars()
            .all()
        )
        for entry in entries:
            try:
                if image_service.move_legacy_image(entry.campaign_id, entry.id):
                    totals["moved"] += 1
            except OSError:
                logging.getLogger(__name__).warning(
                    "sweep_legacy_lore_images: could not move the picture of %s",
                    entry.id,
                    exc_info=True,
                )
                continue
            if image_service.private_image_relative(entry.campaign_id, entry.id):
                entry.image_url = image_service.image_route_url(
                    entry.campaign_id, entry.id, "1"
                )
                totals["rewritten"] += 1
        await db.commit()
    return totals


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_orphan_campaign_media",
)
def sweep_orphan_campaign_media() -> None:
    """Remove campaign media directories that no campaign row owns (#1075),
    and, inside a campaign's own, the directories of maps and page pictures
    that no map or page row owns (#1598).

    Runs daily via Celery Beat. Idempotent; safe beside imports and uploads
    (see ORPHAN_MEDIA_MIN_AGE_HOURS).
    """
    import asyncio

    asyncio.run(_sweep_orphan_campaign_media_async())


def _remove_old_media_dir(directory, cutoff: float, totals: dict[str, int]) -> bool:
    """Remove one ownerless media *directory* unless something in it changed
    after *cutoff*, counting into *totals*. True when it went."""
    import logging

    from app.services import files_service

    logger = logging.getLogger(__name__)
    try:
        newest, size, files = files_service.tree_stats(directory)
        if newest > cutoff:
            return False
        files_service.remove_campaign_dir(directory)
    except (OSError, ValueError) as exc:
        totals["failed"] += 1
        logger.warning(
            "sweep_orphan_campaign_media: could not remove %s: %s", directory, exc
        )
        return False
    totals["removed"] += 1
    totals["bytes"] += size
    totals["files"] += files
    logger.info(
        "sweep_orphan_campaign_media: removed %s bytes=%d files=%d",
        directory,
        size,
        files,
    )
    return True


def _dirs_named_by_id(parent) -> dict:
    """``{id: directory}`` for the real directories in *parent* whose name is
    a UUID. Anything else there is not the sweep's to judge."""
    import uuid as _uuid

    found = {}
    try:
        entries = list(parent.iterdir())
    except OSError:
        return found  # no such directory yet
    for entry in entries:
        try:
            item_id = _uuid.UUID(entry.name)
        except ValueError:
            continue
        if not entry.is_symlink() and entry.is_dir():
            found[item_id] = entry
    return found


async def _ownerless_item_dirs(db, campaign_dirs: list) -> list:
    """The map and page-picture directories inside *campaign_dirs* that no row
    owns: what a purge could not remove. A row in the bin still owns its files.

    A table with no rows at all is not believed, for the reason an empty
    campaigns table is not: a restore loads one table at a time."""
    from sqlalchemy import select

    from app.models.lore_entry import LoreEntry
    from app.models.map import Map

    ownerless = []
    for folder, model in (("maps", Map), ("lore", LoreEntry)):
        found = [
            pair
            for directory in campaign_dirs
            if not (directory / folder).is_symlink()
            for pair in _dirs_named_by_id(directory / folder).items()
        ]
        if not found:
            continue
        owned = set((await db.execute(select(model.id))).scalars().all())
        if owned:
            ownerless += [path for item_id, path in found if item_id not in owned]
    return ownerless


async def _sweep_orphan_campaign_media_async(
    min_age_hours: float = ORPHAN_MEDIA_MIN_AGE_HOURS,
) -> dict[str, int]:
    """Separated for testing. Returns ``removed``, ``bytes``, ``files``,
    ``failed``."""
    import logging
    import time

    from sqlalchemy import select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.services import files_service
    from app.tasks import map_tiles

    logger = logging.getLogger(__name__)
    totals = {"removed": 0, "bytes": 0, "files": 0, "failed": 0}
    cutoff = time.time() - min_age_hours * 3600

    # Candidates first, from the disk alone.
    candidates: dict = {}
    for root in files_service.campaign_media_roots():
        for campaign_id, directory in _dirs_named_by_id(root).items():
            candidates.setdefault(campaign_id, []).append(directory)

    if candidates:
        # Trashed campaigns have a row too and are deliberately included: the
        # question is "is there a row", not "is it live".
        async with task_session() as db:
            existing = set(
                (
                    await db.execute(
                        select(Campaign.id).where(Campaign.id.in_(list(candidates)))
                    )
                )
                .scalars()
                .all()
            )
            # "No row" is only evidence when the table can be believed. An
            # empty one is what a database that is being restored, was just
            # replaced, or is the wrong one looks like, and from there every
            # campaign's files would read as nobody's. Nothing is removed
            # then: an orphan kept another day costs disk, and files removed
            # ahead of a restore cannot be had back.
            any_campaign = (
                await db.execute(select(Campaign.id).limit(1))
            ).first() is not None
            item_dirs = await _ownerless_item_dirs(
                db, [d for i in existing for d in candidates[i]]
            )

        if not any_campaign:
            logger.warning(
                "sweep_orphan_campaign_media: there are %d campaign media "
                "directories and no campaign rows at all; nothing was removed. "
                "If this server really has no campaigns, remove them by hand.",
                sum(len(d) for d in candidates.values()),
            )
            return totals

        for directory in item_dirs:
            _remove_old_media_dir(directory, cutoff, totals)
        for campaign_id, directories in candidates.items():
            if campaign_id in existing:
                continue
            # Every one is tried, so not a generator.
            gone = [_remove_old_media_dir(d, cutoff, totals) for d in directories]
            if not all(gone):
                continue  # something of this id is still in use: leave its state
            # The map walk's own state for this id, under the same age rule.
            state = map_tiles.import_walk_state_path(campaign_id)
            for path in (state, state.with_suffix(".lock")):
                try:
                    if (
                        path.is_file()
                        and not path.is_symlink()
                        and path.stat().st_mtime <= cutoff
                    ):
                        path.unlink()
                except OSError as exc:
                    logger.warning(
                        "sweep_orphan_campaign_media: could not remove %s: %s",
                        path,
                        exc,
                    )

    logger.info(
        "sweep_orphan_campaign_media: removed=%d bytes=%d files=%d failed=%d",
        totals["removed"],
        totals["bytes"],
        totals["files"],
        totals["failed"],
    )
    return totals
