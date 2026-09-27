"""A page's picture (D234, the owner's W16): anyone who may edit the page
directly, under the campaign's Who may edit, uploads or removes it; setting
one from a web address stays a GM's, because it makes the server fetch
something. Under "suggest" a player edits nothing directly, so gets no
pictures either (D233).
"""

from __future__ import annotations

import pytest


def _url(world, path: str = "") -> str:
    return f"/api/campaigns/{world.campaign.id}{path}"


async def _page(api, world, who: str, title: str) -> dict:
    response = await api(
        who,
        "POST",
        _url(world, "/lore"),
        json={"entry_type": "npc", "title": title, "body": "Someone at the bell."},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _upload(api, world, who, entry_id, png):
    return await api(
        who,
        "POST",
        _url(world, f"/lore/{entry_id}/image"),
        files={"file": ("pike.png", png, "image/png")},
    )


@pytest.fixture
def png(media_root, tiny_png_bytes) -> bytes:
    return tiny_png_bytes


async def test_a_player_who_may_edit_uploads_and_removes(api, world, png):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    response = await _upload(api, world, "priya", mine["id"], png)
    assert response.status_code == 200, response.text
    assert response.json()["image_url"]
    response = await api("priya", "DELETE", _url(world, f"/lore/{mine['id']}/image"))
    assert response.status_code == 204


async def test_a_page_she_may_not_edit_keeps_its_picture(api, world, png):
    danas = await _page(api, world, "dana", "Odile Marsh")
    response = await _upload(api, world, "priya", danas["id"], png)
    assert response.status_code == 403
    assert (
        await api("priya", "DELETE", _url(world, f"/lore/{danas['id']}/image"))
    ).status_code == 403


async def test_under_suggest_a_player_gets_no_pictures(api, world, db, png):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    world.campaign.wiki_edit_mode = "suggest"
    await db.flush()
    response = await _upload(api, world, "priya", mine["id"], png)
    assert response.status_code == 403
    assert "suggest" in response.json()["detail"]
    assert (
        await api("priya", "DELETE", _url(world, f"/lore/{mine['id']}/image"))
    ).status_code == 403


async def test_a_picture_from_a_web_address_stays_a_gms(api, world, db, png):
    world.campaign.wiki_edit_mode = "everyone"
    await db.flush()
    mine = await _page(api, world, "priya", "Tamsin Reed")
    response = await api(
        "priya",
        "POST",
        _url(world, f"/lore/{mine['id']}/image/from-url"),
        json={"url": "https://example.org/pike.png"},
    )
    assert response.status_code == 403
    # Though in this mode she may upload one to any page she can see.
    danas = await _page(api, world, "dana", "Odile Marsh")
    assert (await _upload(api, world, "priya", danas["id"], png)).status_code == 200


async def test_a_gm_is_unchanged(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    response = await _upload(api, world, "dana", page["id"], png)
    assert response.status_code == 200, response.text
    assert (
        await api("dana", "DELETE", _url(world, f"/lore/{page['id']}/image"))
    ).status_code == 204
    # A page a player can't see is not shared with them, pictures and all.
    secret = await api(
        "dana",
        "POST",
        _url(world, "/lore"),
        json={
            "entry_type": "npc",
            "title": "Mercy Adlam",
            "body": "x",
            "audience": {"kind": "gm"},
        },
    )
    response = await _upload(api, world, "priya", secret.json()["id"], png)
    assert response.status_code == 403
    assert response.json()["detail"] == "This page isn't shared with you."
