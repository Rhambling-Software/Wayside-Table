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
    fields = {"x": 1.0, "y": 2.0, "kind": "place", "label": "Odile Marsh", **kw}
    marker = MapMarker(map_id=m.id, audience_kind=audience_kind, **fields)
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


async def test_a_gm_can_upload_a_map_image_and_its_check_is_queued(
    api, world, db, media_root, monkeypatch
):
    """The picture is checked in the worker (#1074), so the answer is the
    map waiting: "cutting", with no picture yet. What the worker then does
    is in ``tests/export/test_map_upload_in_worker.py``."""
    from app.tasks import map_tiles

    asked: list[str] = []
    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", asked.append)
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
    assert body["width"] is None and body["height"] is None
    assert body["tiles_status"] == "cutting"
    assert body["has_image"] is False
    assert asked == [str(m.id)]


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


async def test_a_map_over_the_cap_is_refused(api, world, db, media_root, monkeypatch):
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


async def test_a_damaged_map_image_is_taken_for_the_worker_not_a_500(
    api, world, db, media_root, monkeypatch
):
    """A picture whose header reads and whose pixels do not: a JPEG cut short.
    It used to pass the checks and fail in the re-encode, as a 500; then it
    was a 422. Now the route does not decode a map's picture at all (#1074):
    it is the worker that finds this one damaged and says so on the map's
    page (``tests/export/test_map_upload_in_worker.py``)."""
    from app.tasks import map_tiles

    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", lambda *a: None)
    whole = io.BytesIO()
    img = Image.new("RGB", (96, 64))
    img.putdata(
        [((x * 7) % 256, (y * 11) % 256, 90) for y in range(64) for x in range(96)]
    )
    img.save(whole, format="JPEG")
    half = whole.getvalue()[: len(whole.getvalue()) // 2]

    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()

    url = f"/api/campaigns/{world.campaign.id}/maps/{m.id}"
    response = await api(
        "dana", "POST", f"{url}/image", files={"file": ("map.jpg", half, "image/jpeg")}
    )
    assert response.status_code == 200, response.text

    after = (await api("dana", "GET", url)).json()
    assert after["has_image"] is False
    assert after["tiles_status"] == "cutting"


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


async def test_only_a_map_the_table_sees_has_tiles_a_browser_keeps(api, world, db):
    atlas = await _atlas(db, world)
    kept = {}
    for kind in ("gm", "table"):
        m = await _map(
            db,
            world,
            atlas,
            audience_kind=kind,
            tiles_status="ready",
            image_path=f"campaigns/{world.campaign.id}/maps/{uuid.uuid4()}/original.png",
        )
        await db.commit()
        response = await api("dana", "GET", _tile_url(world.campaign.id, m.id))
        assert response.status_code == 200
        kept[kind] = response.headers["cache-control"]
    assert kept == {"gm": "private, no-store", "table": "private, max-age=3600"}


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


# ── P7: the trail stays in its campaign and its audience ────────────────────


async def _party(db, campaign, name="The Lowmoor Irregulars"):
    from app.models.party import Party

    party = Party(campaign_id=campaign.id, name=name)
    db.add(party)
    await db.flush()
    return party


async def test_another_campaigns_party_trail_is_a_404(api, world, db):
    theirs = await _party(db, world.other_campaign, "Kit's crew")
    await db.commit()
    cid = world.campaign.id

    read = await api("priya", "GET", f"/api/campaigns/{cid}/parties/{theirs.id}/trail")
    assert read.status_code == 404
    write = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/parties/{theirs.id}/trail",
        json={"map_id": str(uuid.uuid4()), "x": 1, "y": 1},
    )
    assert write.status_code == 404


