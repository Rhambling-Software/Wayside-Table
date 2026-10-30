"""Handout files and the map in a campaign's export, and back in on import
(#991 part 2; export schema 18).

Before this an export carried a page's picture and no other file: a handout
came back without its PDF, and no part of the map travelled at all. These
tests put files and a map on the old campaign through the ordinary routes,
move the campaign, and look at the new one **on disk and in the database**:

* **Files**: each attachment comes back on its page, checked as its upload
  was, under a new name in the new campaign's **private** store and nowhere
  else; a binned page's file travels only in the bin; an archive entry's name
  is never a path.
* **The map**: atlases, maps, markers, links and the trail come back with
  every reference pointing at the new campaign's rows; ``table`` and
  ``party`` are kept and everything else is the GMs'; a marker narrowed to
  the GMs is not "revealed". A map's picture is copied in, the worker checks
  it and cuts its tiles, and until then the map has no image.
* **The limit**: a file with no room is left out and listed, by the export
  (its README) and by the import (its answer). Everything else still comes.
* **A file that is not what it says** refuses the import, and a refused
  import leaves no file behind, whichever entry refused it.
* **An older file** imports as it did, and one that claims to be older has
  its ``atlas`` and its ``attachments`` left unread.

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana
runs *The Amberwake Accord*; Priya plays Ossian Vale.
"""

from __future__ import annotations

import asyncio
import errno
import io
import itertools
import json
import random
import threading
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import select

from app.models.lore_entry import (
    LoreAttachment,
    LoreEntry,
    LoreEntryAudiencePerson,
    LoreType,
)
from app.models.map import (
    Atlas,
    Map,
    MapLink,
    MapMarker,
    MapMarkerAudiencePerson,
    TrailStop,
)
from app.models.party import Party
from app.models.session import Session
from app.routers import maps as maps_router
from app.services import (
    archive_zip,
    atlas_archive,
    files_archive,
    files_service,
    image_service,
    party_service,
)
from app.services.archive_zip import Archive
from app.tasks import map_tiles
from tests.export.test_export_bin import _export, _join, _ok, _rows
from tests.import_answer import import_answer

MB = 1024 * 1024

# ── Files to carry ───────────────────────────────────────────────────────────


def _png(size=(64, 32), colour=(10, 20, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color=colour).save(out, format="PNG")
    return out.getvalue()


def _pdf(pages: int = 2) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _busy_png(size=(300, 300)) -> bytes:
    """A picture that does not compress, so its file has some size."""
    noise = random.Random(991).randbytes(size[0] * size[1] * 3)
    out = io.BytesIO()
    Image.frombytes("RGB", size, noise).save(out, format="PNG")
    return out.getvalue()


TEXT = b"The harbour office opens at the second bell.\nAsk for the ledger clerk.\n"
NOT_A_FILE = bytes(range(256)) * 8  # no type an upload takes

HANDOUT = "The harbourmaster's letter"
SECRET = "The Survey Office's cipher"
FOR_PRIYA = "What Ossian found in the margins"
BINNED = "A burnt manifest"


def _base(campaign_id) -> str:
    return f"/api/campaigns/{campaign_id}"


async def _post(api, content: bytes):
    return import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )


async def _import(api, content: bytes) -> tuple[uuid.UUID, dict]:
    response = await _post(api, content)
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"]), response.json()


_uploaded = itertools.count()


async def _attach(api, db, world, page: LoreEntry, name: str, content: bytes) -> dict:
    made = await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{page.id}/attachments",
            files={"file": (name, content, "application/octet-stream")},
        ),
        201,
    )
    # Each upload is its own moment, as it is outside a test's one
    # transaction: a page's files are listed in the order they were added.
    row = await db.get(LoreAttachment, uuid.UUID(made["id"]))
    row.created_at = datetime(2026, 3, 1, tzinfo=timezone.utc) + timedelta(
        seconds=next(_uploaded)
    )
    await db.flush()
    return made


async def _page(db, world, title: str, **kw) -> LoreEntry:
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.document,
        title=title,
        body="",
        **kw,
    )
    db.add(page)
    await db.flush()
    return page


def _private(media_root: Path, campaign_id) -> Path:
    return media_root / "private" / "campaigns" / str(campaign_id)


def _files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


def _campaign_dirs(media_root: Path) -> set[str]:
    """Every campaign that has anything stored, private or public."""
    found = set()
    for parent in (media_root / "private" / "campaigns", media_root / "campaigns"):
        if parent.exists():
            found |= {p.name for p in parent.iterdir()}
    return found


async def _upload_map(api, db, m: Map, picture: bytes, queued) -> None:
    """A GM uploads *picture* as *m*'s, and the worker checks it (#1074).

    The route only stores the upload and asks the worker. This is the
    worker's check, in the test's own session, and no more of the task than
    that: the map is left as an upload leaves it once it has passed, with
    its picture and its tiles still to cut.
    """
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(m.campaign_id)}/maps/{m.id}/image",
            files={"file": ("map.png", picture, "image/png")},
        )
    )
    assert queued.pop() == str(m.id)
    failure = await map_tiles._check_uploaded_picture(
        db,
        m,
        files_service.uploaded_map_path(m.campaign_id, m.id),
        files_service.uploaded_map_checking_path(m.campaign_id, m.id),
    )
    assert failure is None, failure


