"""Handouts between the table and Foundry, and "Previously on..." (#1382, D389, D390).

Three things, all through the paired world and the campaign's own socket:

* **A reveal goes to Foundry (D389).** When a shelf card is revealed to the
  players and the campaign's world is open, one ``show_journal`` command makes
  (or updates) a journal there whose page is the reveal's frozen ``title`` and
  ``player_text``, observable by the Foundry users linked to the members it was
  revealed to (everyone, for the table), and shows it to them. Taking the reveal
  back sets that ownership to none again.
* **A show in Foundry comes back (D389).** When the GM uses "Show players" on a
  journal or an image to everyone, the module reports it and, only while a
  session is in progress, it becomes a reveal row of that session.
* **"Previously on..." (D390).** When a session goes in progress with the world
  open, or the world opens while one is, one journal in the world is updated
  with the previous session's *approved* recap and shown to the players, once
  per session.

Nothing GM-only is read here: the reveal's player text, the approved recap, and
nothing else. The campaign is always the caller's, never the frame's.
"""

from __future__ import annotations

import html
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.foundry.text import clean_text
from app.models.campaign import CampaignMember
from app.models.foundry import FoundryCommand, FoundryUser, FoundryWorld
from app.models.session import Session
from app.models.shelf_reveal import (
    REVEAL_TARGET_FOUNDRY,
    REVEAL_TARGET_FROM_FOUNDRY,
    ShelfReveal,
)
from app.services import foundry_clock, foundry_push

logger = logging.getLogger(__name__)

