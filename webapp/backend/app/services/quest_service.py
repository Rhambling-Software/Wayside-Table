"""Quests as pages (lane 8 PR 4, #734, §3.7).

A quest is a :class:`~app.models.lore_entry.LoreEntry` of kind ``quest`` with
one :class:`~app.models.quest.QuestDetails` row. Every other reader of "the
quests" goes through here, so "quest" means one thing everywhere: the bot's
``/quests`` (:mod:`app.routers.bot`), the pre-session reminder's open threads
(:mod:`app.tasks.reminder_tasks`), Prep's context
(:mod:`app.services.generation_service`), the shelf's open loops
(:mod:`app.services.shelf_service`), and the wiki's own quest log.

Replaces the old ``plot_threads``-backed routes (``GET/POST/PATCH/DELETE
.../planning/threads`` and ``GET .../quests``), removed by this PR — a quest's
audience (D166) does what ``player_visible`` did, and a GM's private truth is
a ``:::gm`` block in the body rather than a separate ``notes`` column.

**Every body read goes through** :mod:`app.services.wiki_text`. This module
never puts a page's stored ``body`` on anything it returns: the one place
that needs the GM's own view of it, :func:`gm_open_quests_context`, renders it
before handing back a plain string, so nothing built on top of this module can
forward a GM block by accident.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case as sa_case
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import AUDIENCE_GM
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails
from app.services import wiki_audience, wiki_text
from app.services.audience_service import Viewer

#: Not yet resolved one way or another (IS-104's status list).
OPEN_STATUSES = (QuestStatus.rumored, QuestStatus.active)
CLOSED_STATUSES = (QuestStatus.completed, QuestStatus.failed, QuestStatus.abandoned)


def _closed_last():
    """Open quests (rumoured, active) before closed ones, then by age — the
    same order the old ``plot_threads`` routes gave."""
    return sa_case((QuestDetails.status.in_(CLOSED_STATUSES), 1), else_=0)


@dataclass(frozen=True)
class QuestPage:
    """One quest, as a caller outside the GM's own tools needs it. No
    ``body``: a page's stored text is never handed out raw (see the module
    docstring)."""

    id: uuid.UUID
    title: str
    status: QuestStatus
    summary: str | None
    audience_kind: str
    started_session_id: uuid.UUID | None
    resolved_session_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    LoreEntry.id,
    LoreEntry.title,
    QuestDetails.status,
    LoreEntry.summary,
    LoreEntry.audience_kind,
    QuestDetails.started_session_id,
    QuestDetails.ended_session_id,
    LoreEntry.created_at,
    LoreEntry.updated_at,
)


def _page(row) -> QuestPage:
    return QuestPage(
        id=row.id,
        title=row.title,
        status=row.status,
        summary=row.summary,
        audience_kind=row.audience_kind,
        started_session_id=row.started_session_id,
        resolved_session_id=row.ended_session_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _base_query():
    return (
        select(*_COLUMNS)
        .select_from(LoreEntry)
        .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
        .where(LoreEntry.entry_type == LoreType.quest, LoreEntry.deleted_at.is_(None))
    )


async def create_quest(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    title: str,
    notes: str | None = None,
    player_summary: str | None = None,
    status: QuestStatus = QuestStatus.active,
    audience_kind: str = AUDIENCE_GM,
    created_by: uuid.UUID | None = None,
    posted_by_user_id: uuid.UUID | None = None,
) -> LoreEntry:
    """A new quest page. *notes* becomes a ``:::gm`` block at the top of the
    body (as lane 8 PR 1 moved every other GM note); *player_summary* is the
    page's summary. D166: a page written by hand starts at ``table``, one
    made from a Prep tool at ``gm`` — callers choose *audience_kind*, and a
    quick add that says nothing keeps this function's own default, ``gm``,
    matching what the old Quests drawer's quick add did (``player_visible:
    false``)."""
    body = ""
    notes = (notes or "").strip()
    if notes:
        body = f":::gm\n{wiki_text.escape_markers(notes)}\n:::"
    entry = LoreEntry(
        campaign_id=campaign_id,
        entry_type=LoreType.quest,
        title=title,
        body=body,
        summary=player_summary,
        audience_kind=audience_kind,
        created_by=created_by,
    )
    db.add(entry)
    await db.flush()
    db.add(
        QuestDetails(
            lore_entry_id=entry.id,
            status=status,
            posted_by_user_id=posted_by_user_id,
        )
    )
    await db.flush()
    return entry


async def list_quests_for_viewer(
    db: AsyncSession, campaign_id: uuid.UUID, viewer: Viewer
) -> list[QuestPage]:
    """Every quest *viewer*'s audience lets them see (D166/D167), open
    quests first — the wiki's own quest log, and the player-facing replacement
    for the old ``GET .../quests``."""
    rows = await db.execute(
        _base_query()
        .where(
            LoreEntry.campaign_id == campaign_id,
            wiki_audience.sql_page_visible(viewer),
        )
        .order_by(_closed_last(), LoreEntry.created_at, LoreEntry.id)
    )
    return [_page(r) for r in rows]


async def list_open_quests(db: AsyncSession, campaign_id: uuid.UUID) -> list[QuestPage]:
    """Every open (rumoured or active) quest, the GM's own view — for the
    shelf's open loops (a GM-only board; §3.9 of the survey). Carries no
    body: the shelf never showed a quest's notes, only its title and status."""
    rows = await db.execute(
        _base_query()
        .where(
            LoreEntry.campaign_id == campaign_id,
            QuestDetails.status.in_(OPEN_STATUSES),
        )
        .order_by(LoreEntry.updated_at.desc())
    )
    return [_page(r) for r in rows]