async def _seed(api, world, db, queued) -> dict:
    """Files of each kind and a map with everything on it, made as a GM
    makes them."""
    w = world
    base = _base(w.campaign.id)
    now = datetime.now(timezone.utc)

    # ── Pages and their files ────────────────────────────────────────────
    handout = await _page(db, w, HANDOUT, audience_kind="table")
    secret = await _page(db, w, SECRET, audience_kind="gm")
    chosen = await _page(db, w, FOR_PRIYA, audience_kind="chosen")
    db.add(LoreEntryAudiencePerson(lore_entry_id=chosen.id, user_id=w.id("priya")))
    binned = await _page(db, w, BINNED, audience_kind="table")
    await db.flush()
    await _attach(api, db, w, handout, "letter.pdf", _pdf(3))
    await _attach(api, db, w, handout, "seal.png", _png((40, 40), (200, 30, 30)))
    await _attach(api, db, w, handout, "hours.txt", TEXT)
    await _attach(api, db, w, secret, "cipher.pdf", _pdf(1))
    await _attach(api, db, w, chosen, "margins.png", _png((20, 10), (1, 2, 3)))
    await _attach(
        api, db, w, binned, "manifest.txt", b"Forty casks, none of them wine.\n"
    )
    assert (await api("dana", "DELETE", f"{base}/lore/{binned.id}")).status_code == 204

    # ── Two atlases, three maps, two with a picture ──────────────────────
    coast = Atlas(
        campaign_id=w.campaign.id,
        name="The Amber Coast",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    prep = Atlas(
        campaign_id=w.campaign.id,
        name="Dana's prep",
        audience_kind="gm",
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    db.add_all([coast, prep])
    await db.flush()
    region = Map(
        campaign_id=w.campaign.id,
        atlas_id=coast.id,
        name="The coast road",
        scale_label="1 hex = 6 miles",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    halls = Map(
        campaign_id=w.campaign.id,
        atlas_id=coast.id,
        name="The Drowned Halls",
        audience_kind="party",
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    vault = Map(
        campaign_id=w.campaign.id,
        atlas_id=prep.id,
        name="The vault under the office",
        audience_kind="gm",
        created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
    )
    db.add_all([region, halls, vault])
    await db.flush()
    coast.root_map_id = region.id
    for m, picture in (
        (region, _busy_png((300, 300))),
        (halls, _png((120, 80), (40, 40, 40))),
    ):
        await _upload_map(api, db, m, picture, queued)

    # ── Markers, one of each audience ────────────────────────────────────
    def marker(on: Map, label: str, kind: str = "place", **kw) -> MapMarker:
        k = MapMarker(
            map_id=on.id,
            x=kw.pop("x", 10.0),
            y=kw.pop("y", 20.0),
            kind=kind,
            label=label,
            audience_people=[],
            **kw,
        )
        db.add(k)
        return k

    harbour = marker(
        region, "Kettlebridge harbour", lore_entry_id=handout.id, x=1.5, y=2.5
    )
    stair = marker(region, "The tide stair", kind="portal", child_map_id=halls.id)
    camp = marker(region, "The party's camp", audience_kind="party")
    cache = marker(region, "The smugglers' cache", kind="danger", audience_kind="gm")
    shown = marker(
        region,
        "The wreck of the Amber Gull",
        kind="quest",
        audience_kind="table",
        revealed_at=now,
        org_entry_id=secret.id,
    )
    whispered = marker(
        region,
        "Where Ossian was told to dig",
        kind="note",
        audience_kind="chosen",
        revealed_at=now,
    )
    whispered.audience_people = [MapMarkerAudiencePerson(user_id=w.id("priya"))]
    mine = marker(
        region,
        "Dana's own note",
        kind="note",
        audience_kind="mine",
        audience_user_id=w.id("dana"),
    )
    door = marker(halls, "The sealed door", line="It opens at low tide.")
    by_bin = marker(halls, "Where the manifest burnt", lore_entry_id=binned.id)
    await db.flush()
    halls.parent_marker_id = stair.id

    # ── A link between two maps, and one the GMs keep ────────────────────
    db.add_all(
        [
            MapLink(
                from_marker_id=stair.id,
                to_marker_id=door.id,
                note="Two hours at low tide",
            ),
            MapLink(
                from_marker_id=cache.id,
                to_marker_id=harbour.id,
                note="By night",
                audience_kind="gm",
            ),
        ]
    )

    # ── The party's trail ────────────────────────────────────────────────
    party = await party_service.ensure_main_party(db, w.campaign.id)
    db.add_all(
        [
            TrailStop(
                party_id=party.id,
                session_id=w.played.id,
                marker_id=harbour.id,
                days_on_road=0,
                created_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            ),
            TrailStop(
                party_id=party.id,
                map_id=halls.id,
                x=33.0,
                y=44.0,
                days_on_road=3,
                created_at=datetime(2026, 2, 2, tzinfo=timezone.utc),
            ),
        ]
    )
    await db.flush()
    return {
        "pages": {p.title: p for p in (handout, secret, chosen, binned)},
        "maps": {m.name: m for m in (region, halls, vault)},
        "atlases": {a.name: a for a in (coast, prep)},
        "markers": {
            k.label: k
            for k in (harbour, stair, camp, cache, shown, whispered, mine, door, by_bin)
        },
        "party": party,
    }


def _rewrite(content: bytes, change=None, **entries: bytes | None) -> bytes:
    """*content* with ``data.json`` passed through *change*, and the entries
    named (a dict, through ``**``) replaced or, given None, dropped."""
    source = zipfile.ZipFile(io.BytesIO(content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name in source.namelist():
            body = source.read(name)
            if name == "data.json" and change is not None:
                data = json.loads(body)
                change(data)
                body = json.dumps(data).encode()
            elif name in entries:
                if entries[name] is None:
                    continue
                body = entries[name]
            zf.writestr(name, body)
    return out.getvalue()


async def _new_rows(db, new_id) -> dict:
    pages = {e.title: e for e in await _rows(db, LoreEntry, new_id)}
    atlases = {a.name: a for a in await _rows(db, Atlas, new_id)}
    maps = {m.name: m for m in await _rows(db, Map, new_id)}
    markers = {
        k.label: k
        for k in (
            await db.scalars(
                select(MapMarker).where(
                    MapMarker.map_id.in_([m.id for m in maps.values()])
                )
            )
        ).all()
    }
    return {"pages": pages, "atlases": atlases, "maps": maps, "markers": markers}


# ── The file ─────────────────────────────────────────────────────────────────


async def test_the_export_carries_each_file_once_and_the_map(
    api, world, db, media_root, queued
):
    seeded = await _seed(api, world, db, queued)
    _, archive, data = await _export(api, world)
    assert data["schema_version"] == "21"

    pages = {p["title"]: p for p in data["lore_entries"]}
    # Each attachment is on its page's own object, in upload order, and its
    # entry holds the stored file's bytes.
    assert [a["kind"] for a in pages[HANDOUT]["attachments"]] == [
        "pdf",
        "image",
        "text",
    ]
    assert pages[HANDOUT]["attachments"][0]["pages"] == 3
    for title in (HANDOUT, SECRET, FOR_PRIYA):
        rows = (
            await db.scalars(
                select(LoreAttachment)
                .where(LoreAttachment.lore_entry_id == seeded["pages"][title].id)
                .order_by(LoreAttachment.created_at, LoreAttachment.id)
            )
        ).all()
        assert len(rows) == len(pages[title]["attachments"]) > 0
        for row, written in zip(rows, pages[title]["attachments"], strict=True):
            stored = files_service.absolute_path(world.campaign.id, row.path)
            assert written["asset_path"].startswith("media/files/")
            assert archive.read(written["asset_path"]) == stored.read_bytes()
            # Nothing of the stored name, which is the old server's, travels.
            assert stored.stem not in json.dumps(written)

    # A binned page's file is in the bin's own folder, named by nothing a
    # person reads, and on the page's object in ``wiki_bin`` only.
    assert BINNED not in pages
    (in_bin,) = [p for p in data["wiki_bin"]["pages"] if p["title"] == BINNED]
    (binned_file,) = in_bin["attachments"]
    assert binned_file["asset_path"].startswith("media/bin/files/")
    assert (
        archive.read(binned_file["asset_path"]) == b"Forty casks, none of them wine.\n"
    )
    live_files = [n for n in archive.namelist() if n.startswith("media/files/")]
    assert len(live_files) == 5

    # The map: every row, by key, and each picture once. No tiles.
    atlas = data["atlas"]
    assert [a["name"] for a in atlas["atlases"]] == ["The Amber Coast", "Dana's prep"]
    assert [a["audience"] for a in atlas["atlases"]] == [
        {"kind": "table"},
        {"kind": "gm"},
    ]
    maps = {m["name"]: m for m in atlas["maps"]}
    assert maps["The coast road"]["image_asset_path"] == "media/maps/0.png"
    assert maps["The vault under the office"]["image_asset_path"] is None
    region = seeded["maps"]["The coast road"]
    assert archive.read("media/maps/0.png") == (
        files_service.absolute_path(world.campaign.id, region.image_path).read_bytes()
    )
    assert not [n for n in archive.namelist() if "tiles" in n]
    assert sorted(n for n in archive.namelist() if n.startswith("media/maps/")) == [
        "media/maps/0.png",
        "media/maps/1.png",
    ]
    markers = {k["label"]: k for k in atlas["markers"]}
    assert len(markers) == 9
    assert markers["Kettlebridge harbour"]["lore_key"] == pages[HANDOUT]["key"]
    assert (
        markers["The tide stair"]["child_map_key"] == maps["The Drowned Halls"]["key"]
    )
    assert markers["Where the manifest burnt"]["lore_key"] == in_bin["key"]
    assert (
        maps["The Drowned Halls"]["parent_marker_key"]
        == markers["The tide stair"]["key"]
    )
    assert len(atlas["links"]) == 2 and len(atlas["trail"]) == 2
    # No id of the old server is anywhere in the section.
    text = json.dumps(atlas)
    for group in ("maps", "atlases", "markers", "pages"):
        for row in seeded[group].values():
            assert str(row.id) not in text
    assert str(world.campaign.id) not in text and str(world.played.id) not in text
    # The README says nothing was left out.
    assert "left out" not in archive.read("README.md").decode()


async def test_the_files_and_the_map_come_back(
    api, world, db, media_root, queued, walks, worker
):
    seeded = await _seed(api, world, db, queued)
    content, archive, data = await _export(api, world)
    old_private = _private(media_root, world.campaign.id)
    before = {p: p.read_bytes() for p in _files_under(old_private)}
    queued.clear()

    new_id, answer = await _import(api, content)
    assert answer["files_left_out"] == []
    new = await _new_rows(db, new_id)
    new_private = _private(media_root, new_id)

    # ── Files ────────────────────────────────────────────────────────────
    async def files_of(title: str) -> list[LoreAttachment]:
        return list(
            (
                await db.scalars(
                    select(LoreAttachment)
                    .where(LoreAttachment.lore_entry_id == new["pages"][title].id)
                    .order_by(LoreAttachment.created_at, LoreAttachment.id)
                )
            ).all()
        )

    handout = await files_of(HANDOUT)
    assert [(a.kind, a.pages) for a in handout] == [
        ("pdf", 3),
        ("image", None),
        ("text", None),
    ]
    file_pages = {p["title"]: p for p in data["lore_entries"]}
    for row, written in zip(handout, file_pages[HANDOUT]["attachments"], strict=True):
        # Under the new campaign's private directory, by a new random name.
        assert row.path.startswith(f"campaigns/{new_id}/files/")
        stored = files_service.absolute_path(new_id, row.path)
        assert new_private in stored.parents and stored.is_file()
        uuid.UUID(stored.stem)
        carried = archive.read(written["asset_path"])
        if row.kind == "image":
            # What its upload would store: re-encoded, as it was the first time.
            _ext, carried = image_service.validate_and_reencode(
                carried, max_pixels=image_service.PICTURE_MAX_PIXELS
            )
        assert stored.read_bytes() == carried
        assert row.bytes == len(carried)
        assert row.created_by == world.id("dana")

    # A private page's file is on a private page still, and one for a named
    # person is the GMs' now. Neither is anywhere a player could fetch it.
    assert new["pages"][SECRET].audience_kind == "gm"
    assert new["pages"][FOR_PRIYA].audience_kind == "gm"
    assert len(await files_of(SECRET)) == 1 and len(await files_of(FOR_PRIYA)) == 1
    # The binned page's file is on the binned page, in the bin.
    assert new["pages"][BINNED].deleted_at is not None
    (burnt,) = await files_of(BINNED)
    assert files_service.absolute_path(new_id, burnt.path).read_bytes() == (
        b"Forty casks, none of them wine.\n"
    )
    # Nothing of the new campaign is outside the private store, and nothing
    # of the old one moved.
    assert not (media_root / "campaigns" / str(new_id)).exists()
    assert {p: p.read_bytes() for p in _files_under(old_private)} == before
    # A player who joins the new campaign reads the table's handout through
    # the private files route, and neither of the others: not the GMs' page,
    # and not the one that was for her by name (she is not named here; it
    # came back as the GMs').
    await _join(db, world, new_id, "priya")
    for row in handout:
        response = await api("priya", "GET", f"{_base(new_id)}/files/{row.id}")
        assert response.status_code == 200
        assert response.headers["X-Accel-Redirect"] == f"/internal-files/{row.path}"
    for row in [*await files_of(SECRET), *await files_of(FOR_PRIYA)]:
        response = await api("priya", "GET", f"{_base(new_id)}/files/{row.id}")
        assert response.status_code == 404
        assert (
            await api("dana", "GET", f"{_base(new_id)}/files/{row.id}")
        ).status_code == 200

    # ── The map's rows ───────────────────────────────────────────────────
    assert {n: a.audience_kind for n, a in new["atlases"].items()} == {
        "The Amber Coast": "table",
        "Dana's prep": "gm",
    }
    maps = new["maps"]
    assert {n: m.audience_kind for n, m in maps.items()} == {
        "The coast road": "table",
        "The Drowned Halls": "party",
        "The vault under the office": "gm",
    }
    region, halls, vault = (
        maps["The coast road"],
        maps["The Drowned Halls"],
        maps["The vault under the office"],
    )
    assert region.scale_label == "1 hex = 6 miles"
    assert region.atlas_id == halls.atlas_id == new["atlases"]["The Amber Coast"].id
    assert vault.atlas_id == new["atlases"]["Dana's prep"].id
    assert new["atlases"]["The Amber Coast"].root_map_id == region.id
    markers = new["markers"]
    assert len(markers) == 9
    assert {label: k.audience_kind for label, k in markers.items()} == {
        "Kettlebridge harbour": "table",
        "The tide stair": "table",
        "The party's camp": "party",
        "The smugglers' cache": "gm",
        "The wreck of the Amber Gull": "table",
        # For a named person, and the GM's own: both the GMs' now.
        "Where Ossian was told to dig": "gm",
        "Dana's own note": "gm",
        "The sealed door": "table",
        "Where the manifest burnt": "table",
    }
    for k in markers.values():
        assert k.audience_user_id is None and k.audience_party_id is None
        assert (
            await db.scalars(
                select(MapMarkerAudiencePerson).where(
                    MapMarkerAudiencePerson.marker_id == k.id
                )
            )
        ).all() == []
    # Read as the player who was named on the old server: she sees what the
    # table sees, and nothing that was the GMs', hers by name, or a party's
    # she is not in here. The GMs' atlas is not listed to her at all.
    seen = await _ok(await api("priya", "GET", f"{_base(new_id)}/atlases"))
    assert [a["name"] for a in seen] == ["The Amber Coast"]
    seen = await _ok(
        await api("priya", "GET", f"{_base(new_id)}/maps/{region.id}/markers")
    )
    assert sorted(k["label"] for k in seen) == [
        "Kettlebridge harbour",
        "The tide stair",
        "The wreck of the Amber Gull",
    ]
    assert (
        await api("priya", "GET", f"{_base(new_id)}/maps/{vault.id}")
    ).status_code == 404
    # Revealed to the table stays revealed (its Undo still works); revealed
    # to one person came back as the GMs', and is not revealed.
    assert markers["The wreck of the Amber Gull"].revealed_at is not None
    assert markers["Where Ossian was told to dig"].revealed_at is None
    assert markers["The smugglers' cache"].revealed_at is None
    # What a marker names: the new campaign's page, map and marker.
    harbour = markers["Kettlebridge harbour"]
    assert (harbour.x, harbour.y, harbour.kind) == (1.5, 2.5, "place")
    assert harbour.lore_entry_id == new["pages"][HANDOUT].id
    assert (
        markers["The wreck of the Amber Gull"].org_entry_id == new["pages"][SECRET].id
    )
    assert markers["Where the manifest burnt"].lore_entry_id == new["pages"][BINNED].id
    assert markers["The tide stair"].child_map_id == halls.id
    assert halls.parent_marker_id == markers["The tide stair"].id
    assert markers["The sealed door"].line == "It opens at low tide."

    links = (
        await db.scalars(
            select(MapLink).where(
                MapLink.from_marker_id.in_([k.id for k in markers.values()])
            )
        )
    ).all()
    assert {
        (link.from_marker_id, link.to_marker_id, link.note, link.audience_kind)
        for link in links
    } == {
        (
            markers["The tide stair"].id,
            markers["The sealed door"].id,
            "Two hours at low tide",
            "table",
        ),
        (markers["The smugglers' cache"].id, harbour.id, "By night", "gm"),
    }

    (party,) = [p for p in await _rows(db, Party, new_id) if p.is_main]
    sessions = {s.title: s for s in await _rows(db, Session, new_id)}
    stops = (
        await db.scalars(
            select(TrailStop)
            .where(TrailStop.party_id == party.id)
            .order_by(TrailStop.created_at)
        )
    ).all()
    assert [
        (s.session_id, s.marker_id, s.map_id, s.x, s.y, s.days_on_road) for s in stops
    ] == [
        (sessions[world.played.title].id, harbour.id, None, None, None, 0),
        (None, None, halls.id, 33.0, 44.0, 3),
    ]

    # ── Nothing points at the old campaign ───────────────────────────────
    old_ids = {world.campaign.id, world.played.id, seeded["party"].id}
    for group in ("pages", "maps", "atlases", "markers"):
        old_ids |= {row.id for row in seeded[group].values()}
    pointers = []
    for row in [
        *new["atlases"].values(),
        *maps.values(),
        *markers.values(),
        *links,
        *stops,
    ]:
        pointers += [
            getattr(row, column.name)
            for column in row.__table__.columns
            if column.name.endswith("_id") or column.name == "id"
        ]
    assert not old_ids & set(pointers)

    # ── The pictures: copied in, then the worker's ───────────────────────
    # One task for the import, whose maps are these two (#1077).
    assert walks == [str(new_id)] and queued == []
    assert sorted(await map_tiles._maps_waiting(new_id, None)) == sorted(
        [str(region.id), str(halls.id)]
    )
    for m, entry in ((region, "media/maps/0.png"), (halls, "media/maps/1.png")):
        # No image until it has been checked, and the page waits for it.
        assert m.image_path is None and m.width is None
        assert m.tiles_status == "cutting"
        waiting = files_service.imported_map_path(new_id, m.id)
        assert new_private in waiting.parents
        assert waiting.read_bytes() == archive.read(entry)
    assert vault.image_path is None and vault.tiles_status == "none"
    # A player cannot fetch what has not been checked.
    response = await api("dana", "GET", f"{_base(new_id)}/maps/{region.id}/image")
    assert response.status_code == 404

    result = await worker(str(region.id))
    # Four native tiles, and one at half size (#1282).
    assert result["status"] == "ready" and result["tiles"] == 5
    await db.refresh(region)
    # ``original.<hash>.png`` since #1078 fix 6 (a name of the picture's own).
    assert region.image_path.startswith(
        f"campaigns/{new_id}/maps/{region.id}/original."
    )
    assert region.image_path.endswith(".png")
    assert (region.width, region.height, region.tiles_status) == (300, 300, "ready")
    stored = files_service.absolute_path(new_id, region.image_path)
    assert stored.read_bytes() == archive.read("media/maps/0.png")
    assert not files_service.imported_map_path(new_id, region.id).exists()
    assert not files_service.imported_map_checking_path(new_id, region.id).exists()
    assert (
        files_service.map_tile_dir(new_id, region.id) / "0" / "1" / "1.jpg"
    ).is_file()
    response = await api("dana", "GET", f"{_base(new_id)}/maps/{region.id}/image")
    assert response.headers["X-Accel-Redirect"] == (
        f"/internal-files/{region.image_path}"
    )


async def test_an_exported_campaign_exports_the_same_again(
    api, world, db, media_root, queued, walks, walker
):
    """Export, import, let the worker finish, export the new campaign: the
    files and the map are the same, by what they hold."""
    await _seed(api, world, db, queued)
    content, first, data = await _export(api, world)
    queued.clear()
    new_id, _ = await _import(api, content)
    assert walks == [str(new_id)]
    assert (await walker(str(new_id)))["status"] == "done"

    response = await api("dana", "GET", f"{_base(new_id)}/export")
    assert response.status_code == 200, response.text
    second = zipfile.ZipFile(io.BytesIO(response.content))
    again = json.loads(second.read("data.json"))

    def media(archive) -> dict:
        return {
            n: archive.read(n) for n in archive.namelist() if n.startswith("media/")
        }

    # A page's place in the file is by type and title, as before; the files
    # under it are the same files.
    assert sorted(media(first).values()) == sorted(media(second).values())

    def shape(section: dict) -> dict:
        strip = ("created_at", "revealed_at")
        return {
            name: [{k: v for k, v in row.items() if k not in strip} for row in rows]
            for name, rows in section.items()
        }

    expected = shape(data["atlas"])
    # What the import narrowed, it narrowed for good.
    for marker in expected["markers"]:
        if marker["audience"]["kind"] not in ("table", "party"):
            marker["audience"] = {"kind": "gm"}
    got = shape(again["atlas"])
    by_label = lambda rows: sorted(rows, key=lambda r: r["label"])  # noqa: E731
    assert [m["label"] for m in by_label(got["markers"])] == [
        m["label"] for m in by_label(expected["markers"])
    ]
    assert [m["audience"] for m in by_label(got["markers"])] == [
        m["audience"] for m in by_label(expected["markers"])
    ]
    assert [
        (m["name"], m["audience"], bool(m["image_asset_path"])) for m in got["maps"]
    ] == [
        (m["name"], m["audience"], bool(m["image_asset_path"]))
        for m in expected["maps"]
    ]
    assert len(got["links"]) == 2 and len(got["trail"]) == 2
    revealed = {m["label"]: m["revealed_at"] for m in again["atlas"]["markers"]}
    assert revealed["The wreck of the Amber Gull"] is not None
    assert [label for label, at in revealed.items() if at] == [
        "The wreck of the Amber Gull"
    ]


# ── An older file ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("version", ["16", "17"])
async def test_a_file_that_claims_to_be_older_has_its_files_and_map_left_unread(
    api, world, db, media_root, queued, walks, version
):
    """18's sections in a file that says it is older are not read: no map,
    no attachment, no file written for either, nothing queued."""
    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)
    queued.clear()

    def older(data: dict) -> None:
        data["schema_version"] = version

    new_id, answer = await _import(api, _rewrite(content, older))
    assert answer["files_left_out"] == []
    new = await _new_rows(db, new_id)
    assert HANDOUT in new["pages"]
    assert new["atlases"] == {} and new["maps"] == {} and new["markers"] == {}
    attachments = (
        await db.scalars(
            select(LoreAttachment).where(
                LoreAttachment.lore_entry_id.in_([p.id for p in new["pages"].values()])
            )
        )
    ).all()
    assert attachments == []
    assert _files_under(_private(media_root, new_id)) == []
    assert queued == [] and walks == []


async def test_a_schema_17_file_imports_as_it_did(api, world, db, media_root, queued):
    """A file with none of 18's parts, as a 17 server wrote it."""
    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)

    def as_17(data: dict) -> None:
        data["schema_version"] = "17"
        del data["atlas"]
        for page in [*data["lore_entries"], *data["wiki_bin"]["pages"]]:
            del page["attachments"]

    media = {
        n: None
        for n in zipfile.ZipFile(io.BytesIO(content)).namelist()
        if n.startswith(("media/files/", "media/bin/files/", "media/maps/"))
    }
    new_id, answer = await _import(api, _rewrite(content, as_17, **media))
    assert answer["sheets_left_out"] == [] and answer["files_left_out"] == []
    new = await _new_rows(db, new_id)
    assert {HANDOUT, SECRET, FOR_PRIYA, BINNED} <= set(new["pages"])
    assert new["maps"] == {}


# ── The limit ────────────────────────────────────────────────────────────────


async def test_an_export_leaves_out_a_file_that_would_take_it_past_the_limit(
    api, world, db, media_root, queued, walks, limit
):
    """The export fits what its own server would import. The file with no
    room is left out and listed with its map; the smaller ones after it
    still go; and the README says what to do."""
    seeded = await _seed(api, world, db, queued)
    region = seeded["maps"]["The coast road"]
    big = files_service.absolute_path(world.campaign.id, region.image_path)
    # Room for everything but the larger map: measured from a full export.
    full, _archive, full_data = await _export(api, world)
    limit(
        len(full)
        + files_archive.json_size(full_data)
        + files_archive._EXPORT_RESERVE
        - big.stat().st_size
        + 2000
    )

    content, archive, data = await _export(api, world)
    maps = {m["name"]: m for m in data["atlas"]["maps"]}
    assert maps["The coast road"]["image_asset_path"] is None
    assert maps["The coast road"]["image_left_out"] is True
    assert maps["The Drowned Halls"]["image_asset_path"] == "media/maps/1.png"
    assert "image_left_out" not in maps["The Drowned Halls"]
    names = archive.namelist()
    assert "media/maps/0.png" not in names and "media/maps/1.png" in names
    assert len([n for n in names if n.startswith("media/files/")]) == 5
    readme = archive.read("README.md").decode()
    assert "## Files left out" in readme
    assert '- The picture of the map "The coast road" (' in readme
    assert "Admin, under Import a campaign" in readme
    assert readme.count("\n- ") == 1
    assert len(content) < len(full)

    # The import says so too, and brings the map without its picture.
    queued.clear()
    new_id, answer = await _import(api, content)
    assert answer["files_left_out"] == [
        {
            "kind": "map",
            "name": "The coast road",
            "reason": "export",
            "size_bytes": None,
        }
    ]
    new = await _new_rows(db, new_id)
    assert new["maps"]["The coast road"].tiles_status == "none"
    # One task, and the one picture that came is what waits for it.
    assert walks == [str(new_id)] and queued == []
    assert files_service.imported_map_path(
        new_id, new["maps"]["The Drowned Halls"].id
    ).is_file()


async def test_an_export_with_no_room_for_any_file_lists_each_with_its_page(
    api, world, db, media_root, queued, limit, tiny_png_bytes
):
    seeded = await _seed(api, world, db, queued)
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{seeded['pages'][HANDOUT].id}/image",
            files={"file": ("p.png", tiny_png_bytes, "image/png")},
        )
    )
    limit(1000)
    _content, archive, data = await _export(api, world)
    assert [n for n in archive.namelist() if n.startswith("media/")] == []
    pages = {p["title"]: p for p in data["lore_entries"]}
    assert pages[HANDOUT]["image_asset_path"] is None
    assert pages[HANDOUT]["image_left_out"] is True
    assert [
        (a["asset_path"], a["left_out"]) for a in pages[HANDOUT]["attachments"]
    ] == [(None, True)] * 3
    readme = archive.read("README.md").decode()
    assert f'- The picture on the wiki page "{HANDOUT}" (' in readme
    assert f'- A file on the wiki page "{HANDOUT}" (pdf, ' in readme
    assert f'- A file on the wiki page "{SECRET}" (pdf, ' in readme
    # A page in the bin is named by nothing a person reads, here either.
    assert BINNED not in readme
    assert "- A file on a wiki page in the bin (text, " in readme
    assert readme.count("\n- ") == 9

    limit(100 * MB)
    new_id, answer = await _import(api, _content)
    said = answer["files_left_out"]
    assert len(said) == 9 and {row["reason"] for row in said} == {"export"}
    assert {
        "kind": "picture",
        "name": HANDOUT,
        "reason": "export",
        "size_bytes": None,
    } in said
    assert (
        sum(row["kind"] == "attachment" and row["name"] == HANDOUT for row in said) == 3
    )
    assert sum(row["kind"] == "map" for row in said) == 2
    new = await _new_rows(db, new_id)
    # The old server's address for the picture did not come with the page.
    assert new["pages"][HANDOUT].image_url is None
    assert _files_under(_private(media_root, new_id)) == []


async def test_an_import_leaves_out_a_file_that_would_take_it_past_the_limit(
    api, world, db, media_root, queued, walks, limit
):
    """The archive is under the limit as a file, and unpacks to more: its
    ``data.json`` is mostly one long description. The files that fit come;
    the one that would go over is left out and listed with its map."""
    world.campaign.description = "The tide comes in. " * 40_000
    await _seed(api, world, db, queued)
    content, archive, data = await _export(api, world)
    files = sum(
        archive.getinfo(n).file_size
        for n in archive.namelist()
        if n.startswith("media/")
    )
    unpacked = archive.getinfo("data.json").file_size
    last = archive.getinfo("media/maps/1.png").file_size
    assert len(content) < unpacked + files - last
    # Room for data.json and every file but the last map.
    limit(unpacked + files - 1)
    queued.clear()

    new_id, answer = await _import(api, content)
    assert answer["files_left_out"] == [
        {
            "kind": "map",
            "name": "The Drowned Halls",
            "reason": "limit",
            "size_bytes": last,
        }
    ]
    new = await _new_rows(db, new_id)
    assert walks == [str(new_id)] and queued == []
    assert files_service.imported_map_path(
        new_id, new["maps"]["The coast road"].id
    ).is_file()
    assert new["maps"]["The Drowned Halls"].tiles_status == "none"
    assert not files_service.imported_map_path(
        new_id, new["maps"]["The Drowned Halls"].id
    ).exists()
    # Its markers came all the same.
    assert (
        new["markers"]["The sealed door"].map_id == new["maps"]["The Drowned Halls"].id
    )


async def test_an_attachment_and_a_picture_with_no_room_are_left_out_of_an_import(
    api, world, db, media_root, queued, limit, tiny_png_bytes
):
    world.campaign.description = "The tide comes in. " * 40_000
    page = await _page(db, world, HANDOUT, audience_kind="table")
    await _attach(api, db, world, page, "letter.pdf", _pdf(1))
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{page.id}/image",
            files={"file": ("p.png", tiny_png_bytes, "image/png")},
        )
    )
    content, archive, _data = await _export(api, world)
    limit(archive.getinfo("data.json").file_size + 10)
    assert len(content) < archive.getinfo("data.json").file_size

    new_id, answer = await _import(api, content)
    assert [
        (row["kind"], row["name"], row["reason"]) for row in answer["files_left_out"]
    ] == [
        ("picture", HANDOUT, "limit"),
        ("attachment", HANDOUT, "limit"),
    ]
    assert all(row["size_bytes"] > 0 for row in answer["files_left_out"])
    new = await _new_rows(db, new_id)
    assert new["pages"][HANDOUT].image_url is None
    assert _files_under(_private(media_root, new_id)) == []


