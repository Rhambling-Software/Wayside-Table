"""An import counts what a file holds before it builds anything (#1105, D289).

``data.json`` is capped in bytes and values, which bounds the parse. What an
import then *builds* is bounded here: by a count of every kind of row, taken
before one is constructed, against ``import_bounds.BOUNDS``.

What these tests hold:

* the table itself: the owner's four numbers, and that every kind is both
  counted by the importer and names the rows it bounds;
* for every kind: a file at its bound passes the count, and one over is
  refused, in words, before the campaign's own row is constructed;
* the count is the builder's own: a dict or a string where a list is
  expected, a key written twice, pages split between the wiki and its bin;
* nothing is created that was not counted: every model the importer
  constructs has a line in ``ROWS_BUILT`` (read from its source), and a file
  with one of everything builds no more of any model than its count allows.
  Every import in the suite runs under that same check
  (``conftest.import_read_at_once``);
* the two statements that carried one argument a row no longer do, and the
  sessions' numbers are taken in one.

None of them builds the rows of a file at the real bounds: that is measured,
not unit-tested (the figures are in ``docs/design/import-and-picture-limits.md``).
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import io
import json
import uuid
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import event, func, select

from app.database import Base
from app.models.campaign import Campaign
from app.models.import_job import ImportJob
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreLink, LoreReference
from app.models.session import Session
from app.models.unlinked_member import UnlinkedMember
from app.services import (
    atlas_archive,
    discussion_archive,
    files_archive,
    import_bounds,
    import_jobs,
    import_service,
    party_archive,
    prep_shelf_archive,
    quest_archive,
    sheet_archive,
    wiki_links,
    wiki_settings_service,
)
from app.services.import_service import ImportError as Refusal
from app.services.session_numbering import (
    allocate_session_number,
    allocate_session_numbers,
)
from tests.import_answer import import_answer

BOUNDS = import_bounds.BOUNDS

SHEET = {
    "definition": {
        "system": "generic",
        "entity_kind": "creature",
        "version": 1,
        "key": "generic-creature",
        "source": "builtin",
        "digest": None,
    },
    "data": {"name": "A creature"},
}


def _base() -> dict:
    return {"schema_version": "20", "campaign": {"name": "Counted"}}


def _pages(n: int, **each) -> list[dict]:
    return [
        {"key": f"p{i}", "title": f"Page {i}", "entry_type": "npc", **each}
        for i in range(n)
    ]


def _one_page(**what) -> list[dict]:
    return _pages(1, **what)


def holding(kind: str, n: int) -> dict:
    """A file with *n* of *kind*, and of everything else as little as holds
    them."""
    data = _base()
    session = {"key": "s0"}
    atlas = {"atlases": [{"key": "a", "name": "An atlas"}]}
    maps = [{"key": "m", "atlas_key": "a", "name": "A map"}]
    match kind:
        case "sessions":
            data["sessions"] = [{"key": f"s{i}"} for i in range(n)]
        case "pages":
            data["lore_entries"] = _pages(n)
        case "members":
            data["members"] = [
                {"key": f"m{i}", "display_name": f"Member {i}"} for i in range(n)
            ]
        case "transcript_lines":
            data["sessions"] = [{**session, "transcript": "\n".join(["x"] * n)}]
        case "summary_versions":
            data["sessions"] = [{**session, "summary_versions": [{"text": "s"}] * n}]
        case "transcript_version_lines":
            # Five versions (all an import reads) whose lines add up to n.
            per, rest = divmod(n, 5)
            data["sessions"] = [
                {
                    **session,
                    "transcript": "x",
                    "transcript_versions": [
                        {"text": "\n".join(["x"] * (per + (1 if i < rest else 0)))}
                        for i in range(5)
                    ],
                }
            ]
        case "session_notes":
            data["sessions"] = [
                {**session, "notes": [{"visibility": "table", "content": "n"}] * n}
            ]
        case "attendance":
            data["sessions"] = [{**session, "attendance": [{"attended": True}] * n}]
        case "prep_sheets":
            data["prep"] = {"sheets": [{"session_key": "s0", "want": "w"}] * n}
        case "prep_items":
            data["prep"] = {
                "items": [{"kind": "note", "section": "generated", "snapshot": {}}] * n
            }
        case "shelf_cards":
            data["sessions"] = [session]
            data["shelf"] = {
                "cards": [
                    {"key": f"c{i}", "session_key": "s0", "card_kind": "note"}
                    for i in range(n)
                ]
            }
        case "shelf_pins":
            data["sessions"] = [session]
            data["shelf"] = {
                "pins": [
                    {"key": f"k{i}", "start_session_key": "s0", "card_kind": "note"}
                    for i in range(n)
                ]
            }
        case "reveals":
            data["sessions"] = [session]
            data["shelf"] = {
                "reveals": [
                    {"session_key": "s0", "audience": {"kind": "table"}, "title": "t"}
                ]
                * n
            }
        case "scenes":
            data["shelf"] = {
                "scenes": [{"key": f"sc{i}", "name": f"Scene {i}"} for i in range(n)]
            }
        case "page_aliases":
            data["lore_entries"] = _one_page(
                aliases=[{"alias": f"a{i}"} for i in range(n)]
            )
        case "page_appearances":
            data["sessions"] = [session]
            data["lore_entries"] = _one_page(session_appearances=["s0"] * n)
        case "page_owners":
            data["lore_entries"] = _one_page(
                owners=[{"member_key": "m0", "owner_role": "primary"}] * n
            )
        case "page_links":
            data["lore_entries"] = _one_page(body=" ".join(["[[Page 0]]"] * n))
        case "attachments":
            data["lore_entries"] = _one_page(attachments=[{"left_out": True}] * n)
        case "quests":
            data["lore_entries"] = _pages(n, quest={"status": "active"})
        case "quest_objectives":
            data["lore_entries"] = _one_page(
                quest={"status": "active", "objectives": [{"text": "Do it"}] * n}
            )
        case "sheets":
            data["lore_entries"] = _pages(n, sheet=SHEET)
        case "relationships":
            data["lore_entries"] = _pages(2)
            data["lore_relationships"] = [
                {"from_key": "p0", "to_key": "p1", "relation_label": "knows"}
            ] * n
        case "name_targets":
            data["lore_entries"] = _pages(1)
            data["wiki"] = {
                "name_targets": [
                    {"entry_key": "p0", "name": f"Name {i}"} for i in range(n)
                ]
            }
        case "wiki_templates":
            data["wiki"] = {"templates": [{"entry_type": "npc", "text": "t"}] * n}
        case "milestones":
            data["milestones"] = [{"key": f"ms{i}", "title": "M"} for i in range(n)]
        case "npcs":
            data["npcs"] = [{"key": f"n{i}", "name": "N"} for i in range(n)]
        case "npc_appearances":
            data["sessions"] = [session]
            data["npcs"] = [
                {"key": "n0", "name": "N", "session_appearances": ["s0"] * n}
            ]
        case "loot":
            data["loot_entries"] = [{"name": "Rope"}] * n
        case "xp_awards":
            data["xp_awards"] = [{"amount": 10}] * n
        case "gold":
            data["gold_entries"] = [{"amount": "1.5"}] * n
        case "table_rules":
            data["table_rules"] = [
                {"kind": "line", "text": f"Line {i}"} for i in range(n)
            ]
        case "random_tables":
            data["random_tables"] = [
                {"name": f"Table {i}", "results": ["A"]} for i in range(n)
            ]
        case "story_arcs":
            data["story_arcs"] = {
                "arcs": [{"key": f"arc{i}", "title": f"Arc {i}"} for i in range(n)]
            }
        case "threads":
            data["discussions"] = [
                {"kind": "question", "title": f"T{i}", "posts": [{"body": "b"}]}
                for i in range(n)
            ]
        case "posts":
            data["discussions"] = [
                {"kind": "question", "title": "T", "posts": [{"body": "b"}] * n}
            ]
        case "parties":
            data["parties"] = [{"key": f"y{i}", "name": f"Party {i}"} for i in range(n)]
        case "party_members":
            data["lore_entries"] = _pages(1)
            data["parties"] = [
                {
                    "key": "y",
                    "name": "A party",
                    "members": [{"lore_key": "p0", "left_at": "2020-01-01"}] * n,
                }
            ]
        case "atlases":
            data["atlas"] = {
                "atlases": [{"key": f"a{i}", "name": f"Atlas {i}"} for i in range(n)]
            }
        case "maps":
            data["atlas"] = {
                **atlas,
                "maps": [
                    {"key": f"m{i}", "atlas_key": "a", "name": f"Map {i}"}
                    for i in range(n)
                ],
            }
        case "markers" | "map_links":
            markers = [
                {
                    "key": f"k{i}",
                    "map_key": "m",
                    "x": 0.5,
                    "y": 0.5,
                    "kind": "place",
                    "label": f"Marker {i}",
                }
                for i in range(n if kind == "markers" else 2)
            ]
            links = (
                [{"from_marker_key": "k0", "to_marker_key": "k1"}] * n
                if kind == "map_links"
                else []
            )
            data["atlas"] = {**atlas, "maps": maps, "markers": markers, "links": links}
        case "trail_stops":
            data["parties"] = [{"key": "y", "name": "The party", "is_main": True}]
            data["atlas"] = {
                **atlas,
                "maps": maps,
                "trail": [{"party_key": "y", "map_key": "m", "x": 0.1, "y": 0.1}] * n,
            }
        case _:  # pragma: no cover - a kind with no file here fails below
            raise KeyError(kind)
    return data


class _Archive:
    """An archive that is its ``data.json`` already parsed and nothing else:
    for the tests that are about the count and not the zip."""

    files_size = 0

    def __init__(self, data) -> None:
        self._data = data

    def has(self, name: str) -> bool:
        return name == "data.json"

    def read_json(self, name: str, limit: int):
        return self._data

    def declared_size(self, name):
        return None

    def fits(self, name) -> bool:
        return True


class _Counted(Exception):
    """The count was taken and held; the test stops the import there."""


@pytest.fixture
def stop_after_the_count(monkeypatch):
    """End an import where it would start to build: at the first thing it
    does once the whole count has been looked at."""

    def stop(db):
        raise _Counted()

    monkeypatch.setattr(import_bounds, "Written", stop)


def _zip(data) -> bytes:
    spool = io.BytesIO()
    with zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.json", data if isinstance(data, str) else json.dumps(data))
    return spool.getvalue()


async def _post(client, data):
    return import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(data), "application/zip")},
        )
    )


async def _campaigns(db) -> int:
    return await db.scalar(select(func.count()).select_from(Campaign))


def _small(monkeypatch, kind: str, most: int) -> None:
    """Take *kind*'s bound down to *most* for a test."""
    monkeypatch.setitem(BOUNDS, kind, dataclasses.replace(BOUNDS[kind], most=most))


