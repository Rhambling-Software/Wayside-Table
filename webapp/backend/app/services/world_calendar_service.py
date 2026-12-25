"""The in-world calendar, in the database (#126).

``app.services.world_calendar`` is the arithmetic and knows nothing of storage;
this module is where a campaign's calendar, its sessions' dates and its wiki
timeline events' dates meet it. The rules it keeps:

* **One calendar per campaign** (C1). Saving it checks every stored date
  against the change (C6, ``check_change``), refuses with the list of what
  uses a removed entry, and otherwise rewrites the dates for the entries' new
  positions (``remap_dates``) and recomputes every sort number, all in the
  caller's transaction.
* **A stored date is what the GM picked** (C4). The sort number beside it is
  derived, and is recomputed whenever the calendar is saved.
* **A cancelled session carries no dates** (C9).
* **Names of days are the GM's own text.** Nothing here turns them into markup.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from sqlalchemy.orm.attributes import flag_modified

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import Session, SessionStatus
from app.models.world_calendar import (
    SOURCE_COPIED,
    SOURCE_CUSTOM,
    SOURCE_FILE,
    WorldCalendar,
)
from app.schemas.world_calendar import CalendarDefinition
from app.services import world_calendar as engine
from app.services.world_calendar import CalendarError

#: The values a calendar's ``source`` may take besides a preset key.
SOURCES = (SOURCE_CUSTOM, SOURCE_FILE, SOURCE_COPIED)

PRESET_DESCRIPTIONS = {
    "twelve_thirty": "Twelve months of thirty days, numbered for you to rename.",
    "twelve_thirty_festivals": (
        "Twelve months of thirty days, five festival days between them, and a "
        "leap day every four years."
    ),
    "gregorian": "The real-world calendar, for modern, historical and science-fiction games.",
    "blank": "Start from nothing and build your own.",
}

#: The longest a named age's label may be (Q187 b).
AGE_LABEL_MAX = 60
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")
_DATE_KEYS = ("y", "m", "d", "precision", "about")


class CalendarBlocked(Exception):
    """A change the calendar's dates refuse (C6). ``result`` is the check."""

    def __init__(self, result: dict[str, Any]):
        super().__init__("calendar change refused")
        self.result = result


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


async def get_calendar(
    db: AsyncSession, campaign_id: uuid.UUID
) -> WorldCalendar | None:
    return await db.scalar(
        select(WorldCalendar).where(WorldCalendar.campaign_id == campaign_id)
    )


async def get_definition(db: AsyncSession, campaign_id: uuid.UUID) -> dict | None:
    """The campaign's calendar definition (a plain dict), or None."""
    return await db.scalar(
        select(WorldCalendar.definition).where(WorldCalendar.campaign_id == campaign_id)
    )


def validate_definition(raw: Any) -> dict:
    """The plain dict form of a definition, validated. Raises ``ValueError``."""
    return CalendarDefinition.model_validate(raw).model_dump(mode="json")


def clean_date(date: dict) -> dict:
    """Only the keys a stored date holds."""
    return {k: date[k] for k in _DATE_KEYS if k in date}


def presets() -> list[dict]:
    out = []
    for key in engine.PRESET_KEYS:
        d = engine.load_preset(key)
        out.append(
            {
                "key": key,
                "name": d.get("name") or "Blank calendar",
                "description": PRESET_DESCRIPTIONS.get(key, ""),
                "definition": validate_definition(d),
            }
        )
    return out


# ---------------------------------------------------------------------------
# A session's dates
# ---------------------------------------------------------------------------


def compute_sorts(
    defn: dict, start: dict, amount: int, unit: str, past_midnight: bool
) -> tuple[int, int]:
    """(start sort, end sort) of a session's range under ``defn``."""
    s, e = engine.session_range(defn, start, amount, unit, past_midnight)
    return engine.to_sort(defn, s), engine.to_sort(defn, e)


def clear_session_dates(session: Session) -> None:
    session.world_start = None
    session.world_span_amount = None
    session.world_span_unit = None
    session.world_past_midnight = False
    session.world_start_sort = None
    session.world_end_sort = None