def test_fits_asks_before_the_read_and_a_lie_is_still_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a", b"a" * 600)
        zf.writestr("b", b"b" * 600)
        zf.writestr("c", b"c" * 300)
    archive = Archive.from_bytes(buf.getvalue(), budget_bytes=1000)
    assert archive.declared_size("a") == 600 and archive.declared_size("nope") is None
    assert archive.fits("a") and not archive.fits("nope") and not archive.fits(None)
    archive.read_bytes("a", MB)
    # 400 left: b does not fit and is not read, so c still does.
    assert not archive.fits("b")
    assert archive.fits("c")
    assert archive.read_bytes("c", MB) == b"c" * 300


# ── A file that is not what it says ──────────────────────────────────────────


async def test_an_invalid_attachment_refuses_the_import_and_leaves_no_file(
    api, world, db, media_root, queued, walks, tiny_png_bytes, discarded
):
    """Earlier pages' pictures and files were already written when the bad
    file was met. They go with the rest."""
    seeded = await _seed(api, world, db, queued)
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{world.article.id}/image",
            files={"file": ("p.png", tiny_png_bytes, "image/png")},
        )
    )
    content, _archive, data = await _export(api, world)
    pages = {p["title"]: p for p in data["lore_entries"]}
    bad = pages[FOR_PRIYA]["attachments"][0]["asset_path"]
    campaigns_before = _campaign_dirs(media_root)
    queued.clear()

    response = await _post(api, _rewrite(content, **{bad: NOT_A_FILE}))
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail.startswith(f"Lore entry '{FOR_PRIYA}' has an invalid bundled file: ")
    assert "Unsupported file type" in detail
    # It had written files, and they were removed.
    assert len(discarded) == 1 and discarded[0] >= 4
    assert "Traceback" not in response.text and list(response.json()) == ["detail"]
    # No new campaign has anything stored, and nothing was asked of the worker.
    assert _campaign_dirs(media_root) == campaigns_before == {str(world.campaign.id)}
    assert queued == [] and walks == []
    assert seeded["pages"][HANDOUT].id  # the old campaign is as it was
    assert len(_files_under(_private(media_root, world.campaign.id))) > 6


