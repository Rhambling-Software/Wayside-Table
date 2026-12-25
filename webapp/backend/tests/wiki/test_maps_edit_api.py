"""Editing the map (#1260, #1263): a marker's PATCH, trail stops that keep
their place, travel links that can be removed or kept from players, maps and
atlases that can be changed and sent to a bin, and the purge.

The same invented table as ``test_maps_api`` (``tests.discussions.world``).
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.map import Atlas, Map, MapLink, MapMarker, TrailStop
from tests.wiki.test_maps_api import _marker, _party


async def _atlas(db, world, *, audience_kind="table", name="The Amber Coast") -> Atlas:
    atlas = Atlas(campaign_id=world.campaign.id, name=name, audience_kind=audience_kind)
    db.add(atlas)
    await db.flush()
    return atlas


async def _map(
    db, world, atlas, *, audience_kind="table", name="The Drowned Halls", **kw
):
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name=name,
        audience_kind=audience_kind,
        **kw,
    )
    db.add(m)
    await db.flush()
    return m


def _u(world, path: str) -> str:
    return f"/api/campaigns/{world.campaign.id}{path}"


async def _other_marker(db, world):
    atlas = Atlas(
        campaign_id=world.other_campaign.id, name="Elsewhere", audience_kind="table"
    )
    db.add(atlas)
    await db.flush()
    other_map = Map(
        campaign_id=world.other_campaign.id,
        atlas_id=atlas.id,
        name="Their coast",
        audience_kind="table",
    )
    db.add(other_map)
    await db.flush()
    return other_map, await _marker(db, other_map)


async def _binned(db, row, days_ago=0):
    row.deleted_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    await db.flush()


# ── PATCH a marker ───────────────────────────────────────────────────────────


async def test_a_gm_edits_any_marker_and_null_clears_the_line(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, line="A drowned fane", created_by=None)
    await db.commit()
    url = _u(world, f"/markers/{marker.id}")

    r = await api(
        "dana",
        "PATCH",
        url,
        json={"label": "Odile Fane", "kind": "danger", "x": 5.5, "y": 6.5},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["label"], body["kind"], body["x"], body["y"]) == (
        "Odile Fane",
        "danger",
        5.5,
        6.5,
    )
    assert body["line"] == "A drowned fane"  # not sent: left alone
    assert body["audience"]["kind"] == "table"

    r = await api("dana", "PATCH", url, json={"line": None})
    assert r.json()["line"] is None
    assert r.json()["label"] == "Odile Fane"


async def test_a_gm_links_and_unlinks_a_page_a_map_and_a_holding(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    below = await _map(db, world, atlas, name="Below")
    marker = await _marker(db, m)
    await db.commit()
    url = _u(world, f"/markers/{marker.id}")

    r = await api(
        "dana",
        "PATCH",
        url,
        json={
            "lore_entry_id": str(world.article.id),
            "org_entry_id": str(world.quest.id),
            "child_map_id": str(below.id),
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["lore_entry_id"] == str(world.article.id)
    assert r.json()["org_entry_id"] == str(world.quest.id)
    assert r.json()["child_map_id"] == str(below.id)

    r = await api(
        "dana",
        "PATCH",
        url,
        json={"lore_entry_id": None, "org_entry_id": None, "child_map_id": None},
    )
    body = r.json()
    assert (body["lore_entry_id"], body["org_entry_id"], body["child_map_id"]) == (
        None,
        None,
        None,
    )


async def test_a_marker_cannot_link_a_page_from_another_campaign_or_the_bin(
    api, world, db
):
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
    marker = await _marker(db, m)
    await db.commit()
    url = _u(world, f"/markers/{marker.id}")

    r = await api("dana", "PATCH", url, json={"lore_entry_id": str(theirs.id)})
    assert r.status_code == 422
    assert r.json()["detail"] == "That page isn't in this campaign."

    binned = await api(
        "dana", "PATCH", url, json={"lore_entry_id": str(world.trashed_article.id)}
    )
    assert binned.status_code == 422
    assert binned.json()["detail"] == "That page is in the trash. Restore it first."
    binned = await api(
        "dana", "PATCH", url, json={"org_entry_id": str(world.trashed_article.id)}
    )
    assert binned.status_code == 422

    created = await api(
        "dana",
        "POST",
        _u(world, f"/maps/{m.id}/markers"),
        json={
            "x": 1,
            "y": 1,
            "kind": "place",
            "label": "X",
            "lore_entry_id": str(world.trashed_article.id),
        },
    )
    assert created.status_code == 422


async def test_a_marker_whose_page_later_went_to_the_bin_can_still_be_relabelled(
    api, world, db
):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, lore_entry_id=world.trashed_article.id)
    await db.commit()
    r = await api(
        "dana", "PATCH", _u(world, f"/markers/{marker.id}"), json={"label": "Renamed"}
    )
    assert r.status_code == 200, r.text


async def test_a_marker_cannot_open_a_map_in_the_bin_or_another_campaigns(
    api, world, db
):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    gone = await _map(db, world, atlas, name="Gone")
    await _binned(db, gone)
    other_map, _ = await _other_marker(db, world)
    marker = await _marker(db, m)
    await db.commit()
    url = _u(world, f"/markers/{marker.id}")

    assert (
        await api("dana", "PATCH", url, json={"child_map_id": str(gone.id)})
    ).status_code == 404
    assert (
        await api("dana", "PATCH", url, json={"child_map_id": str(other_map.id)})
    ).status_code == 404
    created = await api(
        "dana",
        "POST",
        _u(world, f"/maps/{m.id}/markers"),
        json={
            "x": 1,
            "y": 1,
            "kind": "place",
            "label": "X",
            "child_map_id": str(gone.id),
        },
    )
    assert created.status_code == 404


async def test_a_marker_cannot_lose_its_label_kind_or_place(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m)
    await db.commit()
    for field in ("label", "kind", "x", "y"):
        r = await api(
            "dana", "PATCH", _u(world, f"/markers/{marker.id}"), json={field: None}
        )
        assert r.status_code == 422, field


async def test_a_player_edits_only_her_own_marker_within_her_kinds(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    hers = await _marker(
        db, m, created_by=world.users["priya"].id, audience_kind="mine"
    )
    hers.audience_user_id = world.users["priya"].id
    gms = await _marker(db, m, label="GM's", created_by=world.users["dana"].id)
    await db.commit()
    url = _u(world, f"/markers/{hers.id}")

    r = await api(
        "priya",
        "PATCH",
        url,
        json={"label": "Mine now", "kind": "danger", "audience": {"kind": "table"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["label"] == "Mine now"
    assert r.json()["audience"]["kind"] == "table"

    # Somebody else's, which she can see: 403.
    r = await api(
        "priya", "PATCH", _u(world, f"/markers/{gms.id}"), json={"label": "Mine"}
    )
    assert r.status_code == 403
    assert (
        r.json()["detail"] == "Only the GMs and whoever added it can change a marker."
    )

    for body, sentence in (
        ({"kind": "holding"}, "A player's marker is a note, a place or a danger."),
        (
            {"lore_entry_id": str(world.article.id)},
            "Only a GM links a marker to a page or a map.",
        ),
        (
            {"audience": {"kind": "gm"}},
            "Choose who sees it: just you, the party, or everyone at the table.",
        ),
    ):
        r = await api("priya", "PATCH", url, json=body)
        assert r.status_code == 422, body
        assert r.json()["detail"] == sentence

    # Only a GM changes a player's marker's audience to the GMs'.
    r = await api("dana", "PATCH", url, json={"audience": {"kind": "gm"}})
    assert r.status_code == 200
    assert r.json()["audience"]["kind"] == "gm"
    # And it is now hers no longer to see: a 404, not a 403.
    r = await api("priya", "PATCH", url, json={"label": "Again"})
    assert r.status_code == 404


async def test_a_marker_the_viewer_cannot_see_is_a_404_to_edit(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    secret = await _marker(db, m, audience_kind="gm")
    gm_map = await _map(db, world, atlas, audience_kind="gm", name="Prep")
    on_secret_map = await _marker(db, gm_map)
    await db.commit()
    for marker in (secret, on_secret_map):
        r = await api(
            "priya", "PATCH", _u(world, f"/markers/{marker.id}"), json={"label": "x"}
        )
        assert r.status_code == 404


async def test_marker_edit_is_scoped_to_its_campaign_and_to_live_maps(api, world, db):
    _, theirs = await _other_marker(db, world)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m)
    await db.commit()
    r = await api(
        "dana", "PATCH", _u(world, f"/markers/{theirs.id}"), json={"label": "x"}
    )
    assert r.status_code == 404
    r = await api(
        "dana", "PATCH", _u(world, f"/markers/{uuid.uuid4()}"), json={"label": "x"}
    )
    assert r.status_code == 404

    await _binned(db, m)
    await db.commit()
    r = await api(
        "dana", "PATCH", _u(world, f"/markers/{marker.id}"), json={"label": "x"}
    )
    assert r.status_code == 404


async def test_a_portal_with_travel_links_cannot_change_kind(api, world, db):
    atlas = await _atlas(db, world)
    coast = await _map(db, world, atlas)
    halls = await _map(db, world, atlas, name="Halls")
    stair = await _marker(db, coast, kind="portal", label="Stair")
    below = await _marker(db, halls, kind="portal", label="Lower")
    lone = await _marker(db, coast, kind="portal", label="Lone")
    await db.commit()
    made = await api(
        "dana",
        "POST",
        _u(world, f"/maps/{coast.id}/links"),
        json={"from_marker_id": str(stair.id), "to_marker_id": str(below.id)},
    )
    assert made.status_code == 201

    r = await api(
        "dana", "PATCH", _u(world, f"/markers/{stair.id}"), json={"kind": "place"}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Remove its links to other maps first."
    # The same kind, and a portal without links, are fine.
    assert (
        await api(
            "dana", "PATCH", _u(world, f"/markers/{stair.id}"), json={"kind": "portal"}
        )
    ).status_code == 200
    assert (
        await api(
            "dana", "PATCH", _u(world, f"/markers/{lone.id}"), json={"kind": "place"}
        )
    ).status_code == 200

    # Once the link is removed, the kind can change.
    link_id = made.json()["id"]
    assert (
        await api("dana", "DELETE", _u(world, f"/links/{link_id}"))
    ).status_code == 204
    assert (
        await api(
            "dana", "PATCH", _u(world, f"/markers/{stair.id}"), json={"kind": "place"}
        )
    ).status_code == 200


async def test_a_gm_changing_a_markers_audience_clears_its_reveal(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, audience_kind="gm")
    await db.commit()
    url = _u(world, f"/markers/{marker.id}")
    revealed = await api(
        "dana", "POST", url + "/reveal", json={"audience": {"kind": "table"}}
    )
    assert revealed.json()["revealed_at"] is not None
    r = await api("dana", "PATCH", url, json={"audience": {"kind": "gm"}})
    assert r.json()["audience"]["kind"] == "gm"
    assert r.json()["revealed_at"] is None


# ── Second parties (D168) ────────────────────────────────────────────────────


async def test_a_player_marks_for_a_second_party_she_is_in(api, world, db):
    from tests.wiki.test_parties_api import _watch

    watch = await _watch(api, world)  # Marcus's Wren is in the Watch
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    body = {
        "x": 1,
        "y": 1,
        "kind": "note",
        "label": "For the Watch",
        "audience": {"kind": "party", "party_id": watch["id"]},
    }

    made = await api("marcus", "POST", _u(world, f"/maps/{m.id}/markers"), json=body)
    assert made.status_code == 201, made.text
    wire = made.json()["audience"]
    assert wire["kind"] == "party"
    assert wire["party"]["id"] == watch["id"]
    assert wire["party"]["name"] == "The Tuesday Watch"

    listed = lambda who: api(who, "GET", _u(world, f"/maps/{m.id}/markers"))  # noqa: E731
    assert [x["label"] for x in (await listed("marcus")).json()] == ["For the Watch"]
    assert (await listed("priya")).json() == []

    # Priya is not in the Watch: she can't make something she couldn't see.
    refused = await api("priya", "POST", _u(world, f"/maps/{m.id}/markers"), json=body)
    assert refused.status_code == 422
    # Editing keeps the party; a different party id round-trips too.
    r = await api(
        "marcus",
        "PATCH",
        _u(world, f"/markers/{made.json()['id']}"),
        json={"audience": {"kind": "party", "party_id": watch["id"]}, "label": "Watch"},
    )
    assert r.status_code == 200
    assert r.json()["audience"]["party"]["id"] == watch["id"]


# ── Trail stops ──────────────────────────────────────────────────────────────


async def test_a_stop_made_from_a_marker_keeps_its_place_when_the_marker_goes(
    api, world, db
):
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, x=3.0, y=4.0, label="Odile Marsh")
    await db.commit()
    trail = _u(world, f"/parties/{party.id}/trail")

    added = await api(
        "dana",
        "POST",
        trail,
        json={"marker_id": str(marker.id), "session_id": str(world.played.id)},
    )
    assert added.status_code == 201, added.text
    assert (added.json()["map_id"], added.json()["x"], added.json()["y"]) == (
        str(m.id),
        3.0,
        4.0,
    )

    gone = await api("dana", "DELETE", _u(world, f"/markers/{marker.id}"))
    assert gone.status_code == 204

    listed = (await api("priya", "GET", trail)).json()
    assert len(listed) == 1
    stop = listed[0]
    assert stop["id"] == added.json()["id"]
    assert stop["session_id"] == str(world.played.id)
    assert (stop["map_id"], stop["x"], stop["y"], stop["marker_id"]) == (
        str(m.id),
        3.0,
        4.0,
        None,
    )


async def test_a_gm_removes_a_trail_stop(api, world, db):
    party = await _party(db, world.campaign)
    other_party = await _party(db, world.campaign, "The second crew")
    theirs = await _party(db, world.other_campaign, "Kit's crew")
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    stop = TrailStop(party_id=party.id, map_id=m.id, x=1.0, y=1.0)
    foreign = TrailStop(party_id=theirs.id, map_id=m.id, x=1.0, y=1.0)
    db.add_all([stop, foreign])
    await db.commit()
    url = _u(world, f"/parties/{party.id}/trail/{stop.id}")

    assert (await api("priya", "DELETE", url)).status_code == 403
    # The wrong party, another campaign's party, a stop that isn't there.
    wrong = _u(world, f"/parties/{other_party.id}/trail/{stop.id}")
    assert (await api("dana", "DELETE", wrong)).status_code == 404
    other = _u(world, f"/parties/{theirs.id}/trail/{foreign.id}")
    assert (await api("dana", "DELETE", other)).status_code == 404
    missing = _u(world, f"/parties/{party.id}/trail/{uuid.uuid4()}")
    assert (await api("dana", "DELETE", missing)).status_code == 404

    assert (await api("dana", "DELETE", url)).status_code == 204
    assert (
        await api("dana", "GET", _u(world, f"/parties/{party.id}/trail"))
    ).json() == []
    assert await db.get(TrailStop, foreign.id) is not None


# ── Travel links ─────────────────────────────────────────────────────────────


async def _linked(api, db, world, **link):
    atlas = await _atlas(db, world)
    coast = await _map(db, world, atlas)
    halls = await _map(db, world, atlas, name="Halls")
    stair = await _marker(db, coast, kind="portal", label="Stair")
    below = await _marker(db, halls, kind="portal", label="Lower")
    await db.commit()
    made = await api(
        "dana",
        "POST",
        _u(world, f"/maps/{coast.id}/links"),
        json={"from_marker_id": str(stair.id), "to_marker_id": str(below.id), **link},
    )
    return coast, halls, made


async def test_a_gm_only_travel_link_is_hidden_from_players(api, world, db):
    coast, _, made = await _linked(api, db, world, audience={"kind": "gm"})
    assert made.status_code == 201, made.text
    assert made.json()["audience"] == "gm"
    url = _u(world, f"/maps/{coast.id}/links")
    assert len((await api("dana", "GET", url)).json()) == 1
    assert (await api("dana", "GET", url)).json()[0]["audience"] == "gm"
    assert (await api("priya", "GET", url)).json() == []


async def test_a_travel_link_is_the_tables_by_default(api, world, db):
    coast, _, made = await _linked(api, db, world)
    assert made.json()["audience"] == "table"
    assert (
        len((await api("priya", "GET", _u(world, f"/maps/{coast.id}/links"))).json())
        == 1
    )


async def test_a_travel_link_audience_is_the_table_or_the_gms(api, world, db):
    for kind in ("party", "mine", "chosen"):
        _, _, made = await _linked(api, db, world, audience={"kind": kind})
        assert made.status_code == 422, kind
        assert made.json()["detail"] == "A link is for the table or for GMs only."


async def test_only_a_gm_removes_a_travel_link_of_this_campaign(api, world, db):
    _, _, made = await _linked(api, db, world)
    link_id = made.json()["id"]
    assert (
        await api("priya", "DELETE", _u(world, f"/links/{link_id}"))
    ).status_code == 403
    # Through another campaign's URL it isn't there.
    other = f"/api/campaigns/{world.other_campaign.id}/links/{link_id}"
    assert (await api("kit", "DELETE", other)).status_code == 404
    assert (
        await api("dana", "DELETE", _u(world, f"/links/{uuid.uuid4()}"))
    ).status_code == 404
    assert await db.get(MapLink, uuid.UUID(link_id)) is not None
    assert (
        await api("dana", "DELETE", _u(world, f"/links/{link_id}"))
    ).status_code == 204
    assert await db.get(MapLink, uuid.UUID(link_id)) is None


# ── PATCH a map and an atlas ─────────────────────────────────────────────────


async def test_a_gm_changes_a_map_and_null_clears_its_scale_and_parent(api, world, db):
    atlas = await _atlas(db, world)
    top = await _map(db, world, atlas, name="Top", scale_label="Region")
    holder = await _marker(db, top, label="Opening")
    sub = await _map(db, world, atlas, name="Sub")
    await db.commit()
    url = _u(world, f"/maps/{sub.id}")

    r = await api(
        "dana",
        "PATCH",
        url,
        json={
            "name": "Renamed",
            "scale_label": "Town",
            "audience": {"kind": "gm"},
            "parent_marker_id": str(holder.id),
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["name"], body["scale_label"], body["parent_marker_id"]) == (
        "Renamed",
        "Town",
        str(holder.id),
    )
    assert body["audience"]["kind"] == "gm"
    assert (await api("dana", "GET", url)).json() == body

    r = await api(
        "dana", "PATCH", url, json={"scale_label": None, "parent_marker_id": None}
    )
    assert r.json()["scale_label"] is None
    assert r.json()["parent_marker_id"] is None
    assert r.json()["name"] == "Renamed"


async def test_only_a_gm_changes_a_map_and_a_name_cannot_be_cleared(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    await db.commit()
    url = _u(world, f"/maps/{m.id}")
    assert (await api("priya", "PATCH", url, json={"name": "x"})).status_code == 403
    r = await api("dana", "PATCH", url, json={"name": None})
    assert r.status_code == 422
    assert r.json()["detail"] == "A map needs a name."
    other = f"/api/campaigns/{world.other_campaign.id}/maps/{m.id}"
    assert (await api("kit", "PATCH", other, json={"name": "x"})).status_code == 404


async def test_a_map_cannot_open_from_itself_or_from_inside_itself(api, world, db):
    atlas = await _atlas(db, world)
    top = await _map(db, world, atlas, name="Top")
    on_top = await _marker(db, top)
    sub = await _map(db, world, atlas, name="Sub", parent_marker_id=on_top.id)
    on_sub = await _marker(db, sub)
    subsub = await _map(db, world, atlas, name="Subsub", parent_marker_id=on_sub.id)
    on_subsub = await _marker(db, subsub)
    _, theirs = await _other_marker(db, world)
    gone = await _map(db, world, atlas, name="Gone")
    on_gone = await _marker(db, gone)
    await _binned(db, gone)
    await db.commit()
    sentence = "A map can't open from a marker on itself or on a map inside it."

    for marker in (on_top, on_sub, on_subsub):
        r = await api(
            "dana",
            "PATCH",
            _u(world, f"/maps/{top.id}"),
            json={"parent_marker_id": str(marker.id)},
        )
        assert r.status_code == 422, marker.label
        assert r.json()["detail"] == sentence
    r = await api(
        "dana",
        "PATCH",
        _u(world, f"/maps/{sub.id}"),
        json={"parent_marker_id": str(on_subsub.id)},
    )
    assert r.status_code == 422
    for stray in (theirs, on_gone):
        r = await api(
            "dana",
            "PATCH",
            _u(world, f"/maps/{sub.id}"),
            json={"parent_marker_id": str(stray.id)},
        )
        assert r.status_code == 422
        assert r.json()["detail"] == "That marker isn't on a map in this campaign."
    r = await api(
        "dana",
        "PATCH",
        _u(world, f"/maps/{sub.id}"),
        json={"parent_marker_id": str(uuid.uuid4())},
    )
    assert r.status_code == 422


async def test_a_new_map_opens_only_from_a_marker_in_its_campaign(api, world, db):
    atlas = await _atlas(db, world)
    top = await _map(db, world, atlas, name="Top")
    here = await _marker(db, top)
    _, theirs = await _other_marker(db, world)
    gone = await _map(db, world, atlas, name="Gone")
    on_gone = await _marker(db, gone)
    await _binned(db, gone)
    await db.commit()
    url = _u(world, f"/atlases/{atlas.id}/maps")

    for stray in (theirs.id, on_gone.id, uuid.uuid4()):
        r = await api(
            "dana", "POST", url, json={"name": "Sub", "parent_marker_id": str(stray)}
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == "That marker isn't on a map in this campaign."
    r = await api(
        "dana", "POST", url, json={"name": "Sub", "parent_marker_id": str(here.id)}
    )
    assert r.status_code == 201, r.text
    assert r.json()["parent_marker_id"] == str(here.id)


@pytest.mark.parametrize("far", ["NaN", "Infinity", "-Infinity", "1e400", "5e9"])
async def test_a_position_no_map_has_is_refused(api, world, db, far):
    """JSON's own numbers can't say the first three, but the parser takes them."""
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, created_by=world.users["priya"].id)
    party = await _party(db, world.campaign)
    await db.commit()
    before = (marker.x, marker.y)
    sent = {"headers": {"content-type": "application/json"}}
    for who, method, path, body in (
        (
            "priya",
            "POST",
            f"/maps/{m.id}/markers",
            f'{{"kind": "note", "label": "Here", "x": {far}, "y": 1, "audience": {{"kind": "table"}}}}',
        ),
        ("priya", "PATCH", f"/markers/{marker.id}", f'{{"y": {far}}}'),
        (
            "dana",
            "POST",
            f"/parties/{party.id}/trail",
            f'{{"map_id": "{m.id}", "x": 1, "y": {far}}}',
        ),
    ):
        r = await api(who, method, _u(world, path), content=body, **sent)
        assert r.status_code == 422, (path, r.text)
        assert r.json()["detail"] == "That position isn't on the map."
    await db.refresh(marker)
    assert (marker.x, marker.y) == before


async def test_a_gm_changes_an_atlas(api, world, db):
    atlas = await _atlas(db, world)
    first = await _map(db, world, atlas, name="First")
    other_atlas = await _atlas(db, world)
    stray = await _map(db, world, other_atlas, name="Stray")
    await db.commit()
    url = _u(world, f"/atlases/{atlas.id}")

    r = await api(
        "dana",
        "PATCH",
        url,
        json={
            "name": "The Coast",
            "audience": {"kind": "gm"},
            "root_map_id": str(first.id),
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["name"], body["root_map_id"]) == ("The Coast", str(first.id))
    assert body["audience"]["kind"] == "gm"
    listed = (await api("dana", "GET", _u(world, "/atlases"))).json()
    assert body in [a for a in listed if a["id"] == str(atlas.id)]

    r = await api("dana", "PATCH", url, json={"root_map_id": str(stray.id)})
    assert r.status_code == 422
    assert r.json()["detail"] == "The first map has to be a map in this atlas."
    assert (await api("dana", "PATCH", url, json={"name": None})).status_code == 422
    assert (await api("priya", "PATCH", url, json={"name": "x"})).status_code == 403
    other = f"/api/campaigns/{world.other_campaign.id}/atlases/{atlas.id}"
    assert (await api("kit", "PATCH", other, json={"name": "x"})).status_code == 404


# ── The bin: every read leaves out a map or atlas in it ──────────────────────


async def _scene(api, db, world, media_root=None):
    """An atlas with two maps; the one that will be binned has a marker, a
    picture with tiles, a travel link, a page's marker and a trail stop."""
    atlas = await _atlas(db, world)
    keep = await _map(db, world, atlas, name="Keep")
    gone = await _map(
        db,
        world,
        atlas,
        name="Gone",
        image_path="campaigns/x/maps/y/original.png",
        tiles_status="ready",
    )
    keeper = await _marker(db, keep, kind="portal", label="Up")
    marker = await _marker(
        db,
        gone,
        kind="portal",
        label="Down",
        lore_entry_id=world.article.id,
    )
    party = await _party(db, world.campaign)
    stop = TrailStop(
        party_id=party.id, marker_id=marker.id, map_id=gone.id, x=1.0, y=2.0
    )
    db.add(stop)
    await db.commit()
    made = await api(
        "dana",
        "POST",
        _u(world, f"/maps/{keep.id}/links"),
        json={"from_marker_id": str(keeper.id), "to_marker_id": str(marker.id)},
    )
    assert made.status_code == 201
    return atlas, keep, gone, marker, party