async def list_open_quest_titles(
    db: AsyncSession, campaign_id: uuid.UUID, *, limit: int = 5
) -> list[str]:
    """Open quest titles the whole table may read — the pre-session
    reminder's "open threads" (never a GM-only quest, since the reminder
    posts to the players' Discord channel)."""
    rows = await db.execute(
        select(LoreEntry.title)
        .select_from(LoreEntry)
        .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
        .where(
            LoreEntry.entry_type == LoreType.quest,
            LoreEntry.deleted_at.is_(None),
            LoreEntry.campaign_id == campaign_id,
            wiki_audience.sql_table_pages(),
            QuestDetails.status.in_(OPEN_STATUSES),
        )
        .order_by(LoreEntry.updated_at.desc())
        .limit(limit)
    )
    return [r[0] for r in rows]


async def gm_open_quests_context(
    db: AsyncSession, campaign_id: uuid.UUID, *, body_chars: int = 400
) -> str:
    """A text block of the campaign's open quests for Prep's context
    (:func:`app.services.generation_service.threads_context`) — the one place
    this module reads a page's stored text, and only the GM's own view of it
    (``wiki_text.GM_VIEWER``), truncated and stripped of marker lines before
    it goes anywhere near a prompt."""
    rows = await db.execute(
        select(LoreEntry, QuestDetails.status)
        .select_from(LoreEntry)
        .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
        .where(
            LoreEntry.entry_type == LoreType.quest,
            LoreEntry.deleted_at.is_(None),
            LoreEntry.campaign_id == campaign_id,
            QuestDetails.status.in_(OPEN_STATUSES),
        )
        .order_by(LoreEntry.updated_at.desc())
    )
    lines = []
    for entry, status in rows:
        status_value = status.value if hasattr(status, "value") else str(status)
        line = f"- [{status_value}] {entry.title}"
        # The GM's own Prep tool: a GM reads every block (test_body_readers.py).
        text = wiki_text.strip_markers(
            wiki_text.render_for(entry.body, wiki_text.GM_VIEWER)
        ).strip()
        if text:
            line += f": {text[:body_chars]}"
        lines.append(line)
    if not lines:
        return ""
    return "Open quests:\n" + "\n".join(lines)


@dataclass(frozen=True)
class BotQuest:
    title: str
    status: QuestStatus
    player_summary: str | None


async def list_active_table_quests_for_guild(
    db: AsyncSession, guild_id: str
) -> list[BotQuest]:
    """Active, table-audience quests for a guild's campaign(s) — the bot's
    ``/quests`` (#115). Same shape as before the move: title, status, the
    page's summary. Never a GM-only quest."""
    rows = await db.execute(
        select(LoreEntry.title, QuestDetails.status, LoreEntry.summary)
        .select_from(LoreEntry)
        .join(QuestDetails, QuestDetails.lore_entry_id == LoreEntry.id)
        .join(Campaign, Campaign.id == LoreEntry.campaign_id)
        .where(
            LoreEntry.entry_type == LoreType.quest,
            LoreEntry.deleted_at.is_(None),
            Campaign.guild_id == guild_id,
            wiki_audience.sql_table_pages(),
            QuestDetails.status == QuestStatus.active,
        )
        .order_by(LoreEntry.created_at.asc(), LoreEntry.id.asc())
    )
    return [BotQuest(title=t, status=s, player_summary=p) for t, s, p in rows]