# ── The table ────────────────────────────────────────────────────────────────


def test_the_owners_bounds_are_the_owners():
    """D289: 5,000 sessions, 50,000 wiki pages, 500 members, 500,000
    transcript lines. Not to be lowered to make something fit."""
    assert BOUNDS["sessions"].most == 5_000
    assert BOUNDS["pages"].most == 50_000
    assert BOUNDS["members"].most == 500
    assert BOUNDS["transcript_lines"].most == 500_000


def test_the_refusal_names_the_kind_the_count_and_the_bound():
    assert import_bounds.sentence("sessions", 80_000) == (
        "This file has 80,000 sessions; the most taken in one import is 5,000. "
        "Nothing was imported."
    )
    assert import_bounds.sentence("pages", 1_234_567).startswith(
        "This file has 1,234,567 wiki pages; the most taken in one import is 50,000."
    )


def test_one_of_a_kind_is_said_in_the_singular(monkeypatch):
    for kind, bound in BOUNDS.items():
        assert bound.one and bound.many and bound.one != bound.many, kind
        assert bound.most >= 100, kind
    _small(monkeypatch, "parties", 0)
    assert import_bounds.sentence("parties", 1).startswith(
        "This file has 1 party; the most taken in one import is 0."
    )


def test_the_operations_guide_lists_every_bound():
    """The numbers live in one table in the code; the guide an operator reads
    has a row for each, and is changed with them."""
    guide = (Path(__file__).parents[4] / "docs" / "OPERATIONS.md").read_text(
        encoding="utf-8"
    )
    for kind, bound in BOUNDS.items():
        row = f"| {bound.many[0].upper()}{bound.many[1:]} | {bound.most:,} |"
        assert row in guide, f"docs/OPERATIONS.md has no row for {kind}: {row}"