async def _reads(api, world, who, atlas, keep, gone, marker, party):
    """Every read surface for the map `gone` (and its marker), by status or
    contents."""
    m = f"/maps/{gone.id}"
    return {
        "atlas list": [
            a["id"] for a in (await api(who, "GET", _u(world, "/atlases"))).json()
        ],
        "maps list": (
            await api(who, "GET", _u(world, f"/atlases/{atlas.id}/maps"))
        ).json()
        if (await api(who, "GET", _u(world, f"/atlases/{atlas.id}/maps"))).status_code
        == 200
        else (
            await api(who, "GET", _u(world, f"/atlases/{atlas.id}/maps"))
        ).status_code,
        "get": (await api(who, "GET", _u(world, m))).status_code,
        "image": (await api(who, "GET", _u(world, m + "/image"))).status_code,
        "tile": (await api(who, "GET", _u(world, m + "/tiles/0/0/0"))).status_code,
        "markers": (await api(who, "GET", _u(world, m + "/markers"))).status_code,
        "links of it": (await api(who, "GET", _u(world, m + "/links"))).status_code,
        "links of the other": (
            await api(who, "GET", _u(world, f"/maps/{keep.id}/links"))
        ).json(),
        "on the map": (
            await api(who, "GET", _u(world, f"/lore/{world.article.id}/markers"))
        ).json(),
        "trail": (
            await api(who, "GET", _u(world, f"/parties/{party.id}/trail"))
        ).json(),
        "patch": (
            await api("dana", "PATCH", _u(world, m), json={"name": "x"})
        ).status_code
        if who == "dana"
        else None,
        "edit marker": (
            await api(
                "dana", "PATCH", _u(world, f"/markers/{marker.id}"), json={"label": "x"}
            )
        ).status_code
        if who == "dana"
        else None,
    }