async def test_a_map_picture_that_is_no_picture_refuses_the_import_at_the_last_entry(
    api, world, db, media_root, queued, walks, discarded
):
    """The maps are the last thing an import reads: every page's file is on
    disk by then. A refusal there removes them all."""
    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)
    queued.clear()

    response = await _post(api, _rewrite(content, **{"media/maps/1.png": _pdf(1)}))
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == (
        "Map 'The Drowned Halls' has an invalid bundled image: Unsupported "
        "image type: application/pdf. Allowed: JPEG, PNG, WebP, GIF."
    )
    # Six attachments, and the first map's picture, copied in and waiting.
    assert discarded == [7]
    assert _campaign_dirs(media_root) == {str(world.campaign.id)}
    assert queued == [] and walks == []


async def test_a_file_the_archive_lies_about_refuses_the_import(
    api, world, db, media_root, queued
):
    """Left out is for a file that is honestly too big. One whose entry is
    not the size it says is refused, with everything else."""
    from tests.export.test_archive_zip import _patch

    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)
    lying = _patch(content, "media/maps/0.png", size=10)

    response = await _post(api, lying)
    assert response.status_code == 422, response.text
    assert (
        "Map 'The coast road' has an invalid bundled image" in response.json()["detail"]
    )
    assert _campaign_dirs(media_root) == {str(world.campaign.id)}


