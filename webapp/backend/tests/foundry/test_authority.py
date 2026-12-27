"""A token is only as good as the person who paired it, and the campaign it is for.

Two rules (security review of #5): pairing cannot revoke a colleague's token by
claiming their Foundry user id, and a token stops working when its campaign is
deleted or the Wayside Table GM who paired it is no longer a GM.
"""

from datetime import datetime, timezone

from sqlalchemy import delete, select

from app.models.campaign import CampaignMember
from app.models.foundry import FoundryToken
from app.services import campaign_access, foundry_link
from tests.foundry.conftest import (
    FAST,
    QUIET,
    FakeSocket,
    fuser,
    hello,
    pair,
    pair_msg,
    until,
)


async def _tokens(env):
    async with env.reading() as db:
        return (
            (
                await db.execute(
                    select(FoundryToken).execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )


# ── 1. Replacement is limited to your own pairings ───────────────────────────


async def test_other_gm_claiming_a_colleagues_foundry_id_does_not_replace_it(
    env, campaign, gm_user, other_gm
):
    _, _, ryans = await pair(env, campaign, gm_user, timings=QUIET)
    # other_gm (not the owner) pairs a Foundry user who claims Ryan's id.
    _, _, claimed = await pair(env, campaign, other_gm, timings=QUIET)
    hashes = {t.token_hash for t in await _tokens(env)}
    assert foundry_link.hash_token(ryans) in hashes
    assert foundry_link.hash_token(claimed) in hashes


async def test_a_gm_replaces_their_own_earlier_pairing(env, campaign, other_gm):
    _, _, first = await pair(env, campaign, other_gm, timings=QUIET)
    _, _, second = await pair(env, campaign, other_gm, timings=QUIET)
    hashes = {t.token_hash for t in await _tokens(env)}
    assert hashes == {foundry_link.hash_token(second)}
    assert foundry_link.hash_token(first) not in hashes


async def test_the_owner_replaces_a_colleagues_pairing(
    env, campaign, gm_user, other_gm
):
    _, _, theirs = await pair(env, campaign, other_gm, timings=QUIET)
    _, _, owners = await pair(env, campaign, gm_user, timings=QUIET)
    hashes = {t.token_hash for t in await _tokens(env)}
    assert hashes == {foundry_link.hash_token(owners)}


# ── 2. Authority of the token ────────────────────────────────────────────────


async def _paired_by_other_gm(env, campaign, other_gm):
    task, ws, token = await pair(env, campaign, other_gm)
    await until(lambda: "holder" in ws.types())
    return task, ws, token


async def _assert_refused_at_hello(env, token):
    task, ws = await hello(env, token)
    await task
    assert ws.sent[0]["code"] == "unpaired" and ws.closed[0] == 4401


async def test_deleted_campaign_refuses_hello_and_closes_open_socket(
    env, campaign, other_gm
):
    _, ws, token = await _paired_by_other_gm(env, campaign, other_gm)
    async with env.reading():
        campaign.deleted_at = datetime.now(timezone.utc)
        await env.db.flush()
    await until(lambda: ws.closed is not None)
    assert ws.closed[0] == 4401 and ws.sent[-1]["code"] == "unpaired"
    await _assert_refused_at_hello(env, token)


async def test_pairer_demoted_to_player_revokes_the_token(env, campaign, other_gm):
    from app.models.campaign import MemberRole

    _, ws, token = await _paired_by_other_gm(env, campaign, other_gm)
    async with env.reading() as db:
        member = (
            await db.execute(
                select(CampaignMember).where(CampaignMember.user_id == other_gm.id)
            )
        ).scalar_one()
        member.role = MemberRole.player
        await db.flush()
    await until(lambda: ws.closed is not None)
    assert ws.closed[0] == 4401 and ws.sent[-1]["code"] == "unpaired"
    await _assert_refused_at_hello(env, token)


async def test_pairer_removed_from_the_campaign_revokes_the_token(
    env, campaign, other_gm
):
    _, ws, token = await _paired_by_other_gm(env, campaign, other_gm)
    async with env.reading() as db:
        await db.execute(
            delete(CampaignMember).where(CampaignMember.user_id == other_gm.id)
        )
    await until(lambda: ws.closed is not None)
    assert ws.closed[0] == 4401
    await _assert_refused_at_hello(env, token)


async def test_pairer_user_deleted_revokes_the_token(env, campaign, other_gm):
    _, ws, token = await _paired_by_other_gm(env, campaign, other_gm)
    async with env.reading() as db:
        tok = (await db.execute(select(FoundryToken))).scalar_one()
        tok.paired_by_user_id = None  # what ON DELETE SET NULL leaves
        await db.flush()
    await until(lambda: ws.closed is not None)
    assert ws.closed[0] == 4401
    await _assert_refused_at_hello(env, token)


async def test_owner_demoted_to_player_loses_their_own_token(env, campaign, gm_user):
    """Owning the campaign is not enough: the pairer must still be a GM."""
    from app.models.campaign import MemberRole

    assert campaign.owner_id == gm_user.id
    _, ws, token = await pair(env, campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    async with env.reading() as db:
        member = (
            await db.execute(
                select(CampaignMember).where(
                    CampaignMember.campaign_id == campaign.id,
                    CampaignMember.user_id == gm_user.id,
                )
            )
        ).scalar_one()
        member.role = MemberRole.player
        await db.flush()
    await until(lambda: ws.closed is not None)
    assert ws.closed[0] == 4401 and ws.sent[-1]["code"] == "unpaired"
    await _assert_refused_at_hello(env, token)


async def test_hello_from_a_non_gamemaster_is_4403(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.hang_up()
    task, ws = await hello(env, token, u=fuser(role=3))
    await task
    assert ws.closed[0] == 4403
    assert "holder" not in ws.types()


async def test_a_token_is_bound_to_its_foundry_user(env, campaign, gm_user):
    _, ws0, token = await pair(env, campaign, gm_user)
    ws0.hang_up()
    task, ws = await hello(env, token, u=fuser("someone-else", "Mallory"))
    await task
    assert ws.sent[0]["code"] == "unpaired" and ws.closed[0] == 4401
    assert (await _rows_names(env)) == ["Ryan"]


async def _rows_names(env):
    async with env.reading() as db:
        rows = (await db.execute(select(FoundryToken))).scalars().all()
        return [r.foundry_user_name for r in rows]


async def test_a_code_made_before_read_only_does_not_pair(env, db, campaign, gm_user):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    await campaign_access.set_read_only(db, campaign.id)
    await db.flush()
    await db.refresh(campaign)
    ws = FakeSocket()
    task = env.start(ws, FAST)
    ws.feed(pair_msg(code))
    await task
    assert ws.sent[0]["message"] == foundry_link.MSG_READ_ONLY
    assert ws.closed[0] == 4401
    assert await _tokens(env) == []