def test_every_row_an_import_builds_is_bounded_by_a_count_that_exists():
    for model, by in import_bounds.ROWS_BUILT.items():
        if by == import_bounds.A_FEW:
            continue
        for kind, rows in by:
            assert kind in BOUNDS, f"{model} is bounded by '{kind}', which is no kind"
            assert rows >= 1
    bounding = {
        kind
        for by in import_bounds.ROWS_BUILT.values()
        if by != import_bounds.A_FEW
        for kind, _rows in by
    }
    # The counts that bound work and text, and no row of their own: a
    # session's notes are folded into its two shared notes, its attendance
    # into one placeholder row, and a transcript is text on its session (its
    # versions are rows, bounded per session, #1491).
    no_rows = {
        "transcript_lines",
        "transcript_version_lines",
        "session_notes",
        "attendance",
    }
    assert set(BOUNDS) - bounding == no_rows


#: Where an import constructs rows. A module that starts to must be added.
BUILDERS = (
    import_service,
    discussion_archive,
    party_archive,
    quest_archive,
    prep_shelf_archive,
    atlas_archive,
    files_archive,
    sheet_archive,
    wiki_links,
    wiki_settings_service,
)


def _constructed(module) -> set[str]:
    """The ORM models *module*'s source constructs: every call of a name
    that is a mapped class."""
    mapped = {mapper.class_.__name__ for mapper in Base.registry.mappers}
    found = set()
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in mapped:
                found.add(name)
    return found


def test_every_model_the_importer_constructs_has_a_bound():
    """Read from the source: a new kind of row in an import fails here until
    it has a count in ``BOUNDS`` and a line in ``ROWS_BUILT``."""
    constructed = set().union(*(_constructed(module) for module in BUILDERS))
    assert {"LoreEntry", "Session", "MapMarker", "ShelfCard"} <= constructed
    unbounded = constructed - set(import_bounds.ROWS_BUILT)
    assert not unbounded, (
        f"An import constructs {sorted(unbounded)} with no bound on how many: "
        "count the list they are made from (import_bounds.BOUNDS) and say so "
        "in import_bounds.ROWS_BUILT."
    )


