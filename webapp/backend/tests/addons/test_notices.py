"""What an add-on says on the app's own pages (#1145)."""

import asyncio

import pytest

from app.addons import Addon, loader, notices
from app.addons.api import Action, Notice
from app.version import ADDON_API_VERSION

LAST_WEEK = Notice(
    "Something ends soon", "On Thursday.", "warn", Action("See", "/addon/a")
)


@pytest.fixture
def says(monkeypatch):
    """An add-on that says *answer*, and what it was asked."""
    asked = []

    def install(answer):
        async def answers(place):
            asked.append(place)
            return await answer() if callable(answer) else answer

        addon = Addon(ADDON_API_VERSION, notices=answers)
        monkeypatch.setattr(loader, "current", lambda: addon)
        monkeypatch.setattr("app.routers.addon.current", lambda: addon)
        return asked

    return install


async def test_a_page_shows_what_the_add_on_says(says, player_client, player_user):
    asked = says([LAST_WEEK])
    assert (await player_client.get("/api/addon")).json()["notices"] is True
    answer = await player_client.get("/api/addon/notices/home")
    assert answer.json() == [
        {
            "kind": "warn",
            "title": "Something ends soon",
            "text": "On Thursday.",
            "action": {"label": "See", "href": "/addon/a"},
            "blocks": False,
        }
    ]
    assert asked == [notices.Place("home", player_user.id)]


async def test_a_link_stays_on_this_server(says, player_client):
    says([Notice("Look", action=Action("Go", "//evil.example"))])
    (notice,) = (await player_client.get("/api/addon/notices/home")).json()
    assert notice["action"] is None


async def test_a_campaigns_are_for_its_members(
    says, player_client, player_user, campaign_with_player, dnd5e_campaign
):
    asked = says([LAST_WEEK])
    path = "/api/addon/notices/campaign"
    assert (await player_client.get(f"{path}/{dnd5e_campaign.id}")).status_code == 403
    assert asked == []
    mine = campaign_with_player.id
    assert len((await player_client.get(f"{path}/{mine}")).json()) == 1
    assert asked == [notices.Place("campaign", player_user.id, mine)]


async def test_an_add_on_that_fails_says_nothing(says, monkeypatch, player_client):
    async def breaks():
        raise RuntimeError("no")

    async def is_slow():
        await asyncio.sleep(5)

    monkeypatch.setattr(notices, "ANSWER_SECONDS", 0.05)
    for answer in (breaks, is_slow, lambda: asyncio.sleep(0, None)):
        says(answer)
        response = await player_client.get("/api/addon/notices/home")
        assert (response.status_code, response.json()) == (200, [])


async def test_a_server_without_an_add_on_says_nothing(player_client):
    assert (await player_client.get("/api/addon/notices/home")).json() == []


async def test_nobody_signed_out_is_told(anon_client):
    assert (await anon_client.get("/api/addon/notices/home")).status_code == 401