async def test_a_map_in_the_bin_is_left_out_of_every_read(api, world, db):
    atlas, keep, gone, marker, party = await _scene(api, db, world)
    for who in ("dana", "priya"):
        before = await _reads(api, world, who, atlas, keep, gone, marker, party)
        assert before["get"] == 200 and before["image"] == 200 and before["tile"] == 200
        assert len(before["links of the other"]) == 1
        assert len(before["on the map"]) == 1
        assert before["trail"][0]["map_id"] == str(gone.id)

    assert (
        await api("priya", "DELETE", _u(world, f"/maps/{gone.id}"))
    ).status_code == 403
    assert (
        await api("dana", "DELETE", _u(world, f"/maps/{gone.id}"))
    ).status_code == 204

    for who in ("dana", "priya"):
        after = await _reads(api, world, who, atlas, keep, gone, marker, party)
        assert after["get"] == 404
        assert after["image"] == 404
        assert after["tile"] == 404
        assert after["markers"] == 404
        assert after["links of it"] == 404
        assert after["links of the other"] == []
        assert after["on the map"] == []
        assert [s["map_id"] for s in after["trail"]] == [None]
        assert after["trail"][0]["place"] is None
        assert [
            m["name"]
            for m in (
                await api(who, "GET", _u(world, f"/atlases/{atlas.id}/maps"))
            ).json()
        ] == ["Keep"]
    after = await _reads(api, world, "dana", atlas, keep, gone, marker, party)
    assert after["patch"] == 404 and after["edit marker"] == 404
    # Nor can one be put into a marker, or a trail stop.
    r = await api(
        "dana",
        "POST",
        _u(world, f"/parties/{party.id}/trail"),
        json={"map_id": str(gone.id), "x": 1, "y": 1},
    )
    assert r.status_code == 404
    # Its row and its markers are all still there.
    assert (await db.get(Map, gone.id)).deleted_at is not None
    assert await db.get(MapMarker, marker.id) is not None


