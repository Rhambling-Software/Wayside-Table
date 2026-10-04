"""The largest campaign import, as an admin setting (#991 part 2, D273).

1 GB unless an administrator has set it, held to 100 MB–4 GB in code whatever
the row says, an administrator's to read and to change, and audited.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.user import User
from app.services import settings_service

URL = "/api/admin/settings/import-limit"
MB = 1024 * 1024


async def test_the_limit_is_a_gigabyte_until_it_is_set(db: AsyncSession):
    assert await settings_service.get_campaign_import_limit_mb(db) == 1024
    assert await settings_service.get_campaign_import_limit_bytes(db) == 1024 * MB


@pytest.mark.parametrize(
    "stored, read",
    [
        ({"mb": 2048}, 2048),
        ({"mb": 100}, 100),
        ({"mb": 4096}, 4096),
        # Outside the range: held to it, whatever the row says.
        ({"mb": 1}, 100),
        ({"mb": 0}, 100),
        ({"mb": -5}, 100),
        ({"mb": 10**9}, 4096),
        # Not a size at all: the default.
        ({"mb": "2048"}, 1024),
        ({"mb": True}, 1024),
        ({"mb": 1.5}, 1024),
        ({"megabytes": 2048}, 1024),
    ],
)
async def test_a_stored_limit_is_held_to_its_range(db: AsyncSession, stored, read):
    await settings_service.set_setting(
        db, settings_service.KEY_CAMPAIGN_IMPORT_LIMIT, stored
    )
    assert await settings_service.get_campaign_import_limit_mb(db) == read
    assert await settings_service.get_campaign_import_limit_bytes(db) == read * MB


async def test_an_administrator_reads_the_limit_and_its_range(
    admin_client: AsyncClient,
):
    response = await admin_client.get(URL)
    assert response.status_code == 200
    assert response.json() == {
        "mb": 1024,
        "min_mb": 100,
        "max_mb": 4096,
        "default_mb": 1024,
    }


async def test_an_administrator_sets_the_limit_and_it_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    response = await admin_client.put(URL, json={"mb": 2048})
    assert response.status_code == 200
    assert response.json()["mb"] == 2048
    assert (await admin_client.get(URL)).json()["mb"] == 2048
    assert await settings_service.get_campaign_import_limit_bytes(db) == 2048 * MB

    rows = (
        await db.scalars(
            select(AuditLog).where(
                AuditLog.event == "admin.settings.import_limit.updated"
            )
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].actor_id == admin_user.id
    assert rows[0].context["mb"] == 2048


@pytest.mark.parametrize("asked, stored", [(5, 100), (99_999, 4096), (-1, 100)])
async def test_a_number_outside_the_range_is_stored_as_the_nearest_end(
    admin_client: AsyncClient, db: AsyncSession, asked, stored
):
    response = await admin_client.put(URL, json={"mb": asked})
    assert response.status_code == 200
    assert response.json()["mb"] == stored
    assert await settings_service.get_campaign_import_limit_mb(db) == stored


async def test_a_limit_that_is_not_a_whole_number_is_refused(admin_client: AsyncClient):
    for body in ({"mb": "lots"}, {"mb": 1.5}, {}):
        assert (await admin_client.put(URL, json=body)).status_code == 422


async def test_a_player_can_neither_read_nor_set_it(
    player_client: AsyncClient, db: AsyncSession
):
    assert (await player_client.get(URL)).status_code == 403
    assert (await player_client.put(URL, json={"mb": 4096})).status_code == 403
    assert await settings_service.get_campaign_import_limit_mb(db) == 1024


async def test_a_gm_who_is_not_an_administrator_cannot_set_it(
    gm_client: AsyncClient, db: AsyncSession
):
    assert (await gm_client.put(URL, json={"mb": 4096})).status_code == 403
    assert await settings_service.get_campaign_import_limit_mb(db) == 1024
