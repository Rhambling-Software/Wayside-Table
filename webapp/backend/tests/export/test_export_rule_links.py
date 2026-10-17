"""A rule's link to its rules pack in the campaign export, and back in on
import (#1070; export schema 19).

A rule on the shelf, a pinned rule, a rule in a prep sheet and a page made
from a pack's record each point at that record. Before schema 19 none of the
four links travelled. These tests move a campaign and look at each of them
against a server that has the same pack, another version of it with and
without the record, and no such pack; and at the things a link must never be
made to: a pack an admin disabled, one under a notice nobody has decided, a
campaign's own pack, and anything a file names by an id.

One database is both servers here. "Another server" is made by loading the
pack again after the export, which gives every record a new id, exactly as
another server's records have other ids.

The table is the discussions tests' (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

import copy
import io
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.models.content_notice import ContentNotice
from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry
from app.models.prep_item import PrepItem
from app.models.reference_entry import ReferenceEntry
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.services import game_system_service, rules_archive
from tests.export.test_export_prep_shelf import (
    _add_card,
    _export,
    _ok,
    _sessions,
    _shelf,
    _zip,
)
from tests.test_reference_search import make_entry, make_pack
from tests.import_answer import import_answer

PACK_KEY = "amberwake-bestiary"
SHA_ONE = "a1" * 32
SHA_TWO = "b2" * 32

NOTHING = {
    "relinked": 0,
    "other_version": 0,
    "left_alone": 0,
    "no_pack": 0,
    "no_entry": 0,
}


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _records(db, pack: ContentPack, *, drowner: bool = True) -> dict:
    """Load the pack's records, as a pack's import does: every one is a new
    row with a new id."""
    await db.execute(delete(ReferenceEntry).where(ReferenceEntry.pack_id == pack.id))
    out = {}
    if drowner:
        out["drowner"] = await make_entry(
            db,
            pack,
            slug="tide-drowner",
            name="Tide Drowner",
            summary="A thing of kelp and cold hands.",
            stats={"hp": 22},
        )
    out["hag"] = await make_entry(
        db, pack, slug="salt-hag", name="Salt Hag", summary="She sells calm weather."
    )
    await db.flush()
    return out


async def _seed(api, world, db) -> dict:
    """A campaign with a rule in each of the four places one can be."""
    w = world
    now = datetime.now(timezone.utc)
    w.played.confirmed_time = now - timedelta(days=7)
    w.upcoming.confirmed_time = now + timedelta(days=7)
    pack = await make_pack(db, key=PACK_KEY)
    pack.version = "1.0"
    pack.source = {"filename": "amberwake.zip", "sha256": SHA_ONE, "bytes": 10}
    records = await _records(db, pack)
    drowner, hag = records["drowner"], records["hag"]

    card = await _add_card(
        api, w.played, card_kind="rule", reference_entry_id=str(drowner.id)
    )
    await _ok(
        await api("dana", "POST", f"/api/sessions/{w.played.id}/shelf/{card['id']}/pin")
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.upcoming.id}/prep/items",
            json={"kind": "rule", "reference_entry_id": str(drowner.id)},
        ),
        201,
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"/api/reference/{hag.id}/make-ours",
            json={"campaign_id": str(w.campaign.id), "title": "Old Mother Brine"},
        ),
        201,
    )
    return {"pack": pack, "drowner": drowner, "hag": hag}


def _rule_rows(data: dict) -> list[dict]:
    """Every row of the file that is a rule's: cards, pins and prep items."""
    return [
        row
        for rows in (
            data["shelf"]["cards"],
            data["shelf"]["pins"],
            data["prep"]["items"],
        )
        for row in rows
        if row.get("card_kind", row.get("kind")) == "rule"
    ]


def _page_rows(data: dict) -> list[dict]:
    return [p for p in data["lore_entries"] if p["title"] == "Old Mother Brine"]


async def _import(api, content: bytes) -> tuple[uuid.UUID, dict]:
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return uuid.UUID(body["id"]), body["rule_links"]