def test_every_module_an_import_builds_through_is_read_for_its_models():
    """The modules ``import_service`` hands the file's sections to are the
    ones read above: one it starts to use must be added to ``BUILDERS``."""
    source = inspect.getsource(import_service)
    services = Path(inspect.getfile(import_service)).parent
    archives = {
        path.stem for path in services.glob("*_archive.py") if f"{path.stem}." in source
    }
    read = {module.__name__.rsplit(".", 1)[1] for module in BUILDERS}
    # Reads only: what this server holds of the records a file names, and the
    # settings a setup file carries (#125), which build no rows of their own;
    # and the versions of a text, which transcript_versions and
    # summary_versions write, the last few of each session (#1652).
    assert archives - read == {"rules_archive", "setup_archive", "versions_archive"}


# ── Every kind: at its bound, and one over ───────────────────────────────────

#: A small bound for the kinds a test builds a file of. The mechanism is the
#: same at 7 as at 50,000; the real numbers are tested below without
#: building, and measured with it.
SMALL = 7


@pytest.mark.parametrize("kind", sorted(BOUNDS))
async def test_a_file_at_the_bound_is_counted_and_let_through(
    kind, db, gm_user, monkeypatch, stop_after_the_count
):
    _small(monkeypatch, kind, SMALL)
    counts = import_bounds.Counts()
    with pytest.raises(_Counted):
        await import_service.import_campaign.__wrapped__(
            _Archive(holding(kind, SMALL)), gm_user, db, counts=counts
        )
    assert counts[kind] == SMALL


@pytest.mark.parametrize("kind", sorted(BOUNDS))
async def test_one_over_the_bound_is_refused_before_anything_is_built(
    kind, db, gm_user, monkeypatch
):
    _small(monkeypatch, kind, SMALL)
    report: dict = {}
    made = []
    monkeypatch.setattr(
        import_service, "Campaign", lambda **columns: made.append(columns)
    )
    with import_bounds.watching(db) as built:
        with pytest.raises(Refusal) as refused:
            await import_service.import_campaign(
                _Archive(holding(kind, SMALL + 1)), gm_user, db, report
            )
        await db.flush()
    assert str(refused.value) == import_bounds.sentence(kind, SMALL + 1)
    assert f"{SMALL + 1} {BOUNDS[kind].many}" in str(refused.value)
    # Not one row, of any kind, and no id under which a file could be stored.
    assert made == [] and built == {}
    assert "campaign_id" not in report


@pytest.mark.parametrize("kind", ["sessions", "pages", "members", "transcript_lines"])
async def test_the_owners_bounds_hold_at_their_own_numbers(
    kind, db, gm_user, stop_after_the_count
):
    """The real numbers, counted and not built: 5,000 sessions pass and 5,001
    do not, and so for the other three."""
    most = BOUNDS[kind].most
    with pytest.raises(_Counted):
        await import_service.import_campaign(_Archive(holding(kind, most)), gm_user, db)
    with pytest.raises(Refusal) as refused:
        await import_service.import_campaign(
            _Archive(holding(kind, most + 1)), gm_user, db
        )
    assert str(refused.value) == import_bounds.sentence(kind, most + 1)


async def test_the_refusal_is_the_jobs_own_sentence_and_leaves_nothing(
    gm_client, db, media_root, monkeypatch
):
    """Through the route and the worker's task: the job fails with a 422 and
    the sentence, no campaign is made, nothing is stored and the upload is
    removed."""
    _small(monkeypatch, "sessions", SMALL)
    before = await _campaigns(db)
    response = await gm_client.post(
        "/api/campaigns/import",
        files={
            "file": (
                "export.zip",
                _zip(holding("sessions", SMALL + 1)),
                "application/zip",
            )
        },
    )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "failed" and job["status_code"] == 422
    assert job["detail"] == (
        "This file has 8 sessions; the most taken in one import is 7. "
        "Nothing was imported."
    )
    row = await import_jobs.get_job(db, uuid.UUID(job["id"]))
    assert row.campaign_id is None
    assert await _campaigns(db) == before
    assert await db.scalar(select(func.count()).select_from(Session)) == 0
    stored = [p for p in Path(media_root).rglob("*") if p.is_file()]
    assert stored == []
    assert await db.scalar(select(func.count()).select_from(ImportJob)) == 1


async def test_a_file_at_the_bound_is_imported(gm_client, db, monkeypatch):
    _small(monkeypatch, "sessions", SMALL)
    response = await _post(gm_client, holding("sessions", SMALL))
    assert response.status_code == 201, response.text
    assert await db.scalar(select(func.count()).select_from(Session)) == SMALL


# ── The count is the builder's own ───────────────────────────────────────────


async def test_the_wiki_and_its_bin_are_counted_together(db, gm_user, monkeypatch):
    _small(monkeypatch, "pages", SMALL)
    data = _base()
    data["lore_entries"] = _pages(4)
    data["wiki_bin"] = {"pages": [{**p, "key": f"b{p['key']}"} for p in _pages(4)]}
    with pytest.raises(Refusal) as refused:
        await import_service.import_campaign(_Archive(data), gm_user, db)
    assert "8 wiki pages" in str(refused.value)