async def test_a_file_named_and_not_there_refuses_the_import(
    api, world, db, media_root, queued
):
    await _seed(api, world, db, queued)
    content, _archive, data = await _export(api, world)
    gone = {p["title"]: p for p in data["lore_entries"]}[HANDOUT]["attachments"][0]

    response = await _post(api, _rewrite(content, **{gone["asset_path"]: None}))
    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"Lore entry '{HANDOUT}' references missing file '{gone['asset_path']}'."
    )
    response = await _post(api, _rewrite(content, **{"media/maps/0.png": None}))
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Map 'The coast road' references missing image asset 'media/maps/0.png'."
    )
    assert _campaign_dirs(media_root) == {str(world.campaign.id)}


async def test_an_error_after_files_are_written_leaves_none(
    api, world, db, media_root, queued, monkeypatch
):
    """Not a refusal: something of ours broke, after every page's file was
    on disk. The files still go."""
    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)
    seen = {}

    async def breaks(db_, campaign_id, *args, **kwargs):
        seen["files"] = _files_under(_private(media_root, campaign_id))
        raise RuntimeError("the database went away")

    monkeypatch.setattr(atlas_archive, "write", breaks)
    response = await _post(api, content)
    # The job's end (#1054): in words of ours, never the exception's.
    assert response.status_code == 500
    assert "went away" not in response.text
    assert len(seen["files"]) >= 6
    assert _campaign_dirs(media_root) == {str(world.campaign.id)}