async def _links(db, campaign_id) -> dict[str, list]:
    """What each rule of the campaign points at, as the database has it:
    the record's id, or None."""
    await db.flush()
    fresh = {"populate_existing": True}
    sessions = [s.id for s in (await _sessions(db, campaign_id)).values()]
    cards = (
        await db.scalars(
            select(ShelfCard)
            .where(ShelfCard.session_id.in_(sessions), ShelfCard.card_kind == "rule")
            .execution_options(**fresh)
        )
    ).all()
    pins = (
        await db.scalars(
            select(ShelfPin)
            .where(ShelfPin.campaign_id == campaign_id, ShelfPin.card_kind == "rule")
            .execution_options(**fresh)
        )
    ).all()
    items = (
        await db.scalars(
            select(PrepItem)
            .where(PrepItem.campaign_id == campaign_id, PrepItem.kind == "rule")
            .execution_options(**fresh)
        )
    ).all()
    page = await db.scalar(
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id, LoreEntry.title == "Old Mother Brine"
        )
        .execution_options(**fresh)
    )
    assert cards and pins and items and page is not None
    return {
        "cards": [c.reference_entry_id for c in cards],
        "pins": [p.reference_entry_id for p in pins],
        "items": [i.reference_entry_id for i in items],
        "page": [page.source_reference_entry_id],
        "snapshots": [r.snapshot for r in (*cards, *pins, *items)],
    }


async def _reads_alone(api, db, campaign_id) -> None:
    """A rule with no link still reads: its card shows what it kept."""
    played = (await _sessions(db, campaign_id))["The Tidewright's Bargain"]
    [card] = [c for c in await _shelf(api, played.id) if c["card_kind"] == "rule"]
    assert card["reference_entry_id"] is None
    assert card["snapshot"]["title"] == "Tide Drowner"
    assert card["snapshot"]["stats"] == {"hp": 22}
    assert card["pinned"] is True


# ── What the file says ───────────────────────────────────────────────────────


async def test_the_export_names_the_pack_and_the_record_and_no_id(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)

    assert data["schema_version"] == "21"
    rules = _rule_rows(data)
    assert len(rules) == 3
    for row in rules:
        assert row["rule_ref"] == {
            "pack": {
                "key": PACK_KEY,
                "scope": "instance",
                "system_key": "dnd5e",
                "version": "1.0",
                "sha256": SHA_ONE,
            },
            "kind": "creature",
            "slug": "tide-drowner",
        }
    [page] = _page_rows(data)
    assert page["based_on_rule"]["slug"] == "salt-hag"
    assert page["based_on_rule"]["pack"]["key"] == PACK_KEY
    # Every other row and page says it has none.
    assert all(
        c["rule_ref"] is None
        for c in data["shelf"]["cards"]
        if c["card_kind"] != "rule"
    )
    assert all(
        p["based_on_rule"] is None
        for p in (*data["lore_entries"], *data["wiki_bin"]["pages"])
        if p["title"] != "Old Mother Brine"
    )
    # No record's id is in the file.
    text = zipfile.ZipFile(io.BytesIO(content)).read("data.json").decode()
    assert str(seeded["drowner"].id) not in text
    assert str(seeded["hag"].id) not in text


# ── The three cases ──────────────────────────────────────────────────────────


async def test_the_same_pack_at_the_same_version_is_linked_again(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    old = {seeded["drowner"].id, seeded["hag"].id}
    # Another server's copy of the same pack: the same records, other ids.
    here = await _records(db, seeded["pack"])

    new_id, report = await _import(api, content)

    links = await _links(db, new_id)
    for place in ("cards", "pins", "items"):
        assert set(links[place]) == {here["drowner"].id}, place
    assert links["page"] == [here["hag"].id]
    assert not old & {here["drowner"].id, here["hag"].id}
    rows = len(_rule_rows(data)) + 1
    assert report == {**NOTHING, "relinked": rows}
    # The card's own copy is as it was, and names this server's pack.
    for snapshot in links["snapshots"]:
        assert snapshot["title"] == "Tide Drowner"
        assert snapshot["pack_id"] == str(seeded["pack"].id)
    # The GM can open it: the shelf says which record the card is.
    played = (await _sessions(db, new_id))["The Tidewright's Bargain"]
    [card] = [c for c in await _shelf(api, played.id) if c["card_kind"] == "rule"]
    assert card["reference_entry_id"] == str(here["drowner"].id)
    page = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_id, LoreEntry.title == "Old Mother Brine"
        )
    )
    read = await _ok(
        await api("dana", "GET", f"/api/campaigns/{new_id}/lore/{page.id}")
    )
    assert read["entry"]["source_reference_entry_id"] == str(here["hag"].id)