@pytest.mark.parametrize(
    "shape",
    [
        # A dict is looped over by its keys, and each key here names the
        # session: every one of them would be a row.
        {f"s{i}": 1 for i in range(SMALL + 1)},
        # And a string by its characters.
        "s" * (SMALL + 1),
    ],
    ids=["a dict", "a string"],
)
async def test_what_is_not_a_list_is_counted_as_the_loop_would_take_it(
    shape, db, gm_user, monkeypatch
):
    """``session_appearances`` is looped over whatever it is. A count that
    read only lists would let these through, and the loop would build a row
    for every key."""
    _small(monkeypatch, "page_appearances", SMALL)
    data = _base()
    data["sessions"] = [{"key": f"s{i}"} for i in range(SMALL + 1)] + [{"key": "s"}]
    data["lore_entries"] = _one_page(session_appearances=shape)
    with pytest.raises(Refusal) as refused:
        await import_service.import_campaign(_Archive(data), gm_user, db)
    assert str(refused.value) == import_bounds.sentence("page_appearances", SMALL + 1)


def test_size_is_the_number_of_turns_a_loop_takes():
    assert import_bounds.size([1, 2, 3]) == 3
    assert import_bounds.size({"a": 1, "b": 2}) == 2
    assert import_bounds.size("abcd") == 4
    for cannot_be_looped_over in (None, 5, 2.5, True):
        assert import_bounds.size(cannot_be_looped_over) == 0
    assert import_bounds.lines(None) == 0 and import_bounds.lines("") == 0
    assert import_bounds.lines("one") == 1 and import_bounds.lines("one\ntwo\n") == 3
    assert import_bounds.lines(["not", "text"]) == 0


async def test_a_key_written_twice_is_counted_as_it_is_read(gm_client, db, monkeypatch):
    """JSON lets a key appear twice and the parser keeps the last. The count
    is taken from what was parsed, as the builder's loops are, so whichever
    list the parser kept is the one counted and the one built."""
    _small(monkeypatch, "sessions", SMALL)
    over = json.dumps([{"key": f"s{i}"} for i in range(SMALL + 1)])
    head = '{"schema_version": "20", "campaign": {"name": "Twice"}'
    last_is_over = f'{head}, "sessions": [], "sessions": {over}}}'
    response = await _post(gm_client, last_is_over)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("This file has 8 sessions;")

    first_is_over = f'{head}, "sessions": {over}, "sessions": [{{"key": "only"}}]}}'
    response = await _post(gm_client, first_is_over)
    assert response.status_code == 201, response.text
    assert await db.scalar(select(func.count()).select_from(Session)) == 1


async def test_a_member_is_made_from_the_members_list_and_nowhere_else(gm_client, db):
    """A placeholder is an account's stub, and the bound on them is low on
    purpose. Naming a member somewhere else in the file makes none."""
    data = _base()
    data["sessions"] = [
        {
            "key": "s0",
            "attendance": [{"member_key": f"ghost{i}"} for i in range(40)],
            "notes": [
                {"author_member_key": f"ghost{i}", "content": "c"} for i in range(40)
            ],
        }
    ]
    data["lore_entries"] = _one_page(
        owners=[{"member_key": f"ghost{i}", "owner_role": "primary"} for i in range(40)]
    )
    data["xp_awards"] = [{"amount": 1, "member_key": "ghost1", "scope": "member"}]
    data["parties"] = [
        {"key": "y", "name": "P", "members": [{"character": {"lore_key": "p0"}}]}
    ]
    response = await _post(gm_client, data)
    assert response.status_code == 201, response.text
    assert await db.scalar(select(func.count()).select_from(UnlinkedMember)) == 0


# ── Nothing is built that was not counted ────────────────────────────────────


