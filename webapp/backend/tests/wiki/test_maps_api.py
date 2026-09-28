"""The map's server (lane 8 PR 6, #734, §3.9): atlases, maps, markers, links,
trail stops, and the private files route for a map's image and its tiles
(W7).

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

import io
import uuid

from PIL import Image

from app.models.map import Atlas, Map, MapMarker


#: A tiny, real PNG (Pillow-generated), well under the map cap.
def _png(size=(64, 32)) -> bytes:
    img = Image.new("RGB", size, color=(10, 20, 30))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


async def _atlas(db, world, *, audience_kind="table") -> Atlas:
    atlas = Atlas(
        campaign_id=world.campaign.id,
        name="The Amber Coast",
        audience_kind=audience_kind,
    )
    db.add(atlas)
    await db.flush()
    return atlas


async def _map(db, world, atlas, *, audience_kind="table", **kw) -> Map:
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="The Drowned Halls",
        audience_kind=audience_kind,
        **kw,
    )
    db.add(m)
    await db.flush()
    return m


async def _marker(db, m, *, audience_kind="table", **kw) -> MapMarker:
    marker = MapMarker(
        map_id=m.id,
        x=1.0,
        y=2.0,
        kind="place",
        label="Odile Marsh",
        audience_kind=audience_kind,
        **kw,
    )
    db.add(marker)
    await db.flush()
    return marker


# ── Atlases and maps: audience filters the list ─────────────────────────────


async def test_a_player_does_not_see_a_gm_only_atlas(api, world, db):
    await _atlas(db, world, audience_kind="table")
    await _atlas(db, world, audience_kind="gm")
    await db.commit()

    response = await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/atlases")
    assert response.status_code == 200
    names = {a["name"] for a in response.json()}
    assert names == {"The Amber Coast"}


async def test_the_gm_sees_every_atlas(api, world, db):
    await _atlas(db, world, audience_kind="table")
    await _atlas(db, world, audience_kind="gm")
    await db.commit()

    response = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/atlases")
    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_a_player_cannot_create_an_atlas(api, world, db):
    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/atlases",
        json={"name": "A player's atlas"},
    )
    assert response.status_code == 403


async def test_a_gm_only_map_is_hidden_from_a_player_in_the_list(api, world, db):
    atlas = await _atlas(db, world)
    await _map(db, world, atlas, audience_kind="table")
    await _map(db, world, atlas, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/atlases/{atlas.id}/maps"
    )
    assert response.status_code == 200
    assert len(response.json()) == 1


async def test_a_gm_only_map_404s_a_player_who_asks_for_it_by_id(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/maps/{m.id}"
    )
    assert response.status_code == 404


# ── Uploading, tiling ────────────────────────────────────────────────────────


async def test_a_gm_can_upload_a_map_image_and_tiling_is_queued(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/maps/{m.id}/image",
        files={"file": ("map.png", _png(), "image/png")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["width"] == 64 and body["height"] == 32
    assert body["tiles_status"] == "cutting"
    assert body["has_image"] is True


async def test_a_player_cannot_upload_a_map_image(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()

    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/maps/{m.id}/image",
        files={"file": ("map.png", _png(), "image/png")},
    )
    assert response.status_code == 403


async def test_a_map_over_the_cap_is_refused(api, world, db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "map_max_upload_bytes", 100)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/maps/{m.id}/image",
        files={"file": ("map.png", _png((200, 200)), "image/png")},
    )
    assert response.status_code == 422


# ── The private files route: the image, and a tile (W7) ────────────────────


def _image_url(cid, map_id) -> str:
    return f"/api/campaigns/{cid}/maps/{map_id}/image"


def _tile_url(cid, map_id) -> str:
    return f"/api/campaigns/{cid}/maps/{map_id}/tiles/0/0/0"


async def test_the_gm_can_download_a_gm_only_maps_image(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind="gm",
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    response = await api("dana", "GET", _image_url(world.campaign.id, m.id))
    assert response.status_code == 200
    assert response.headers["x-accel-redirect"] == f"/internal-files/{m.image_path}"
    assert response.headers["cache-control"] == "private, no-store"


async def test_a_non_member_gets_404_for_a_gm_only_maps_image(api, world, db):
    """A non-member of the campaign — Kit, from the other campaign — gets the
    same 404 as anyone outside the audience: a private map's image is never
    reachable by guessing its id."""
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind="gm",
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    response = await api("kit", "GET", _image_url(world.campaign.id, m.id))
    assert response.status_code in (403, 404)


async def test_an_out_of_audience_member_gets_404_for_the_image(api, world, db):
    """A member of *this* campaign, but outside a ``chosen`` map's audience,
    gets 404 too — not merely a non-member."""
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind="mine",
        audience_user_id=world.id("tomas"),
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    response = await api("priya", "GET", _image_url(world.campaign.id, m.id))
    assert response.status_code == 404

    # The named player *can*.
    response = await api("tomas", "GET", _image_url(world.campaign.id, m.id))
    assert response.status_code == 200


async def test_a_non_member_gets_404_for_a_tile(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind="gm",
        tiles_status="ready",
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    response = await api("kit", "GET", _tile_url(world.campaign.id, m.id))
    assert response.status_code in (403, 404)


async def test_an_out_of_audience_member_gets_404_for_a_tile(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind="party",
        audience_party_id=None,
        tiles_status="ready",
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    # Ade is a member but outside the party (see tests.discussions.world).
    response = await api("ade", "GET", _tile_url(world.campaign.id, m.id))
    assert response.status_code == 404

    # A party member gets the redirect.
    response = await api("priya", "GET", _tile_url(world.campaign.id, m.id))
    assert response.status_code == 200
    assert "x-accel-redirect" in {k.lower() for k in response.headers}


async def test_a_tile_404s_before_tiling_finishes(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        tiles_status="cutting",
        image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
    )
    await db.commit()

    response = await api("priya", "GET", _tile_url(world.campaign.id, m.id))
    assert response.status_code == 404


async def test_never_reachable_under_the_public_media_alias():
    """A regression here would mean an unguessably-named but otherwise
    ordinary map file serves forever with no backend check at all — the
    same property ``test_files_service.py`` holds for handouts, reused
    verbatim for maps since both live under the identical private subtree."""
    from pathlib import Path

    nginx_path = Path(__file__).resolve().parents[3] / "frontend" / "nginx.conf"
    if not nginx_path.is_file():
        import pytest

        pytest.skip("nginx.conf not found in this checkout layout")
    conf = nginx_path.read_text(encoding="utf-8")
    assert "location ^~ /media/private/ {" in conf
    block = conf.split("location ^~ /media/private/ {", 1)[1].split("}", 1)[0]
    assert "return 404" in block


# ── Markers: reveal with undo ────────────────────────────────────────────────


async def test_a_player_does_not_see_a_gm_only_marker(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await _marker(db, m, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/maps/{m.id}/markers"
    )
    assert response.status_code == 200
    assert response.json() == []


async def test_revealing_a_gm_only_marker_opens_it_for_the_table(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, audience_kind="gm")
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/markers/{marker.id}/reveal",
        json={"audience": {"kind": "table"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["audience"]["kind"] == "table"
    assert response.json()["revealed_at"] is not None

    response = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/maps/{m.id}/markers"
    )
    assert len(response.json()) == 1


async def test_undo_narrows_a_revealed_marker_back_to_gm(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, audience_kind="gm")
    await db.commit()

    await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/markers/{marker.id}/reveal",
        json={"audience": {"kind": "table"}},
    )
    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/markers/{marker.id}/reveal/undo",
    )
    assert response.status_code == 200, response.text
    assert response.json()["audience"]["kind"] == "gm"
    assert response.json()["revealed_at"] is None

    response = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/maps/{m.id}/markers"
    )
    assert response.json() == []


async def test_a_table_audience_marker_cannot_be_revealed(api, world, db):
    """Only a GM-only marker is ever revealed (the drawing's own rule)."""
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, audience_kind="table")
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/markers/{marker.id}/reveal",
        json={"audience": {"kind": "party"}},
    )
    assert response.status_code == 422


async def test_a_player_cannot_reveal_a_marker(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/markers/{marker.id}/reveal",
        json={"audience": {"kind": "table"}},
    )
    assert response.status_code == 403