async def test_an_atlas_in_the_bin_hides_all_its_maps(api, world, db):
    atlas, keep, gone, marker, party = await _scene(api, db, world)
    assert (
        await api("priya", "DELETE", _u(world, f"/atlases/{atlas.id}"))
    ).status_code == 403
    assert (
        await api("dana", "DELETE", _u(world, f"/atlases/{atlas.id}"))
    ).status_code == 204

    for who in ("dana", "priya"):
        assert (await api(who, "GET", _u(world, "/atlases"))).json() == []
        assert (
            await api(who, "GET", _u(world, f"/atlases/{atlas.id}/maps"))
        ).status_code == 404
        for m in (keep, gone):
            assert (
                await api(who, "GET", _u(world, f"/maps/{m.id}"))
            ).status_code == 404
            assert (
                await api(who, "GET", _u(world, f"/maps/{m.id}/markers"))
            ).status_code == 404
            assert (
                await api(who, "GET", _u(world, f"/maps/{m.id}/image"))
            ).status_code == 404
        assert (
            await api(who, "GET", _u(world, f"/lore/{world.article.id}/markers"))
        ).json() == []
        trail = (await api(who, "GET", _u(world, f"/parties/{party.id}/trail"))).json()
        assert [s["map_id"] for s in trail] == [None]
    # The atlas cannot be changed while it is in the bin, and its maps
    # cannot be restored on their own.
    assert (
        await api(
            "dana", "PATCH", _u(world, f"/atlases/{atlas.id}"), json={"name": "x"}
        )
    ).status_code == 404
    assert (
        await api(
            "dana", "POST", _u(world, f"/atlases/{atlas.id}/maps"), json={"name": "n"}
        )
    ).status_code == 404


