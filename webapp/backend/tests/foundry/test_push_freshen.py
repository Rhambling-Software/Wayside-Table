"""A send that waits carries its page as it is when it goes out, and a handout
that was taken back is never shown again."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from app.models.campaign import Campaign
from app.models.foundry import FoundryLink
from app.models.lore_entry import LoreEntry, LoreType
from app.models.user import User
from app.services import foundry_handouts, foundry_push
from sqlalchemy import func, select
from tests.foundry.conftest import make_world, until
from tests.foundry.test_clock_handouts import (
    NOW,
    commands,
    deliver,
    make_session,
    open_world,
    revealed,
)
from tests.foundry.test_push_queue import commands as sent_commands
from tests.foundry.test_push_queue import holder_socket
from tests.foundry.test_push_routes import (  # noqa: F401
    finish,
    npc_run,
    only_command,
    page,
    push,
    ready,
)

# ruff: noqa: F811


def now():
    return datetime.now(timezone.utc)


async def place(db, campaign, **kw):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title=kw.pop("title", "The harbour house"),
        body=kw.pop("body", "Pellow keeps the maps."),
        audience_kind=kw.pop("audience_kind", "table"),
    )
    db.add(entry)
    await db.flush()
    return entry


async def go_out(db, campaign, at=None):
    """What the holder's socket does: claim, then read each source again."""
    at = at or now()
    claimed = await foundry_push.claim_commands(db, campaign.id, at)
    return await foundry_push.freshen_claimed(db, campaign.id, claimed, at)


def text_of(row):
    return json.dumps(row.payload)


def link_flag(row):
    return row.payload["document"]["flags"]["quest-board"]["link"]


async def test_a_waiting_page_goes_out_as_it_is_now(db, ready, gm_client):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    cmd = await only_command(db, ready)
    flag, before = link_flag(cmd), text_of(cmd)
    assert "Pellow" in before
    entry.title, entry.body = "The customs house", "Shut for repairs."
    entry.audience_kind = "gm"
    await db.flush()

    [row] = await go_out(db, ready)
    assert row.id == cmd.id and row.kind == "create_journal"
    assert "Shut for repairs." in text_of(row) and "Pellow" not in text_of(row)
    assert row.label == "The customs house"
    assert link_flag(row) == flag
    # What is kept is what was sent, so the link's hash is right afterwards.
    await db.refresh(cmd)
    assert cmd.payload == row.payload and cmd.status == "sent"


async def test_an_unchanged_page_is_left_as_it_was(db, ready, gm_client):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    cmd = await only_command(db, ready)
    was = cmd.payload
    [row] = await go_out(db, ready)
    assert (row.id, row.payload) == (cmd.id, was)


async def test_a_page_that_became_an_npc_goes_as_an_actor(db, ready, gm_client):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    entry.entry_type = LoreType.npc
    await db.flush()
    [row] = await go_out(db, ready)
    assert row.kind == "create_actor" and "document_type" not in row.payload


async def test_a_page_in_the_bin_is_not_sent(db, ready, gm_client):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    cmd = await only_command(db, ready)
    entry.deleted_at = now()
    await db.flush()
    assert await go_out(db, ready) == []
    await db.refresh(cmd)
    assert cmd.status == "cancelled"


async def test_a_page_that_grew_too_large_fails_with_the_reason(
    db, ready, gm_client, monkeypatch
):
    entry, other = await place(db, ready), await place(db, ready, title="Quay")
    await push(gm_client, ready, "lore_entry", entry.id)
    await push(gm_client, ready, "lore_entry", other.id)
    entry.body = "word " * 4000
    await db.flush()
    monkeypatch.setattr(foundry_push, "PAYLOAD_MAX_BYTES", 8000)
    # The other one still goes.
    [row] = await go_out(db, ready)
    assert row.label == "Quay"
    failed = await foundry_push._active_command(db, ready.id, "lore_entry", entry.id, 0)
    assert failed is None
    from app.models.foundry import FoundryCommand

    cmd = (
        await db.execute(
            select(FoundryCommand).where(FoundryCommand.source_id == entry.id)
        )
    ).scalar_one()
    assert (cmd.status, cmd.error) == ("failed", foundry_push.MSG_TOO_BIG)


async def test_a_changed_page_sent_again_goes_as_a_new_update(db, ready, gm_client):
    """The first send may have landed: the module answers a known id, or a known
    link, without writing, so the newer text needs its own id and an update."""
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    [first] = await go_out(db, ready)
    await foundry_push.requeue_commands(db, ready.id, now(), ids=[first.id])
    entry.body = "Shut for repairs."
    await db.flush()

    [second] = await go_out(db, ready)
    assert second.id != first.id and second.kind == "update_journal"
    assert second.payload["document_id"] == link_flag(second) == link_flag(first)
    assert "Shut for repairs." in text_of(second)
    old = await db.get(foundry_push.FoundryCommand, first.id, populate_existing=True)
    new = await db.get(foundry_push.FoundryCommand, second.id, populate_existing=True)
    assert old.status == "cancelled"
    # The tries are counted over both, so it still gives up in the end.
    assert (new.status, new.attempts) == ("sent", 2)
    await finish(db, new, "J1", created=False)
    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert (str(link.id), link.document_id) == (link_flag(first), "J1")