async def test_a_full_media_volume_is_a_507_in_words_and_leaves_no_file(
    api, world, db, media_root, queued, monkeypatch, discarded
):
    await _seed(api, world, db, queued)
    content, _archive, _data = await _export(api, world)

    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(atlas_archive, "receive_map_image", full)
    response = await _post(api, content)
    assert response.status_code == 507, response.text
    assert response.json() == {
        "detail": (
            "This server ran out of room while storing the campaign's files. "
            "Nothing was imported."
        )
    }
    assert discarded == [6]
    assert _campaign_dirs(media_root) == {str(world.campaign.id)}


def test_a_full_disk_under_a_map_picture_is_the_disks_error_not_a_damaged_entry(
    tmp_path, monkeypatch
):
    """The archive's reader calls any OSError while it reads a damaged
    entry. The disk filling up is not the file's fault, and must not be
    said to be."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("media/maps/0.png", _png())
    archive = Archive.from_bytes(buf.getvalue())

    class FullDisk:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def write(self, chunk):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(atlas_archive, "open", lambda *a: FullDisk(), raising=False)
    with pytest.raises(OSError) as raised:
        atlas_archive.receive_map_image(
            archive, "media/maps/0.png", uuid.uuid4(), uuid.uuid4()
        )
    assert raised.value.errno == errno.ENOSPC
    assert not isinstance(raised.value, archive_zip.Refused)
    assert _files_under(tmp_path) == []


async def test_the_clear_up_runs_after_a_read_still_running_and_survives_a_cancel():
    """A cancelled request stops waiting for a read; the read runs on, on
    the archive thread, and may write a file. The clear-up is queued behind
    it, and runs whether or not anything is still waiting for it."""
    order: list[str] = []
    gate = threading.Event()

    def slow_read() -> None:
        gate.wait(10)
        order.append("the read finished")

    reading = asyncio.ensure_future(archive_zip.off_loop(slow_read))
    await asyncio.sleep(0.05)
    waiting = asyncio.ensure_future(
        asyncio.shield(archive_zip.after_reads(order.append, "cleared up"))
    )
    await asyncio.sleep(0.05)
    assert order == []
    waiting.cancel()  # the request is cancelled again while it waits
    gate.set()
    await reading
    await archive_zip.off_loop(lambda: None)
    assert order == ["the read finished", "cleared up"]


async def test_an_entrys_name_is_never_a_path(api, world, db, media_root, queued):
    """A file made by hand names its files whatever it likes. The name is
    looked up in the archive and goes no further: each file lands under the
    new campaign's private directory, by a name this server made."""

    def name_them(data: dict) -> None:
        data["lore_entries"][0]["attachments"] = [
            {"asset_path": "../../../../etc/cron.d/quest"},
            {"asset_path": "/tmp/absolute.txt"},
            {"asset_path": "media/../../private/campaigns/other/files/x.txt"},
        ]
        data["atlas"] = {
            "atlases": [{"key": "a", "name": "An atlas"}],
            "maps": [
                {
                    "key": "m",
                    "atlas_key": "a",
                    "name": "A map",
                    "image_asset_path": "../../maps/escape.png",
                }
            ],
        }

    base = {
        "schema_version": "18",
        "campaign": {"name": "Made by hand"},
        "members": [],
        "sessions": [],
        "milestones": [],
        "lore_entries": [
            {"key": "0", "title": "A page", "entry_type": "document", "body": ""}
        ],
        "lore_relationships": [],
        "npcs": [],
    }
    name_them(base)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(base))
        zf.writestr("../../../../etc/cron.d/quest", b"* * * * * root true\n")
        zf.writestr("/tmp/absolute.txt", b"absolute\n")
        zf.writestr("media/../../private/campaigns/other/files/x.txt", b"other\n")
        zf.writestr("../../maps/escape.png", _png())
    everything_before = set(_files_under(media_root))

    new_id, _answer = await _import(api, buf.getvalue())
    new_private = _private(media_root, new_id)
    written = set(_files_under(media_root)) - everything_before
    assert len(written) == 4
    for path in written:
        assert new_private in path.parents
        assert path.name == "imported" or uuid.UUID(path.stem)
    assert not Path("/tmp/absolute.txt").exists()
    assert not (media_root / "private" / "campaigns" / "other").exists()


# ── A file made by hand ──────────────────────────────────────────────────────


def _file(**atlas) -> dict:
    return {
        "schema_version": "18",
        "campaign": {"name": "Made by hand"},
        "members": [],
        "sessions": [{"key": "s", "title": "The first night"}],
        "milestones": [],
        "lore_entries": [
            {"key": "p", "title": "A page", "entry_type": "document", "body": ""}
        ],
        "lore_relationships": [],
        "npcs": [],
        "atlas": {
            "atlases": [{"key": "a", "name": "An atlas"}],
            "maps": [{"key": "m", "atlas_key": "a", "name": "A map"}],
            **atlas,
        },
    }