async def test_a_map_in_the_bin_is_not_in_the_export(api, world, db):
    atlas, keep, gone, marker, party = await _scene(api, db, world)

    def section(r):
        data = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("data.json"))
        return data["atlas"]

    full = section(await api("dana", "GET", _u(world, "/export")))
    assert {m["name"] for m in full["maps"]} == {"Keep", "Gone"}
    assert len(full["markers"]) == 2 and len(full["trail"]) == 1

    await api("dana", "DELETE", _u(world, f"/maps/{gone.id}"))
    out = section(await api("dana", "GET", _u(world, "/export")))
    assert [m["name"] for m in out["maps"]] == ["Keep"]
    assert [k["label"] for k in out["markers"]] == ["Up"]
    assert out["links"] == [] and out["trail"] == []

    await api("dana", "DELETE", _u(world, f"/atlases/{atlas.id}"))
    out = section(await api("dana", "GET", _u(world, "/export")))
    assert out["atlases"] == [] and out["maps"] == [] and out["markers"] == []


async def test_the_bin_lists_what_is_in_it_and_restore_brings_it_back(api, world, db):
    atlas, keep, gone, marker, party = await _scene(api, db, world)
    bin_url = _u(world, "/maps-bin")
    assert (await api("dana", "GET", bin_url)).json() == []
    await api("dana", "DELETE", _u(world, f"/maps/{gone.id}"))

    assert (await api("priya", "GET", bin_url)).status_code == 403
    (item,) = (await api("dana", "GET", bin_url)).json()
    assert item["kind"] == "map" and item["id"] == str(gone.id)
    assert item["name"] == "Gone"
    assert item["atlas_id"] == str(atlas.id) and item["atlas_name"] == atlas.name
    assert item["deleted_by"] == {
        "user_id": str(world.users["dana"].id),
        "name": "Dana",
    }
    deleted = datetime.fromisoformat(item["deleted_at"])
    purge = datetime.fromisoformat(item["purge_at"])
    assert purge > deleted
    from app.retention import trash_purge_at
    from app.services.settings_service import get_trash_retention_days

    assert purge == trash_purge_at(deleted, await get_trash_retention_days(db))

    assert (
        await api("priya", "POST", _u(world, f"/maps/{gone.id}/restore"))
    ).status_code == 403
    r = await api("dana", "POST", _u(world, f"/maps/{gone.id}/restore"))
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(gone.id)
    assert (await api("dana", "GET", bin_url)).json() == []
    assert (await api("priya", "GET", _u(world, f"/maps/{gone.id}"))).status_code == 200
    assert (
        await api("priya", "GET", _u(world, f"/maps/{gone.id}/markers"))
    ).status_code == 200
    # Restoring what is not in the bin, or is not here.
    again = await api("dana", "POST", _u(world, f"/maps/{gone.id}/restore"))
    assert again.status_code == 409
    assert again.json()["detail"] == "That map isn't in the trash."
    other = f"/api/campaigns/{world.other_campaign.id}/maps/{gone.id}/restore"
    assert (await api("kit", "POST", other)).status_code == 404
    missing = _u(world, f"/maps/{uuid.uuid4()}/restore")
    assert (await api("dana", "POST", missing)).status_code == 404


