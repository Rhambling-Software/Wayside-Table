"""The campaign timeline: sessions, milestones and wiki events in one list.

D47, ``IS-094``, ``IS-358``, ``IS-359`` — see ``app.schemas.timeline`` for what
the shape is and why. This module is how it is built. Four rules it lives by:

**One clock.** Every line has an ``at``, and every ``at`` is worked out the same
way: the thing's own date if it has one, else the time of the session it belongs
to, else when it was created. A milestone recorded against Session 13 with no
date of its own therefore sits against Session 13, which is what the drawing
shows and what a GM adding one expects — they picked a session, not a date.

**A player is never handed a ``gm`` wiki event.** The filtering is done here, by
the reader, through the same ``lore_service`` predicate the wiki itself uses.
This is the one part of the merge that is a leak rather than a bug if it is
wrong, and the surface is read by every member of the campaign.

**A generated milestone is carried, but never as something writable.** An NPC's
repeat appearance has no row behind it, so it gets an obviously synthetic id
and ``editable: false``. The milestones endpoint hands back the *session's* id
for these; doing the same here would put an id in an edit control that would
write to the wrong table if anything ever believed it.

**Sessions arrive as they are played.** ``proposed`` and ``confirmed`` sessions
are not on it — the drawing's empty state promises "it fills as sessions are
played" — and neither are cancelled ones, which are the record of an evening
that did not happen.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only, selectinload

from app.models.lore_entry import LoreEntry
from app.models.milestone import Milestone
from app.models.session import Session, SessionStatus
from app.schemas.timeline import (
    MILESTONE_MARKS,
    TIMELINE_KINDS,
    TimelineEntry,
    TimelineSource,
)
from app.services import (
    lore_service,
    milestone_service,
    wiki_audience,
    world_calendar_service,
)
from app.services.audience_service import load_roster
from app.services.home_service import first_sentence

#: Tie-break within one instant, so a reload never shuffles two lines that
#: happened at the same moment. A session comes before the milestones and wiki
#: events recorded against it: the evening is the thing, the rest are notes on
#: it.
_KIND_ORDER = {kind: i for i, kind in enumerate(TIMELINE_KINDS)}

#: The statuses that count as "played". A session on the timeline is one that
#: happened or is happening.
_PLAYED = (SessionStatus.completed, SessionStatus.in_progress)


def _utc(value: datetime) -> datetime:
    """Every ``at`` aware and in UTC, so one sort key can order the three kinds.

    Every column feeding this is ``timestamptz``, so this only ever bites on a
    row written before one of them was — but a naive datetime compared against
    an aware one raises, and a timeline that raises on one old row is worse
    than one that assumes UTC for it.
    """
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _mark(icon: str | None) -> str | None:
    """A milestone's icon, if the page has a glyph for it.

    Writes have been validated against :data:`MILESTONE_MARKS` since #729, but
    rows written before that may hold anything at all. An unknown mark reads as
    no mark rather than as a broken line.
    """
    return icon if icon in MILESTONE_MARKS else None


async def _sessions(
    db: AsyncSession, campaign_id: uuid.UUID, defn: dict | None = None
) -> tuple[list[TimelineEntry], dict[uuid.UUID, datetime], dict[uuid.UUID, int]]:
    """The played sessions, and every session's time and number for the others.

    The time map covers *all* of this campaign's sessions, not only the played
    ones: a milestone or a wiki event may point at a session that has not been
    played yet, and it should still be placed against it. It doubles as the
    campaign's own set of session ids, which is what keeps a
    ``session_id`` copied into a wiki event's JSON from another campaign out of
    the answer.
    """
    rows = (
        (
            await db.execute(
                select(Session)
                .options(
                    # Never the transcript: it is the largest column in the
                    # database and the timeline wants one sentence of the
                    # summary.
                    load_only(
                        Session.id,
                        Session.number,
                        Session.title,
                        Session.summary,
                        Session.status,
                        Session.confirmed_time,
                        Session.created_at,
                        Session.world_start,
                        Session.world_span_amount,
                        Session.world_span_unit,
                        Session.world_past_midnight,
                        Session.world_start_sort,
                        Session.world_end_sort,
                    )
                )
                .where(Session.campaign_id == campaign_id)
            )
        )
        .scalars()
        .all()
    )
    times = {s.id: _utc(s.confirmed_time or s.created_at) for s in rows}
    numbers = {s.id: s.number for s in rows}
    entries = []
    for s in rows:
        if s.status not in _PLAYED:
            continue
        view = world_calendar_service.session_view(defn, s)
        entries.append(
            TimelineEntry(
                kind="session",
                id=str(s.id),
                title=s.title,
                line=first_sentence(s.summary),
                session_id=s.id,
                at=times[s.id],
                editable=False,
                world_label=view["range"] if view else None,
                world_sort=float(s.world_start_sort)
                if view and s.world_start_sort is not None
                else None,
                world_end_sort=s.world_end_sort if view else None,
            )
        )
    return entries, times, numbers


async def _milestones(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_times: dict[uuid.UUID, datetime],
    *,
    is_gm: bool,
) -> list[TimelineEntry]:
    """Milestones, both the GM's own and the generated ones (``IS-359``)."""
    rows = (
        (
            await db.execute(
                select(Milestone).where(Milestone.campaign_id == campaign_id)
            )
        )
        .scalars()
        .all()
    )
    entries = [
        TimelineEntry(
            kind="milestone",
            id=str(m.id),
            title=m.title,
            line=m.description,
            session_id=m.session_id if m.session_id in session_times else None,
            # Its own date, else the evening it was recorded against, else when
            # it was written down.
            at=_utc(
                m.milestone_date or session_times.get(m.session_id) or m.created_at
            ),
            mark=_mark(m.icon),
            editable=is_gm,
        )
        for m in rows
    ]

    for reappearance in await milestone_service.list_reappearances(db, campaign_id):
        at = session_times.get(reappearance.session_id)
        if at is None:
            # An appearance against a session in another campaign cannot be
            # placed, and has no business being here anyway.
            continue
        entries.append(
            TimelineEntry(
                kind="milestone",
                # Deliberately not a UUID: there is no row to write back to.
                id=f"npc:{reappearance.npc_id}:{reappearance.session_id}",
                title=f"{reappearance.npc_name} reappeared",
                session_id=reappearance.session_id,
                at=at,
                editable=False,
            )
        )
    return entries


