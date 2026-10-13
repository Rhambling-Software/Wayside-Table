"""A page's picture is an upload (#1138, D297): the server stores no address on
another server as a page's picture, since every reader's browser would fetch it.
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


@pytest.fixture
def png(media_root, tiny_png_bytes) -> bytes:
    return tiny_png_bytes


async def test_a_gm_cannot_set_a_page_picture_to_an_outside_address(api, world):
    page = await _page(api, world, "dana", "Odile Marsh")
    for url in (
        "https://tracker.example/p.png",
        "//tracker.example/p.png",
        "data:image/png;base64,AAAA",
        "/api/auth/logout",
    ):
        response = await api(
            "dana", "PATCH", _url(world, f"/lore/{page['id']}"), json={"image_url": url}
        )
        assert response.status_code == 422, url
    # Taking it away is still allowed.
    response = await api(
        "dana", "PATCH", _url(world, f"/lore/{page['id']}"), json={"image_url": None}
    )
    assert response.status_code == 200, response.text
    assert response.json()["image_url"] is None


async def test_a_picture_the_page_already_has_is_accepted_back(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    uploaded = await api(
        "dana",
        "POST",
        _url(world, f"/lore/{page['id']}/image"),
        files={"file": ("pike.png", png, "image/png")},
    )
    stored = uploaded.json()["image_url"]
    response = await api(
        "dana", "PATCH", _url(world, f"/lore/{page['id']}"), json={"image_url": stored}
    )
    assert response.status_code == 200, response.text


def test_the_own_picture_rule():
    from app.services.image_service import is_own_picture_url, own_picture_url

    good = [
        "/api/campaigns/3f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f/files/3f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f",
        "/api/campaigns/c-1/lore/e-1/image",
        "/api/campaigns/c-1/lore/e-1/image?v=1",
    ]
    bad = [
        None,
        "",
        "https://x",
        "http://x/p.png",
        "//x/p.png",
        "/api/auth/logout",
        "/api/anything",
        "/api/campaigns/c-1/maps/m-1/image",
        "data:image/png;base64,AAAA",
        "javascript:alert(1)",
        "/api/campaigns/c-1/files/../../auth/logout",
        "/api/campaigns/c-1/files/f 1",
        "/api/campaigns/c-1/files/f-1\n",
        "/API/campaigns/c-1/files/f-1",
    ]
    assert all(is_own_picture_url(u) for u in good)
    assert not any(is_own_picture_url(u) for u in bad)
    assert own_picture_url(good[0]) == good[0]
    assert own_picture_url("https://x") is None