async def test_an_atlas_comes_back_with_its_maps_and_not_a_map_before_it(
    api, world, db
):
    atlas, keep, gone, marker, party = await _scene(api, db, world)
    bin_url = _u(world, "/maps-bin")
    await api("dana", "DELETE", _u(world, f"/maps/{gone.id}"))
    await api("dana", "DELETE", _u(world, f"/atlases/{atlas.id}"))

    (item,) = (await api("dana", "GET", bin_url)).json()
    assert item["kind"] == "atlas" and item["id"] == str(atlas.id)
    assert item["atlas_id"] is None

    blocked = await api("dana", "POST", _u(world, f"/maps/{gone.id}/restore"))
    assert blocked.status_code == 409
    assert (
        blocked.json()["detail"]
        == "Its atlas is in the trash. Restore the atlas first."
    )

    assert (
        await api("priya", "POST", _u(world, f"/atlases/{atlas.id}/restore"))
    ).status_code == 403
    r = await api("dana", "POST", _u(world, f"/atlases/{atlas.id}/restore"))
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(atlas.id)
    # The map that was binned on its own is still in the bin.
    (item,) = (await api("dana", "GET", bin_url)).json()
    assert item["kind"] == "map" and item["id"] == str(gone.id)
    assert [
        m["name"]
        for m in (
            await api("priya", "GET", _u(world, f"/atlases/{atlas.id}/maps"))
        ).json()
    ] == ["Keep"]
    again = await api("dana", "POST", _u(world, f"/atlases/{atlas.id}/restore"))
    assert again.status_code == 409
    assert again.json()["detail"] == "That atlas isn't in the trash."
    other = f"/api/campaigns/{world.other_campaign.id}/atlases/{atlas.id}/restore"
    assert (await api("kit", "POST", other)).status_code == 404


# ── The purge ────────────────────────────────────────────────────────────────


async def test_the_purge_leaves_a_map_inside_its_grace(
    api, world, db, same_task_session, media_root
):
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    atlas, keep, gone, marker, party = await _scene(api, db, world)
    await _binned(db, gone, days_ago=3)
    await db.commit()

    counts = await _purge_trashed_maps_async()
    assert counts == {"atlases": 0, "maps": 0}
    assert await db.get(Map, gone.id) is not None


async def test_the_purge_leaves_an_atlas_inside_its_grace(
    api, world, db, same_task_session, media_root
):
    """#1600: a just-deleted atlas keeps itself and every map in it."""
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    atlas, keep, gone, marker, party = await _scene(api, db, world)
    await _binned(db, atlas, days_ago=3)
    await db.commit()

    counts = await _purge_trashed_maps_async()
    assert counts == {"atlases": 0, "maps": 0}
    assert await db.get(Atlas, atlas.id) is not None
    assert await db.get(Map, gone.id) is not None


async def test_the_purge_follows_the_administrators_grace(
    api, world, db, same_task_session, media_root
):
    """#1600: with a 120-day trash, 90 days is not long enough."""
    from app.services import settings_service
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    atlas, keep, gone, marker, party = await _scene(api, db, world)
    await settings_service.set_setting(
        db, settings_service.KEY_TRASH_RETENTION_DAYS, {"days": 120}
    )
    await _binned(db, gone, days_ago=90)
    await db.commit()

    assert await _purge_trashed_maps_async() == {"atlases": 0, "maps": 0}
    assert await db.get(Map, gone.id) is not None