def session_view(defn: dict | None, session: Session) -> dict | None:
    """A dated session's range as the pages draw it, or None.

    ``{"start", "end", "range", "moons"}``: both ends as day dates, the range
    as the calendar reads it, and each moon's phase on the start day.
    """
    if defn is None or not session.world_start:
        return None
    try:
        start, end = engine.session_range(
            defn,
            session.world_start,
            session.world_span_amount or 1,
            session.world_span_unit or "days",
            bool(session.world_past_midnight),
        )
        return {
            "start": start,
            "end": end,
            "range": engine.format_range(defn, start, end),
            "moons": engine.moon_phases(defn, start),
        }
    except CalendarError:
        # A row the calendar no longer reads is a missing range, not a page
        # that fails to open.
        return None


def apply_session_dates(
    session: Session, defn: dict | None, fields: dict[str, Any]
) -> None:
    """Apply the ``world_*`` fields of a session update (GM only, by the route).

    ``fields`` holds only what the request set. ``world_start: null`` clears
    every date of the session. A start with no span gets one day; a span with
    no start changes the span of the date the session already has. Raises
    ``ValueError`` (a ``CalendarError`` is one) for what the calendar refuses.
    """
    if not fields:
        return
    if "world_start" in fields and fields["world_start"] is None:
        clear_session_dates(session)
        return
    if session.status == SessionStatus.cancelled:
        raise ValueError("A cancelled session has no dates in the story.")
    if defn is None:
        raise ValueError("This campaign has no calendar yet. Set one up first.")

    start = fields.get("world_start") or session.world_start
    if start is None:
        raise ValueError("Pick the day the session started before saying how long.")
    start = clean_date(dict(start))
    start.setdefault("precision", "day")
    start.setdefault("about", False)
    if start["precision"] != "day":
        raise ValueError("A session starts on an exact day.")
    start["about"] = False

    unit = fields.get("world_span_unit") or session.world_span_unit or "days"
    amount = fields.get("world_span_amount") or session.world_span_amount or 1
    past = fields.get("world_past_midnight")
    if past is None:
        past = bool(session.world_past_midnight)
    if unit != "hours":
        past = False
    start_sort, end_sort = compute_sorts(defn, start, amount, unit, past)

    session.world_start = start
    session.world_span_amount = int(amount)
    session.world_span_unit = unit
    session.world_past_midnight = bool(past)
    session.world_start_sort = start_sort
    session.world_end_sort = end_sort


async def default_start_for(
    db: AsyncSession, defn: dict | None, session: Session
) -> dict | None:
    """Where an undated session most likely starts: the day the previous dated
    session ended (the dated, uncancelled one with the highest number below
    this one's), or None (Q185)."""
    if defn is None:
        return None
    end_sort = await db.scalar(
        select(Session.world_end_sort)
        .where(
            Session.campaign_id == session.campaign_id,
            Session.number < session.number,
            Session.world_end_sort.is_not(None),
            Session.status != SessionStatus.cancelled,
        )
        .order_by(Session.number.desc())
        .limit(1)
    )
    if end_sort is None:
        return None
    try:
        return engine.from_sort(defn, int(end_sort))
    except CalendarError:
        return None


async def range_label(db: AsyncSession, session: Session) -> str | None:
    """The session's range as the calendar reads it ("3–5 Mirtul, 1492 DR")."""
    if not session.world_start:
        return None
    defn = await get_definition(db, session.campaign_id)
    view = session_view(defn, session)
    return view["range"] if view else None