async def test_another_version_with_the_record_is_linked_and_said_so(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    pack = seeded["pack"]
    pack.version = "2.0"
    pack.source = {"filename": "amberwake-2.zip", "sha256": SHA_TWO, "bytes": 12}
    here = await _records(db, pack)

    new_id, report = await _import(api, content)

    links = await _links(db, new_id)
    assert set(links["cards"]) == {here["drowner"].id}
    assert links["page"] == [here["hag"].id]
    rows = len(_rule_rows(data)) + 1
    assert report == {**NOTHING, "relinked": rows, "other_version": rows}


async def test_another_version_without_the_record_leaves_it_alone(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    pack = seeded["pack"]
    pack.version = "2.0"
    pack.source = {"filename": "amberwake-2.zip", "sha256": SHA_TWO, "bytes": 12}
    # Version 2 dropped the Tide Drowner and kept the Salt Hag.
    here = await _records(db, pack, drowner=False)

    new_id, report = await _import(api, content)

    links = await _links(db, new_id)
    for place in ("cards", "pins", "items"):
        assert set(links[place]) == {None}, place
    assert links["page"] == [here["hag"].id]
    rules = len(_rule_rows(data))
    assert report == {
        "relinked": 1,
        "other_version": 1,
        "left_alone": rules,
        "no_pack": 0,
        "no_entry": rules,
    }
    await _reads_alone(api, db, new_id)


async def test_a_record_of_another_kind_by_the_same_name_is_not_it(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    await _records(db, seeded["pack"], drowner=False)
    await make_entry(
        db, seeded["pack"], slug="tide-drowner", name="Tide Drowner", kind="spell"
    )

    new_id, report = await _import(api, content)

    assert set((await _links(db, new_id))["cards"]) == {None}
    assert report["no_entry"] == len(_rule_rows(data))


async def test_a_pack_this_server_does_not_have_leaves_every_rule_alone(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    await db.execute(delete(ContentPack).where(ContentPack.id == seeded["pack"].id))
    await db.flush()

    new_id, report = await _import(api, content)

    links = await _links(db, new_id)
    for place in ("cards", "pins", "items", "page"):
        assert set(links[place]) == {None}, place
    rows = len(_rule_rows(data)) + 1
    assert report == {**NOTHING, "left_alone": rows, "no_pack": rows}
    await _reads_alone(api, db, new_id)
    # And its prep item, from what it kept.
    upcoming = (await _sessions(db, new_id))["Kettlebridge at dusk"]
    sheet = await _ok(await api("dana", "GET", f"/api/sessions/{upcoming.id}/prep"))
    [item] = [i for i in sheet["items"] if i["kind"] == "rule"]
    assert item["reference_entry_id"] is None
    assert item["snapshot"]["title"] == "Tide Drowner"


# ── What a link is never made to ─────────────────────────────────────────────


async def _all_alone(api, db, content, data) -> None:
    new_id, report = await _import(api, content)
    links = await _links(db, new_id)
    for place in ("cards", "pins", "items", "page"):
        assert set(links[place]) == {None}, place
    rows = len(_rule_rows(data)) + 1
    # The answer does not say why: a pack taken down reads as one not here.
    assert report == {**NOTHING, "left_alone": rows, "no_pack": rows}
    await _reads_alone(api, db, new_id)


@pytest.mark.parametrize("status", ["disabled", "importing", "failed"])
async def test_a_pack_that_is_not_in_use_is_not_linked_to(api, world, db, status):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    await _records(db, seeded["pack"])
    pack = await db.get(ContentPack, seeded["pack"].id)
    pack.status = status
    await db.flush()

    await _all_alone(api, db, content, data)


def _notice(pack_id, status: str) -> ContentNotice:
    return ContentNotice(
        reporter_name="A. Rightsholder",
        reporter_contact="rights@example.invalid",
        claim="The bestiary reprints our creatures.",
        targets={"pack_ids": [str(pack_id)], "record_ids": [], "text": ""},
        status=status,
    )


@pytest.mark.parametrize("status", ["received", "reviewing"])
async def test_a_pack_under_an_undecided_notice_is_not_linked_to(
    api, world, db, status
):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    await _records(db, seeded["pack"])
    db.add(_notice(seeded["pack"].id, status))
    await db.flush()

    await _all_alone(api, db, content, data)


async def test_a_notice_that_was_turned_down_does_not_stop_a_link(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    here = await _records(db, seeded["pack"])
    db.add(_notice(seeded["pack"].id, "rejected"))
    db.add(_notice(uuid.uuid4(), "received"))
    await db.flush()

    new_id, report = await _import(api, content)

    assert set((await _links(db, new_id))["cards"]) == {here["drowner"].id}
    assert report["left_alone"] == 0


async def test_a_pack_of_another_game_is_not_the_same_pack(api, world, db):
    seeded = await _seed(api, world, db)
    content, data = await _export(api, world)
    systems = await game_system_service.ensure_builtin_systems(db)
    await db.execute(delete(ContentPack).where(ContentPack.id == seeded["pack"].id))
    other = await make_pack(db, key=PACK_KEY, system_id=systems["pf2e"].id)
    await _records(db, other)

    await _all_alone(api, db, content, data)


async def test_a_campaigns_own_pack_is_never_matched_to_an_instance_pack(
    api, world, db
):
    """A campaign's own pack stays behind with the campaign. An instance pack
    that happens to have its key is another pack."""
    w = world
    own = await make_pack(
        db, key="house-rules", scope="campaign", campaign_id=w.campaign.id
    )
    entry = await make_entry(db, own, slug="tide-drowner", name="Tide Drowner")
    await _add_card(api, w.played, card_kind="rule", reference_entry_id=str(entry.id))
    content, data = await _export(api, world)
    [row] = _rule_rows(data)
    assert row["rule_ref"]["pack"]["scope"] == "campaign"
    # Another campaign's pack of that key, and an instance pack of that key.
    theirs = await make_pack(
        db, key="house-rules", scope="campaign", campaign_id=w.other_campaign.id
    )
    await make_entry(db, theirs, slug="tide-drowner", name="Tide Drowner")
    instance = await make_pack(db, key="house-rules")
    await make_entry(db, instance, slug="tide-drowner", name="Tide Drowner")
    await db.flush()

    new_id, report = await _import(api, content)

    played = (await _sessions(db, new_id))["The Tidewright's Bargain"]
    [card] = await _shelf(api, played.id)
    assert card["reference_entry_id"] is None
    assert card["snapshot"]["title"] == "Tide Drowner"
    assert report == {**NOTHING, "left_alone": 1, "no_pack": 1}
    # Relabelled as an instance pack's by hand, it is that instance pack's
    # record: one every campaign may search, and nobody's private one.
    edited = copy.deepcopy(data)
    _rule_rows(edited)[0]["rule_ref"]["pack"]["scope"] = "instance"
    new_id, report = await _import(api, _zip(edited))
    played = (await _sessions(db, new_id))["The Tidewright's Bargain"]
    [card] = await _shelf(api, played.id)
    linked = await db.get(ReferenceEntry, uuid.UUID(card["reference_entry_id"]))
    assert linked.pack_id == instance.id


# ── Files somebody edited ────────────────────────────────────────────────────

GOOD = {
    "pack": {"key": PACK_KEY, "scope": "instance", "system_key": "dnd5e"},
    "kind": "creature",
    "slug": "tide-drowner",
}


def _bad_refs() -> list:
    def with_pack(**changes) -> dict:
        return {**GOOD, "pack": {**GOOD["pack"], **changes}}

    return [
        "tide-drowner",
        7,
        True,
        [],
        [GOOD],
        {},
        {"pack": PACK_KEY, "kind": "creature", "slug": "tide-drowner"},
        {**GOOD, "slug": None},
        {**GOOD, "slug": ""},
        {**GOOD, "slug": 12},
        {**GOOD, "slug": "x" * (rules_archive.SLUG_MAX + 1)},
        {**GOOD, "slug": "tide-drowner\x00"},
        {**GOOD, "slug": "tide-\ud800drowner"},
        {**GOOD, "kind": "not-a-kind"},
        {**GOOD, "kind": ["creature"]},
        with_pack(key="k" * (rules_archive.KEY_MAX + 1)),
        with_pack(key=None),
        with_pack(key="amber\x00wake"),
        with_pack(scope="everywhere"),
        with_pack(scope=None),
        with_pack(system_key=None),
        with_pack(system_key="s" * (rules_archive.SYSTEM_KEY_MAX + 1)),
        with_pack(version=3),
        with_pack(version="v" * (rules_archive.VERSION_MAX + 1)),
        with_pack(sha256="abc"),
        with_pack(sha256=["a" * 64]),
    ]


def test_the_good_reference_reads_and_each_bad_one_does_not():
    assert rules_archive.read(GOOD) is not None
    for bad in _bad_refs():
        assert rules_archive.read(bad) is None, bad


async def test_a_reference_that_is_not_one_is_ignored_not_an_error(api, world, db):
    seeded = await _seed(api, world, db)
    _, data = await _export(api, world)
    await _records(db, seeded["pack"])
    bad = _bad_refs()
    # Enough rule cards to carry every bad reference, each on the first shelf.
    template = next(c for c in data["shelf"]["cards"] if c["card_kind"] == "rule")
    data["shelf"]["cards"] = [
        {**template, "key": f"bad-{n}", "pin_key": None, "rule_ref": ref}
        for n, ref in enumerate(bad)
    ]
    for n, row in enumerate([*data["shelf"]["pins"], *data["prep"]["items"]]):
        row["rule_ref"] = bad[n % len(bad)]
    _page_rows(data)[0]["based_on_rule"] = bad[0]

    new_id, report = await _import(api, _zip(data))

    links = await _links(db, new_id)
    assert len(links["cards"]) == len(bad)
    for place in ("cards", "pins", "items", "page"):
        assert set(links[place]) == {None}, place
    # Not a reference, so not a rule that lost its pack either.
    assert report == NOTHING


async def test_an_id_in_the_file_links_nothing(api, world, db):
    """Nothing is linked by an id the file gives: not in place of a reference,
    and not beside one."""
    seeded = await _seed(api, world, db)
    _, data = await _export(api, world)
    here = await _records(db, seeded["pack"])
    drowner, hag = here["drowner"], here["hag"]
    ids = {
        "entry_id": str(hag.id),
        "id": str(hag.id),
        "reference_entry_id": str(hag.id),
        "pack_id": str(seeded["pack"].id),
    }

    # An id in place of the names: no reference at all.
    by_id = copy.deepcopy(data)
    for row in _rule_rows(by_id):
        row["rule_ref"] = dict(ids)
        row.update(reference_entry_id=str(hag.id))
    _page_rows(by_id)[0]["based_on_rule"] = dict(ids)
    _page_rows(by_id)[0]["source_reference_entry_id"] = str(drowner.id)
    new_id, report = await _import(api, _zip(by_id))
    links = await _links(db, new_id)
    for place in ("cards", "pins", "items", "page"):
        assert set(links[place]) == {None}, place
    assert report == NOTHING

    # An id beside the names: the names decide, and the id is not read.
    beside = copy.deepcopy(data)
    for row in _rule_rows(beside):
        row["rule_ref"] = {**row["rule_ref"], **ids}
        row["rule_ref"]["pack"]["id"] = str(uuid.uuid4())
        row.update(reference_entry_id=str(hag.id))
    new_id, report = await _import(api, _zip(beside))
    links = await _links(db, new_id)
    for place in ("cards", "pins", "items"):
        assert set(links[place]) == {drowner.id}, place


async def test_a_shelf_takes_one_card_of_a_record_and_the_second_stands_alone(
    api, world, db
):
    seeded = await _seed(api, world, db)
    _, data = await _export(api, world)
    here = await _records(db, seeded["pack"])
    [first] = [c for c in data["shelf"]["cards"] if c["card_kind"] == "rule"]
    data["shelf"]["cards"].append(
        {**first, "key": "again", "pin_key": None, "tonight_notes": "The second."}
    )

    new_id, report = await _import(api, _zip(data))

    links = await _links(db, new_id)
    assert sorted(links["cards"], key=str) == sorted(
        [here["drowner"].id, None], key=str
    )
    assert report["left_alone"] == 1
    assert report["no_pack"] == 0 and report["no_entry"] == 0
    played = (await _sessions(db, new_id))["The Tidewright's Bargain"]
    assert len(await _shelf(api, played.id)) == 2


async def test_a_reference_on_a_row_that_is_not_a_rule_is_not_read(api, world, db):
    seeded = await _seed(api, world, db)
    await _add_card(api, world.played, card_kind="note", title="Toll", text="Paid.")
    _, data = await _export(api, world)
    await _records(db, seeded["pack"])
    [note] = [c for c in data["shelf"]["cards"] if c["card_kind"] == "note"]
    note["rule_ref"] = copy.deepcopy(_rule_rows(data)[0]["rule_ref"])

    new_id, report = await _import(api, _zip(data))

    played = (await _sessions(db, new_id))["The Tidewright's Bargain"]
    [card] = [c for c in await _shelf(api, played.id) if c["card_kind"] == "note"]
    assert card["reference_entry_id"] is None
    assert report["relinked"] == len(_rule_rows(data)) + 1


# ── Older files ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("version", ["15", "17", "18"])
@pytest.mark.parametrize("with_the_fields", [True, False])
async def test_a_file_older_than_19_links_nothing_whatever_it_holds(
    api, world, db, version, with_the_fields
):
    """A schema 18 file imports as it did: every rule stands alone. One that
    claims 18 and carries the new fields has them left unread."""
    seeded = await _seed(api, world, db)
    _, data = await _export(api, world)
    # The pack is here, at the same version, with the same records.
    data["schema_version"] = version
    if not with_the_fields:
        for row in (
            *data["shelf"]["cards"],
            *data["shelf"]["pins"],
            *data["prep"]["items"],
        ):
            del row["rule_ref"]
        for page in (*data["lore_entries"], *data["wiki_bin"]["pages"]):
            del page["based_on_rule"]

    new_id, report = await _import(api, _zip(data))

    links = await _links(db, new_id)
    for place in ("cards", "pins", "items", "page"):
        assert set(links[place]) == {None}, place
    assert report == NOTHING
    await _reads_alone(api, db, new_id)
    assert seeded["drowner"].id is not None


async def test_a_file_with_no_rules_says_nothing_about_them(api, world, db):
    content, data = await _export(api, world)
    assert _rule_rows(data) == []
    _, report = await _import(api, content)
    assert report == NOTHING


async def test_a_file_from_a_newer_quest_board_is_still_refused(api, world, db):
    await _seed(api, world, db)
    _, data = await _export(api, world)
    data["schema_version"] = "22"
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(data), "application/zip")},
        )
    )
    assert response.status_code == 422, response.text
    assert "up to version 21" in response.json()["detail"]


# ── Bounds ───────────────────────────────────────────────────────────────────


async def test_an_import_looks_for_so_many_records_and_no_more(
    api, world, db, monkeypatch
):
    """Past the bound a rule stands alone; the import is not refused."""
    seeded = await _seed(api, world, db)
    _, data = await _export(api, world)
    await _records(db, seeded["pack"])
    monkeypatch.setattr(rules_archive, "REFS_MAX", 1)
    # The page's record is the second different one the file names.
    new_id, report = await _import(api, _zip(data))

    links = await _links(db, new_id)
    assert None in {*links["cards"], *links["page"]}
    assert report["relinked"] >= 1 and report["left_alone"] >= 1