async def test_the_purge_removes_a_map_its_files_and_the_stops_it_would_strand(
    api, world, db, same_task_session, media_root
):
    from app.services import files_service
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    atlas, keep, gone, marker, party = await _scene(api, db, world)
    # A second stop, on a marker that stays, is not touched.
    survivor = TrailStop(party_id=party.id, map_id=keep.id, x=1.0, y=1.0)
    db.add(survivor)
    directory = files_service._private_map_dir(world.campaign.id, gone.id)
    (directory / "tiles" / "0" / "0").mkdir(parents=True)
    (directory / "original.png").write_bytes(b"png")
    (directory / "tiles" / "0" / "0" / "0.jpg").write_bytes(b"jpg")
    kept_dir = files_service._private_map_dir(world.campaign.id, keep.id)
    kept_dir.mkdir(parents=True)
    (kept_dir / "original.png").write_bytes(b"png")
    await _binned(db, gone, days_ago=90)
    await db.commit()

    ids = (gone.id, marker.id, keep.id, survivor.id, party.id)
    counts = await _purge_trashed_maps_async()

    assert counts == {"atlases": 0, "maps": 1}
    db.expire_all()
    assert await db.get(Map, ids[0]) is None
    assert await db.get(MapMarker, ids[1]) is None
    assert await db.get(Map, ids[2]) is not None
    assert (
        await db.scalars(select(TrailStop.id).where(TrailStop.party_id == ids[4]))
    ).all() == [ids[3]]
    assert not directory.exists()
    assert (kept_dir / "original.png").exists()


async def test_the_purge_of_an_atlas_takes_its_maps_pictures_and_stops(
    api, world, db, same_task_session, media_root
):
    from app.services import files_service
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    atlas, keep, gone, marker, party = await _scene(api, db, world)
    other_atlas = await _atlas(db, world)
    other = await _map(db, world, other_atlas, name="Elsewhere")
    # #1600: a stop on a map alone, and one on a marker alone.
    db.add(TrailStop(party_id=party.id, map_id=keep.id, x=3.0, y=4.0))
    db.add(TrailStop(party_id=party.id, marker_id=marker.id))
    dirs = [
        files_service._private_map_dir(world.campaign.id, m.id) for m in (keep, gone)
    ]
    for d in dirs:
        d.mkdir(parents=True)
        (d / "original.png").write_bytes(b"png")
    await _binned(db, atlas, days_ago=90)
    await db.commit()

    ids = (atlas.id, keep.id, gone.id, other.id, party.id)
    counts = await _purge_trashed_maps_async()

    assert counts == {"atlases": 1, "maps": 2}
    db.expire_all()
    assert await db.get(Atlas, ids[0]) is None
    assert await db.get(Map, ids[1]) is None and await db.get(Map, ids[2]) is None
    assert await db.get(Map, ids[3]) is not None
    assert (
        await db.scalars(select(TrailStop.id).where(TrailStop.party_id == ids[4]))
    ).all() == []
    assert not any(d.exists() for d in dirs)
    # Run again: nothing left to do.
    assert await _purge_trashed_maps_async() == {"atlases": 0, "maps": 0}


async def test_the_purge_is_on_the_beat_schedule():
    from app.tasks.celery_app import celery_app

    tasks = {e["task"] for e in celery_app.conf.beat_schedule.values()}
    assert "app.tasks.reminder_tasks.purge_trashed_maps" in tasks


# ── The thumbnail (#1263) ────────────────────────────────────────────────────


def _thumb_url(world, map_id) -> str:
    return _u(world, f"/maps/{map_id}/thumb")


async def _with_thumb(db, world, media_root, **kw):
    from app.services import files_service

    atlas = await _atlas(db, world)
    m = await _map(
        db,
        world,
        atlas,
        tiles_status="ready",
        image_path=f"campaigns/{world.campaign.id}/maps/x/original.png",
        **kw,
    )
    path = files_service.map_thumb_path(world.campaign.id, m.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"jpg")
    await db.commit()
    return m


async def test_the_thumbnail_is_served_like_a_tile(api, world, db, media_root):
    m = await _with_thumb(db, world, media_root)
    r = await api("priya", "GET", _thumb_url(world, m.id))
    assert r.status_code == 200
    assert r.headers["x-accel-redirect"] == (
        f"/internal-files/campaigns/{world.campaign.id}/maps/{m.id}/thumb.jpg"
    )
    assert r.headers["cache-control"] == "private, max-age=3600"

    narrow = await _with_thumb(db, world, media_root, audience_kind="gm")
    r = await api("dana", "GET", _thumb_url(world, narrow.id))
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store"


async def test_the_thumbnail_404s_outside_the_audience_and_before_it_exists(
    api, world, db, media_root
):
    from app.services import files_service

    gm_only = await _with_thumb(db, world, media_root, audience_kind="gm")
    assert (await api("priya", "GET", _thumb_url(world, gm_only.id))).status_code == 404
    other = f"/api/campaigns/{world.other_campaign.id}/maps/{gm_only.id}/thumb"
    assert (await api("kit", "GET", other)).status_code == 404

    plain = await _with_thumb(db, world, media_root)
    files_service.map_thumb_path(world.campaign.id, plain.id).unlink()
    assert (await api("priya", "GET", _thumb_url(world, plain.id))).status_code == 404

    cutting = await _with_thumb(db, world, media_root)
    cutting.tiles_status = "cutting"
    await db.commit()
    assert (await api("priya", "GET", _thumb_url(world, cutting.id))).status_code == 404


async def test_the_thumbnail_404s_for_a_map_or_atlas_in_the_bin(
    api, world, db, media_root
):
    m = await _with_thumb(db, world, media_root)
    assert (await api("priya", "GET", _thumb_url(world, m.id))).status_code == 200
    await api("dana", "DELETE", _u(world, f"/maps/{m.id}"))
    for who in ("dana", "priya"):
        assert (await api(who, "GET", _thumb_url(world, m.id))).status_code == 404

    await api("dana", "POST", _u(world, f"/maps/{m.id}/restore"))
    assert (await api("priya", "GET", _thumb_url(world, m.id))).status_code == 200
    await api("dana", "DELETE", _u(world, f"/atlases/{m.atlas_id}"))
    assert (await api("priya", "GET", _thumb_url(world, m.id))).status_code == 404