def _zip(data: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    return buf.getvalue()


def _marker(**kw) -> dict:
    return {
        "key": "k",
        "map_key": "m",
        "x": 1,
        "y": 2,
        "kind": "place",
        "label": "Here",
        **kw,
    }


@pytest.mark.parametrize(
    "audience, kept",
    [
        ({"kind": "table"}, "table"),
        ({"kind": "party"}, "party"),
        (None, "gm"),
        ({"kind": "gm"}, "gm"),
        ({"kind": "mine"}, "gm"),
        ({"kind": "chosen", "people": [{"member_key": "0"}]}, "gm"),
        ({"kind": "everyone"}, "gm"),
        ({"kind": None}, "gm"),
        ("table", "gm"),
        ({}, "gm"),
    ],
)
async def test_an_audience_is_kept_or_narrowed_and_never_widened(
    api, db, world, media_root, audience, kept
):
    """For an atlas, a map, a marker and a link alike. And a marker that is
    the GMs' is never revealed, whatever the file says of it."""
    said = "2026-03-01T12:00:00+00:00"
    file = _file(
        markers=[
            _marker(audience=audience, revealed_at=said),
            _marker(key="k2", label="There"),
        ],
        links=[{"from_marker_key": "k", "to_marker_key": "k2", "audience": audience}],
    )
    file["atlas"]["atlases"][0]["audience"] = audience
    file["atlas"]["maps"][0]["audience"] = audience
    new_id, _ = await _import(api, _zip(file))
    new = await _new_rows(db, new_id)
    marker = new["markers"]["Here"]
    (link,) = (
        await db.scalars(select(MapLink).where(MapLink.from_marker_id == marker.id))
    ).all()
    assert (
        new["atlases"]["An atlas"].audience_kind
        == new["maps"]["A map"].audience_kind
        == marker.audience_kind
        == link.audience_kind
        == kept
    )
    assert (marker.revealed_at is not None) == (kept != "gm")


async def test_a_revealed_time_in_the_future_is_now(api, db, world, media_root):
    file = _file(
        markers=[
            _marker(audience={"kind": "table"}, revealed_at="2999-01-01T00:00:00+00:00")
        ]
    )
    new_id, _ = await _import(api, _zip(file))
    marker = (await _new_rows(db, new_id))["markers"]["Here"]
    assert marker.revealed_at <= datetime.now(timezone.utc)


async def test_a_stop_keeps_its_place_on_the_trail_across_an_import(
    api, db, world, media_root
):
    """#1269: a stop comes back after the session the file says, whatever
    numbers the sessions are given; a file from before #1269 says nothing,
    and a stop between sessions then follows the last session played before
    it was entered."""
    from app.services import map_service

    file = _file(
        trail=[
            # Entered first, for the second session.
            {
                "party_key": "0",
                "map_key": "m",
                "x": 2,
                "y": 2,
                "session_key": "s2",
                "created_at": "2026-03-01T00:00:00+00:00",
            },
            # Between the two, as the file says.
            {
                "party_key": "0",
                "map_key": "m",
                "x": 15,
                "y": 1,
                "after_session_key": "s1",
                "created_at": "2026-03-02T00:00:00+00:00",
            },
            # The first session's own.
            {
                "party_key": "0",
                "map_key": "m",
                "x": 1,
                "y": 1,
                "session_key": "s1",
                "created_at": "2026-03-03T00:00:00+00:00",
            },
            # A file from before #1269: after the second, by its date.
            {
                "party_key": "0",
                "map_key": "m",
                "x": 25,
                "y": 1,
                "created_at": "2026-02-20T00:00:00+00:00",
            },
            # Moved before the first session's own stop (#1275), and reached
            # by portal (#1273).
            {
                "party_key": "0",
                "map_key": "m",
                "x": 0,
                "y": 1,
                "session_key": "s1",
                "position": 0,
                "jumped": True,
                "created_at": "2026-03-04T00:00:00+00:00",
            },
        ],
    )
    file["sessions"] = [
        {
            "key": "s1",
            "title": "The first night",
            "status": "completed",
            "confirmed_time": "2026-01-10T19:00:00+00:00",
        },
        {
            "key": "s2",
            "title": "The second night",
            "status": "completed",
            "confirmed_time": "2026-02-10T19:00:00+00:00",
        },
    ]
    file["parties"] = [
        {"key": "0", "name": "The party", "is_main": True, "members": []}
    ]
    new_id, _ = await _import(api, _zip(file))
    (party,) = await _rows(db, Party, new_id)
    stops = await map_service.list_trail(db, party.id)
    assert [s.x for s in stops] == [0, 1, 15, 2, 25]
    assert [s.jumped for s in stops] == [True, False, False, False, False]


async def test_a_reference_to_nothing_is_dropped_and_never_guessed(
    api, db, world, media_root
):
    """A key the file does not hold names nothing: not a row of this file,
    and not a row of any other campaign, whose ids a file could carry."""
    theirs = str(world.article.id)
    file = _file(
        markers=[
            _marker(lore_key=theirs, org_lore_key="nope", child_map_key=theirs),
            _marker(key="orphan", map_key=theirs, label="On no map"),
            _marker(key="k2", label="With a page", lore_key="p", child_map_key="m"),
        ],
        links=[
            {"from_marker_key": "k", "to_marker_key": "orphan"},
            {"from_marker_key": "k", "to_marker_key": theirs},
            {"from_marker_key": "k", "to_marker_key": "k2", "note": "Kept"},
        ],
        trail=[
            {"party_key": "0", "marker_key": "k", "session_key": theirs},
            {"party_key": "0", "marker_key": "orphan"},
            {"party_key": "0", "map_key": "m", "x": 1},
            {"party_key": "0", "map_key": "m", "x": 1, "y": 2, "session_key": "s"},
            {"party_key": "nobody", "marker_key": "k"},
        ],
    )
    file["parties"] = [
        {"key": "0", "name": "The party", "is_main": True, "members": []}
    ]
    file["atlas"]["atlases"][0]["root_map_key"] = theirs
    file["atlas"]["maps"] += [
        {"key": "lost", "atlas_key": theirs, "name": "In no atlas"},
        {
            "key": "m2",
            "atlas_key": "a",
            "name": "Under a marker",
            "parent_marker_key": theirs,
        },
    ]
    new_id, _ = await _import(api, _zip(file))
    new = await _new_rows(db, new_id)
    assert set(new["maps"]) == {"A map", "Under a marker"}
    assert new["atlases"]["An atlas"].root_map_id is None
    assert new["maps"]["Under a marker"].parent_marker_id is None
    assert set(new["markers"]) == {"Here", "With a page"}
    here = new["markers"]["Here"]
    assert (here.lore_entry_id, here.org_entry_id, here.child_map_id) == (
        None,
        None,
        None,
    )
    assert new["markers"]["With a page"].lore_entry_id == new["pages"]["A page"].id
    assert new["markers"]["With a page"].child_map_id == new["maps"]["A map"].id
    links = (
        await db.scalars(select(MapLink).where(MapLink.from_marker_id == here.id))
    ).all()
    assert [link.note for link in links] == ["Kept"]
    (party,) = await _rows(db, Party, new_id)
    stops = (
        await db.scalars(select(TrailStop).where(TrailStop.party_id == party.id))
    ).all()
    (session,) = await _rows(db, Session, new_id)
    assert sorted(
        [(s.marker_id, s.map_id, s.session_id) for s in stops], key=str
    ) == sorted(
        [(here.id, None, None), (None, new["maps"]["A map"].id, session.id)], key=str
    )


@pytest.mark.parametrize(
    "change, said",
    [
        (lambda f: f.update(atlas=["not", "an", "object"]), "must be an object"),
        (
            lambda f: f["atlas"].update(maps="all of them"),
            "The map: maps must be a list",
        ),
        (lambda f: f["atlas"].update(markers=[["a", "list"]]), "must be an object"),
        (
            lambda f: f["atlas"]["atlases"][0].update(name=7),
            "An atlas's name must be text",
        ),
        (
            lambda f: f["atlas"]["atlases"][0].update(name="  "),
            "An atlas's name is empty",
        ),
        (
            lambda f: f["atlas"]["maps"][0].update(name="m" * 201),
            "A map's name is longer than 200 characters",
        ),
        (
            lambda f: f["atlas"]["maps"][0].update(scale_label="s" * 201),
            "The scale of map 'A map' is longer than 200 characters",
        ),
        (
            lambda f: f["atlas"]["maps"][0].update(image_asset_path=["a"]),
            "The picture of map 'A map' must be text",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(kind="treasure")]),
            "Invalid kind 'treasure' for the marker 'Here'",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(x="left")]),
            "The position of the marker 'Here' must be a number",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(y=True)]),
            "The position of the marker 'Here' must be a number",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(x=10**400)]),
            "The position of the marker 'Here' must be a number",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(label="l" * 201)]),
            "A marker's label is longer than 200 characters",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(line="l" * 2001)]),
            "The line of the marker 'Here' is longer than 2000 characters",
        ),
        (
            lambda f: f["atlas"].update(markers=[_marker(label="a\x00b")]),
            "NUL character",
        ),
        (
            lambda f: f["atlas"].update(links=[{"note": "n" * 501}]),
            "A link's note is longer than 500 characters",
        ),
        (
            lambda f: f["atlas"].update(trail=[{"days_on_road": -1}]),
            "must not be negative",
        ),
        (
            lambda f: f["atlas"].update(trail=[{"days_on_road": 1.5}]),
            "must be a whole number",
        ),
        (
            lambda f: f["atlas"].update(trail=[{"x": "east"}]),
            "A trail stop's position must be a number",
        ),
        (
            lambda f: f["lore_entries"][0].update(attachments={"asset_path": "a"}),
            "The attachments of page 'A page' must be a list",
        ),
        (
            lambda f: f["lore_entries"][0].update(attachments=[{"asset_path": 4}]),
            "asset_path must be text",
        ),
    ],
)
async def test_a_part_that_is_not_what_it_should_be_is_refused_in_words(
    api, world, media_root, change, said
):
    file = _file()
    change(file)
    campaigns_before = _campaign_dirs(media_root)
    response = await _post(api, _zip(file))
    assert response.status_code == 422, response.text
    assert said in response.json()["detail"]
    assert "Traceback" not in response.text
    assert _campaign_dirs(media_root) == campaigns_before


