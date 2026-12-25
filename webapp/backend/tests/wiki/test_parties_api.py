"""The party's server through the API (lane 8 PR 3, #734): parties and who
has been in them (IS-107 to IS-111, D168), items and who has had them
(IS-119 to IS-122, D198), XP and gold by character, removal undone (D12),
where the party stands (IS-088) and downtime (IS-218 to IS-221).

The invented table is lane 7's *Amberwake Accord* (``tests.discussions.world``).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.map import Atlas, Map, MapMarker, TrailStop
from app.models.party import Party, ReputationChange
from app.models.shelf_reveal import ShelfReveal
from app.services import party_service
from tests.import_answer import import_answer


def _url(world, path: str = "") -> str:
    return f"/api/campaigns/{world.campaign.id}{path}"


async def _page(api, world, title, body="", **extra) -> dict:
    payload = {"entry_type": "npc", "title": title, "body": body or title, **extra}
    response = await api("dana", "POST", _url(world, "/lore"), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _watch(api, world) -> dict:
    """The Tuesday Watch, with Marcus's Wren moved into it."""
    response = await api(
        "dana", "POST", _url(world, "/parties"), json={"name": "The Tuesday Watch"}
    )
    assert response.status_code == 201, response.text
    watch = response.json()
    response = await api(
        "dana",
        "POST",
        _url(world, f"/parties/{watch['id']}/members"),
        json={
            "character_id": str(world.characters["Wren Halloway"].id),
            "session_id": str(world.played.id),
            "left_reason": "swapped",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


# ── Parties ──────────────────────────────────────────────────────────────────


async def test_every_campaign_has_its_party_with_everyone_playing_in_it(api, world):
    response = await api("priya", "GET", _url(world, "/parties"))
    assert response.status_code == 200
    (party,) = response.json()
    assert party["name"] == "The party" and party["is_main"]
    names = {
        m["character"]["name"] for m in party["members"] if m["kind"] == "character"
    }
    # Active characters are in it; nobody played Old Bastian or Nix here.
    assert names == {"Ossian Vale", "Wren Halloway", "Bastian Crowe"}
    ossian = next(
        m for m in party["members"] if m["character"]["name"] == "Ossian Vale"
    )
    assert ossian["character"]["player"]["name"] == "Priya"
    assert party["yours"] is True
    assert (await api("kit", "GET", _url(world, "/parties"))).status_code == 403


async def test_a_character_moves_to_another_party_with_why(api, world):
    watch = await _watch(api, world)
    assert [m["character"]["name"] for m in watch["members"]] == ["Wren Halloway"]
    parties = (await api("marcus", "GET", _url(world, "/parties"))).json()
    main = parties[0]
    wren = next(m for m in main["members"] if m["character"]["name"] == "Wren Halloway")
    assert not wren["current"]
    assert wren["left"]["reason"] == "swapped"
    assert wren["left"]["session_id"] == str(world.played.id)
    assert [p["yours"] for p in parties] == [False, True]
    # Again into the same party is refused.
    response = await api(
        "dana",
        "POST",
        _url(world, f"/parties/{watch['id']}/members"),
        json={"character_id": str(world.characters["Wren Halloway"].id)},
    )
    assert response.status_code == 409


async def test_only_a_gm_keeps_the_record(api, world):
    for method, path, body in (
        ("POST", "/parties", {"name": "Priya's own"}),
        (
            "POST",
            "/reputation",
            {"org_entry_id": str(uuid.uuid4()), "level_position": 1},
        ),
    ):
        response = await api("priya", method, _url(world, path), json=body)
        assert response.status_code == 403, path


async def test_party_names_are_one_each_and_a_rename_keeps_its_blocks(api, world):
    watch = await _watch(api, world)
    response = await api(
        "dana", "POST", _url(world, "/parties"), json={"name": "the tuesday  watch"}
    )
    assert response.status_code == 409
    page = await _page(
        api,
        world,
        "The Brass Kettle",
        "An inn.\n\n:::party The Tuesday Watch\nThe Watch drinks here.\n:::",
        entry_type="business",
    )

    async def reads(who: str) -> bool:
        text = (await api(who, "GET", _url(world, f"/lore/{page['id']}"))).json()
        return "The Watch drinks here." in text["entry"]["text"]

    assert await reads("marcus") and not await reads("priya")
    response = await api(
        "dana",
        "PATCH",
        _url(world, f"/parties/{watch['id']}"),
        json={"name": "The Night Watch"},
    )
    assert response.status_code == 200 and response.json()["name"] == "The Night Watch"
    text = (await api("dana", "GET", _url(world, f"/lore/{page['id']}"))).json()
    assert ":::party The Night Watch" in text["entry"]["text"]
    assert await reads("marcus") and not await reads("priya")


async def test_a_party_block_names_a_party_this_campaign_has(api, world):
    await _watch(api, world)
    page = await _page(api, world, "Odile Marsh")
    for text, who, status in (
        (":::party The Tuesday Watch\nx\n:::", "dana", 200),
        (":::party Nobody's Watch\nx\n:::", "dana", 422),
        # Priya isn't in the Watch, so couldn't read what she wrote.
        (":::party The Tuesday Watch\nx\n:::", "priya", 403),
    ):
        response = await api(
            who, "PATCH", _url(world, f"/lore/{page['id']}"), json={"text": text}
        )
        assert response.status_code in ((status,) if status != 403 else (403, 422)), (
            text,
            who,
            response.text,
        )


async def test_a_party_is_deleted_only_when_nothing_hangs_on_it(api, world):
    watch = await _watch(api, world)
    main = (await api("dana", "GET", _url(world, "/parties"))).json()[0]
    assert (
        await api("dana", "DELETE", _url(world, f"/parties/{main['id']}"))
    ).status_code == 409
    assert (
        await api("dana", "DELETE", _url(world, f"/parties/{watch['id']}"))
    ).status_code == 409
    empty = (
        await api("dana", "POST", _url(world, "/parties"), json={"name": "Nobody yet"})
    ).json()
    shown = (
        await api("dana", "POST", _url(world, "/parties"), json={"name": "Shown to"})
    ).json()
    await api.start(
        "dana",
        kind="discussion",
        title="For them",
        body="Only for them.",
        audience={"kind": "party", "party_id": shown["id"]},
    )
    assert (
        await api("dana", "DELETE", _url(world, f"/parties/{shown['id']}"))
    ).status_code == 409
    assert (
        await api("dana", "DELETE", _url(world, f"/parties/{empty['id']}"))
    ).status_code == 204


def _hangs_on(kind: str, world, party_id, page_id, atlas_id, map_id):
    """One row of *kind* that a party's deletion would lose, or show to the
    main party (no party on an audience means that one, D168)."""
    cid = world.campaign.id
    shown = {"audience_kind": "party", "audience_party_id": party_id}
    return {
        "map": lambda: Map(
            campaign_id=cid, atlas_id=atlas_id, name="Night map", **shown
        ),
        "atlas": lambda: Atlas(campaign_id=cid, name="Night atlas", **shown),
        "marker": lambda: MapMarker(
            map_id=map_id, kind="place", label="X", x=0.5, y=0.5, **shown
        ),
        "handout": lambda: ShelfReveal(title="A letter", player_text="Come.", **shown),
        "trail": lambda: TrailStop(party_id=party_id, map_id=map_id, x=0.1, y=0.1),
        "loot": lambda: LootEntry(campaign_id=cid, party_id=party_id, name="Rope"),
        "xp": lambda: XpAward(
            campaign_id=cid, party_id=party_id, amount=50, scope=XpAwardScope.party
        ),
        "gold": lambda: GoldLedgerEntry(
            campaign_id=cid, party_id=party_id, amount=Decimal(5)
        ),
        "standing": lambda: ReputationChange(
            campaign_id=cid, party_id=party_id, org_entry_id=page_id, level_position=1
        ),
    }[kind]()


@pytest.mark.parametrize(
    "kind",
    [
        "map",
        "atlas",
        "marker",
        "handout",
        "trail",
        "loot",
        "xp",
        "gold",
        "standing",
    ],
)
async def test_a_party_something_hangs_on_stays(api, world, db, kind):
    party = (
        await api("dana", "POST", _url(world, "/parties"), json={"name": "Night Shift"})
    ).json()
    page = await _page(api, world, "The Lamplighters", entry_type="organization")
    atlas = Atlas(campaign_id=world.campaign.id, name="The coast")
    db.add(atlas)
    await db.flush()
    base = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="The coast")
    db.add(base)
    await db.flush()
    party_id = uuid.UUID(party["id"])
    row = _hangs_on(kind, world, party_id, uuid.UUID(page["id"]), atlas.id, base.id)
    db.add(row)
    await db.flush()

    response = await api("dana", "DELETE", _url(world, f"/parties/{party_id}"))
    assert response.status_code == 409, response.text
    assert await db.get(Party, party_id) is not None

    await db.delete(row)
    await db.flush()
    response = await api("dana", "DELETE", _url(world, f"/parties/{party_id}"))
    assert response.status_code == 204, response.text


async def test_a_partys_page_is_a_live_page_of_this_wiki(api, world):
    page = await _page(api, world, "The Watch House", entry_type="settlement")
    gone = await api("dana", "DELETE", _url(world, f"/lore/{page['id']}"))
    assert gone.status_code in (200, 204), gone.text
    for field in ("lore_entry_id", "home_entry_id"):
        response = await api(
            "dana",
            "POST",
            _url(world, "/parties"),
            json={"name": f"By {field}", field: page["id"]},
        )
        assert response.status_code == 422, response.text


async def test_leaving_is_recorded_and_undone(api, world):
    watch = await _watch(api, world)
    member = watch["members"][0]
    response = await api(
        "dana",
        "POST",
        _url(world, f"/parties/{watch['id']}/members/{member['id']}/leave"),
        json={"reason": "died", "session_id": str(world.played.id)},
    )
    assert response.status_code == 200
    left = response.json()["members"][0]
    assert not left["current"] and left["left"]["reason"] == "died"
    response = await api(
        "dana",
        "PATCH",
        _url(world, f"/parties/{watch['id']}/members/{member['id']}"),
        json={"current": True},
    )
    assert response.json()["members"][0]["current"]


async def test_a_companion_is_a_page_and_hides_with_it(api, world):
    main = (await api("dana", "GET", _url(world, "/parties"))).json()[0]
    pike = await _page(api, world, "Pike", entry_type="creature")
    garrow = await _page(api, world, "Garrow", audience={"kind": "gm"})
    for page, role in ((pike, "companion"), (garrow, "hireling")):
        response = await api(
            "dana",
            "POST",
            _url(world, f"/parties/{main['id']}/members"),
            json={
                "lore_entry_id": page["id"],
                "role": role,
                "of_character_id": str(world.characters["Wren Halloway"].id),
            },
        )
        assert response.status_code == 201, response.text
    seen = (await api("priya", "GET", _url(world, "/parties"))).json()[0]
    pages = [m["page"]["title"] for m in seen["members"] if m["kind"] == "page"]
    assert pages == ["Pike"]  # Garrow is the GMs'
    assert garrow["id"] not in str(seen)


# ── Items (IS-119 to IS-122, D198) ───────────────────────────────────────────


async def test_a_line_is_held_by_a_character_the_pool_an_npc_or_a_place(api, world):
    ossian = world.characters["Ossian Vale"]
    npc = await _page(api, world, "Tamsin Reed")
    for holder, expect in (
        ({"kind": "character", "character_id": str(ossian.id)}, "Ossian Vale"),
        ({"kind": "npc", "entry_id": npc["id"]}, "Tamsin Reed"),
        ({"kind": "pool"}, None),
    ):
        response = await api(
            "dana",
            "POST",
            _url(world, "/loot"),
            json={"name": "Arrows", "qty": 50, "holder": holder},
        )
        assert response.status_code == 201, response.text
        line = response.json()
        assert line["holder"]["kind"] == holder["kind"]
        assert line["holder"].get("name") == expect
    # The old page's field is still written: Ossian's player.
    lines = (await api("dana", "GET", _url(world, "/loot"))).json()
    by_kind = {line["holder"]["kind"]: line for line in lines}
    assert by_kind["character"]["holder_user_id"] == str(world.id("priya"))
    # A player named the old way gets the character they play (D198).
    response = await api(
        "dana",
        "POST",
        _url(world, "/loot"),
        json={"name": "Rope", "holder_user_id": str(world.id("tomas"))},
    )
    assert response.json()["holder"]["name"] == "Bastian Crowe"
    # Someone else's campaign's character is refused.
    response = await api(
        "dana",
        "POST",
        _url(world, "/loot"),
        json={
            "name": "Rope",
            "holder": {"kind": "character", "character_id": str(uuid.uuid4())},
        },
    )
    assert response.status_code == 422


async def test_a_holder_or_a_page_nobody_told_you_of_is_nobody(api, world):
    gm_npc = await _page(api, world, "Mercy Adlam", audience={"kind": "gm"})
    line = (
        await api(
            "dana",
            "POST",
            _url(world, "/loot"),
            json={
                "name": "A sealed letter",
                "holder": {"kind": "npc", "entry_id": gm_npc["id"]},
                "lore_entry_id": gm_npc["id"],
            },
        )
    ).json()
    seen = next(
        item
        for item in (await api("priya", "GET", _url(world, "/loot"))).json()
        if item["id"] == line["id"]
    )
    assert seen["holder"] == {
        "kind": "npc",
        "character_id": None,
        "entry_id": None,
        "name": None,
    }
    assert seen["page"] is None
    assert gm_npc["id"] not in str(seen)


async def test_who_has_had_it(api, world):
    wren = world.characters["Wren Halloway"]
    ossian = world.characters["Ossian Vale"]
    line = (
        await api(
            "dana",
            "POST",
            _url(world, "/loot"),
            json={
                "name": "Split-key",
                "holder": {"kind": "character", "character_id": str(wren.id)},
                "session_id": str(world.played.id),
            },
        )
    ).json()
    response = await api(
        "dana",
        "POST",
        _url(world, f"/loot/{line['id']}/transfer"),
        json={
            "holder": {"kind": "character", "character_id": str(ossian.id)},
            "note": "To read the mark",
        },
    )
    assert response.json()["holder"]["name"] == "Ossian Vale"
    response = await api(
        "dana",
        "POST",
        _url(world, f"/loot/{line['id']}/custody"),
        json={"event": "lost", "note": "Dropped in the tide-gate"},
    )
    assert response.status_code == 201, response.text
    rows = (
        await api("priya", "GET", _url(world, f"/loot/{line['id']}/custody"))
    ).json()
    assert [r["event"] for r in rows] == ["found", "given", "lost"]
    assert rows[0]["to_holder"]["name"] == "Wren Halloway"
    assert rows[1]["from_holder"]["name"] == "Wren Halloway"
    assert rows[1]["to_holder"]["name"] == "Ossian Vale"
    assert rows[1]["note"] == "To read the mark"
    # Recording custody is a GM's.
    response = await api(
        "priya",
        "POST",
        _url(world, f"/loot/{line['id']}/custody"),
        json={"event": "sold"},
    )
    assert response.status_code == 403


async def test_an_unidentified_item_is_named_as_the_party_knows_it(api, world):
    ring = await _page(
        api,
        world,
        "Ring of the Drowned Tide",
        "A plain silver band.",
        entry_type="artifact",
    )
    response = await api(
        "priya",
        "PUT",
        _url(world, f"/lore/{ring['id']}/identity"),
        json={"player_title": "A tarnished silver ring"},
    )
    assert response.status_code == 403
    response = await api(
        "dana",
        "PUT",
        _url(world, f"/lore/{ring['id']}/identity"),
        json={"player_title": "A tarnished silver ring"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Ring of the Drowned Tide"  # the GM's
    assert response.json()["player_title"] == "A tarnished silver ring"
    line = (
        await api(
            "dana",
            "POST",
            _url(world, "/loot"),
            json={"name": "Ring of the Drowned Tide", "lore_entry_id": ring["id"]},
        )
    ).json()

    async def as_priya():
        page = (await api("priya", "GET", _url(world, f"/lore/{ring['id']}"))).json()
        found = (await api("priya", "GET", _url(world, "/lore?search=Drowned"))).json()
        by_name = (
            await api(
                "priya", "GET", _url(world, "/lore/by-name/Ring of the Drowned Tide")
            )
        ).json()
        loot = next(
            i
            for i in (await api("priya", "GET", _url(world, "/loot"))).json()
            if i["id"] == line["id"]
        )
        return page["entry"], found, by_name, loot

    entry, found, by_name, loot = await as_priya()
    assert entry["title"] == "A tarnished silver ring"
    assert entry["unidentified"] and entry["player_title"] is None
    assert found == []  # not found by its true name
    assert "Drowned" not in str(by_name)
    assert loot["name"] == "A tarnished silver ring"
    assert loot["page"]["title"] == "A tarnished silver ring"

    response = await api(
        "dana",
        "PUT",
        _url(world, f"/lore/{ring['id']}/identity"),
        json={"player_title": "A tarnished silver ring", "identified": True},
    )
    assert response.json()["identified_at"] is not None
    entry, found, _by_name, loot = await as_priya()
    assert entry["title"] == "Ring of the Drowned Tide" and not entry["unidentified"]
    assert [f["id"] for f in found] == [ring["id"]]
    assert loot["name"] == "Ring of the Drowned Tide"


async def test_an_unidentified_item_on_a_hidden_page_keeps_its_name(api, world):
    """#1627: the line is on everyone's ledger while its page is the GMs'."""
    ring = await _page(
        api,
        world,
        "Ring of the Drowned Tide",
        "A plain silver band.",
        entry_type="artifact",
        audience={"kind": "gm"},
    )
    named = await api(
        "dana",
        "PUT",
        _url(world, f"/lore/{ring['id']}/identity"),
        json={"player_title": "A tarnished silver ring"},
    )
    assert named.status_code == 200
    made = await api(
        "dana",
        "POST",
        _url(world, "/loot"),
        json={"name": "Ring of the Drowned Tide", "lore_entry_id": ring["id"]},
    )

    async def line(who):
        rows = (await api(who, "GET", _url(world, "/loot"))).json()
        return next(i for i in rows if i["id"] == made.json()["id"])

    hers = await line("priya")
    assert hers["name"] == "A tarnished silver ring"
    assert hers["page"] is None
    assert (await line("dana"))["name"] == "Ring of the Drowned Tide"


# ── XP and gold by character, removal undone ─────────────────────────────────


async def test_xp_and_gold_belong_to_characters(api, world):
    ossian = world.characters["Ossian Vale"]
    response = await api(
        "dana",
        "POST",
        _url(world, "/xp"),
        json={"amount": 120, "scope": "member", "character_id": str(ossian.id)},
    )
    assert response.status_code == 201, response.text
    award = response.json()
    assert award["character_id"] == str(ossian.id)
    assert award["member_user_id"] == str(world.id("priya"))
    gold = (
        await api(
            "dana",
            "POST",
            _url(world, "/gold"),
            json={"amount": "-50", "character_id": str(ossian.id)},
        )
    ).json()
    totals = (await api("priya", "GET", _url(world, "/loot-totals"))).json()
    assert totals["xp"]["per_character"] == {str(ossian.id): 120}
    assert float(totals["gold"]["per_character"][str(ossian.id)]) == -50

    # Removed, and put back (D12).
    for kind, row in (("xp", award), ("gold", gold)):
        assert (
            await api("dana", "DELETE", _url(world, f"/{kind}/{row['id']}"))
        ).status_code == 204
    totals = (await api("dana", "GET", _url(world, "/loot-totals"))).json()
    assert totals["xp"]["per_character"] == {} and totals["gold"]["total"] in ("0", 0)
    assert (await api("dana", "GET", _url(world, "/xp"))).json() == []
    for kind, row in (("xp", award), ("gold", gold)):
        response = await api(
            "dana", "POST", _url(world, f"/{kind}/{row['id']}/restore")
        )
        assert response.status_code == 200, response.text
        assert response.json()["deleted_at"] is None
    totals = (await api("dana", "GET", _url(world, "/loot-totals"))).json()
    assert totals["xp"]["per_character"] == {str(ossian.id): 120}
    # Restoring what isn't removed is not found.
    assert (
        await api("dana", "POST", _url(world, f"/xp/{award['id']}/restore"))
    ).status_code == 404


async def test_a_removed_line_comes_back(api, world):
    line = (
        await api("dana", "POST", _url(world, "/loot"), json={"name": "Lantern oil"})
    ).json()
    assert (
        await api("dana", "DELETE", _url(world, f"/loot/{line['id']}"))
    ).status_code == 204
    assert line["id"] not in str(
        (await api("dana", "GET", _url(world, "/loot"))).json()
    )
    response = await api("dana", "POST", _url(world, f"/loot/{line['id']}/restore"))
    assert response.status_code == 200 and response.json()["name"] == "Lantern oil"


# ── Where the party stands (IS-088) ──────────────────────────────────────────


async def test_where_the_party_stands_is_the_latest_change_you_may_see(api, world):
    company = await _page(
        api, world, "The Tidewatch Company", entry_type="organization"
    )
    secret = await _page(
        api,
        world,
        "The Survey Office",
        entry_type="organization",
        audience={"kind": "gm"},
    )
    for org, level, audience in (
        (company, 3, None),
        (company, 5, {"kind": "gm"}),
        (secret, 1, None),
    ):
        response = await api(
            "dana",
            "POST",
            _url(world, "/reputation"),
            json={
                "org_entry_id": org["id"],
                "level_position": level,
                "session_id": str(world.played.id),
                "note": f"level {level}",
                "audience": audience,
            },
        )
        assert response.status_code == 201, response.text
    mine = (await api("priya", "GET", _url(world, "/reputation"))).json()
    assert mine["levels"][0] == "Revered" and len(mine["levels"]) == 7
    (track,) = mine["tracks"]  # the GMs' organisation isn't there at all
    assert track["org"]["title"] == "The Tidewatch Company"
    assert track["level"] == "Liked"
    assert [h["note"] for h in track["history"]] == ["level 3"]
    gm = (await api("dana", "GET", _url(world, "/reputation"))).json()
    tracks = {t["org"]["title"]: t for t in gm["tracks"]}
    assert tracks["The Tidewatch Company"]["level"] == "Disliked"
    assert secret["id"] not in str(mine)
    response = await api(
        "dana",
        "POST",
        _url(world, "/reputation"),
        json={"org_entry_id": company["id"], "level_position": 8},
    )
    assert response.status_code == 422


async def test_a_removed_reputation_change_stops_showing(api, world):
    """#1600: a GM takes back a wrong change."""
    company = await _page(
        api, world, "The Tidewatch Company", entry_type="organization"
    )
    ids = []
    for level in (3, 5):
        response = await api(
            "dana",
            "POST",
            _url(world, "/reputation"),
            json={"org_entry_id": company["id"], "level_position": level},
        )
        assert response.status_code == 201, response.text
        ids.append(response.json()["id"])
    response = await api("dana", "DELETE", _url(world, f"/reputation/{ids[1]}"))
    assert response.status_code == 204

    body = (await api("dana", "GET", _url(world, "/reputation"))).json()

    (track,) = body["tracks"]
    assert track["level_position"] == 3
    assert [h["id"] for h in track["history"]] == [ids[0]]


async def test_a_change_with_no_session_belongs_with_what_was_recorded_by_then(
    api, world, db
):
    """It used to come after every session's, so it stayed the current one."""
    company = await _page(
        api, world, "The Tidewatch Company", entry_type="organization"
    )
    start = datetime.now(timezone.utc)

    async def change(minute, level, session=None):
        response = await api(
            "dana",
            "POST",
            _url(world, "/reputation"),
            json={
                "org_entry_id": company["id"],
                "level_position": level,
                "session_id": str(session.id) if session else None,
                "note": f"level {level}",
            },
        )
        assert response.status_code == 201, response.text
        row = await db.get(ReputationChange, uuid.UUID(response.json()["id"]))
        row.created_at = start + timedelta(minutes=minute)
        await db.flush()

    async def notes():
        body = (await api("dana", "GET", _url(world, "/reputation"))).json()
        (track,) = body["tracks"]
        return track["level_position"], [h["note"] for h in track["history"]]

    await change(0, 4)
    await change(1, 1, world.played)
    level, history = await notes()
    assert level == 1 and set(history) == {"level 4", "level 1"}
    newest_first = history[0] == "level 1"

    # Between sessions: after the one played, and the current one again.
    await change(2, 2)
    assert (await notes())[0] == 2
    # Two sessions recorded in the wrong order keep the story's order.
    await change(3, 5, world.upcoming)
    await change(4, 3, world.played)
    level, history = await notes()
    assert level == 5
    told = history[::-1] if newest_first else history
    assert told[0] == "level 4" and told[-1] == "level 5"


# ── Downtime (IS-218 to IS-221) ──────────────────────────────────────────────


async def test_downtime_is_logged_by_its_player_and_approved_by_a_gm(api, world, db):
    ossian = world.characters["Ossian Vale"]
    wren = world.characters["Wren Halloway"]
    body = {
        "character_id": str(ossian.id),
        "activity": "Earn Income",
        "days": 4,
        "session_id": str(world.played.id),
        "note": "Worked the Lowmoor ferries",
    }
    response = await api("priya", "POST", _url(world, "/downtime"), json=body)
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["status"] == "pending"
    assert entry["character"]["name"] == "Ossian Vale"
    # Not for someone else's character.
    response = await api(
        "priya",
        "POST",
        _url(world, "/downtime"),
        json={**body, "character_id": str(wren.id)},
    )
    assert response.status_code == 403
    # She edits it while it waits; a player can't approve.
    response = await api(
        "priya", "PATCH", _url(world, f"/downtime/{entry['id']}"), json={"days": 5}
    )
    assert response.json()["days"] == 5
    assert (
        await api("priya", "POST", _url(world, f"/downtime/{entry['id']}/approve"))
    ).status_code == 403
    response = await api(
        "dana", "POST", _url(world, f"/downtime/{entry['id']}/approve")
    )
    assert response.json()["status"] == "approved"
    response = await api(
        "priya", "PATCH", _url(world, f"/downtime/{entry['id']}"), json={"days": 9}
    )
    assert response.status_code == 409
    # Everyone reads it, with each character's days between sessions.
    # Approved days only; a second entry still waiting shows apart.
    waiting = await api(
        "priya",
        "POST",
        _url(world, "/downtime"),
        json={**body, "days": 3, "activity": "Retrain"},
    )
    assert waiting.status_code == 201, waiting.text
    out = (await api("marcus", "GET", _url(world, "/downtime"))).json()
    assert [(t["days"], t["pending_days"]) for t in out["totals"]] == [(5, 3)]
    assert (
        await api("priya", "DELETE", _url(world, f"/downtime/{waiting.json()['id']}"))
    ).status_code == 204
    out = (await api("marcus", "GET", _url(world, "/downtime"))).json()
    assert out["totals"] == [
        {
            "session_id": str(world.played.id),
            "session_number": world.played.number,
            "character_id": str(ossian.id),
            "days": 5,
            "pending_days": 0,
        }
    ]
    # A GM's own is approved as written; removing is undone.
    gm = (
        await api(
            "dana",
            "POST",
            _url(world, "/downtime"),
            json={**body, "character_id": str(wren.id), "activity": "Research"},
        )
    ).json()
    assert gm["status"] == "approved"
    assert (
        await api("dana", "DELETE", _url(world, f"/downtime/{gm['id']}"))
    ).status_code == 204
    assert (
        len((await api("dana", "GET", _url(world, "/downtime"))).json()["entries"]) == 1
    )
    response = await api("dana", "POST", _url(world, f"/downtime/{gm['id']}/restore"))
    assert response.status_code == 200


async def test_pathfinder_offers_its_activities(api, world, db):
    assert (await api("priya", "GET", _url(world, "/downtime"))).json()[
        "activities"
    ] == []
    world.campaign.game_system = "Pathfinder 2e"
    await db.flush()
    activities = (await api("priya", "GET", _url(world, "/downtime"))).json()[
        "activities"
    ]
    assert activities == list(party_service.PF2E_ACTIVITIES)


# ── Export and import ────────────────────────────────────────────────────────


async def test_an_export_never_widens_what_it_carries(api, world, db):
    """An import has one party and nobody else's account: another party's
    page goes out as the GMs', an unidentified item stays unidentified, and a
    removed award stays out."""
    import io
    import json
    import zipfile

    from sqlalchemy import select

    from app.models.lore_entry import LoreEntry
    from app.models.loot import XpAward

    watch = await _watch(api, world)
    await _page(
        api,
        world,
        "The Watch's roster",
        audience={"kind": "party", "party_id": watch["id"]},
    )
    await _page(api, world, "The bell rumour", audience={"kind": "party"})
    ring = await _page(api, world, "Ring of the Drowned Tide", entry_type="artifact")
    await api(
        "dana",
        "PUT",
        _url(world, f"/lore/{ring['id']}/identity"),
        json={"player_title": "A tarnished silver ring"},
    )
    award = (
        await api(
            "dana", "POST", _url(world, "/xp"), json={"amount": 5, "scope": "party"}
        )
    ).json()
    await api("dana", "DELETE", _url(world, f"/xp/{award['id']}"))

    response = await api("dana", "GET", _url(world, "/export"))
    assert response.status_code == 200
    data = json.loads(zipfile.ZipFile(io.BytesIO(response.content)).read("data.json"))
    kinds = {e["title"]: e["audience"]["kind"] for e in data["lore_entries"]}
    assert kinds["The Watch's roster"] == "gm"
    assert kinds["The bell rumour"] == "party"
    ring_out = next(e for e in data["lore_entries"] if e["title"] == ring["title"])
    assert ring_out["player_title"] == "A tarnished silver ring"
    assert ring_out["identified_at"] is None
    assert data["xp_awards"] == []

    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", response.content, "application/zip")},
        )
    )
    assert response.status_code == 201, response.text
    new_id = uuid.UUID(response.json()["id"])
    imported = (
        await db.execute(
            select(LoreEntry).where(
                LoreEntry.campaign_id == new_id,
                LoreEntry.title == "Ring of the Drowned Tide",
            )
        )
    ).scalar_one()
    assert imported.player_title == "A tarnished silver ring"
    assert imported.identified_at is None
    assert (
        await db.execute(select(XpAward).where(XpAward.campaign_id == new_id))
    ).scalars().all() == []
    # The new campaign has its own party, for "the party" to mean. Since
    # schema 17 the other parties come too (#991: a sheet's XP is its party's),
    # but only as a party and its members: a page that was for the Watch is
    # still the GMs', above.
    parties = await party_service.list_parties(db, new_id)
    assert sorted(p.is_main for p in parties) == [False, True]
    assert sum(p.is_main for p in parties) == 1
