"""The administrator's per-world approval for portraits from a Foundry on the
home network (#1428): who may list and change it, and what it will accept."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.foundry.conftest import make_world

LIST = "/api/admin/foundry-worlds"
ORIGIN = "https://foundry.lan:30000"


def trust_url(world):
    return f"{LIST}/{world.id}/local-trust"


async def test_an_administrator_lists_worlds_and_trusts_one(
    admin_client: AsyncClient, db: AsyncSession, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    world.origin = ORIGIN
    await db.flush()

    rows = (await admin_client.get(LIST)).json()["worlds"]
    assert rows == [
        {
            "id": str(world.id),
            "world_title": "The Amberwake Accord",
            "campaign_name": pf2e_campaign.name,
            "origin": "https://foundry.lan:30000",
            "host": "foundry.lan:30000",
            "trusted": False,
        }
    ]

    done = await admin_client.put(
        trust_url(world), json={"trusted": True, "origin": ORIGIN}
    )
    assert done.status_code == 200 and done.json()["trusted"] is True
    assert (await admin_client.get(LIST)).json()["worlds"][0]["trusted"] is True

    undone = await admin_client.put(trust_url(world), json={"trusted": False})
    assert undone.json()["trusted"] is False


async def test_a_world_with_no_recorded_https_origin_cannot_be_trusted(
    admin_client: AsyncClient, db: AsyncSession, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    response = await admin_client.put(
        trust_url(world), json={"trusted": True, "origin": ORIGIN}
    )
    assert response.status_code == 409
    assert isinstance(response.json()["detail"], str)


async def test_a_stale_origin_is_refused_and_nothing_is_trusted(
    admin_client: AsyncClient, db: AsyncSession, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    world.origin = "https://new.lan"  # re-paired after the administrator looked
    await db.flush()
    response = await admin_client.put(
        trust_url(world), json={"trusted": True, "origin": ORIGIN}
    )
    assert response.status_code == 409
    assert isinstance(response.json()["detail"], str)
    assert (await admin_client.get(LIST)).json()["worlds"][0]["trusted"] is False


async def test_trusting_needs_the_origin_that_was_shown(
    admin_client: AsyncClient, db: AsyncSession, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    world.origin = ORIGIN
    await db.flush()
    for body in ({"trusted": True}, {"trusted": True, "origin": "foundry.lan"}):
        assert (await admin_client.put(trust_url(world), json=body)).status_code == 422


async def test_trust_is_audited_with_the_host(
    admin_client: AsyncClient, db: AsyncSession, pf2e_campaign, gm_user
):
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    world = await make_world(db, pf2e_campaign, gm_user)
    world.origin = ORIGIN
    await db.flush()
    await admin_client.put(trust_url(world), json={"trusted": True, "origin": ORIGIN})
    row = (
        await db.execute(
            select(AuditLog).where(AuditLog.event == "admin.foundry_world.local_trust")
        )
    ).scalar_one()
    assert row.context["host"] == "foundry.lan:30000" and row.context["trusted"]


async def test_an_unknown_world_is_not_found(admin_client: AsyncClient):
    import uuid

    response = await admin_client.put(
        f"{LIST}/{uuid.uuid4()}/local-trust", json={"trusted": True}
    )
    assert response.status_code == 404


async def test_players_and_gms_may_not_list_or_trust(
    player_client: AsyncClient,
    gm_client: AsyncClient,
    db: AsyncSession,
    pf2e_campaign,
    gm_user,
):
    world = await make_world(db, pf2e_campaign, gm_user)
    world.origin = ORIGIN
    await db.flush()
    for client in (player_client, gm_client):
        assert (await client.get(LIST)).status_code == 403
        response = await client.put(
            trust_url(world), json={"trusted": True, "origin": ORIGIN}
        )
        assert response.status_code == 403