def test_the_imports_limits_are_the_map_forms_own():
    """A file past one of these was made by hand, and would come in as a map
    no GM could then save."""

    def most(model, field: str) -> int:
        return next(
            m.max_length
            for m in model.model_fields[field].metadata
            if getattr(m, "max_length", None) is not None
        )

    assert most(maps_router.AtlasIn, "name") == atlas_archive.NAME_MAX
    assert most(maps_router.MapIn, "name") == atlas_archive.NAME_MAX
    assert most(maps_router.MapIn, "scale_label") == atlas_archive.SCALE_LABEL_MAX
    assert most(maps_router.MarkerIn, "label") == atlas_archive.MARKER_LABEL_MAX
    assert most(maps_router.MarkerIn, "line") == atlas_archive.MARKER_LINE_MAX
    assert most(maps_router.LinkIn, "note") == atlas_archive.LINK_NOTE_MAX


# ── A map's picture, and the worker ──────────────────────────────────────────


async def _one_map(api, db, picture: bytes) -> tuple[uuid.UUID, Map, dict]:
    file = _file()
    file["atlas"]["maps"][0]["image_asset_path"] = "media/maps/m.png"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(file))
        zf.writestr("media/maps/m.png", picture)
    new_id, answer = await _import(api, buf.getvalue())
    return new_id, (await _new_rows(db, new_id))["maps"]["A map"], answer


async def test_a_picture_with_too_many_pixels_is_left_out_and_listed(
    api, db, world, media_root, queued, walks, monkeypatch
):
    """Memory to check a picture goes by its pixels. One over what the
    worker checks is not copied in for it: the map comes, and the answer
    says its picture did not."""
    monkeypatch.setattr(image_service, "MAP_MAX_PIXELS", 100)
    picture = _png((20, 10))
    new_id, m, answer = await _one_map(api, db, picture)
    assert answer["files_left_out"] == [
        {"kind": "map", "name": "A map", "reason": "pixels", "size_bytes": len(picture)}
    ]
    assert (m.image_path, m.tiles_status) == (None, "none")
    assert queued == [] and walks == []
    assert _files_under(_private(media_root, new_id)) == []


def test_the_pixel_limit_is_what_was_measured():
    # An 8K map export, and no more: the worker's 1 GB was measured at it.
    assert image_service.MAP_MAX_PIXELS == 8192 * 6144


async def test_a_picture_that_passes_at_first_sight_fails_in_the_worker_in_words(
    api, db, world, media_root, queued, walks, worker
):
    """Its first bytes are a PNG's and its header reads, so the import took
    it. The worker decodes it, as an upload is decoded, and it is cut short:
    the map has no image, and its page says why."""
    whole = _png((300, 300), (5, 6, 7))
    new_id, m, answer = await _one_map(api, db, whole[: len(whole) - 40])
    assert answer["files_left_out"] == [] and walks == [str(new_id)]

    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.image_path is None
    assert m.tiles_status == "failed"
    assert m.tiles_failure_reason == map_tiles.IMPORTED_NOT_AN_IMAGE
    assert "/" not in m.tiles_failure_reason
    # The file is gone, and nothing was written in its place.
    assert _files_under(_private(media_root, new_id)) == []


async def test_a_check_that_killed_its_worker_is_not_tried_again(
    api, db, world, media_root, queued, worker, monkeypatch
):
    """A task is redelivered when its worker dies. A picture that took the
    worker down once must not take the next one: the second delivery finds
    the file as the first left it, and fails the map instead of opening it."""
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    waiting = files_service.imported_map_path(new_id, m.id)
    checking = files_service.imported_map_checking_path(new_id, m.id)
    waiting.rename(checking)  # what a delivery does before it opens the file
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("it was opened again")
    )

    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert m.image_path is None and not checking.exists() and not waiting.exists()


async def test_a_second_delivery_after_the_check_does_nothing(
    api, db, world, media_root, queued, worker
):
    # A redelivery of a finished import finds no file left and the map
    # already ready: it leaves the row alone rather than re-cutting (#1078
    # fix 4).
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    assert (await worker(str(m.id)))["status"] == "ready"
    again = await worker(str(m.id))
    assert again["status"] == "nothing"
    await db.refresh(m)
    assert m.image_path and m.tiles_status == "ready"
    assert (await worker(str(uuid.uuid4())))["status"] == "gone"


async def test_a_map_that_could_not_be_queued_says_so_and_keeps_no_file(
    api, db, world, media_root, monkeypatch
):
    """The broker is down when the import commits. The import still worked;
    the map says its picture could not be checked, and the unchecked file
    is not kept for a check that will never come."""

    def refuses(campaign_id):
        raise ConnectionError("no broker")

    monkeypatch.setattr(map_tiles.restore_imported_maps, "delay", refuses)
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    await db.refresh(m)
    assert m.tiles_status == "failed"
    assert m.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert _files_under(_private(media_root, new_id)) == []


def test_the_worker_takes_one_maps_picture_at_a_time(tmp_path, monkeypatch):
    """The worker runs two tasks at once. Two large pictures decoded
    together do not fit in it, so the check and the tiles hold a lock that
    every worker process shares. The tasks themselves take it, an upload's
    tiles as well as an import's check. (What a task does when it cannot
    have the lock is in ``test_map_jobs_one_per_import``, #1077.)"""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    inside = 0
    most = 0
    count = threading.Lock()

    def work() -> None:
        nonlocal inside, most
        with map_tiles.one_map_at_a_time(wait=60):
            with count:
                inside += 1
                most = max(most, inside)
            threading.Event().wait(0.05)
            with count:
                inside -= 1

    threads = [threading.Thread(target=work) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert most == 1
    # The lock and its gate are no campaign's files, and nothing a failed
    # import removes.
    assert [p.name for p in _files_under(tmp_path)] == [
        ".map-pictures.gate",
        ".map-pictures.lock",
    ]

    entered = []

    @contextmanager
    def recording():
        entered.append("locked")
        yield
        entered.append("unlocked")

    async def checked(map_id):
        entered.append(f"ran {map_id}")
        return {}

    monkeypatch.setattr(map_tiles, "one_map_at_a_time", recording)
    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", checked)
    monkeypatch.setattr(map_tiles, "_cut_map_tiles_async", checked)
    map_tiles.restore_imported_map.run("a")
    map_tiles.cut_map_tiles.run("b")
    assert entered == ["locked", "ran a", "unlocked", "locked", "ran b", "unlocked"]


def test_a_map_picture_is_copied_in_pieces_and_never_read_whole(tmp_path, monkeypatch):
    """The backend has no room for a map's picture in memory (the measured
    figures are in ``files_service``). It is copied through the archive's
    bounded reader, 64 KB at a time."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    picture = _png((600, 600), (1, 2, 3)) + b"\0" * (300 * 1024)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("media/maps/0.png", picture)
    archive = Archive.from_bytes(buf.getvalue())
    monkeypatch.setattr(
        Archive, "read_bytes", lambda *a: pytest.fail("the picture was read whole")
    )
    pieces = []
    real = archive_zip.Archive._read

    def counting(self, name, cap, sink):
        def counted(chunk):
            pieces.append(len(chunk))
            return sink(chunk)

        return real(self, name, cap, counted)

    monkeypatch.setattr(Archive, "_read", counting)
    campaign_id, map_id = uuid.uuid4(), uuid.uuid4()
    atlas_archive.receive_map_image(archive, "media/maps/0.png", campaign_id, map_id)
    assert max(pieces) <= archive_zip.CHUNK and len(pieces) > 4
    dest = files_service.imported_map_path(campaign_id, map_id)
    assert dest.read_bytes() == picture
    assert tmp_path / "private" in dest.parents
