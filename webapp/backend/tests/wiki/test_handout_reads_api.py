"""What a handout reveal opens to a player (#916, lane 8 page P6, §3.8).

A live reveal whose audience covers her lets her read that handout's page and
list its files, and lists it in ``GET /campaigns/{cid}/handouts``. Nothing
else widens: not the wiki's list, not search, not a write. Taking the reveal
back closes it again. The page is rendered for her, so a GM block inside it
is never sent.

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

import uuid

from app.models.lore_entry import LoreAttachment, LoreEntry, LoreType

GM_SECRET = "The ledger's twelfth landing is where Mercy Adlam waits."


async def _handout(db, world, *, title="The ledger's map", audience_kind="gm"):
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.document,
        title=title,
        body=f"Twelve landings, none named.\n\n:::gm\n{GM_SECRET}\n:::\n",
        audience_kind=audience_kind,
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreAttachment(
            lore_entry_id=entry.id,
            kind="image",
            path=f"campaigns/{entry.campaign_id}/files/{uuid.uuid4()}.png",
            bytes=10,
            pages=None,
        )
    )
    await db.flush()
    return entry


async def _reveal(api, world, entry, audience, **extra):
    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": audience, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _to(world, who):
    return {"kind": "chosen", "people": [{"user_id": str(world.id(who))}]}


async def _page(api, world, who, entry):
    return await api(who, "GET", f"/api/campaigns/{world.campaign.id}/lore/{entry.id}")


async def _listed(api, world, who) -> list[dict]:
    response = await api(who, "GET", f"/api/campaigns/{world.campaign.id}/handouts")
    assert response.status_code == 200, response.text
    return response.json()


def _entry_ids(groups) -> set[str]:
    return {h["lore_entry_id"] for g in groups for h in g["handouts"]}


async def test_revealed_to_her_she_reads_it_and_it_is_listed(api, world, db):
    entry = await _handout(db, world)
    await db.commit()
    assert (await _page(api, world, "priya", entry)).status_code == 403
    markers = f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/markers"
    assert (await api("priya", "GET", markers)).status_code == 404

    await _reveal(api, world, entry, _to(world, "priya"))

    # "On the map" asks about the page she now reads: none, not a 404 (#1020).
    on_map = await api("priya", "GET", markers)
    assert on_map.status_code == 200 and on_map.json() == []

    page = await _page(api, world, "priya", entry)
    assert page.status_code == 200, page.text
    body = page.json()["entry"]
    assert "Twelve landings" in body["text"]
    # Hers to read, never to write.
    assert body["can_edit"] is False
    assert body["edit_as"] is None

    files = await api(
        "priya",
        "GET",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/attachments",
    )
    assert files.status_code == 200 and len(files.json()) == 1

    groups = await _listed(api, world, "priya")
    assert _entry_ids(groups) == {str(entry.id)}
    assert groups[0]["session_id"] is None  # between sessions (W8)
    assert groups[0]["handouts"][0]["files"][0]["kind"] == "image"


async def test_a_gm_block_inside_is_never_sent_to_her(api, world, db):
    entry = await _handout(db, world)
    await db.commit()
    await _reveal(api, world, entry, {"kind": "table"})

    page = await _page(api, world, "priya", entry)
    assert page.status_code == 200
    assert GM_SECRET not in page.text
    listed = await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/handouts")
    assert GM_SECRET not in listed.text
    # The GM still reads her own block.
    assert GM_SECRET in (await _page(api, world, "dana", entry)).text


async def test_taken_back_it_closes_and_leaves_the_list(api, world, db):
    entry = await _handout(db, world)
    await db.commit()
    reveal_id = await _reveal(api, world, entry, _to(world, "priya"))
    assert (await _page(api, world, "priya", entry)).status_code == 200

    revoked = await api(
        "dana", "POST", f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke"
    )
    assert revoked.status_code == 200, revoked.text

    # D167: "This page isn't shared with you", the same answer as any page
    # outside her audience.
    assert (await _page(api, world, "priya", entry)).status_code == 403
    assert _entry_ids(await _listed(api, world, "priya")) == set()


async def test_revealed_to_someone_else_it_stays_closed(api, world, db):
    entry = await _handout(db, world)
    await db.commit()
    await _reveal(api, world, entry, _to(world, "marcus"))

    assert (await _page(api, world, "priya", entry)).status_code == 403
    files = await api(
        "priya",
        "GET",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/attachments",
    )
    assert files.status_code == 403
    assert _entry_ids(await _listed(api, world, "priya")) == set()
    assert _entry_ids(await _listed(api, world, "marcus")) == {str(entry.id)}


async def test_a_reveal_widens_only_the_page_read(api, world, db):
    """Not the wiki's list, not search, not a save."""
    entry = await _handout(db, world)
    await db.commit()
    await _reveal(api, world, entry, _to(world, "priya"))

    listing = await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/lore")
    assert str(entry.id) not in {e["id"] for e in listing.json()}
    search = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/lore?search=ledger"
    )
    assert str(entry.id) not in {e["id"] for e in search.json()}
    save = await api(
        "priya",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}",
        json={"body": "Mine now."},
    )
    assert save.status_code in (403, 404)


async def test_the_list_groups_by_session_with_pieces(api, world, db):
    entry = await _handout(db, world, title="Letter from Sister Quill")
    await db.commit()
    await _reveal(
        api,
        world,
        entry,
        {"kind": "table"},
        session_id=str(world.played.id),
        piece_label="The first third",
    )
    await _reveal(api, world, entry, _to(world, "priya"), piece_label="The middle")

    groups = {g["session_id"]: g for g in await _listed(api, world, "priya")}
    assert set(groups) == {None, str(world.played.id)}
    played = groups[str(world.played.id)]
    assert played["session_number"] == world.played.number
    assert groups[None]["handouts"][0]["piece_label"] == "The middle"
    assert played["handouts"][0]["piece_label"] == "The first third"
    assert played["handouts"][0]["audience"]["kind"] == "table"

    # Marcus was shown the first piece only.
    marcus = await _listed(api, world, "marcus")
    assert [h["piece_label"] for g in marcus for h in g["handouts"]] == [
        "The first third"
    ]


async def test_a_players_own_handout_is_hers_and_the_gms(api, world, db):
    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore",
        json={
            "entry_type": "document",
            "title": "A marker, returned",
            "body": "",
            "audience": {"kind": "mine"},
        },
    )
    assert response.status_code == 201, response.text
    entry_id = response.json()["id"]
    assert response.json()["audience"]["kind"] == "mine"

    assert (
        await api("priya", "GET", f"/api/campaigns/{world.campaign.id}/lore/{entry_id}")
    ).status_code == 200
    assert (
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/lore/{entry_id}")
    ).status_code == 200
    assert (
        await api(
            "marcus", "GET", f"/api/campaigns/{world.campaign.id}/lore/{entry_id}"
        )
    ).status_code == 403


async def test_a_player_still_cannot_narrow_any_other_page(api, world, db):
    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore",
        json={
            "entry_type": "npc",
            "title": "Someone secret",
            "body": "",
            "audience": {"kind": "mine"},
        },
    )
    assert response.status_code == 403
