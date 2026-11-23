"""The admin setting for Foundry servers on the administrator's own network
(#1428): who may read and change it, and what it will accept."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import settings_service

URL = "/api/admin/settings/foundry-hosts"


async def test_the_list_is_empty_until_it_is_set(admin_client: AsyncClient):
    response = await admin_client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"hosts": []}


async def test_an_administrator_saves_and_reads_the_list(
    admin_client: AsyncClient, db: AsyncSession
):
    response = await admin_client.put(
        URL,
        json={
            "hosts": [
                " Foundry-Dev.LAN.Ryanbrooks.dev ",
                "192.168.1.30:30000",
                "foundry-dev.lan.ryanbrooks.dev",
                "",
            ]
        },
    )
    assert response.status_code == 200
    expected = ["foundry-dev.lan.ryanbrooks.dev", "192.168.1.30:30000"]
    assert response.json() == {"hosts": expected}
    assert (await admin_client.get(URL)).json() == {"hosts": expected}
    assert await settings_service.get_foundry_trusted_hosts(db) == expected


async def test_players_and_gms_may_not_read_or_change_it(
    player_client: AsyncClient, gm_client: AsyncClient
):
    for client in (player_client, gm_client):
        assert (await client.get(URL)).status_code == 403
        assert (await client.put(URL, json={"hosts": ["a.lan"]})).status_code == 403


@pytest.mark.parametrize(
    "bad",
    [
        "https://foundry.lan",
        "foundry.lan/path",
        "*.lan",
        "foundry.lan:0",
        "foundry.lan:99999",
        "foundry lan",
        "a..lan",
        "-foundry.lan",
        "x" * 254,
    ],
)
async def test_a_bad_entry_refuses_the_whole_list(admin_client: AsyncClient, bad):
    await admin_client.put(URL, json={"hosts": ["keep.lan"]})
    response = await admin_client.put(URL, json={"hosts": ["ok.lan", bad]})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert (await admin_client.get(URL)).json() == {"hosts": ["keep.lan"]}


async def test_at_most_twenty_hosts(admin_client: AsyncClient):
    many = [f"h{i}.lan" for i in range(21)]
    assert (await admin_client.put(URL, json={"hosts": many})).status_code == 422
    assert (await admin_client.put(URL, json={"hosts": many[:20]})).status_code == 200


async def test_a_stored_value_that_no_longer_validates_reads_as_empty(
    db: AsyncSession,
):
    await settings_service.set_setting(
        db, settings_service.KEY_FOUNDRY_TRUSTED_HOSTS, {"hosts": ["https://x/"]}
    )
    assert await settings_service.get_foundry_trusted_hosts(db) == []