async def test_the_purge_removes_the_thumbnail_too(
    api, world, db, media_root, same_task_session
):
    from app.services import files_service
    from app.tasks.reminder_tasks import _purge_trashed_maps_async

    m = await _with_thumb(db, world, media_root)
    await _binned(db, m, days_ago=90)
    await db.commit()
    await _purge_trashed_maps_async()
    assert not files_service.map_thumb_path(world.campaign.id, m.id).exists()


# ── A stop outlives its marker, but not the marker's privacy (#1263) ─────────


async def _stop_at(api, db, world, **marker_kw):
    party = await _party(db, world.campaign)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    marker = await _marker(db, m, **marker_kw)
    await db.commit()
    trail = _u(world, f"/parties/{party.id}/trail")
    added = await api("dana", "POST", trail, json={"marker_id": str(marker.id)})
    assert added.status_code == 201, added.text
    return m, marker, trail


async def test_a_stop_at_a_gm_only_marker_stays_the_gms_when_the_marker_goes(
    api, world, db
):
    m, marker, trail = await _stop_at(api, db, world, audience_kind="gm")
    assert (
        await api("dana", "DELETE", _u(world, f"/markers/{marker.id}"))
    ).status_code == 204

    (hers,) = (await api("priya", "GET", trail)).json()
    assert (hers["map_id"], hers["x"], hers["y"], hers["marker_id"]) == (
        None,
        None,
        None,
        None,
    )
    (gms,) = (await api("dana", "GET", trail)).json()
    assert (gms["map_id"], gms["x"], gms["y"]) == (str(m.id), 1.0, 2.0)


async def test_a_stop_at_a_table_marker_keeps_showing_when_the_marker_goes(
    api, world, db
):
    m, marker, trail = await _stop_at(api, db, world)
    await api("dana", "DELETE", _u(world, f"/markers/{marker.id}"))
    (hers,) = (await api("priya", "GET", trail)).json()
    assert (hers["map_id"], hers["x"], hers["y"]) == (str(m.id), 1.0, 2.0)


async def test_a_stop_at_a_revealed_marker_shows_when_the_marker_goes(api, world, db):
    m, marker, trail = await _stop_at(api, db, world, audience_kind="gm")
    revealed = await api(
        "dana",
        "POST",
        _u(world, f"/markers/{marker.id}/reveal"),
        json={"audience": {"kind": "table"}},
    )
    assert revealed.status_code == 200
    await api("dana", "DELETE", _u(world, f"/markers/{marker.id}"))
    (hers,) = (await api("priya", "GET", trail)).json()
    assert hers["map_id"] == str(m.id)


async def test_a_marker_narrowed_after_the_stop_was_made_hides_it_when_it_goes(
    api, world, db
):
    m, marker, trail = await _stop_at(api, db, world)
    narrowed = await api(
        "dana",
        "PATCH",
        _u(world, f"/markers/{marker.id}"),
        json={"audience": {"kind": "gm"}},
    )
    assert narrowed.status_code == 200
    await api("dana", "DELETE", _u(world, f"/markers/{marker.id}"))
    (hers,) = (await api("priya", "GET", trail)).json()
    assert hers["map_id"] is None
    (gms,) = (await api("dana", "GET", trail)).json()
    assert gms["map_id"] == str(m.id)


async def test_a_portal_links_to_another_on_its_own_map_but_not_to_itself(
    api, world, db
):
    """#1273: the ways in and out of somewhere with no map of its own."""
    atlas = Atlas(campaign_id=world.campaign.id, name="Lowmoor", audience_kind="table")
    db.add(atlas)
    await db.flush()
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Lowmoor",
        audience_kind="table",
    )
    db.add(m)
    await db.flush()
    ways = [
        MapMarker(
            map_id=m.id, x=x, y=1.0, kind="portal", label=label, audience_kind="table"
        )
        for x, label in ((1.0, "Way in"), (9.0, "Way out"))
    ]
    db.add_all(ways)
    await db.commit()
    url = f"/api/campaigns/{world.campaign.id}/maps/{m.id}/links"

    made = await api(
        "dana",
        "POST",
        url,
        json={"from_marker_id": str(ways[0].id), "to_marker_id": str(ways[1].id)},
    )
    assert made.status_code == 201, made.text
    itself = await api(
        "dana",
        "POST",
        url,
        json={"from_marker_id": str(ways[0].id), "to_marker_id": str(ways[0].id)},
    )
    assert itself.status_code == 422
    assert itself.json()["detail"] == "A portal can't link to itself."


async def test_a_map_says_its_lowest_zoom_and_serves_those_tiles(
    api, world, db, media_root
):
    """#1282: a map with its levels cut says how low they go, so the page asks
    for a fitted view's few tiles; one without says 0. A level below the
    lowest a map could have is not asked of the disk at all."""
    from app.services import files_service

    m = await _with_thumb(db, world, media_root)
    atlas_maps = _u(world, f"/atlases/{m.atlas_id}/maps")
    got = {x["id"]: x for x in (await api("priya", "GET", atlas_maps)).json()}
    assert got[str(m.id)]["tiles_min_zoom"] == 0

    tile_dir = files_service.map_tile_dir(world.campaign.id, m.id)
    tile_dir.mkdir(parents=True, exist_ok=True)
    (tile_dir / "levels.json").write_text('{"min_zoom": -3}')
    got = {x["id"]: x for x in (await api("priya", "GET", atlas_maps)).json()}
    assert got[str(m.id)]["tiles_min_zoom"] == -3

    tile = await api("priya", "GET", _u(world, f"/maps/{m.id}/tiles/-3/0/0"))
    assert tile.status_code == 200
    assert tile.headers["x-accel-redirect"].endswith(f"/maps/{m.id}/tiles/-3/0/0.jpg")
    for z, x, y in ((-17, 0, 0), (1, 0, 0), (-1, -1, 0)):
        bad = await api("priya", "GET", _u(world, f"/maps/{m.id}/tiles/{z}/{x}/{y}"))
        assert bad.status_code == 404