def everything() -> dict:
    """A file with some of every kind, made to be built: each row is one
    its builder keeps."""
    data = _base()
    data["members"] = [{"key": "m0", "display_name": "Wren", "role": "player"}]
    data["sessions"] = [
        {
            "key": f"s{i}",
            "summary": "What happened.",
            "transcript": "one\ntwo",
            "notes": [
                {"visibility": "table", "content": "t"},
                {"visibility": "gm", "content": "g"},
            ],
            "attendance": [{"member_key": "m0", "attended": True}],
            "line_of_the_night": {"kind": "quote", "text": "A line", "speaker": "Wren"},
            # Earlier texts of both (#1491): neither ends on the text showing,
            # so each also gets an ``import`` version.
            "summary_versions": [{"text": "An older summary.", "source": "gm_edit"}],
            "transcript_versions": [
                {"text": f"older {n}\nlines", "source": "pipeline"} for n in range(6)
            ],
        }
        for i in range(3)
    ]
    data["milestones"] = [{"key": "ms0", "title": "A milestone", "session_key": "s0"}]
    data["lore_entries"] = [
        {
            "key": "p0",
            "title": "Page 0",
            "entry_type": "npc",
            "body": "See [[Page 1]] and [[Nobody]].\n\n[^1]: A note.",
            "session_appearances": ["s0", "s1"],
            "aliases": [{"alias": "Zero"}],
            "owners": [{"member_key": "m0", "owner_role": "primary"}],
            "sheet": SHEET,
        },
        {
            "key": "p1",
            "title": "Page 1",
            "entry_type": "quest",
            "quest": {"status": "active", "objectives": [{"text": "Find it"}]},
        },
    ]
    data["wiki_bin"] = {
        "pages": [{"key": "b0", "title": "Binned", "entry_type": "npc"}]
    }
    data["lore_relationships"] = [
        {"from_key": "p0", "to_key": "p1", "relation_label": "seeks"}
    ]
    data["npcs"] = [{"key": "n0", "name": "An NPC", "session_appearances": ["s0"]}]
    data["storyline"] = {"body": "So far."}
    # The in-world calendar (v21, #126): one row, whatever the file holds.
    data["schema_version"] = "21"
    data["world_calendar"] = {
        "name": "Counted",
        "source": "custom",
        "definition": {
            "name": "Counted",
            "months": [{"id": "m1", "name": "One", "days": 30}],
        },
    }
    data["loot_entries"] = [{"name": "Rope"}]
    data["xp_awards"] = [{"amount": 10}]
    data["gold_entries"] = [{"amount": "2"}]
    data["table_rules"] = [{"kind": "line", "text": "No spiders"}]
    data["random_tables"] = [{"name": "Trouble", "results": ["A bell"]}]
    data["discussions"] = [
        {"kind": "question", "title": "Why?", "posts": [{"body": "a"}, {"body": "b"}]}
    ]
    data["story_arcs"] = {"arcs": [{"key": "arc0", "title": "An arc"}]}
    data["shelf"] = {
        "scenes": [{"key": "sc0", "name": "The docks"}],
        "pins": [{"key": "k0", "start_session_key": "s0", "card_kind": "note"}],
        "cards": [
            {"key": "c0", "session_key": "s0", "card_kind": "note", "pin_key": "k0"},
            {"key": "c1", "session_key": "s1", "card_kind": "note"},
        ],
        "reveals": [
            {
                "session_key": "s0",
                "card_key": "c0",
                "audience": {"kind": "table"},
                "title": "A handout",
            }
        ],
    }
    data["prep"] = {
        "sheets": [{"session_key": "s0", "want": "A good night"}],
        "items": [{"kind": "note", "section": "generated", "snapshot": {"text": "x"}}],
    }
    data["parties"] = [
        {
            "key": "y0",
            "name": "The party",
            "is_main": True,
            "members": [{"lore_key": "p0"}],
        },
        {"key": "y1", "name": "The others"},
    ]
    data["atlas"] = {
        "atlases": [{"key": "a", "name": "An atlas", "root_map_key": "m"}],
        "maps": [{"key": "m", "atlas_key": "a", "name": "A map"}],
        "markers": [
            {
                "key": f"k{i}",
                "map_key": "m",
                "x": 0.2,
                "y": 0.3,
                "kind": "place",
                "label": f"Marker {i}",
            }
            for i in range(2)
        ],
        "links": [{"from_marker_key": "k0", "to_marker_key": "k1"}],
        "trail": [{"party_key": "y0", "marker_key": "k0", "session_key": "s0"}],
    }
    data["wiki"] = {
        "templates": [{"entry_type": "npc", "text": "## About"}],
        "reputation_levels": ["Loved", "Liked", "Loathed"],
        "name_targets": [{"entry_key": "p1", "name": "The quest"}],
    }
    return data


#: Models the file above does not make a row of, and why. Everything else in
#: ``ROWS_BUILT`` it must: a line there that no import builds is a guess.
NOT_BUILT_HERE = {
    # Needs a file in the archive beside ``data.json``; the count of the
    # rows that name one is tested above, and the files themselves in
    # ``test_export_files_maps``.
    "LoreAttachment",
}


async def test_an_import_builds_no_more_of_anything_than_it_counted(
    db, gm_user, monkeypatch, game_systems
):
    """One of everything, built: every kind is counted, every model built has
    a line in ``ROWS_BUILT``, and none has more rows than its count allows."""
    monkeypatch.setattr(import_service, "HOLD_TO_THE_COUNT", True)
    counts = import_bounds.Counts()
    with import_bounds.watching(db) as built:
        await import_service.import_campaign.__wrapped__(
            _Archive(everything()), gm_user, db, counts=counts
        )
        await db.flush()
    never_counted = {
        kind for kind in BOUNDS if not counts.get(kind) and kind != "attachments"
    }
    assert not never_counted, f"this file holds none of {sorted(never_counted)}"
    assert import_bounds.over_allowance(built, counts) == []
    assert set(built) <= set(import_bounds.ROWS_BUILT)
    never_built = set(import_bounds.ROWS_BUILT) - set(built) - NOT_BUILT_HERE
    assert not never_built, f"this file builds no {sorted(never_built)}"


