"""The campaign timeline, in one response (#729, lane 3: CAMP-6).

D47 split Storyline into two parts: **the story**, which is chapters of
generated prose, and **the timeline** — "sessions, milestones and wiki events,
one line each, filterable". The three have existed separately for a long time
and have never been merged: ``Session`` rows, ``Milestone`` rows, and the
``timeline_events`` JSONB list hanging off each wiki entry (``IS-094``,
``IS-358``, ``IS-359``).

Merging them on the client would mean three requests, three sort keys and three
different ideas of what a date is. So this is a read model: one list, one sort
key, one shape per line, and nothing in it is writable. Every field is a fact
one of the three sources already tells — what this adds is agreement about
which fact goes in which slot.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

#: The kinds a line can be, in the order the drawing's filter row offers them.
#: The ``?kinds=`` filter is validated against this exactly as ``search-all``
#: validates its own.
TIMELINE_KINDS: tuple[str, ...] = ("session", "milestone", "wiki")

#: The eight marks a milestone may carry — the glyphs the timeline can actually
#: draw (lane 2c, ``timelinePart``). Validated on write so the page is never
#: handed an icon it has no glyph for; a row written before this existed and
#: carrying something else reads back as ``mark: null`` rather than breaking
#: the list.
MILESTONE_MARKS: frozenset[str] = frozenset(
    {"xp", "good", "map", "quests", "people", "places", "loot", "lore"}
)


class TimelineSource(BaseModel):
    """Where a ``wiki`` line came from — "From her page, People"."""

    entry_id: uuid.UUID
    entry_title: str
    # The wiki chapter the entry's type sorts into (People, Places, Groups,
    # Things, Events, Lore). See ``lore_service.chapter_for``.
    chapter: str


class TimelineEntry(BaseModel):
    """One line on the timeline."""

    kind: Literal["session", "milestone", "wiki"]
    # A string, not a UUID: only two of the three kinds have a primary key of
    # their own. A wiki event is identified by its entry plus its own id within
    # that entry, and a *generated* milestone (an NPC's repeat appearance) has
    # no row at all — see ``timeline_service``. Both get an obviously
    # synthetic, colon-separated id so nothing can mistake one for something it
    # could PATCH.
    id: str
    # Null only for a session: the product lets a session go unnamed, and
    # "Untitled" is the page's word to choose, not the server's. A milestone's
    # title and a wiki event's title are both non-blank by construction.
    title: str | None = None
    line: str | None = None
    session_id: uuid.UUID | None = None
    # The number of the session this line hangs off (#760, D86) — "Session
    # 13" — for every kind that has a ``session_id``; null when it has none.
    session_number: int | None = None
    at: datetime
    # The milestone's icon, when it is one of the eight the page can draw.
    mark: str | None = None
    # Whether *this reader* can edit *this line here*, on the timeline. False
    # for every session and wiki line (they are edited on their own pages),
    # false for a generated milestone (there is nothing to edit), and false for
    # everyone who is not a GM — D36's rule that a control appears only when it
    # can work, rather than being a button that can only answer 403.
    editable: bool = False
    source: TimelineSource | None = None
    # Where it falls in the story (#126, C11), for the "In the world" order.
    # ``world_label`` is how the calendar reads it ("3–5 Mirtul, 1492 DR", or an
    # age's own label); ``world_sort`` the number to order by (days since the
    # calendar's day zero; an age's hand-placed position sits on the same line);
    # ``world_end_sort`` the last day of a session's range, for "9 days later".
    # ``world_age`` marks a named age with no year, drawn in italics and never
    # part of date arithmetic. All null for an undated line, which the page
    # gathers under "No date in the story".
    world_label: str | None = None
    world_sort: float | None = None
    world_end_sort: int | None = None
    world_age: bool = False