KIND = "show_journal"
SOURCE_REVEAL = "shelf_reveal"
SOURCE_RECAP = "session_recap"
RECAP_TITLE = "Previously on…"
OWNER_NONE = 0
OWNER_OBSERVER = 2
FLAG_SCOPE = "quest-board"
NAME_MAX = 200
TEXT_MAX = 20000
IMAGE_URL_MAX = 500
ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
#: A handout that waits longer than this is dropped: it is only worth showing
#: while the table is looking.
SHOW_LIFETIME = timedelta(minutes=10)
MAX_INDEX = 3


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def text_to_html(text: str) -> str:
    """Plain text as paragraphs, escaped. The reveal's words are plain text."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    return "".join(
        "<p>" + html.escape(p, quote=False).replace("\n", "<br>") + "</p>"
        for p in paras
    )


async def _world(db: AsyncSession, campaign_id: uuid.UUID) -> FoundryWorld | None:
    return (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()


async def _open_world(
    db: AsyncSession, redis, campaign_id: uuid.UUID
) -> FoundryWorld | None:
    world = await _world(db, campaign_id)
    if world is None or not await foundry_push.holder_connected(redis, campaign_id):
        return None
    return world


def _link_of(payload: Any) -> str | None:
    try:
        return payload["document"]["flags"][FLAG_SCOPE]["link"]
    except (KeyError, TypeError):
        return None


async def _queue(
    db: AsyncSession,
    redis,
    world: FoundryWorld,
    *,
    source_type: str,
    source_id: uuid.UUID,
    name: str,
    html_text: str,
    default: int,
    users: dict[str, int],
    show: bool,
    show_users: list[str],
    revoke: bool = False,
    lifetime: timedelta = SHOW_LIFETIME,
    link_id: str | None = None,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> FoundryCommand:
    """Queue one ``show_journal`` for a source. A command for the same source
    that has not been sent is replaced by this one (the newest state wins); one
    already sent is left to finish, and this one waits behind it. Commits."""
    now = now or _utcnow()
    campaign_id = world.campaign_id
    # Whatever still waits for this source is stale.
    await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.source_type == source_type,
            FoundryCommand.source_id == source_id,
            FoundryCommand.status == "queued",
        )
        .values(status="cancelled", done_at=now)
        .execution_options(synchronize_session=False)
    )
    link = await foundry_push._link_for(
        db, world.id, source_type, source_id, 0, foundry_push.DOC_JOURNAL
    )
    in_flight = (
        (
            await db.execute(
                select(FoundryCommand).where(
                    FoundryCommand.campaign_id == campaign_id,
                    FoundryCommand.source_type == source_type,
                    FoundryCommand.source_id == source_id,
                    FoundryCommand.status == "sent",
                )
            )
        )
        .scalars()
        .all()
    )
    link_uuid = link.id if link is not None else None
    if link_uuid is None:
        for cmd in in_flight:
            found = _link_of(cmd.payload)
            if found:
                link_uuid = uuid.UUID(found)
    if link_uuid is None and link_id:
        link_uuid = uuid.UUID(link_id)
    link_uuid = link_uuid or uuid.uuid4()
    taken = {c.source_index for c in in_flight}
    index = next((i for i in range(MAX_INDEX + 1) if i not in taken), MAX_INDEX)
    payload: dict[str, Any] = {
        "document_type": foundry_push.DOC_JOURNAL,
        "document": {
            "name": name[:NAME_MAX] or "Untitled",
            "html": html_text,
            "ownership": {"default": default, "users": users},
            "flags": {FLAG_SCOPE: {"link": str(link_uuid)}},
        },
        "show": show,
        "show_users": show_users,
        "revoke": revoke,
    }
    if link is not None:
        payload["document_id"] = link.document_id
    command = FoundryCommand(
        campaign_id=campaign_id,
        kind=KIND,
        payload=payload,
        source_type=source_type,
        source_id=source_id,
        source_index=index,
        link_id=link.id if link is not None else None,
        label=name[:200] or "Untitled",
        status="queued",
        created_by_user_id=user_id,
        created_at=now,
        expires_at=now + lifetime,
    )
    db.add(command)
    await db.commit()
    await foundry_push.publish_nudge(redis, campaign_id)
    return command


# ── A reveal goes to Foundry ────────────────────────────────────────────────


async def reveal_observers(
    db: AsyncSession, campaign_id: uuid.UUID, reveal: ShelfReveal
) -> tuple[int, dict[str, int], list[str]] | None:
    """``(default, {foundry user id: level}, show_users)`` for the people the
    reveal was shown to. The table: every player observes, shown to all. A
    narrower audience: nobody by default and OBSERVER for the Foundry users
    linked to its members. None when it is narrower and no Foundry user is
    linked to any of them (nobody to show it to: it is not sent)."""
    if reveal.audience_kind == "table":
        return OWNER_OBSERVER, {}, []
    if reveal.audience_kind != "chosen":
        return None
    from app.services.audience_service import load_roster
    from app.services.handout_service import _reveal_audience

    roster = await load_roster(db, campaign_id)
    members = set(roster.members_of(_reveal_audience(reveal))) - set(roster.gm_ids)
    if not members:
        return None
    rows = (
        (
            await db.execute(
                select(FoundryUser.user_id)
                .join(
                    CampaignMember,
                    (CampaignMember.user_id == FoundryUser.member_user_id)
                    & (CampaignMember.campaign_id == FoundryUser.campaign_id),
                )
                .where(
                    FoundryUser.campaign_id == campaign_id,
                    FoundryUser.is_gm.is_(False),
                    FoundryUser.member_user_id.in_(members),
                )
            )
        )
        .scalars()
        .all()
    )
    ids = sorted({r for r in rows if ID_RE.match(r)})
    if not ids:
        return None
    return OWNER_NONE, {i: OWNER_OBSERVER for i in ids}, ids


async def send_reveal(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    reveal: ShelfReveal,
    *,
    user_id: uuid.UUID | None = None,
) -> bool:
    """Queue a reveal's journal for the campaign's open world. True when one is
    waiting for it. Quietly False with no world, a world that is not open, or
    nobody in Foundry to show it to. Never touches a reveal that has no words."""
    if not (reveal.player_text or "").strip() and not (reveal.title or "").strip():
        return False
    world = await _open_world(db, redis, campaign_id)
    if world is None:
        return False
    who = await reveal_observers(db, campaign_id, reveal)
    if who is None:
        return False
    default, users, show_users = who
    await _queue(
        db,
        redis,
        world,
        source_type=SOURCE_REVEAL,
        source_id=reveal.id,
        name=reveal.title,
        html_text=text_to_html(reveal.player_text),
        default=default,
        users=users,
        show=True,
        show_users=show_users,
        user_id=user_id,
    )
    return True


async def take_back_reveal(
    db: AsyncSession, redis, campaign_id: uuid.UUID, reveal: ShelfReveal
) -> bool:
    """A reveal was taken back: set its journal's ownership back to none. A
    command still waiting (never reached Foundry) is cancelled instead. True
    when there was a journal to hide or a command to cancel. Kept for as long
    as an ordinary command, because hiding is the one that must land."""
    if REVEAL_TARGET_FOUNDRY not in (reveal.targets or []):
        return False
    world = await _world(db, campaign_id)
    if world is None:
        return False
    shows = (
        (
            await db.execute(
                select(FoundryCommand)
                .where(
                    FoundryCommand.campaign_id == campaign_id,
                    FoundryCommand.source_type == SOURCE_REVEAL,
                    FoundryCommand.source_id == reveal.id,
                    or_(
                        FoundryCommand.status.in_(foundry_push.ACTIVE),
                        and_(
                            FoundryCommand.status == "failed",
                            FoundryCommand.error_code.in_(("no_answer", "expired")),
                        ),
                        # Sent, put back in the queue and cancelled there: the
                        # first send may still have made its journal.
                        and_(
                            FoundryCommand.status == "cancelled",
                            FoundryCommand.attempts > 0,
                        ),
                    ),
                )
                .order_by(FoundryCommand.created_at)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    # Read once the commands are held: an answer that arrived meanwhile has made
    # the link, and its command is no longer among them.
    link = await foundry_push._link_for(
        db, world.id, SOURCE_REVEAL, reveal.id, 0, foundry_push.DOC_JOURNAL
    )
    # One that went out may have made its journal, whatever became of the answer.
    went_out = [c for c in shows if c.status == "sent" or c.attempts > 0]
    if link is None and not went_out:
        # Nothing in Foundry, and nothing on its way: cancel what waits.
        waiting = [c for c in shows if c.status == "queued"]
        for cmd in waiting:
            cmd.status, cmd.done_at = "cancelled", _utcnow()
        await db.commit()
        return bool(waiting)
    await _queue(
        db,
        redis,
        world,
        source_type=SOURCE_REVEAL,
        source_id=reveal.id,
        name=reveal.title,
        html_text="",
        default=OWNER_NONE,
        users={},
        show=False,
        show_users=[],
        revoke=True,
        lifetime=foundry_push.COMMAND_LIFETIME,
        link_id=_link_of(went_out[-1].payload) if went_out else None,
    )
    return True


# ── A show in Foundry comes back ────────────────────────────────────────────


def validate_shown(data: Any) -> dict | None:
    """``{kind, title, text, image}`` from a ``handout_shown`` event, or None.
    The text is plain and cut; an image is kept only as an ``https:`` address
    (anything else, such as a path inside the world, is dropped: Quest Board
    cannot open it and never fetches it)."""
    if not isinstance(data, dict) or data.get("kind") not in ("journal", "image"):
        return None
    title = clean_text(data["title"] if isinstance(data.get("title"), str) else "")
    title = " ".join(title.split())[:NAME_MAX]
    if not title:
        return None
    text = data.get("text")
    text = clean_text(text if isinstance(text, str) else "").strip()[:TEXT_MAX]
    image = data.get("image")
    image = (
        image
        if isinstance(image, str)
        and re.match(r"^https://[^\s<>\"']+$", image)
        and len(image) <= IMAGE_URL_MAX
        else None
    )
    return {"kind": data["kind"], "title": title, "text": text, "image": image}


async def add_shown(
    db: AsyncSession, campaign_id: uuid.UUID, shown: dict, now: datetime | None = None
) -> ShelfReveal | None:
    """Add what the GM showed in Foundry to the session in progress, as a reveal
    row for the whole table. None, and nothing stored, when no session of the
    campaign is in progress. Commits."""
    from app.services import foundry_play

    session: Session | None = await foundry_play.playing_session(db, campaign_id)
    if session is None:
        return None
    words = shown["text"] or shown["image"] or ""
    reveal = ShelfReveal(
        session_id=session.id,
        title=shown["title"],
        player_text=words,
        targets=[REVEAL_TARGET_FROM_FOUNDRY],
        revealed_at=now or _utcnow(),
    )
    db.add(reveal)
    await db.commit()
    return reveal


# ── "Previously on..." ──────────────────────────────────────────────────────


async def recap_html(db: AsyncSession, session: Session) -> str | None:
    """The previous session's approved recap as journal HTML, or None. The same
    session the table's "Previously on" reads; but only an approved summary
    (D96), and as plain words (a journal has no wiki links)."""
    from app.services import shelf_service, wiki_links

    previous = await shelf_service._previous_played_session(db, session)
    if previous is None or previous.content_approved_at is None:
        return None
    words = wiki_links.plain_text((previous.summary or "").strip()).strip()
    if not words:
        return None
    return text_to_html(words[:TEXT_MAX])


async def maybe_queue_recap(
    db: AsyncSession, redis, campaign_id: uuid.UUID, *, now: datetime | None = None
) -> bool:
    """Queue "Previously on..." for the session in progress, when the world is
    open and there is an approved recap, once per session. One journal per
    campaign, updated each session (its link is the campaign's). True when it
    was queued."""
    now = now or _utcnow()
    from app.services import foundry_play

    session = await foundry_play.playing_session(db, campaign_id)
    if session is None:
        return False
    world = await _open_world(db, redis, campaign_id)
    if world is None:
        return False
    body = await recap_html(db, session)
    if body is None:
        return False
    # The stamp and the command are one commit: no recap means no stamp.
    if not await foundry_clock.mark_recap_queued(db, session.id, campaign_id, now):
        return False
    await _queue(
        db,
        redis,
        world,
        source_type=SOURCE_RECAP,
        source_id=campaign_id,
        name=RECAP_TITLE,
        html_text=body,
        default=OWNER_OBSERVER,
        users={},
        show=True,
        show_users=[],
        now=now,
    )
    return True