async def test_a_row_built_past_the_count_fails_the_import_in_a_test(
    db, gm_user, monkeypatch
):
    """The check the whole suite runs under: an importer that reads a list
    its count does not is caught by any test that imports such a file."""
    monkeypatch.setattr(import_service, "HOLD_TO_THE_COUNT", True)
    real = import_service.import_campaign.__wrapped__

    async def builds_them_anyway(archive, user, db, report, campaign_id, *, counts):
        campaign = await real(archive, user, db, report, campaign_id, counts=counts)
        db.add_all(
            LoreEntryAlias(lore_entry_id=page_id, alias="uncounted")
            for page_id in (
                await db.scalars(
                    select(LoreEntry.id).where(LoreEntry.campaign_id == campaign.id)
                )
            ).all()
        )
        return campaign

    held = import_service._held_to_its_count(builds_them_anyway)
    with pytest.raises(import_service.BuiltMoreThanCounted) as caught:
        await held(_Archive(holding("pages", 2)), gm_user, db)
    assert "LoreEntryAlias: 2 built, 0 counted" in str(caught.value)


async def test_in_production_it_is_logged_and_the_import_stands(
    db, gm_user, monkeypatch, caplog
):
    monkeypatch.setattr(import_service, "HOLD_TO_THE_COUNT", False)
    monkeypatch.setitem(import_bounds.ROWS_BUILT, "LoreEntry", (("milestones", 1),))
    campaign = await import_service.import_campaign(
        _Archive(holding("pages", 2)), gm_user, db
    )
    assert campaign.id is not None
    assert "built more rows than it counted" in caplog.text
    assert "LoreEntry: 2 built, 0 counted" in caplog.text


def test_what_was_built_is_held_to_what_was_counted():
    counts = {"sessions": 3, "parties": 1}
    assert (
        import_bounds.over_allowance(
            {"Session": 3, "SessionNote": 6, "Party": 2, "Campaign": 1}, counts
        )
        == []
    )
    assert import_bounds.over_allowance({"Session": 4}, counts) == [
        "Session: 4 built, 3 counted"
    ]
    assert import_bounds.over_allowance({"Vote": 1}, counts) == [
        "Vote: 1 built, and no count bounds it"
    ]


# ── Written as it goes ───────────────────────────────────────────────────────


async def test_rows_are_written_a_few_thousand_at_a_time():
    class Db:
        flushes = 0

        async def flush(self):
            self.flushes += 1

    db = Db()
    written = import_bounds.Written(db, every=10)
    for _row in range(9):
        await written.more()
    assert db.flushes == 0
    await written.more()
    assert db.flushes == 1
    await written.more(25)
    assert db.flushes == 2


async def test_an_import_never_has_more_than_a_few_thousand_rows_waiting(
    db, gm_user, monkeypatch
):
    """The most rows any one flush writes is bounded by ``WRITE_EVERY`` and a
    section's fixed share, not by the file: 400 pages at 50 a time are never
    400 rows waiting."""
    monkeypatch.setattr(import_bounds, "WRITE_EVERY", 50)
    waiting: list[int] = []

    def note(session, _context, _instances) -> None:
        waiting.append(len(session.new))

    event.listen(db.sync_session, "before_flush", note)
    try:
        data = holding("pages", 400)
        for page in data["lore_entries"]:
            page["body"] = "[[Page 1]] and [[Page 2]]"
        await import_service.import_campaign(_Archive(data), gm_user, db)
        await db.flush()
    finally:
        event.remove(db.sync_session, "before_flush", note)
    assert max(waiting) <= 60
    assert await db.scalar(select(func.count()).select_from(LoreLink)) == 800


# ── One argument a row ───────────────────────────────────────────────────────


class _Statements:
    """Every statement a session sends, with how many arguments it carried."""

    def __init__(self, db) -> None:
        self.sent: list[tuple[str, int]] = []
        self._engine = db.sync_session.get_bind()

    def _note(self, _conn, _cursor, statement, parameters, _context, executemany):
        parameters = parameters or ()
        if parameters and isinstance(parameters[0], (tuple, list, dict)):
            most = max(len(p) for p in parameters)
        else:
            most = len(parameters)
        self.sent.append((statement, most))

    def __enter__(self):
        event.listen(self._engine, "before_cursor_execute", self._note)
        return self

    def __exit__(self, *exc) -> None:
        event.remove(self._engine, "before_cursor_execute", self._note)


async def test_no_statement_of_an_import_carries_an_argument_for_every_row(db, gm_user):
    """About 44,000 pages was a 500: asyncpg takes 32,767 arguments in one
    statement, and the names were read with a list of every page's id. At a
    smaller scale: with 300 pages and 300 sessions, nothing but an INSERT's
    own batch of rows has more than a handful of arguments, so nothing grows
    with the file."""
    data = _base()
    data["sessions"] = [{"key": f"s{i}", "summary": "s"} for i in range(300)]
    data["lore_entries"] = _pages(300, body="[[Page 1]]", aliases=[{"alias": "x"}])
    with _Statements(db) as statements:
        await import_service.import_campaign(_Archive(data), gm_user, db)
        await db.flush()
    assert await db.scalar(select(func.count()).select_from(LoreLink)) == 300
    not_inserts = [
        (statement, arguments)
        for statement, arguments in statements.sent
        if not statement.lstrip().upper().startswith("INSERT")
    ]
    assert not_inserts
    worst = max(not_inserts, key=lambda sent: sent[1])
    assert worst[1] <= 20, worst
    # And an INSERT's batch is SQLAlchemy's to size, under the limit.
    assert max(arguments for _statement, arguments in statements.sent) < 32_767


