"""What every Discord post needs to know about its session (lane 10, EXT-2).

Since lane 10 every post the bot makes has one shape: the kind first, then the
session **by number** ("On: Session 14"), with **Where** — the campaign's voice
channel (D159) — among the facts. Those two travel in each bot event's
``extra`` as ``number`` and ``voice_channel_id``, and this module is the one
place that says how they are read, so no event can name a session differently
from the next.

All additive on the event stream (lane 10 survey §3.7): an older bot ignores
keys it does not know, and every face renders without them. Nothing here reads
or sends campaign content — a number, a channel id, people's names as the
campaign already shows them — except a one-shot's premise (:func:`premise_facts`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession


def session_facts(session, campaign) -> dict:
    """``{"number": 14, "title": "…", "voice_channel_id": "…"}`` for ``extra``.

    A key is left out when there is nothing true to say: no voice channel set
    means no Where line on the post, rather than a wrong one (IS-456).
    """
    facts: dict = {}
    # The session's own title, for the embed title ("Session 14 · The
    # Lantern Market", #1184). Only the stored title, stripped: a session with none
    # sends none, so the bot can trust that a ``title`` here is the real one
    # and never has to tell a placeholder ("Untitled Session", "Session 14")
    # from a name. Nothing else may put a placeholder under this key.
    title = str(getattr(session, "title", None) or "").strip()
    if title:
        facts["title"] = title
    number = getattr(session, "number", None)
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        facts["number"] = number
    voice = str(getattr(campaign, "voice_channel_id", None) or "").strip()
    if voice.isdigit():
        facts["voice_channel_id"] = voice
    # The campaign's IANA zone (#1167), so a post can say "20:00 CEST" beside
    # Discord's own local time. The bot resolves it and never prints the name;
    # one it cannot resolve, or none, leaves the post with Discord's time only.
    zone = str(getattr(campaign, "timezone", None) or "").strip()
    if zone:
        facts["timezone"] = zone
    return facts


#: The most of a one-shot's premise a post carries (a Discord field holds 1024).
PREMISE_MAX = 1000


def premise_facts(session, campaign) -> dict:
    """``{"premise": "…"}`` for a one-shot's first session (#1519): the
    campaign's description is its pitch, so the poll and the "On:" post carry
    it. A long campaign, a later session, or no description sends nothing.

    This is the one place a post carries campaign content: the description
    every member already reads on the campaign's page, posted to the
    campaign's own channel.
    """
    if not getattr(campaign, "is_one_shot", False):
        return {}
    number = getattr(session, "number", None)
    if isinstance(number, int) and not isinstance(number, bool) and number > 1:
        return {}
    text = str(getattr(campaign, "description", None) or "").strip()
    if not text:
        return {}
    if len(text) > PREMISE_MAX:
        text = text[: PREMISE_MAX - 1].rstrip() + "…"
    return {"premise": text}


def played_facts(session, campaign) -> dict:
    """:func:`session_facts` plus the recording's length, for "Played" (EX-029).

    ``recorded_seconds`` is what the bot reported at handoff; a session played
    without the bot has none, and the post then says nothing about length.
    """
    facts = session_facts(session, campaign)
    seconds = getattr(session, "recorded_seconds", None)
    if isinstance(seconds, int) and seconds > 0:
        facts["duration_s"] = seconds
    return facts


def display_name(user) -> str | None:
    """The name the campaign shows for *user* ("Dana"), or None."""
    if user is None:
        return None
    name = getattr(user, "display_name_override", None) or getattr(
        user, "display_name", None
    )
    name = str(name or "").strip()
    return name or None


def when_iso(value: datetime | None) -> str | None:
    """An aware UTC ISO string for a stored time, or None."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


async def rsvp_facts(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID
) -> dict:
    """``{"rsvp": {"yes": [...], "maybe": [...], "no": [...]}}`` for "Who's in".

    Names as the roster shows them, in joining order, from the one roster
    builder (``attendance_service.get_session_rsvps``) so the post cannot
    count the table differently from the session page. Someone who has not
    answered is in none of the lists: not answering is not "no".
    """
    from app.services import attendance_service

    roster = await attendance_service.get_session_rsvps(db, session_id, campaign_id)
    buckets: dict[str, list[str]] = {"yes": [], "maybe": [], "no": []}
    for entry in roster:
        if entry.status in buckets and entry.display_name:
            buckets[entry.status].append(entry.display_name)
    return {"rsvp": buckets}