async def test_a_stop_on_a_gm_only_map_does_not_say_where_to_a_player(api, world, db):
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    secret = await _map(db, world, atlas, audience_kind="gm")
    marker = await _marker(db, secret, label="The drowned stair")
    await db.commit()
    cid = world.campaign.id

    added = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/parties/{party.id}/trail",
        json={
            "marker_id": str(marker.id),
            "session_id": str(world.played.id),
            "days_on_road": 3,
        },
    )
    assert added.status_code == 201, added.text

    gm = (
        await api("dana", "GET", f"/api/campaigns/{cid}/parties/{party.id}/trail")
    ).json()
    assert gm[0]["place"] == "The drowned stair"
    assert gm[0]["map_id"] == str(secret.id)

    hers = (
        await api("priya", "GET", f"/api/campaigns/{cid}/parties/{party.id}/trail")
    ).json()
    assert len(hers) == 1
    assert hers[0]["days_on_road"] == 3
    assert hers[0]["session_id"] == str(world.played.id)
    where = (hers[0]["map_id"], hers[0]["marker_id"], hers[0]["x"], hers[0]["place"])
    assert where == (None, None, None, None)


async def _played(db, world, title):
    from app.models.session import SchedulingMode, Session, SessionStatus

    s = Session(
        campaign_id=world.campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=world.users["dana"].id,
    )
    db.add(s)
    await db.flush()
    return s


async def test_the_trail_is_in_session_order_however_it_was_entered(api, world, db):
    """#1269: a GM records where the party is now, then fills in the earlier
    sessions. The trail runs by session, a stop between sessions after that
    session's own, and the last stop (the map's "The party is here") is still
    the latest one."""
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    second = await _played(db, world, "The salt road")
    third = await _played(db, world, "Under Kettlebridge")
    await db.commit()
    cid = world.campaign.id
    trail = f"/api/campaigns/{cid}/parties/{party.id}/trail"

    async def stop(x, session):
        body = {"map_id": str(m.id), "x": x, "y": 1}
        if session is not None:
            body["session_id"] = str(session.id)
        added = await api("dana", "POST", trail, json=body)
        assert added.status_code == 201, added.text

    await stop(30, third)
    await stop(40, None)  # between sessions, entered after the third
    await stop(10, world.played)
    await stop(20, second)

    got = (await api("priya", "GET", trail)).json()
    assert [s["x"] for s in got] == [10, 20, 30, 40]
    assert got[-1]["session_id"] is None


async def test_a_gm_moves_a_stop_within_its_session(api, world, db):
    """#1275: a stop moves one place at a time among its session's stops, and
    no further than the ends of that session."""
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    cid = world.campaign.id
    trail = f"/api/campaigns/{cid}/parties/{party.id}/trail"
    ids = []
    for x in (1, 2, 3):
        added = await api(
            "dana",
            "POST",
            trail,
            json={
                "map_id": str(m.id),
                "x": x,
                "y": 1,
                "session_id": str(world.played.id),
            },
        )
        ids.append(added.json()["id"])

    moved = await api(
        "dana", "POST", f"{trail}/{ids[2]}/move", json={"direction": "earlier"}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json() == [ids[0], ids[2], ids[1]]
    got = (await api("priya", "GET", trail)).json()
    assert [s["x"] for s in got] == [1, 3, 2]

    first = await api(
        "dana", "POST", f"{trail}/{ids[0]}/move", json={"direction": "earlier"}
    )
    assert first.status_code == 422
    assert first.json()["detail"] == "It is already the first stop of its session."

    # A stop added after the reorder comes after the ones placed.
    await api(
        "dana",
        "POST",
        trail,
        json={"map_id": str(m.id), "x": 4, "y": 1, "session_id": str(world.played.id)},
    )
    got = (await api("priya", "GET", trail)).json()
    assert [s["x"] for s in got] == [1, 3, 2, 4]


async def test_only_a_gm_moves_a_stop_and_only_this_partys(api, world, db):
    party = await _party(db, world.campaign)
    theirs = await _party(db, world.campaign, "The Ember Company")
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    cid = world.campaign.id
    added = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/parties/{party.id}/trail",
        json={"map_id": str(m.id), "x": 1, "y": 1},
    )
    stop = added.json()["id"]

    by_player = await api(
        "priya",
        "POST",
        f"/api/campaigns/{cid}/parties/{party.id}/trail/{stop}/move",
        json={"direction": "later"},
    )
    assert by_player.status_code == 403
    wrong_party = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/parties/{theirs.id}/trail/{stop}/move",
        json={"direction": "later"},
    )
    assert wrong_party.status_code == 404