async def test_the_names_of_a_wiki_are_read_without_a_list_of_its_pages(db, gm_user):
    """``load_names`` is what every save of a page calls too: a wiki of more
    than 32,767 pages could be neither imported nor edited."""
    data = _base()
    data["lore_entries"] = _pages(40, aliases=[{"alias": "Also"}])
    data["wiki_bin"] = {
        "pages": [
            {
                "key": "gone",
                "title": "Gone",
                "entry_type": "npc",
                "aliases": [{"alias": "Departed"}],
            }
        ]
    }
    campaign = await import_service.import_campaign(_Archive(data), gm_user, db)
    await db.flush()
    with _Statements(db) as statements:
        names = await wiki_links.load_names(db, campaign.id)
    assert max(arguments for _statement, arguments in statements.sent) <= 3
    assert len(names.pages) == 40
    # Every live page's alias, and not the binned page's.
    assert len(names.candidates(wiki_links.key("Also"))) == 40
    assert names.candidates(wiki_links.key("Departed")) == []


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "No links here.",
        "[[A]] and [[B|shown]] and ![[C#part]] and [[ ]] and [[|x]]",
        "`[[code]]` then [[Real]]\n```\n[[fenced]]\n```\n[[After]]",
        "Text[^1]\n\n[^1]: https://example.com\n[^2]: A note\n:::gm\n[[Secret]]\n:::",
        "[[A]]\r\n[[B]]\r[[C]]",
    ],
)
def test_the_count_of_a_pages_links_is_what_reading_them_finds(text):
    links, references = wiki_links.parse(text)
    assert wiki_links.count(text) == len(links) + len(references)


async def test_a_fresh_page_is_indexed_as_any_other_and_says_how_many(db, gm_user):
    data = _base()
    data["lore_entries"] = _pages(2, body="[[Page 0]] [[Page 1]]\n\n[^1]: A note.")
    campaign = await import_service.import_campaign(_Archive(data), gm_user, db)
    await db.flush()
    page = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == campaign.id))
    ).first()

    async def rows() -> tuple[int, int]:
        return (
            await db.scalar(
                select(func.count())
                .select_from(LoreLink)
                .where(LoreLink.from_entry_id == page.id)
            ),
            await db.scalar(
                select(func.count())
                .select_from(LoreReference)
                .where(LoreReference.lore_entry_id == page.id)
            ),
        )

    assert await rows() == (2, 1)
    # Indexed again the ordinary way, it is rewritten and not added to.
    assert await wiki_links.index_page(db, page) == 3
    await db.flush()
    assert await rows() == (2, 1)


# ── The sessions' numbers ────────────────────────────────────────────────────


async def test_many_numbers_at_once_are_the_numbers_one_at_a_time_gives(db, gm_user):
    one, many = (
        Campaign(id=uuid.uuid4(), name=name, owner_id=gm_user.id, next_session_number=8)
        for name in ("One at a time", "All at once")
    )
    db.add_all([one, many])
    await db.flush()
    singly = [await allocate_session_number(db, one.id) for _ in range(5)]
    first = await allocate_session_numbers(db, many.id, 5)
    assert singly == [first + place for place in range(5)] == [8, 9, 10, 11, 12]
    await db.refresh(one)
    await db.refresh(many)
    assert one.next_session_number == many.next_session_number == 13
    assert await allocate_session_numbers(db, many.id, 1) == 13
    with pytest.raises(ValueError):
        await allocate_session_numbers(db, many.id, 0)
    with pytest.raises(LookupError):
        await allocate_session_numbers(db, uuid.uuid4(), 2)


async def test_an_import_numbers_its_sessions_in_one_statement(db, gm_user):
    """Kept numbers are kept, the rest follow the highest in the order the
    backfill used (made, then held, then the file's order), exactly as when
    each was a statement of its own, and the counter ends past them all."""
    data = _base()
    data["sessions"] = [
        {"key": "a", "title": "a", "created_at": "2024-03-01T00:00:00Z"},
        {"key": "b", "title": "b", "number": 14},
        {"key": "c", "title": "c", "created_at": "2024-01-01T00:00:00Z"},
        {"key": "d", "title": "d", "number": 14},  # taken: numbered with the rest
        {"key": "e", "title": "e", "number": 3},
        {"key": "f", "title": "f", "confirmed_time": "2023-01-01T00:00:00Z"},
    ]
    with _Statements(db) as statements:
        campaign = await import_service.import_campaign(_Archive(data), gm_user, db)
        await db.flush()
    numbers = dict(
        (
            await db.execute(
                select(Session.title, Session.number).where(
                    Session.campaign_id == campaign.id
                )
            )
        ).all()
    )
    assert numbers == {"b": 14, "e": 3, "c": 15, "a": 16, "f": 17, "d": 18}
    await db.refresh(campaign)
    assert campaign.next_session_number == 19
    allocations = [
        statement
        for statement, _arguments in statements.sent
        if "next_session_number = next_session_number +" in statement
    ]
    assert len(allocations) == 1