async def test_an_unchanged_page_sent_again_keeps_its_id(db, ready, gm_client):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    [first] = await go_out(db, ready)
    await foundry_push.requeue_commands(db, ready.id, now(), ids=[first.id])
    [second] = await go_out(db, ready)
    assert (second.id, second.kind) == (first.id, "create_journal")


async def test_a_generated_npc_goes_out_as_it_is_now(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    run.output = {"npcs": [{**run.output["npcs"][0], "occupation": "Harbour pilot"}]}
    await db.flush()
    [row] = await go_out(db, ready)
    assert "Harbour pilot" in text_of(row)


async def test_a_generated_npc_that_is_gone_is_sent_as_it_was(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await db.delete(run)
    await db.flush()
    [row] = await go_out(db, ready)
    assert "Aldous Pellow" in text_of(row)


async def test_sending_again_while_one_waits_starts_its_wait_again(
    db, ready, gm_client
):
    entry = await place(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    cmd = await only_command(db, ready)
    cmd.expires_at = now() + timedelta(hours=1)
    await db.flush()
    r = await push(gm_client, ready, "lore_entry", entry.id)
    assert r.json()["command"]["id"] == str(cmd.id)
    await db.refresh(cmd)
    assert cmd.expires_at > now() + timedelta(days=13)


async def test_asking_for_the_open_map_while_a_send_waits(
    db, ready, gm_user, gm_client, env
):
    await make_session(db, ready, gm_user)
    open_world(env, ready)
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await push(gm_client, ready, "generation_result", run.id, target="active_scene")
    cmd = await only_command(db, ready)
    await db.refresh(cmd)
    assert cmd.payload["place_token"] is True
    # Reading the source again keeps it.
    [row] = await go_out(db, ready)
    assert row.payload["place_token"] is True


# ── Handouts taken back ──────────────────────────────────────────────────────


async def shown(env, db, campaign, gm_user):
    await make_world(db, campaign, gm_user)
    open_world(env, campaign)
    session = await make_session(db, campaign, gm_user)
    reveal = await revealed(db, campaign, gm_user, session)
    [cmd] = await commands(db, campaign)
    return reveal, cmd


async def take_back(env, db, campaign, reveal):
    out = await foundry_handouts.take_back_reveal(db, env.redis, campaign.id, reveal)
    return out, [c for c in await commands(db, campaign) if c.payload.get("revoke")]


async def test_taking_back_one_that_went_out_and_waits_again(
    env, db, pf2e_campaign, gm_user
):
    reveal, cmd = await shown(env, db, pf2e_campaign, gm_user)
    cmd.status, cmd.sent_at, cmd.attempts = "sent", NOW, 1
    await db.flush()
    await foundry_push.requeue_commands(db, pf2e_campaign.id, NOW, ids=[cmd.id])
    out, hides = await take_back(env, db, pf2e_campaign, reveal)
    assert out is True and len(hides) == 1
    assert link_flag(hides[0]) == link_flag(cmd)
    waiting = [c for c in await commands(db, pf2e_campaign) if c.status == "queued"]
    assert waiting == hides


async def test_taking_back_one_that_never_got_an_answer(
    env, db, pf2e_campaign, gm_user
):
    for code in ("no_answer", "expired"):
        reveal, cmd = await shown_again(env, db, pf2e_campaign, gm_user)
        cmd.status, cmd.attempts, cmd.error_code = "failed", 1, code
        await db.flush()
        out, hides = await take_back(env, db, pf2e_campaign, reveal)
        mine = [h for h in hides if h.source_id == reveal.id]
        assert out is True and len(mine) == 1
        assert link_flag(mine[0]) == link_flag(cmd)


async def test_taking_back_one_that_went_out_and_was_then_cancelled(
    env, db, pf2e_campaign, gm_user
):
    reveal, cmd = await shown(env, db, pf2e_campaign, gm_user)
    cmd.status, cmd.sent_at, cmd.attempts = "sent", NOW, 1
    await db.flush()
    await foundry_push.requeue_commands(db, pf2e_campaign.id, NOW, ids=[cmd.id])
    await foundry_push.cancel_command(db, pf2e_campaign.id, cmd.id, NOW)
    out, hides = await take_back(env, db, pf2e_campaign, reveal)
    assert out is True and len(hides) == 1
    assert link_flag(hides[0]) == link_flag(cmd)


async def test_taking_back_one_cancelled_before_it_went_out(
    env, db, pf2e_campaign, gm_user
):
    reveal, cmd = await shown(env, db, pf2e_campaign, gm_user)
    await foundry_push.cancel_command(db, pf2e_campaign.id, cmd.id, NOW)
    assert await take_back(env, db, pf2e_campaign, reveal) == (False, [])


async def test_taking_back_one_answered_at_that_moment(
    env, db, pf2e_campaign, gm_user, monkeypatch
):
    """The answer is saved while the take-back waits for the command."""
    reveal, cmd = await shown(env, db, pf2e_campaign, gm_user)
    cmd.status, cmd.sent_at, cmd.attempts = "sent", NOW, 1
    await db.flush()
    real, answered = db.execute, []

    async def execute(statement, *args, **kwargs):
        locking = getattr(statement, "_for_update_arg", None) is not None
        if locking and not answered:
            answered.append(True)
            await deliver(db, cmd)
        return await real(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    out, hides = await take_back(env, db, pf2e_campaign, reveal)
    assert answered and out is True and len(hides) == 1


async def shown_again(env, db, campaign, gm_user):
    if not await commands(db, campaign):
        return await shown(env, db, campaign, gm_user)
    session = await make_session(db, campaign, gm_user)
    reveal = await revealed(db, campaign, gm_user, session)
    return reveal, next(
        c for c in await commands(db, campaign) if c.source_id == reveal.id
    )


async def test_one_that_expired_unsent_or_was_refused_needs_no_hiding(
    env, db, pf2e_campaign, gm_user
):
    for attempts, code in ((0, "expired"), (1, "not_allowed")):
        reveal, cmd = await shown_again(env, db, pf2e_campaign, gm_user)
        cmd.status, cmd.attempts, cmd.error_code = "failed", attempts, code
        await db.flush()
        out, hides = await take_back(env, db, pf2e_campaign, reveal)
        assert (out, hides) == (False, [])


async def test_a_show_is_not_sent_again_after_its_hide(env, db, pf2e_campaign, gm_user):
    reveal, show = await shown(env, db, pf2e_campaign, gm_user)
    show.status, show.sent_at, show.attempts = "sent", NOW, 1
    await db.flush()
    _, [hide] = await take_back(env, db, pf2e_campaign, reveal)
    # One transaction gives both the same time; in life the hide is later.
    show.created_at = hide.created_at - timedelta(seconds=5)
    await db.flush()
    await deliver(db, hide)
    await foundry_push.requeue_commands(db, pf2e_campaign.id, NOW, ids=[show.id])
    assert [(c.id, c.status) for c in await commands(db, pf2e_campaign)] == [
        (show.id, "cancelled"),
        (hide.id, "done"),
    ]


async def test_a_show_is_sent_again_when_what_followed_was_cancelled(
    env, db, pf2e_campaign, gm_user
):
    reveal, show = await shown(env, db, pf2e_campaign, gm_user)
    show.status, show.sent_at, show.attempts = "sent", NOW, 1
    await db.flush()
    _, [hide] = await take_back(env, db, pf2e_campaign, reveal)
    show.created_at = hide.created_at - timedelta(seconds=5)
    hide.status = "cancelled"
    await db.flush()
    await foundry_push.requeue_commands(db, pf2e_campaign.id, NOW, ids=[show.id])
    assert [(c.id, c.status) for c in await commands(db, pf2e_campaign)] == [
        (show.id, "queued"),
        (hide.id, "cancelled"),
    ]


async def test_a_show_with_nothing_newer_is_sent_again(env, db, pf2e_campaign, gm_user):
    _, show = await shown(env, db, pf2e_campaign, gm_user)
    show.status, show.sent_at, show.attempts = "sent", NOW, 1
    await db.flush()
    await foundry_push.requeue_commands(db, pf2e_campaign.id, NOW, ids=[show.id])
    assert await db.scalar(select(func.count(FoundryLink.id))) == 0
    [again] = await commands(db, pf2e_campaign)
    assert again.status == "queued"


async def test_the_holder_is_sent_the_page_as_it_is(env, campaign, gm_user):
    _, ws, _ = await holder_socket(env, campaign, gm_user)  # heartbeat: 60 s
    async with env.reading() as db:
        entry = await place(db, await db.get(Campaign, campaign.id))
        await db.commit()
        user = await db.get(User, gm_user.id)
        # Its nudge goes nowhere, so the page has changed by the time it's sent.
        await foundry_push.push_source(
            db,
            AsyncMock(),
            campaign.id,
            user,
            source_type="lore_entry",
            source_id=entry.id,
        )
        entry.body = "Shut for repairs."
        await db.commit()
    assert foundry_push.HUB.wake(str(campaign.id)) == 1
    await until(lambda: sent_commands(ws))
    [frame] = sent_commands(ws)
    assert "Shut for repairs." in json.dumps(frame["payload"])
    assert "Pellow" not in json.dumps(frame["payload"])
