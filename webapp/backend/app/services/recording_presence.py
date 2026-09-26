"""What the backend adds to the bot's recording status (lane 5, #731).

The bot publishes a status for its guild — who it has heard, who is in the
channel, and which session it is recording — and the GM's recording panel and
Table mode's bar read it through ``GET /sessions/{id}/record/live`` and the
``/record/stream`` SSE. Two things the drawing says are not in it, and both are
facts the backend already has, so the bot is not touched (no contract change):

* ``here`` — "4 of 5 here" (D120): how many of the campaign's players are in
  the voice channel, out of how many players it has. Discord ids are matched to
  members through **verified** Discord links. Only while *this* session is
  being recorded, and absent — never "0 of 5" — when not recording or when no
  player has a linked account, because then there is nothing to count with.
* ``other`` — "Already recording Hollow & Ash" (SE-033): when the bot is busy
  with a different session in the same Discord server, which one, and whose
  campaign it is. Two campaigns that share a server share its one bot, so this
  names another campaign's session to this GM. That is what the drawing draws;
  nothing more than its number, title, campaign name and owner is given, and
  never its id, which this GM may have no right to open.

**A test of the bot is never this session** (D124). Its status carries
``test_id`` and no ``session_id``; ``other`` then says who is testing and for
which campaign (``other.test``), and nobody is counted "here".

**Who counts as in the channel.** The payload has two lists: ``speakers``,
everyone the bot has captured audio from during this recording, and
``uncaptured_members``, everyone in the channel it has not heard yet. A speaker
carries ``in_channel`` (#731): ``false`` once they have left, and they are not
counted. A speaker without the key — an older bot, or one whose voice client
was mid-reconnect — is counted, which errs towards "here" rather than telling
the table everyone walked out.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session
from app.models.user import User


@dataclass(frozen=True)
class Roster:
    """A campaign's players, and the Discord ids of those with a verified link.

    Loaded once per request, or once per SSE stream before it lets go of its
    database connection (#96).
    """

    players_total: int
    player_by_discord_id: dict[str, uuid.UUID] = field(default_factory=dict)


async def load_roster(db: AsyncSession, campaign_id: uuid.UUID) -> Roster:
    players = list(
        (
            await db.scalars(
                select(CampaignMember.user_id).where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.role == MemberRole.player,
                )
            )
        ).all()
    )
    if not players:
        return Roster(players_total=0)
    links = (
        await db.execute(
            select(PlatformLink.platform_user_id, PlatformLink.user_id).where(
                PlatformLink.platform == PlatformType.discord,
                PlatformLink.user_id.in_(players),
                PlatformLink.verified_at.is_not(None),
            )
        )
    ).all()
    return Roster(
        players_total=len(players),
        player_by_discord_id={
            str(discord_id): user_id for discord_id, user_id in links
        },
    )


def _is_this_session(payload: dict, session_id: uuid.UUID) -> bool:
    return bool(payload.get("active")) and str(payload.get("session_id")) == str(
        session_id
    )


def _discord_ids_present(payload: dict) -> set[str]:
    present: set[str] = set()
    for speaker in payload.get("speakers") or []:
        if not isinstance(speaker, dict) or speaker.get("in_channel") is False:
            continue
        if speaker.get("user_id") is not None:
            present.add(str(speaker["user_id"]))
    for member in payload.get("uncaptured_members") or []:
        if isinstance(member, dict) and member.get("user_id") is not None:
            present.add(str(member["user_id"]))
    return present


def here(payload: dict, session_id: uuid.UUID, roster: Roster) -> dict | None:
    """``{"players_present", "players_total"}``, or None when there is nothing
    honest to say (see the module docstring)."""
    if not _is_this_session(payload, session_id):
        return None
    if roster.players_total == 0 or not roster.player_by_discord_id:
        return None
    present = {
        roster.player_by_discord_id[discord_id]
        for discord_id in _discord_ids_present(payload)
        if discord_id in roster.player_by_discord_id
    }
    return {"players_present": len(present), "players_total": roster.players_total}


def is_other_session(payload: dict, session_id: uuid.UUID) -> bool:
    """Whether the bot is recording, but not this session."""
    return bool(payload.get("active")) and str(payload.get("session_id")) != str(
        session_id
    )


def is_test(payload: dict) -> bool:
    """Whether the bot is running Test the bot (D124) rather than a session.

    A test's status carries ``test_id`` and no ``session_id``, so it is never
    *this* session and never counts anyone "here"; it is always ``other``.
    """
    return bool(payload.get("active")) and bool(payload.get("test_id"))


def test_other(payload: dict) -> dict:
    """``other`` for a test: "Dana is testing the bot for The Amberwake Accord".

    The name and campaign are the ones the backend gave the bot when it asked
    for the test, so nothing is looked up. ``title`` and ``number`` stay empty
    — a test is not a session.
    """
    return {
        "number": None,
        "title": None,
        "campaign_name": payload.get("campaign_name"),
        "owner_name": None,
        "test": {
            "started_by": payload.get("started_by"),
            "campaign_name": payload.get("campaign_name"),
        },
    }


def bare_other(payload: dict) -> dict:
    """``other`` from the bot's payload alone: only the title it announced."""
    if is_test(payload):
        return test_other(payload)
    return {
        "number": None,
        "title": payload.get("session_title"),
        "campaign_name": None,
        "owner_name": None,
    }


async def describe_other(db: AsyncSession, payload: dict) -> dict:
    """The session the bot is recording instead: its number, title, campaign
    name and owner's name. Falls back to :func:`bare_other` when the session
    cannot be found (an id the bot was given that is not ours)."""
    other = bare_other(payload)
    if is_test(payload):
        return other
    try:
        other_id = uuid.UUID(str(payload.get("session_id")))
    except (TypeError, ValueError):
        return other
    row = (
        await db.execute(
            select(Session.number, Session.title, Campaign.name, User)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .join(User, User.id == Campaign.owner_id)
            .where(Session.id == other_id)
        )
    ).first()
    if row is None:
        return other
    number, title, campaign_name, owner = row
    return {
        "number": number,
        "title": title,
        "campaign_name": campaign_name,
        "owner_name": owner.effective_display_name,
    }


async def describe_other_detached(payload: dict) -> dict:
    """:func:`describe_other` on a connection of its own, for the SSE stream,
    which has given its request's connection back before it starts (#96).
    Opened for one query and closed, only when the other session changes.
    ``task_session`` rather than the pool: nothing in ``app/`` outside the
    entry points takes a pooled session (test_task_session_hygiene, #814).
    """
    from app import database

    async with database.task_session() as db:
        return await describe_other(db, payload)


def enrich(payload: dict, session_id: uuid.UUID, roster: Roster) -> dict:
    """The payload with ``here`` added when it applies. A copy: the bot's own
    payload is what the memo in ``bot_pubsub`` keeps, and it stays the bot's."""
    out = dict(payload)
    presence = here(payload, session_id, roster)
    if presence is not None:
        out["here"] = presence
    return out