async def _wiki(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_times: dict[uuid.UUID, datetime],
    *,
    is_gm: bool,
    viewer_user_id: uuid.UUID,
    defn: dict | None = None,
) -> list[TimelineEntry]:
    """The wiki's own timeline events, filtered to what this reader may see."""
    entries_with_events = (
        (
            await db.execute(
                select(LoreEntry)
                .options(
                    # The body is up to 100 000 characters and the timeline
                    # never reads it.
                    load_only(
                        LoreEntry.id,
                        LoreEntry.title,
                        LoreEntry.entry_type,
                        LoreEntry.timeline_events,
                        LoreEntry.created_at,
                        LoreEntry.proposed_by_bot,
                        LoreEntry.audience_kind,
                        LoreEntry.audience_user_id,
                        LoreEntry.audience_party_id,
                        LoreEntry.player_title,
                        LoreEntry.identified_at,
                    ),
                    selectinload(LoreEntry.owners),
                    selectinload(LoreEntry.audience_people),
                )
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    # Trashed entries are invisible everywhere but the trash
                    # (#408), and so is everything hanging off them.
                    LoreEntry.deleted_at.is_(None),
                    func.jsonb_array_length(LoreEntry.timeline_events) > 0,
                )
            )
        )
        .scalars()
        .all()
    )

    # The page's audience first (lane 8): a page this reader can't see adds
    # nothing, not even its title; then each row's own audience.
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(viewer_user_id)
    lines: list[TimelineEntry] = []
    for entry in entries_with_events:
        visible = lore_service.visible_timeline_events(entry, viewer)
        if not visible:
            continue
        source = TimelineSource(
            entry_id=entry.id,
            entry_title=wiki_audience.title_for(entry, viewer),
            chapter=lore_service.chapter_for(entry.entry_type),
        )
        for index, event in enumerate(visible):
            session_id = _event_session_id(event, session_times)
            details = str(event.get("details") or "").strip()
            world = world_calendar_service.event_world(defn, event)
            lines.append(
                TimelineEntry(
                    kind="wiki",
                    # Its id is only unique within its entry — and is optional,
                    # so an event written without one falls back to its place
                    # in the list.
                    id=f"{entry.id}:{event.get('id') or index}",
                    # A row with no words of its own takes its page's name,
                    # as this reader knows it (#877).
                    title=str(event.get("title") or "").strip() or source.entry_title,
                    line=details or None,
                    session_id=session_id,
                    at=_utc(session_times.get(session_id) or entry.created_at),
                    # Edited on its entry's own page, never here.
                    editable=False,
                    source=source,
                    world_label=world["label"] if world else None,
                    world_sort=world["sort"] if world else None,
                    world_age=bool(world and world["age"]),
                )
            )
    return lines


def _event_session_id(
    event: dict, session_times: dict[uuid.UUID, datetime]
) -> uuid.UUID | None:
    """The session a wiki event hangs off, if it is one of this campaign's.

    ``session_id`` first, then ``start_session_id`` for an event that spans a
    stretch of the campaign — a span begins where it begins. Anything that is
    not a session of this campaign is dropped rather than echoed: the field is
    client-written JSON, and an id from somewhere else is at best noise.
    """
    for key in ("session_id", "start_session_id"):
        raw = event.get(key)
        if not raw:
            continue
        try:
            candidate = uuid.UUID(str(raw))
        except (ValueError, AttributeError, TypeError):
            continue
        if candidate in session_times:
            return candidate
    return None


async def get_timeline(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    viewer_user_id: uuid.UUID,
    is_gm: bool,
    kinds: tuple[str, ...] = TIMELINE_KINDS,
) -> list[TimelineEntry]:
    """The campaign's timeline, newest first, as *viewer_user_id* may read it."""
    defn = await world_calendar_service.get_definition(db, campaign_id)
    session_entries, session_times, session_numbers = await _sessions(
        db, campaign_id, defn
    )

    entries: list[TimelineEntry] = []
    if "session" in kinds:
        entries.extend(session_entries)
    if "milestone" in kinds:
        entries.extend(await _milestones(db, campaign_id, session_times, is_gm=is_gm))
    if "wiki" in kinds:
        entries.extend(
            await _wiki(
                db,
                campaign_id,
                session_times,
                is_gm=is_gm,
                viewer_user_id=viewer_user_id,
                defn=defn,
            )
        )

    # Every line that hangs off a session says which one (#760, D86) — the
    # session's own line, and a milestone or wiki event recorded against it.
    for entry in entries:
        if entry.session_id is not None:
            entry.session_number = session_numbers.get(entry.session_id)

    entries.sort(key=lambda e: (-e.at.timestamp(), _KIND_ORDER[e.kind], e.id))
    return entries