async def today(db: AsyncSession, campaign_id: uuid.UUID) -> dict | None:
    """The campaign's "today" in the story (C9): the end of the latest dated
    played session (highest number), as a label with the moons' phases."""
    defn = await get_definition(db, campaign_id)
    if defn is None:
        return None
    row = (
        await db.execute(
            select(Session)
            .options(
                load_only(
                    Session.id,
                    Session.number,
                    Session.status,
                    Session.world_start,
                    Session.world_span_amount,
                    Session.world_span_unit,
                    Session.world_past_midnight,
                )
            )
            .where(
                Session.campaign_id == campaign_id,
                Session.world_start.is_not(None),
                Session.status.in_(
                    (SessionStatus.completed, SessionStatus.in_progress)
                ),
            )
            .order_by(Session.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    view = session_view(defn, row)
    if view is None:
        return None
    end = view["end"]
    return {
        "label": engine.format_date(defn, end),
        "date": end,
        "moons": engine.moon_phases(defn, end),
        "session_number": row.number,
    }


# ---------------------------------------------------------------------------
# A timeline event's dates (C10)
# ---------------------------------------------------------------------------


def event_date(defn: dict, date: dict) -> dict:
    """A timeline event's ``world_date`` as stored: the date plus its sort."""
    clean = clean_date(dict(date))
    engine.validate_date(defn, clean)
    clean.setdefault("precision", "day")
    clean.setdefault("about", False)
    clean["sort"] = engine.to_sort(defn, clean)
    return clean


def age_label(raw: Any) -> str:
    """A named age's label: short plain text, never markup (Q187 b)."""
    if not isinstance(raw, str):
        raise ValueError("An age needs a label.")
    label = " ".join(_CONTROL.sub(" ", raw).split())
    if not label:
        raise ValueError("An age needs a label.")
    if len(label) > AGE_LABEL_MAX:
        raise ValueError(f"An age's label is at most {AGE_LABEL_MAX} characters.")
    return label


def event_world(defn: dict | None, event: dict) -> dict | None:
    """What the timeline read model says of an event's place in the story:
    ``{"label", "sort", "age"}``, or None for an undated one."""
    age = event.get("named_age")
    if isinstance(age, dict) and age.get("label") is not None:
        try:
            return {
                "label": age_label(age["label"]),
                "sort": float(age["sort"]),
                "age": True,
            }
        except (ValueError, KeyError, TypeError):
            return None
    wd = event.get("world_date")
    if isinstance(wd, dict) and defn is not None:
        try:
            return {
                "label": engine.format_date(defn, wd),
                "sort": float(engine.to_sort(defn, wd)),
                "age": False,
            }
        except (CalendarError, KeyError, TypeError):
            return None
    return None


# ---------------------------------------------------------------------------
# What uses the calendar, and changing it (C6)
# ---------------------------------------------------------------------------


@dataclass
class Use:
    kind: str  # "session" | "timeline"
    label: str
    date: dict
    session_id: uuid.UUID | None = None
    entry_id: uuid.UUID | None = None
    #: How to write the remapped date back.
    event_id: Any = None
    event_index: int | None = None
    extra: dict = field(default_factory=dict)


async def collect_uses(db: AsyncSession, campaign_id: uuid.UUID) -> list[Use]:
    """Every stored date of the campaign: sessions' start days and the wiki
    timeline events' dates. Pages in the bin and suggested pages count, so a
    restored page is still valid."""
    uses: list[Use] = []
    sessions = (
        await db.execute(
            select(Session.id, Session.number, Session.world_start).where(
                Session.campaign_id == campaign_id, Session.world_start.is_not(None)
            )
        )
    ).all()
    for sid, number, start in sessions:
        uses.append(
            Use(kind="session", label=f"Session {number}", date=start, session_id=sid)
        )
    entries = (
        await db.execute(
            select(LoreEntry)
            .options(
                load_only(
                    LoreEntry.id,
                    LoreEntry.title,
                    LoreEntry.updated_at,
                    LoreEntry.timeline_events,
                    LoreEntry.deleted_at,
                )
            )
            .where(LoreEntry.campaign_id == campaign_id)
        )
    ).scalars()
    for entry in entries:
        page = entry.title + (" (in the trash)" if entry.deleted_at else "")
        for i, ev in enumerate(entry.timeline_events or []):
            wd = ev.get("world_date") if isinstance(ev, dict) else None
            if isinstance(wd, dict):
                title = str(ev.get("title") or "").strip() or entry.title
                uses.append(
                    Use(
                        kind="timeline",
                        label=f"{page}: {title}",
                        date=wd,
                        entry_id=entry.id,
                        event_index=i,
                    )
                )
    return uses


def check(old_defn: dict | None, new_defn: dict, uses: list[Use]) -> dict:
    """C6's check over the campaign's dates. With no old calendar, nothing can
    be in use."""
    if old_defn is None or not uses:
        return {"invalid": [], "moved": 0, "in_use": len(uses), "uses": []}
    result = engine.check_change(old_defn, new_defn, [u.date for u in uses])
    by_id = {id(u.date): u for u in uses}
    refused = []
    for date, reason in zip(result["invalid"], result["reasons"]):
        u = by_id.get(id(date))
        if u is not None:
            refused.append((u, reason))
    return {
        "invalid": refused,
        "moved": result["moved"],
        "in_use": len(uses),
    }


def check_payload(result: dict) -> dict:
    """``check`` as the API's JSON."""
    invalid = [
        {
            "kind": u.kind,
            "label": u.label,
            "date": clean_date(u.date),
            "reason": reason,
            "session_id": u.session_id,
            "entry_id": u.entry_id,
        }
        for u, reason in result["invalid"]
    ]
    return {
        "can_save": not invalid,
        "invalid": invalid,
        "moved": result["moved"],
        "in_use": result["in_use"],
    }


async def check_change(
    db: AsyncSession, campaign_id: uuid.UUID, new_defn: dict
) -> dict:
    cal = await get_calendar(db, campaign_id)
    uses = await collect_uses(db, campaign_id) if cal else []
    return check_payload(check(cal.definition if cal else None, new_defn, uses))


STALE = "The calendar was changed since you opened it. Reload it and try again."


async def save_calendar(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    new_defn: dict,
    *,
    source: str,
    user_id: uuid.UUID | None,
    expected_revision: int | None = None,
) -> WorldCalendar:
    """Create or replace the campaign's calendar, moving every stored date with
    its entry. Flushes; the caller commits. Raises ``CalendarBlocked`` when a
    date would be left on something the new calendar no longer has, and
    ``ValueError`` for a stale revision or a bad ``source``."""
    if source not in SOURCES and source not in engine.PRESET_KEYS:
        raise ValueError(f"unknown calendar source '{source}'")
    opened = await get_calendar(db, campaign_id)
    # One save at a time, against the calendar as the one before left it: two
    # GMs saving at once both passed the revision check (#1651).
    await db.execute(
        select(Campaign.id)
        .where(Campaign.id == campaign_id)
        .with_for_update(key_share=True)
    )
    cal = await db.scalar(
        select(WorldCalendar)
        .where(WorldCalendar.campaign_id == campaign_id)
        .execution_options(populate_existing=True)
    )
    if (opened is None) != (cal is None):
        raise ValueError(STALE)
    if cal is None:
        cal = WorldCalendar(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            name=new_defn.get("name") or "",
            definition=new_defn,
            revision=1,
            source=source,
            updated_by_id=user_id,
        )
        db.add(cal)
        await db.flush()
        return cal

    if expected_revision is not None and expected_revision != cal.revision:
        raise ValueError(STALE)
    old_defn = cal.definition
    uses = await collect_uses(db, campaign_id)
    result = check(old_defn, new_defn, uses)
    if result["invalid"]:
        raise CalendarBlocked(check_payload(result))
    await _rewrite_dates(db, campaign_id, old_defn, new_defn, uses)
    cal.name = new_defn.get("name") or ""
    cal.definition = new_defn
    cal.revision = cal.revision + 1
    cal.source = source
    cal.updated_by_id = user_id
    await db.flush()
    return cal


async def _rewrite_dates(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    old_defn: dict,
    new_defn: dict,
    uses: list[Use],
) -> None:
    """Rewrite every stored date for the new calendar and recompute sorts."""
    remapped = engine.remap_dates(old_defn, new_defn, [u.date for u in uses])
    new_dates = {id(u): clean_date(d) for u, d in zip(uses, remapped)}

    # Sessions: the start day follows its entry; both sort numbers are redone.
    sessions = (
        await db.execute(
            select(Session)
            .options(
                # Never the transcript: only the dates are rewritten.
                load_only(
                    Session.id,
                    Session.updated_at,
                    Session.world_start,
                    Session.world_span_amount,
                    Session.world_span_unit,
                    Session.world_past_midnight,
                    Session.world_start_sort,
                    Session.world_end_sort,
                )
            )
            .where(Session.campaign_id == campaign_id, Session.world_start.is_not(None))
        )
    ).scalars()
    by_session = {u.session_id: new_dates[id(u)] for u in uses if u.kind == "session"}
    for s in sessions:
        start = by_session.get(s.id)
        if start is None:
            continue
        s.world_start = start
        s.world_start_sort, s.world_end_sort = compute_sorts(
            new_defn,
            start,
            s.world_span_amount or 1,
            s.world_span_unit or "days",
            bool(s.world_past_midnight),
        )
        # Not an edit of the session: its updated_at (the editors' concurrency
        # token) is written back as it was, so the column's onupdate stays out.
        flag_modified(s, "updated_at")

    # Wiki timeline events: the date follows its entry, with a fresh sort.
    by_entry: dict[uuid.UUID, dict[int, dict]] = {}
    for u in uses:
        if u.kind == "timeline":
            by_entry.setdefault(u.entry_id, {})[u.event_index] = new_dates[id(u)]
    for entry_id, changes in by_entry.items():
        entry = await db.get(
            LoreEntry,
            entry_id,
            options=[
                load_only(LoreEntry.id, LoreEntry.updated_at, LoreEntry.timeline_events)
            ],
        )
        events = [dict(e) if isinstance(e, dict) else e for e in entry.timeline_events]
        for index, date in changes.items():
            d = dict(date)
            d["sort"] = engine.to_sort(new_defn, d)
            events[index] = {**events[index], "world_date": d}
        entry.timeline_events = events
        # Not an edit of the page: leave its updated_at where it was.
        flag_modified(entry, "updated_at")

    await _rewrite_version_dates(db, campaign_id, old_defn, new_defn)


async def _rewrite_version_dates(
    db: AsyncSession, campaign_id: uuid.UUID, old_defn: dict, new_defn: dict | None
) -> None:
    """The same for the pages' old versions, so restoring one brings back the
    day it named (#1651).

    An old version never stops a calendar change. A date the new calendar can't
    hold, or any date when the calendar goes (``new_defn`` None), becomes a
    named age with the date's words, in its old place.
    """
    versions = (
        await db.execute(
            select(LoreEntryVersion.id, LoreEntryVersion.timeline_events)
            .join(LoreEntry, LoreEntry.id == LoreEntryVersion.lore_entry_id)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntryVersion.timeline_events.contains([{"world_date": {}}]),
            )
        )
    ).all()
    for version_id, events in versions:
        moved = [_moved_event(e, old_defn, new_defn) for e in events]
        if moved != events:
            await db.execute(
                update(LoreEntryVersion)
                .where(LoreEntryVersion.id == version_id)
                .values(timeline_events=moved)
            )


def _moved_event(event: Any, old_defn: dict, new_defn: dict | None) -> Any:
    """One old version's timeline event, with its date in the new calendar."""
    date = event.get("world_date") if isinstance(event, dict) else None
    if not isinstance(date, dict):
        return event
    if new_defn is not None:
        try:
            [d] = engine.remap_dates(old_defn, new_defn, [clean_date(date)])
            return {**event, "world_date": event_date(new_defn, d)}
        except (engine.CalendarError, ValueError):
            pass
    try:
        named = {
            "label": age_label(engine.format_date(old_defn, clean_date(date))),
            "sort": engine.to_sort(old_defn, clean_date(date)),
        }
    except (engine.CalendarError, ValueError):
        return event
    return {**{k: v for k, v in event.items() if k != "world_date"}, "named_age": named}


async def delete_calendar(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    """Remove the calendar once no date uses it. Returns False when a date does
    (nothing is deleted)."""
    cal = await get_calendar(db, campaign_id)
    if cal is None:
        return True
    if await collect_uses(db, campaign_id):
        return False
    await _rewrite_version_dates(db, campaign_id, cal.definition, None)
    await db.delete(cal)
    await db.flush()
    return True


async def fill_session_response(
    db: AsyncSession, response: Any, session: Session, *, is_gm: bool
) -> None:
    """Fill the calendar-derived fields of a ``SessionResponse`` (#126).

    The range, the last day and the moons' phases on the start day for a dated
    session; ``world_calendar`` for every session of a campaign with a
    calendar; and, for a GM looking at an undated session that can carry
    dates, the day the previous dated session ended (Q185).
    """
    defn = await get_definition(db, session.campaign_id)
    response.world_calendar = defn is not None
    if defn is None:
        return
    view = session_view(defn, session)
    if view is not None:
        response.world_end = view["end"]
        response.world_range = view["range"]
        response.world_moons = view["moons"]
    elif is_gm and session.status != SessionStatus.cancelled:
        response.world_default_start = await default_start_for(db, defn, session)


async def list_ranges(
    db: AsyncSession, campaign_id: uuid.UUID, sessions: list[Session]
) -> dict[uuid.UUID, str]:
    """{session id: range} for the dated sessions among ``sessions``."""
    if not any(s.world_start for s in sessions):
        return {}
    defn = await get_definition(db, campaign_id)
    if defn is None:
        return {}
    out = {}
    for s in sessions:
        view = session_view(defn, s)
        if view is not None:
            out[s.id] = view["range"]
    return out


def file_document(cal: WorldCalendar) -> dict:
    from app.schemas.world_calendar_api import FILE_FORMAT, FILE_VERSION

    return {
        "format": FILE_FORMAT,
        "version": FILE_VERSION,
        "definition": cal.definition,
    }