async def test_a_stop_reached_by_portal_says_so(api, world, db):
    """#1273: a stop can say no line leads to it."""
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    trail = f"/api/campaigns/{world.campaign.id}/parties/{party.id}/trail"
    walked = await api(
        "dana", "POST", trail, json={"map_id": str(m.id), "x": 1, "y": 1}
    )
    jumped = await api(
        "dana",
        "POST",
        trail,
        json={"map_id": str(m.id), "x": 9, "y": 9, "jumped": True},
    )
    assert (walked.json()["jumped"], jumped.json()["jumped"]) == (False, True)
    got = (await api("priya", "GET", trail)).json()
    assert [s["jumped"] for s in got] == [False, True]


async def test_a_trail_stop_cannot_name_another_campaigns_marker(api, world, db):
    party = await _party(db, world.campaign)
    other_atlas = Atlas(
        campaign_id=world.other_campaign.id, name="Elsewhere", audience_kind="table"
    )
    db.add(other_atlas)
    await db.flush()
    other_map = Map(
        campaign_id=world.other_campaign.id,
        atlas_id=other_atlas.id,
        name="Their coast",
        audience_kind="table",
    )
    db.add(other_map)
    await db.flush()
    theirs = await _marker(db, other_map)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/parties/{party.id}/trail",
        json={"marker_id": str(theirs.id)},
    )
    assert response.status_code == 404


# ── P7: a player's own marker (IS-076) ──────────────────────────────────────


async def test_a_player_adds_a_note_for_herself_and_the_gms(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    cid = world.campaign.id
    rope = "Buried the spare rope here"

    made = await api(
        "priya",
        "POST",
        f"/api/campaigns/{cid}/maps/{m.id}/markers",
        json={
            "x": 5,
            "y": 6,
            "kind": "note",
            "label": rope,
            "audience": {"kind": "mine"},
        },
    )
    assert made.status_code == 201, made.text
    assert made.json()["created_by"] == str(world.id("priya"))

    def labels(r):
        return {mk["label"] for mk in r.json()}

    url = f"/api/campaigns/{cid}/maps/{m.id}/markers"
    assert rope in labels(await api("dana", "GET", url))
    assert rope not in labels(await api("marcus", "GET", url))


async def test_a_players_marker_takes_only_her_three_audiences(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    url = f"/api/campaigns/{world.campaign.id}/maps/{m.id}/markers"
    base = {"x": 1, "y": 1, "kind": "note", "label": "Here"}

    assert (await api("priya", "POST", url, json=base)).status_code == 422
    gm_only = {**base, "audience": {"kind": "gm"}}
    assert (await api("priya", "POST", url, json=gm_only)).status_code == 422
    quest = {**base, "kind": "quest", "audience": {"kind": "table"}}
    assert (await api("priya", "POST", url, json=quest)).status_code == 422
    linked = {
        **base,
        "audience": {"kind": "table"},
        "lore_entry_id": str(world.article.id),
    }
    assert (await api("priya", "POST", url, json=linked)).status_code == 422
    for kind in ("mine", "party", "table"):
        ok = await api("priya", "POST", url, json={**base, "audience": {"kind": kind}})
        assert ok.status_code == 201, (kind, ok.text)


async def test_a_player_cannot_mark_a_map_she_cannot_see(api, world, db):
    atlas = await _atlas(db, world)
    secret = await _map(db, world, atlas, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/maps/{secret.id}/markers",
        json={
            "x": 1,
            "y": 1,
            "kind": "note",
            "label": "Here",
            "audience": {"kind": "mine"},
        },
    )
    assert response.status_code == 404


async def test_a_player_removes_her_own_marker_but_nobody_elses(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    gms = await _marker(db, m, label="Bellrock")
    await db.commit()
    cid = world.campaign.id

    mine = await api(
        "priya",
        "POST",
        f"/api/campaigns/{cid}/maps/{m.id}/markers",
        json={
            "x": 1,
            "y": 1,
            "kind": "note",
            "label": "Mine",
            "audience": {"kind": "table"},
        },
    )
    mine_url = f"/api/campaigns/{cid}/markers/{mine.json()['id']}"
    gms_url = f"/api/campaigns/{cid}/markers/{gms.id}"
    assert (await api("marcus", "DELETE", mine_url)).status_code == 403
    assert (await api("priya", "DELETE", gms_url)).status_code == 403
    assert (await api("priya", "DELETE", mine_url)).status_code == 204
    assert (await api("dana", "DELETE", gms_url)).status_code == 204


async def test_a_gm_marker_cannot_link_another_campaigns_page(api, world, db):
    from app.models.lore_entry import LoreEntry, LoreType

    theirs = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=LoreType.npc,
        title="Not yours",
        body="",
    )
    db.add(theirs)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/maps/{m.id}/markers",
        json={
            "x": 1,
            "y": 1,
            "kind": "place",
            "label": "X",
            "lore_entry_id": str(theirs.id),
        },
    )
    assert response.status_code == 422


# ── P7: travel links and "On the map" ───────────────────────────────────────


async def test_a_link_to_a_hidden_map_is_left_out_for_a_player(api, world, db):
    atlas = await _atlas(db, world)
    coast = await _map(db, world, atlas)
    halls = await _map(db, world, atlas, audience_kind="gm")
    stair = await _marker(db, coast, kind="portal", label="The stair")
    below = await _marker(db, halls, kind="portal", label="The lower gallery")
    await db.commit()
    cid = world.campaign.id
    made = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/maps/{coast.id}/links",
        json={
            "from_marker_id": str(stair.id),
            "to_marker_id": str(below.id),
            "note": "Down the stair",
        },
    )
    assert made.status_code == 201, made.text

    url = f"/api/campaigns/{cid}/maps/{coast.id}/links"
    gm = (await api("dana", "GET", url)).json()
    assert [e["label"] for e in gm[0]["ends"]] == ["The stair", "The lower gallery"]
    assert (await api("priya", "GET", url)).json() == []


