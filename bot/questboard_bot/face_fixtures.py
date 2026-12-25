"""Every drawn post, built from invented examples (D164, O17).

One list, two readers:

* ``tests/test_faces.py`` pins each face — its tone, title, fields, footer and
  link — because the journeys cannot see Discord, so these are EXT-2's
  coverage.
* ``python -m questboard_bot.preview`` posts every one into a channel of the
  developer's own, so the owner can look at them in a real Discord client.

The fiction is lane 10's drawing (``lane8.html``, EXT-2): Session 14 of The
Amberwake Accord, run by Dana. Invented people only, never a real session's
content, and nothing here is ever read from a backend.

Each specimen carries the event ``extra`` it is built from and a ``render``
that turns an ``extra`` into a post, so a test can take the link away and see
the face still stand ("no public address", EXT-2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

import discord

from questboard_bot import faces

CAMPAIGN = "The Amberwake Accord"
GM = "Dana Whitlock"
SESSION_URL = "https://questboard.example/sessions/00000000-0000-0000-0000-000000000014"
HOME_URL = "https://questboard.example/dashboard"
#: A made-up snowflake: Discord draws it as "#unknown" unless the preview is
#: given a real voice channel with ``--voice-channel``.
VOICE_CHANNEL_ID = "100000000000000014"
#: Invented Discord ids for the nudge's mentions. The preview never pings.
PLAYER_IDS = ["100000000000000101", "100000000000000102"]

_A, _B, _C = "🇦", "🇧", "🇨"


@dataclass(frozen=True)
class Post:
    """What one post puts in the channel."""

    embed: discord.Embed | None = None
    content: str | None = None
    reactions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Specimen:
    """One drawn post: its coverage row, a caption, and how it is built."""

    key: str
    row: str
    caption: str
    extra: dict = field(default_factory=dict)
    render: Callable[[dict], Post] = lambda extra: Post()
    #: Whether this face carries the one link when the backend sends one.
    linked: bool = True

    def post(self, **overrides) -> Post:
        return self.render({**self.extra, **overrides})


def specimens(
    now: datetime | None = None, *, voice_channel_id: str = VOICE_CHANNEL_ID
) -> list[Specimen]:
    """Every post, as of *now* (so "in 3 days" reads right in the preview)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    session_at = (now + timedelta(days=3)).replace(hour=19, minute=0, second=0, microsecond=0)
    slot_b = session_at + timedelta(days=1, minutes=-30)
    slot_c = session_at + timedelta(days=5, hours=-6)
    iso = datetime.isoformat

    base = {
        "number": 14,
        "title": "The Amberwake Council",
        "campaign_name": CAMPAIGN,
        "session_url": SESSION_URL,
    }
    voiced = {**base, "voice_channel_id": voice_channel_id}
    slots = [(_A, session_at), (_B, slot_b), (_C, slot_c)]

    def poll_post(extra: dict) -> Post:
        return Post(faces.poll(extra, slots), reactions=(_A, _B, _C))

    def closed_post(extra: dict) -> Post:
        return Post(faces.closed_poll(faces.poll(extra, slots), extra))

    def label(extra: dict) -> str:
        return faces.recording_label(extra.get("number"), extra.get("title"))

    return [
        # ── A session, from proposed to played ──────────────────────────────
        Specimen(
            "proposed", "EX-019", "Proposed, with a poll",
            {**base, "closes_at": iso(now + timedelta(days=2))},
            poll_post,
        ),
        Specimen(
            "time-added", "EX-020", "A time was added",
            {**base, "change": "added", "added_by": GM},
            lambda e: Post(faces.time_added(e, _C, slot_c)),
        ),
        Specimen(
            "poll-closed", "EX-021", "The poll, once it is decided",
            {**base, "confirmed_time": iso(session_at)},
            closed_post,
        ),
        Specimen(
            "confirmed", "EX-022", "Confirmed",
            {**voiced, "confirmed_time": iso(session_at)},
            lambda e: Post(faces.confirmed(e), reactions=("✅", "❌", "❔")),
        ),
        Specimen(
            "confirmed-no-voice", "IS-456", "Confirmed, no voice channel set",
            {**base, "confirmed_time": iso(session_at)},
            lambda e: Post(faces.confirmed(e), reactions=("✅", "❌", "❔")),
        ),
        Specimen(
            "reminder", "EX-026", "A reminder",
            {
                **voiced,
                "confirmed_time": iso(session_at),
                "hours_until": 1,
                "rsvp": {"yes": ["Priya", "Tomás", GM], "maybe": ["Ines"], "no": []},
            },
            lambda e: Post(faces.reminder(e)),
        ),
        Specimen(
            "reminder-last-time", "EX-026", "The last reminder, with last time's recap",
            {
                **voiced,
                "confirmed_time": iso(session_at),
                "hours_until": 24,
                "rsvp": {"yes": ["Priya", "Tomás"], "maybe": [], "no": ["Ines"]},
                "recap_excerpt": (
                    "The party reached the council hall a day late and found the "
                    "ledger already open on the table."
                ),
                "open_threads": ["The missing ledger page", "Who paid the ferryman"],
            },
            lambda e: Post(faces.reminder(e)),
        ),
        Specimen(
            "nudge", "EX-027", "Nudging who has not voted",
            {
                **base,
                "discord_user_ids": PLAYER_IDS,
                "unlinked_names": ["Ines"],
                "nonresponder_count": 3,
                "closes_at": iso(now + timedelta(days=1)),
            },
            lambda e: Post(content=faces.vote_nudge(e)),
        ),
        Specimen(
            "cancelled", "EX-028", "Cancelled",
            {
                **base,
                "confirmed_time": iso(session_at),
                "cancelled_by": GM,
                "reason": "Half of us are ill. Next week instead.",
            },
            lambda e: Post(faces.cancelled(e)),
        ),
        Specimen(
            "played", "EX-029", "Played",
            {**base, "duration_s": 3 * 3600 + 40 * 60},
            lambda e: Post(faces.played(e, "awaiting_approval")),
        ),
        Specimen(
            "played-ask", "EX-029", "Played, asking for one star and one wish (#1255)",
            {
                **base,
                "stars_wishes": {
                    "url": HOME_URL,
                    "closes_at": iso(now + timedelta(hours=36)),
                    "gm_name": GM,
                },
            },
            lambda e: Post(faces.played(e, None)),
        ),
        Specimen(
            "short-handed", "EX-030", "Not enough people (the channel, only when no GM can be told by DM)",
            {**voiced, "confirmed_time": iso(session_at), "likely_attendance": 2, "quorum": 3},
            lambda e: Post(faces.at_risk(e)),
        ),
        Specimen(
            "audio-going", "EX-031", "Audio about to go (the channel, only when no GM can be told by DM)",
            {**base, "number": 6, "deletion_at": iso(now + timedelta(days=4)), "processing_failed": False},
            lambda e: Post(faces.audio_going(e)),
        ),
        # ── At the table and after it ───────────────────────────────────────
        Specimen(
            "revealed", "EX-032", "A card revealed",
            {
                **base,
                "title": "Odile Marsh",
                "player_text": (
                    "A Tidewatch surveyor on the coast road, carrying a warrant "
                    "dated three weeks from now."
                ),
            },
            lambda e: Post(faces.revealed(e)),
        ),
        Specimen(
            "handout", "D61", "A handout, shown to the table or DMed",
            {
                "title": "A torn letter",
                "campaign_name": CAMPAIGN,
                # A handout links to its wiki page, not a session, but every
                # golden specimen shares one URL constant (SESSION_URL) so
                # the link is pinned the same way for all of them.
                "url": SESSION_URL,
            },
            lambda e: Post(faces.handout(e)),
        ),
        Specimen(
            "approved", "EX-035", "Approved",
            {
                **base,
                "approved_by": GM,
                "summary": (
                    "The party reached Kettlebridge, had the split-key mark read, and "
                    "learned the twelve landings are old Company moorings. Odile Marsh "
                    "followed them in."
                ),
            },
            lambda e: Post(faces.approved(e)),
        ),
        Specimen(
            "votes-so-far", "EX-037", "The count so far",
            {**base},
            lambda e: Post(
                faces.vote_counts(e, [(_A, session_at, 4, 0), (_B, slot_b, 2, 1), (_C, slot_c, 3, 0)])
            ),
            linked=False,
        ),
        Specimen(
            "connected", "EX-036", "Checking the connection",
            {"sent_by": GM, "campaign_name": CAMPAIGN},
            lambda e: Post(faces.connected(e)),
            linked=False,
        ),
        Specimen(
            "welcome", "EX-017", "Joining a server",
            {},
            lambda e: Post(faces.welcome(123456789012345678)),
            linked=False,
        ),
        # ── Recording ───────────────────────────────────────────────────────
        Specimen(
            "recording", "EX-010", "The recording announcement",
            {**base},
            lambda e: Post(faces.recording_started(label(e), f"<#{voice_channel_id}>", GM)),
            linked=False,
        ),
        Specimen(
            "test-started", "IS-447", "Test the bot: the announcement",
            {"campaign_name": CAMPAIGN},
            lambda e: Post(faces.test_started(GM, CAMPAIGN, f"<#{voice_channel_id}>", 30)),
            linked=False,
        ),
        Specimen(
            "test-finished", "IS-448", "Test the bot: afterwards",
            {"campaign_name": CAMPAIGN},
            lambda e: Post(faces.test_finished(GM, CAMPAIGN)),
            linked=False,
        ),
        Specimen(
            "saved", "EX-014", "Handed over",
            {**base},
            lambda e: Post(faces.recording_saved(label(e), 5, 3 * 3600 + 40 * 60)),
            linked=False,
        ),
        Specimen(
            "keys-late", "#1502", "Not hearing the voice channel yet",
            {**base},
            lambda e: Post(faces.cannot_hear_yet(label(e))),
            linked=False,
        ),
        Specimen(
            "audio-trouble", "#1502", "The audio stopped decoding",
            {**base},
            lambda e: Post(faces.audio_trouble(label(e))),
            linked=False,
        ),
        Specimen(
            "not-saving", "#1614", "The disk refuses the audio",
            {**base},
            lambda e: Post(faces.audio_not_saving(label(e))),
            linked=False,
        ),
        Specimen(
            "rejoined", "#1614", "Back in the voice channel after a network drop",
            {**base},
            lambda e: Post(faces.recording_rejoined(label(e), 130.0)),
            linked=False,
        ),
        Specimen(
            "cut-off", "#1614", "Disconnected from the voice channel",
            {**base},
            lambda e: Post(faces.recording_cut_off(label(e))),
            linked=False,
        ),
        Specimen(
            "saved-damaged", "#1492", "Handed over, but the audio didn't decode",
            {**base},
            lambda e: Post(
                faces.recording_saved(label(e), 5, 3 * 3600 + 40 * 60, damaged=[GM])
            ),
            linked=False,
        ),
        Specimen(
            "limit", "EX-013", "Stopped at the limit",
            {**base},
            lambda e: Post(faces.limit_reached(label(e), 6)),
            linked=False,
        ),
        Specimen(
            "nothing-recorded", "EX-014", "Nothing captured",
            {**base},
            lambda e: Post(faces.nothing_recorded(label(e))),
            linked=False,
        ),
        Specimen(
            "not-sent-again", "EX-014", "Already transcribed",
            {**base, "number": 13},
            lambda e: Post(faces.not_sent_again(label(e), e.get("session_url"))),
        ),
        Specimen(
            "kept-not-sent", "EX-014", "Wayside Table unreachable",
            {**base},
            lambda e: Post(faces.kept_not_sent(label(e))),
            linked=False,
        ),
        Specimen(
            "recording-problem", "EX-014", "Something went wrong",
            {**base},
            lambda e: Post(
                faces.recording_problem(
                    label(e), "A GM can retry processing from the session's page in Wayside Table."
                )
            ),
            linked=False,
        ),
        Specimen(
            "recovered", "EX-015", "After a restart: recovered",
            {**base},
            lambda e: Post(faces.recovered(label(e))),
            linked=False,
        ),
        Specimen(
            "recovered-not-sent", "EX-015", "After a restart: kept, not yet sent",
            {**base},
            lambda e: Post(faces.recovered_not_sent(label(e))),
            linked=False,
        ),
        Specimen(
            "nothing-to-recover", "EX-015", "After a restart: nothing to recover",
            {**base},
            lambda e: Post(faces.nothing_to_recover(label(e))),
            linked=False,
        ),
        # ── By direct message (EXT-4) ───────────────────────────────────────
        Specimen(
            "dm", "IS-167", "A notification, by DM",
            {
                "line": "Session 14 is on",
                "campaign_name": CAMPAIGN,
                "when": iso(session_at),
                "voice_channel_id": voice_channel_id,
                "url": SESSION_URL,
            },
            lambda e: Post(faces.notification_dm(e)),
        ),
    ]


def without_links(extra: dict) -> dict:
    """*extra* as an instance with no public address sends it: no links, and
    no star-and-wish ask, which the backend makes only with somewhere to
    answer it (#1255)."""
    gone = ("session_url", "campaign_url", "url", "stars_wishes")
    return {k: v for k, v in extra.items() if k not in gone}
