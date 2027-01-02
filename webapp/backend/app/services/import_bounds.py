"""How much one import may hold, by kind of row (#1105, D289).

``data.json`` is capped in bytes and in values (``archive_zip``), and those
caps bound what *parsing* costs. They do not bound what the import then
builds. Every row is an object that costs a few kilobytes while the database
session holds it, whatever it cost in the file: 80,000 sessions of two fields
each are 2 MB of ``data.json`` and took a worker past 900 MB. The stop on the
reading process's growth (``tasks/import_jobs.IMPORT_MEMORY_BYTES``) catches
that, but only after the memory is spent, and all it can say is that the file
"holds more than this server can read".

So the import **counts before it builds**. Once ``data.json`` is parsed and
its sections read, and before one row is constructed or one statement sent,
:func:`refuse_over` looks at how many rows of each kind the file would make
and refuses the import if any kind is over its bound, in words that name the
kind, the count and the bound. The memory stop stays, as the backstop for
whatever a count does not see (the size of the text inside the rows).

**What is counted is what the builder iterates.** Not "what the file says it
has": each count is the length of the very list (or the plan made from it)
that the code which builds the rows then loops over, taken through the same
accessor. A count read one way and a loop read another is how a bound is
walked round, with a duplicate key, a dict where a list was expected, or a
row the counter skips and the builder does not. :func:`size` is the number of
turns a ``for`` takes over whatever JSON gave: a dict is iterated by its keys
and a string by its characters, so both are counted, not waved through as
"not a list".

**Every kind of row has a bound, or a reason it needs none.**
:data:`ROWS_BUILT` says, for each ORM model an import constructs, which
counts bound it. ``tests/export/test_import_bounds.py`` reads the importer's
source for the models it constructs and fails for one that is not listed
there, and an import run under :func:`watching` records how many rows of
each model it really built, so the tests can hold that to what was counted.

The bounds are the owner's (D289) for sessions, wiki pages, members and
transcript lines, and of the same order for the rest: a round number far past
real use. The largest campaign in production has 21 sessions and 62 pages.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator, Mapping

from sqlalchemy import event

from app.services.archive_json import Refused

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Bound:
    """The most rows of one kind an import takes, and the kind in words."""

    most: int
    one: str
    many: str


#: Every kind of row an import counts, and the most of it one import takes.
#: The one place the numbers live: the refusal, the docs and the tests read
#: them from here.
#:
#: The first four are the owner's (D289). Members stay low on purpose: each
#: is a placeholder for an account. "Transcript lines" are the lines of the
#: sessions' transcripts, all sessions together; a transcript is text on its
#: session and makes no rows of its own (``transcript_segments`` never
#: travel), so that bound is on how much there is to read, not on rows.
BOUNDS: dict[str, Bound] = {
    # ── The owner's (D289) ───────────────────────────────────────────────
    "sessions": Bound(5_000, "session", "sessions"),
    "pages": Bound(50_000, "wiki page", "wiki pages"),
    "members": Bound(500, "member", "members"),
    "transcript_lines": Bound(500_000, "transcript line", "transcript lines"),
    # ── On a session ─────────────────────────────────────────────────────
    "session_notes": Bound(50_000, "session note", "session notes"),
    "attendance": Bound(250_000, "attendance record", "attendance records"),
    "prep_sheets": Bound(5_000, "prep sheet", "prep sheets"),
    "prep_items": Bound(100_000, "prep item", "prep items"),
    "shelf_cards": Bound(100_000, "shelf card", "shelf cards"),
    "shelf_pins": Bound(10_000, "pinned card", "pinned cards"),
    "reveals": Bound(50_000, "handout", "handouts"),
    "scenes": Bound(5_000, "scene", "scenes"),
    # Earlier texts of a session's summary and transcript (Q286, #1491). Only
    # the last five of a transcript's are read, and their lines are counted
    # apart from the live transcripts' so a long campaign's history does not
    # eat the owner's bound on those.
    "summary_versions": Bound(100_000, "summary version", "summary versions"),
    "transcript_version_lines": Bound(
        2_500_000, "line of an earlier transcript", "lines of earlier transcripts"
    ),
    # ── On a wiki page ───────────────────────────────────────────────────
    "page_aliases": Bound(100_000, "wiki page alias", "wiki page aliases"),
    "page_appearances": Bound(
        250_000,
        "mention of a session on a wiki page",
        "mentions of a session on wiki pages",
    ),
    "page_owners": Bound(50_000, "wiki page owner", "wiki page owners"),
    "page_links": Bound(
        250_000,
        "link or footnote in a wiki page",
        "links and footnotes in wiki pages",
    ),
    "attachments": Bound(20_000, "attached file", "attached files"),
    "quests": Bound(10_000, "quest", "quests"),
    "quest_objectives": Bound(100_000, "quest objective", "quest objectives"),
    "sheets": Bound(5_000, "sheet", "sheets"),
    "relationships": Bound(
        100_000, "relationship between wiki pages", "relationships between wiki pages"
    ),
    "name_targets": Bound(10_000, "chosen link target", "chosen link targets"),
    "wiki_templates": Bound(100, "page template", "page templates"),
    # ── The campaign's own lists ─────────────────────────────────────────
    "milestones": Bound(5_000, "milestone", "milestones"),
    "npcs": Bound(10_000, "NPC", "NPCs"),
    "npc_appearances": Bound(
        100_000, "mention of a session on an NPC", "mentions of a session on NPCs"
    ),
    "loot": Bound(50_000, "loot entry", "loot entries"),
    "xp_awards": Bound(50_000, "XP award", "XP awards"),
    "gold": Bound(50_000, "gold entry", "gold entries"),
    "table_rules": Bound(1_000, "line or veil", "lines and veils"),
    "random_tables": Bound(200, "random table", "random tables"),
    "story_arcs": Bound(1_000, "story arc", "story arcs"),
    "threads": Bound(10_000, "discussion", "discussions"),
    "posts": Bound(100_000, "discussion post", "discussion posts"),
    "parties": Bound(500, "party", "parties"),
    "party_members": Bound(10_000, "party member", "party members"),
    # ── The map ──────────────────────────────────────────────────────────
    "atlases": Bound(100, "atlas", "atlases"),
    "maps": Bound(2_000, "map", "maps"),
    "markers": Bound(50_000, "map marker", "map markers"),
    "map_links": Bound(50_000, "link between map markers", "links between map markers"),
    "trail_stops": Bound(50_000, "stop on a party's trail", "stops on a party's trail"),
}

#: A model of which an import makes a fixed few, whatever the file holds.
A_FEW = "a fixed few"

#: For each ORM model an import constructs: the counts that bound how many,
#: as ``(kind, rows per one counted)``, or :data:`A_FEW`. The number built is
#: never more than the sum of ``count × rows`` over the kinds (plus the fixed
#: few). A model the importer constructs that is not here fails
#: ``test_import_bounds``: add its count above and its line here together.
ROWS_BUILT: dict[str, tuple[tuple[str, int], ...] | str] = {
    # One campaign, the importer's membership, at most one storyline, and a
    # reputation ladder of at most twenty levels (``wiki_settings_service``).
    "Campaign": A_FEW,
    "CampaignMember": A_FEW,
    "CampaignStoryline": A_FEW,
    "ReputationLevel": A_FEW,
    # The campaign's one in-world calendar (#126), if the file carries it.
    "WorldCalendar": A_FEW,
    # The main party is made whatever the file holds; the rest are the file's.
    "Party": (("parties", 1),),
    "PartyMember": (("party_members", 1),),
    "UnlinkedMember": (("members", 1),),
    # A session, and what is made once for it: one placeholder attendance
    # row, one version of its summary, its two shared notes and a version of
    # each (``_plan_notes`` folds every note in the file into those two).
    "Session": (("sessions", 1),),
    "SessionAttendance": (("sessions", 1),),
    # Each version the file carries, and an ``import`` one for a summary its
    # versions do not end on.
    "SessionSummaryVersion": (("sessions", 1), ("summary_versions", 1)),
    # The last five the file carries and an ``import`` one, before the five
    # are kept (#1491).
    "SessionTranscriptVersion": (("sessions", 6),),
    "SessionNote": (("sessions", 2),),
    # A session's line of the night (#1191), made again as a highlight: at
    # most one for each session.
    "SessionHighlight": (("sessions", 1),),
    "SessionNoteVersion": (("sessions", 2),),
    "Milestone": (("milestones", 1),),
    # A page, live or in the bin, and what hangs off it.
    "LoreEntry": (("pages", 1),),
    "LoreAttachment": (("attachments", 1),),
    "LoreSessionAppearance": (("page_appearances", 1),),
    "LoreEntryAlias": (("page_aliases", 1),),
    "UnlinkedLoreEntryOwner": (("page_owners", 1),),
    "LoreLink": (("page_links", 1),),
    "LoreReference": (("page_links", 1),),
    "LoreRelationship": (("relationships", 1),),
    "LoreNameTarget": (("name_targets", 1),),
    "WikiTemplate": (("wiki_templates", 1),),
    "QuestDetails": (("quests", 1),),
    "QuestObjective": (("quest_objectives", 1),),
    # A sheet and the one version its history starts again with.
    "CharacterSheet": (("sheets", 1),),
    "CharacterSheetVersion": (("sheets", 1),),
    "NPC": (("npcs", 1),),
    "NPCAppearance": (("npc_appearances", 1),),
    "LootEntry": (("loot", 1),),
    "XpAward": (("xp_awards", 1),),
    "GoldLedgerEntry": (("gold", 1),),
    "SafetyEntry": (("table_rules", 1),),
    "CampaignTable": (("random_tables", 1),),
    "DiscussionThread": (("threads", 1),),
    "DiscussionPost": (("posts", 1),),
    "CampaignArc": (("story_arcs", 1),),
    "Scene": (("scenes", 1),),
    "ShelfPin": (("shelf_pins", 1),),
    "ShelfCard": (("shelf_cards", 1),),
    "ShelfReveal": (("reveals", 1),),
    "PrepSheet": (("prep_sheets", 1),),
    "PrepItem": (("prep_items", 1),),
    "Atlas": (("atlases", 1),),
    "Map": (("maps", 1),),
    "MapMarker": (("markers", 1),),
    "MapLink": (("map_links", 1),),
    "TrailStop": (("trail_stops", 1),),
}

#: How many rows of a model :data:`A_FEW` allows: the most any of those
#: models has (the reputation ladder's twenty levels).
A_FEW_ROWS = 20

#: Rows an import may have waiting to be written before it writes them. A row
#: waiting costs its whole object; a row written that nothing else holds is
#: let go. See :class:`Written`.
WRITE_EVERY = 2_000


def size(value: Any) -> int:
    """How many turns a ``for`` takes over *value*, which is whatever JSON
    gave: the length of a list, of a dict (iterated by its keys) or of a
    string (by its characters). A number, ``true`` or ``null`` cannot be
    iterated, and the loop that tried would build nothing: 0."""
    return len(value) if isinstance(value, (list, dict, str, tuple)) else 0


def lines(text: Any) -> int:
    """How many lines a transcript holds: 0 unless it is text with something
    in it."""
    if not isinstance(text, str) or not text:
        return 0
    return text.count("\n") + 1


class Counts(dict):
    """How many rows of each kind a file would make: ``{kind: count}``.
    Only kinds of :data:`BOUNDS` are counted; any other name is a mistake in
    the importer, and says so."""

    def add(self, kind: str, how_many: int) -> None:
        if kind not in BOUNDS:  # pragma: no cover - a programming error
            raise KeyError(f"'{kind}' is not a kind an import counts")
        self[kind] = self.get(kind, 0) + how_many


def sentence(kind: str, count: int) -> str:
    """The refusal for *count* rows of *kind*, as the person importing reads
    it."""
    bound = BOUNDS[kind]
    name = bound.one if count == 1 else bound.many
    return (
        f"This file has {count:,} {name}; the most taken in one import is "
        f"{bound.most:,}. Nothing was imported."
    )


def refuse_over(counts: Mapping[str, int]) -> None:
    """Refuse the import (:class:`~app.services.archive_json.Refused`, the
    import's ordinary 422) if any kind in *counts* is over its bound. The
    first kind over, in the table's order, is the one named."""
    for kind, bound in BOUNDS.items():
        count = counts.get(kind, 0)
        if count > bound.most:
            raise Refused(sentence(kind, count))


def allowance(counts: Mapping[str, int]) -> dict[str, int]:
    """The most rows of each model an import of *counts* may build."""
    out: dict[str, int] = {}
    for model, by in ROWS_BUILT.items():
        if by == A_FEW:
            out[model] = A_FEW_ROWS
            continue
        most = sum(counts.get(kind, 0) * rows for kind, rows in by)
        # The main party, made for every campaign.
        out[model] = most + (1 if model == "Party" else 0)
    return out


def over_allowance(built: Mapping[str, int], counts: Mapping[str, int]) -> list[str]:
    """What an import built that its counts did not allow, in words: one line
    for each model with more rows than :func:`allowance` gives it, or with no
    line in :data:`ROWS_BUILT` at all. Empty when the counts held."""
    allowed = allowance(counts)
    wrong: list[str] = []
    for model, rows in sorted(built.items()):
        if model not in allowed:
            wrong.append(f"{model}: {rows:,} built, and no count bounds it")
        elif rows > allowed[model]:
            wrong.append(f"{model}: {rows:,} built, {allowed[model]:,} counted")
    return wrong


#: The models an import builds rows of without the file having a say in how
#: many beyond what is already counted: nothing of the campaign's. Rows of
#: these are not the file's and are not held to its counts.
NOT_THE_FILES = frozenset(
    {
        # The job's own row, and what the server makes sure it has before a
        # file names it: the built-in systems and their definitions.
        "ImportJob",
        "GameSystem",
        "GameSystemSchema",
        "SheetDefinition",
    }
)


@contextmanager
def watching(db) -> Iterator[dict[str, int]]:
    """While entered, count the rows *db* (an ``AsyncSession``) writes for the
    first time, by model name. For the tests, and for the import's own check
    of itself (``import_service``): what was built is held to what was
    counted."""
    built: dict[str, int] = {}
    session = db.sync_session
    # What was already waiting to be written is not this import's. Held, so
    # that no later row can be mistaken for one of them.
    before = list(session.new)
    not_ours = {id(row) for row in before}

    def note(_session, _context, _instances) -> None:
        for row in _session.new:
            name = type(row).__name__
            if name not in NOT_THE_FILES and id(row) not in not_ours:
                built[name] = built.get(name, 0) + 1

    event.listen(session, "before_flush", note)
    try:
        yield built
    finally:
        event.remove(session, "before_flush", note)


class Written:
    """Writes an import's rows as it goes, :data:`WRITE_EVERY` at a time.

    A row that has been added and not yet written is held whole by the
    session. Left until the end of a section, a hundred thousand map markers
    are a hundred thousand objects at once; written as they come, each is
    let go as soon as nothing else holds it. The import is one transaction
    either way, so nothing is visible sooner and a failure undoes it all.

    ``await written.more(n)`` after adding *n* rows.
    """

    def __init__(self, db, every: int | None = None) -> None:
        self._db = db
        self._every = every or WRITE_EVERY
        self._waiting = 0

    async def more(self, rows: int = 1) -> None:
        self._waiting += rows
        if self._waiting >= self._every:
            self._waiting = 0
            await self._db.flush()