async def test_on_the_map_lists_only_what_the_reader_sees(api, world, db):
    atlas = await _atlas(db, world)
    coast = await _map(db, world, atlas)
    await _marker(
        db, coast, label="The quest's start", kind="quest", lore_entry_id=world.quest.id
    )
    await _marker(
        db,
        coast,
        label="GM's aside",
        kind="quest",
        lore_entry_id=world.quest.id,
        audience_kind="gm",
    )
    await db.commit()
    cid = world.campaign.id
    url = f"/api/campaigns/{cid}/lore/{world.quest.id}/markers"

    hers = await api("priya", "GET", url)
    assert hers.status_code == 200
    assert [(mk["label"], mk["map_name"]) for mk in hers.json()] == [
        ("The quest's start", coast.name)
    ]
    assert len((await api("dana", "GET", url)).json()) == 2
    secret = f"/api/campaigns/{cid}/lore/{world.secret_quest.id}/markers"
    assert (await api("priya", "GET", secret)).status_code == 404


async def test_a_gm_makes_an_atlas_a_map_and_a_chosen_marker(api, world, db):
    """Through the API, each with named people: a new row's audience
    collection must start loaded, or the first write 500s."""
    cid = world.campaign.id
    chosen = {"kind": "chosen", "people": [{"user_id": str(world.id("priya"))}]}
    atlas = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/atlases",
        json={"name": "Coast", "audience": chosen},
    )
    assert atlas.status_code == 201, atlas.text
    made = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/atlases/{atlas.json()['id']}/maps",
        json={"name": "Amberwake", "audience": chosen},
    )
    assert made.status_code == 201, made.text
    marker = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/maps/{made.json()['id']}/markers",
        json={"x": 1, "y": 1, "kind": "place", "label": "Bellrock", "audience": chosen},
    )
    assert marker.status_code == 201, marker.text
    assert marker.json()["audience"]["kind"] == "chosen"
