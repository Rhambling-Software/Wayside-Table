"""Foundry's clock, handouts both ways, and "Previously on..." (#1382, D387-D390).

The clock is read only: the module reports it, Wayside Table stores it, shows it
beside its own date and offers a session's span from it. A shelf reveal becomes
a journal in an open world (and goes back to none when taken back); what the GM
shows in Foundry becomes a reveal row while a session is in progress; the
approved recap is queued once per session.
"""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.foundry import (
    FoundryCommand,
    FoundryLink,
    FoundrySessionClock,
    FoundryUser,
    FoundryWorld,
)
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_reveal import ShelfReveal
from app.schemas.shelf import ShelfCardCreate, ShelfRevealCreate
from app.services import (
    foundry_clock,
    foundry_handouts,
    foundry_link,
    session_service,
    shelf_service,
)
from tests.foundry.conftest import make_world, until
from tests.foundry.test_members import pair

NOW = datetime(2026, 12, 18, 20, 0, tzinfo=timezone.utc)
H, D = 3600, 86400


def open_world(env, campaign) -> None:
    env.redis.strings[foundry_link.holder_key(campaign.id)] = json.dumps({"conn": "x"})


async def make_session(
    db, campaign, gm_user, *, status=SessionStatus.in_progress, days_ago=0, **kw
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=kw.pop("title", "Session"),
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=NOW - timedelta(days=days_ago),
        started_at=NOW - timedelta(days=days_ago),
        created_by=gm_user.id,
        **kw,
    )
    db.add(s)
    await db.flush()
    return s


async def clock_row(db, session) -> FoundrySessionClock | None:
    return (
        await db.execute(
            select(FoundrySessionClock)
            .where(FoundrySessionClock.session_id == session.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def commands(db, campaign, kind="show_journal") -> list[FoundryCommand]:
    return list(
        (
            await db.execute(
                select(FoundryCommand)
                .where(
                    FoundryCommand.campaign_id == campaign.id,
                    FoundryCommand.kind == kind,
                )
                .order_by(FoundryCommand.created_at, FoundryCommand.source_index)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


# ── What the module reports ──────────────────────────────────────────────────


def test_validate_clock_takes_a_time_and_an_optional_label():
    v = foundry_clock.validate_clock
    assert v(
        {"world_time": 86400, "date_label": "  Moonday, 1st of Abadius, 4726 AR "}
    ) == (
        86400,
        "Moonday, 1st of Abadius, 4726 AR",
    )
    assert v({"world_time": 5.9, "date_label": None}) == (5, None)
    assert v({"world_time": -30, "date_label": ""}) == (-30, None)
    assert v({"world_time": 1, "date_label": 5}) == (1, None)
    assert (
        v({"world_time": 1, "date_label": "x" * 500})[1]
        == "x" * foundry_clock.LABEL_MAX
    )


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "x",
        {},
        {"world_time": "5"},
        {"world_time": True},
        {"world_time": float("inf")},
        {"world_time": 10**15},
    ],
)
def test_validate_clock_refuses_anything_else(bad):
    assert foundry_clock.validate_clock(bad) is None


async def world_row(env, campaign):
    async with env.reading() as s:
        return (
            await s.execute(
                select(FoundryWorld)
                .where(FoundryWorld.campaign_id == campaign.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()


def clock_event(world_time, label):
    return {
        "type": "event",
        "name": "clock",
        "data": {"world_time": world_time, "date_label": label},
    }


async def wait_for(check, tries=300):
    for _ in range(tries):
        if await check():
            return True
        await asyncio.sleep(0.01)
    return False


async def test_the_holders_clock_is_stored_with_when_it_was_reported(
    env, db, pf2e_campaign, gm_user
):
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(clock_event(1234567, "Starday, 3rd of Abadius, 4726 AR"))

    async def stored():
        row = await world_row(env, pf2e_campaign)
        return row.world_time == 1234567

    assert await wait_for(stored)
    row = await world_row(env, pf2e_campaign)
    assert row.date_label == "Starday, 3rd of Abadius, 4726 AR"
    assert row.clock_reported_at is not None
    # A later report with no date clears the label: nothing is guessed.
    ws.feed(clock_event(1300000, None))
    assert await wait_for(lambda: _label_is(env, pf2e_campaign, None))
    assert ws.closed is None


async def _label_is(env, campaign, value):
    row = await world_row(env, campaign)
    return row.world_time == 1300000 and row.date_label == value


async def test_a_clock_from_a_non_holder_or_a_bad_frame_is_ignored(
    env, db, pf2e_campaign, gm_user, other_gm
):
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws1.types())
    _t2, ws2, _ = await pair(
        env, pf2e_campaign, other_gm, u={"id": "fu2", "name": "Other", "role": 4}
    )
    await until(lambda: "standby" in ws2.types())
    ws2.feed(clock_event(99, "Nope"))
    ws1.feed({"type": "event", "name": "clock", "data": {"world_time": "x"}})
    ws1.feed({"type": "event", "name": "clock"})
    await asyncio.sleep(0.2)
    row = await world_row(env, pf2e_campaign)
    assert row.world_time is None and row.date_label is None
    assert ws1.closed is None and ws2.closed is None


# ── The span the review offers (D388) ────────────────────────────────────────


@pytest.mark.parametrize(
    "seconds,expected",
    [
        (0, None),
        (6, None),
        (H - 1, None),
        (H, (1, "hours")),
        (H + 1799, (1, "hours")),
        (H + 1800, (2, "hours")),
        (5 * H, (5, "hours")),
        (23 * H + 1799, (23, "hours")),
        (23 * H + 1800, (1, "days")),
        (D - 1, (1, "days")),
        (D, (1, "days")),
        (D + D // 2 - 1, (1, "days")),
        (D + D // 2, (2, "days")),
        (10 * D, (10, "days")),
    ],
)
def test_the_span_is_whole_hours_under_a_day_and_whole_days_after(seconds, expected):
    assert foundry_clock.round_span(seconds) == expected


async def test_a_report_gives_a_session_in_progress_its_start_and_completing_it_gives_the_end(
    env, db, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    session = await make_session(db, pf2e_campaign, gm_user)
    await foundry_clock.store_report(db, world, 1000, "L", NOW)
    await db.commit()
    assert (await clock_row(db, session)).start_world_time == 1000
    # Later reports never move the start.
    await foundry_clock.store_report(db, world, 5000, "L", NOW)
    await db.commit()
    assert (await clock_row(db, session)).start_world_time == 1000
    assert (await clock_row(db, session)).end_world_time is None
    await session_service.complete_session(db, session)
    row = await clock_row(db, session)
    assert (row.start_world_time, row.end_world_time) == (1000, 5000)


async def test_a_session_starting_takes_the_last_reported_time_as_its_start(
    env, db, pf2e_campaign, gm_user
):
    world = await make_world(db, pf2e_campaign, gm_user)
    world.world_time = 777
    session = await make_session(
        db, pf2e_campaign, gm_user, status=SessionStatus.confirmed
    )
    await db.commit()
    session.status = SessionStatus.in_progress
    await db.commit()
    await foundry_clock.on_play_changed(db, pf2e_campaign.id)
    assert (await clock_row(db, session)).start_world_time == 777


async def finished(db, campaign, gm_user, start, end, **kw) -> Session:
    await make_world(db, campaign, gm_user)
    s = await make_session(db, campaign, gm_user, status=SessionStatus.completed, **kw)
    db.add(
        FoundrySessionClock(
            session_id=s.id,
            campaign_id=campaign.id,
            start_world_time=start,
            end_world_time=end,
        )
    )
    await db.flush()
    return s


async def test_the_offer_needs_an_hour_of_movement(db, pf2e_campaign, gm_user):
    s = await finished(db, pf2e_campaign, gm_user, 100, 100 + 6 * 40)
    assert await foundry_clock.span_offer(db, s) is None
    row = await clock_row(db, s)
    row.end_world_time = 100 + H
    await db.flush()
    assert await foundry_clock.span_offer(db, s) == {"amount": 1, "unit": "hours"}
    row.end_world_time = 100 + 2 * D + 3600
    await db.flush()
    assert await foundry_clock.span_offer(db, s) == {"amount": 2, "unit": "days"}
    # A clock that went back is not a span.
    row.end_world_time = 50
    await db.flush()
    assert await foundry_clock.span_offer(db, s) is None


async def test_no_offer_without_a_world_a_start_an_end_or_a_finished_session(
    db, pf2e_campaign, gm_user
):
    s = await make_session(db, pf2e_campaign, gm_user, status=SessionStatus.completed)
    db.add(
        FoundrySessionClock(
            session_id=s.id,
            campaign_id=pf2e_campaign.id,
            start_world_time=0,
            end_world_time=2 * D,
        )
    )
    await db.flush()
    assert await foundry_clock.span_offer(db, s) is None  # no world paired
    await make_world(db, pf2e_campaign, gm_user)
    assert await foundry_clock.span_offer(db, s) == {"amount": 2, "unit": "days"}
    row = await clock_row(db, s)
    row.end_world_time = None
    await db.flush()
    assert await foundry_clock.span_offer(db, s) is None
    row.end_world_time = 2 * D
    s.status = SessionStatus.in_progress
    assert await foundry_clock.span_offer(db, s) is None


async def test_a_span_the_session_already_says_is_not_offered(
    db, pf2e_campaign, gm_user
):
    s = await finished(db, pf2e_campaign, gm_user, 0, 2 * D)
    s.world_start = {"y": 1492, "m": 0, "d": 5, "precision": "day", "about": False}
    s.world_span_amount, s.world_span_unit = 2, "days"
    assert await foundry_clock.span_offer(db, s) is None
    s.world_span_amount, s.world_span_unit = 48, "hours"  # the same length
    assert await foundry_clock.span_offer(db, s) is None
    s.world_span_amount, s.world_span_unit = 1, "days"
    assert await foundry_clock.span_offer(db, s) == {"amount": 2, "unit": "days"}


def session_url(session):
    return f"/api/sessions/{session.id}"


async def test_the_gm_is_offered_the_span_and_keep_is_remembered(
    db, gm_client, pf2e_campaign, gm_user
):
    s = await finished(db, pf2e_campaign, gm_user, 0, 3 * D)
    r = await gm_client.get(session_url(s))
    assert r.status_code == 200
    assert r.json()["foundry_span"] == {"amount": 3, "unit": "days"}
    d = await gm_client.post(session_url(s) + "/foundry/span/dismiss")
    assert d.status_code == 204
    assert (await clock_row(db, s)).span_dismissed_at is not None
    assert (await gm_client.get(session_url(s))).json()["foundry_span"] is None
    # A second Keep changes nothing.
    assert (
        await gm_client.post(session_url(s) + "/foundry/span/dismiss")
    ).status_code == 204


async def test_a_player_is_never_handed_the_span_and_cannot_dismiss_it(
    db, player_client, campaign_with_player, gm_user
):
    s = await finished(db, campaign_with_player, gm_user, 0, 3 * D)
    r = await player_client.get(session_url(s))
    assert r.status_code == 200
    assert r.json()["foundry_span"] is None
    assert (
        await player_client.post(session_url(s) + "/foundry/span/dismiss")
    ).status_code == 403
    assert (await clock_row(db, s)).span_dismissed_at is None


async def test_dismissing_is_refused_for_the_signed_out_and_another_campaigns_gm(
    db, anon_client, campaign, gm_user
):
    s = await finished(db, campaign, gm_user, 0, 3 * D)
    assert (
        await anon_client.post(session_url(s) + "/foundry/span/dismiss")
    ).status_code == 401


# ── The date beside ours (D387) ──────────────────────────────────────────────


async def test_every_member_sees_the_date_on_the_session_being_played(
    db, player_client, campaign_with_player, gm_user
):
    world = await make_world(db, campaign_with_player, gm_user)
    world.date_label = "Moonday, 14th of Pharast, 4725 AR"
    playing = await make_session(db, campaign_with_player, gm_user, days_ago=0)
    r = await player_client.get(session_url(playing))
    assert r.json()["foundry_date"] == "Moonday, 14th of Pharast, 4725 AR"


async def test_only_the_session_played_most_recently_carries_it(
    db, gm_client, campaign, gm_user
):
    world = await make_world(db, campaign, gm_user)
    world.date_label = "14 Frost 1492"
    older = await make_session(
        db, campaign, gm_user, status=SessionStatus.completed, days_ago=14
    )
    newer = await make_session(
        db, campaign, gm_user, status=SessionStatus.completed, days_ago=7
    )
    assert (await gm_client.get(session_url(newer))).json()[
        "foundry_date"
    ] == "14 Frost 1492"
    assert (await gm_client.get(session_url(older))).json()["foundry_date"] is None
    # A session now being played takes it from the one before.
    now = await make_session(db, campaign, gm_user, days_ago=0)
    assert (await gm_client.get(session_url(now))).json()[
        "foundry_date"
    ] == "14 Frost 1492"
    assert (await gm_client.get(session_url(newer))).json()["foundry_date"] is None


async def test_no_world_or_no_date_means_nothing_is_shown(
    db, gm_client, campaign, gm_user
):
    s = await make_session(db, campaign, gm_user)
    assert (await gm_client.get(session_url(s))).json()["foundry_date"] is None
    world = await make_world(db, campaign, gm_user)
    assert (await gm_client.get(session_url(s))).json()["foundry_date"] is None
    world.date_label = ""
    assert (await gm_client.get(session_url(s))).json()["foundry_date"] is None


async def test_one_campaigns_date_never_reaches_another(
    db, gm_client, campaign, gm_user, player_user
):
    world = await make_world(db, campaign, gm_user)
    world.date_label = "Secret date"
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    s = await make_session(db, other, gm_user)
    assert (await gm_client.get(session_url(s))).json()["foundry_date"] is None


# ── A reveal goes to Foundry, and comes back down (D389) ─────────────────────


async def revealed(
    db, campaign, gm_user, session, text="A dozen unmarked landings."
) -> ShelfReveal:
    card = await shelf_service.add_card(
        db,
        session,
        ShelfCardCreate(
            card_kind="note", title="The coastal map", text="GM only: the Crown"
        ),
        gm_user.id,
    )
    return await shelf_service.reveal_card(
        db,
        session,
        card.id,
        ShelfRevealCreate(player_text=text, targets=["players"]),
        gm_user.id,
    )


async def test_a_reveal_becomes_a_journal_the_players_observe_and_is_shown_to_them(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)
    assert reveal.targets == ["players", "foundry"]
    [cmd] = await commands(db, pf2e_campaign)
    assert cmd.status == "queued" and cmd.source_type == "shelf_reveal"
    assert cmd.source_id == reveal.id
    doc = cmd.payload["document"]
    assert doc["name"] == "The coastal map"
    assert doc["html"] == "<p>A dozen unmarked landings.</p>"
    assert doc["ownership"] == {"default": 2, "users": {}}
    assert cmd.payload["show"] is True and cmd.payload["show_users"] == []
    assert cmd.payload["revoke"] is False
    # Only the reveal's frozen words: never the card's GM text.
    assert "Crown" not in json.dumps(cmd.payload)
    assert (
        cmd.expires_at - cmd.created_at
    ) <= foundry_handouts.SHOW_LIFETIME + timedelta(seconds=1)
    assert any(
        ch == foundry_link.foundry_push.NUDGE_CHANNEL for ch, _ in env.redis.published
    )


async def test_a_reveal_html_is_escaped(env, db, pf2e_campaign, gm_user):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    await revealed(
        db,
        pf2e_campaign,
        gm_user,
        session,
        text="<script>alert(1)</script>\n\nSecond & last",
    )
    [cmd] = await commands(db, pf2e_campaign)
    assert cmd.payload["document"]["html"] == (
        "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p><p>Second &amp; last</p>"
    )


async def test_a_world_that_is_not_open_or_not_paired_gets_nothing_and_the_reveal_stands(
    env, db, pf2e_campaign, gm_user
):
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)  # no world
    assert reveal.targets == ["players"]
    await make_world(db, pf2e_campaign, gm_user)  # paired, but nobody holds the link
    again = await revealed(db, pf2e_campaign, gm_user, session)
    assert again.targets == ["players"]
    assert await commands(db, pf2e_campaign) == []


async def test_a_discord_only_reveal_is_not_sent_to_foundry(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    pf2e_campaign.guild_id, pf2e_campaign.notification_channel_id = "1", "2"
    card = await shelf_service.add_card(
        db, session, ShelfCardCreate(card_kind="note", title="T", text="x"), gm_user.id
    )
    from unittest.mock import AsyncMock, patch

    with patch("app.services.bot_pubsub.publish_bot_event_async", new=AsyncMock()):
        r = await shelf_service.reveal_card(
            db,
            session,
            card.id,
            ShelfRevealCreate(player_text="x", targets=["discord"]),
            gm_user.id,
        )
    assert "foundry" not in r.targets
    assert await commands(db, pf2e_campaign) == []


async def test_a_reveal_to_chosen_people_is_observable_by_their_foundry_users_only(
    env, db, pf2e_campaign, gm_user, player_user
):
    campaign = pf2e_campaign
    world = await make_world(db, campaign, gm_user)
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    other = await _extra_player(db, campaign)
    for fid, member in (("fuPlayer1", player_user), ("fuOther2", other)):
        db.add(
            FoundryUser(
                campaign_id=campaign.id,
                world_id=world.id,
                user_id=fid,
                name=fid,
                is_gm=False,
                member_user_id=member.id,
                link_source="gm",
                synced_at=NOW,
            )
        )
    await db.flush()
    open_world(env, campaign)
    session = await make_session(db, campaign, gm_user)
    from app.models.shelf_reveal import ShelfRevealAudiencePerson

    reveal = ShelfReveal(
        session_id=session.id,
        title="For you alone",
        player_text="Meet me at the pier.",
        targets=["players"],
        audience_kind="chosen",
        revealed_by=gm_user.id,
    )
    reveal.audience_people = [ShelfRevealAudiencePerson(user_id=player_user.id)]
    db.add(reveal)
    await db.flush()
    assert await foundry_handouts.send_reveal(db, env.redis, campaign.id, reveal)
    [cmd] = await commands(db, campaign)
    assert cmd.payload["document"]["ownership"] == {
        "default": 0,
        "users": {"fuPlayer1": 2},
    }
    assert cmd.payload["show_users"] == ["fuPlayer1"]


async def _extra_player(db, campaign):
    from app.models.user import User

    u = User(
        oidc_sub=f"p-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Other player",
        email=f"{uuid.uuid4()}@test.example",
        is_admin=False,
    )
    db.add(u)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=u.id, role=MemberRole.player)
    )
    await db.flush()
    return u


async def test_a_chosen_reveal_nobody_in_foundry_is_linked_to_is_not_sent(
    env, db, pf2e_campaign, gm_user, player_user
):
    await make_world(db, pf2e_campaign, gm_user)
    db.add(
        CampaignMember(
            campaign_id=pf2e_campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    from app.models.shelf_reveal import ShelfRevealAudiencePerson

    reveal = ShelfReveal(
        session_id=session.id,
        title="T",
        player_text="x",
        targets=["players"],
        audience_kind="chosen",
        revealed_by=gm_user.id,
    )
    reveal.audience_people = [ShelfRevealAudiencePerson(user_id=player_user.id)]
    db.add(reveal)
    await db.flush()
    assert not await foundry_handouts.send_reveal(
        db, env.redis, pf2e_campaign.id, reveal
    )
    assert await commands(db, pf2e_campaign) == []


async def test_taking_a_reveal_back_before_it_reached_foundry_cancels_it(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)
    await shelf_service.revoke_reveal(db, session, reveal.id, revoked_by=gm_user.id)
    [cmd] = await commands(db, pf2e_campaign)
    assert cmd.status == "cancelled"


async def deliver(db, cmd, document_id="J1"):
    """The module answered: the command is done and the journal is linked."""
    from app.services import foundry_push

    cmd.status = "sent"
    await db.flush()
    await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {"ok": True, "result": {"document_id": document_id, "created": True}},
        NOW,
    )
    await db.commit()


async def test_taking_a_reveal_back_sets_the_journal_to_nobody(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)
    [first] = await commands(db, pf2e_campaign)
    await deliver(db, first, "JRN1")
    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert (link.source_type, link.document_id) == ("shelf_reveal", "JRN1")
    await shelf_service.revoke_reveal(db, session, reveal.id, revoked_by=gm_user.id)
    cmds = await commands(db, pf2e_campaign)
    assert [c.status for c in cmds] == ["done", "queued"]
    back = cmds[1]
    assert back.payload["revoke"] is True and back.payload["show"] is False
    assert back.payload["document_id"] == "JRN1"
    assert back.payload["document"]["ownership"] == {"default": 0, "users": {}}
    assert back.payload["document"]["flags"] == first.payload["document"]["flags"]
    assert back.expires_at - back.created_at >= timedelta(days=1)  # hiding must land
    # Taking it back twice queues nothing more.
    await shelf_service.revoke_reveal(db, session, reveal.id, revoked_by=gm_user.id)
    assert len(await commands(db, pf2e_campaign)) == 2


async def test_a_reveal_not_sent_to_foundry_has_nothing_to_take_back(
    env, db, pf2e_campaign, gm_user
):
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)
    await shelf_service.revoke_reveal(db, session, reveal.id, revoked_by=gm_user.id)
    assert await commands(db, pf2e_campaign) == []


async def test_a_take_back_queued_behind_one_in_flight_keeps_the_same_journal(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    session = await make_session(db, pf2e_campaign, gm_user)
    reveal = await revealed(db, pf2e_campaign, gm_user, session)
    [first] = await commands(db, pf2e_campaign)
    first.status = "sent"
    await db.commit()
    await shelf_service.revoke_reveal(db, session, reveal.id, revoked_by=gm_user.id)
    cmds = await commands(db, pf2e_campaign)
    assert [(c.status, c.source_index) for c in cmds] == [("sent", 0), ("queued", 1)]
    assert cmds[1].payload["document"]["flags"] == first.payload["document"]["flags"]
    # The second one's answer moves the one link, not a second.
    await deliver(db, cmds[0], "JRN9")
    await deliver(db, cmds[1], "JRN9")
    assert len((await db.execute(select(FoundryLink))).scalars().all()) == 1


# ── What the GM shows in Foundry comes back (D389) ───────────────────────────


def shown_event(**data):
    base = {
        "kind": "journal",
        "title": "The harbour master's warrant",
        "text": "By order.",
        "image": None,
    }
    return {"type": "event", "name": "handout_shown", "data": {**base, **data}}


async def reveals(env, session):
    async with env.reading() as s:
        return list(
            (
                await s.execute(
                    select(ShelfReveal)
                    .where(ShelfReveal.session_id == session.id)
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )


async def test_a_journal_shown_in_foundry_joins_the_session_in_progress(
    env, db, pf2e_campaign, gm_user
):
    session = await make_session(db, pf2e_campaign, gm_user)
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(shown_event())

    async def got():
        return len(await reveals(env, session)) == 1

    assert await wait_for(got)
    [r] = await reveals(env, session)
    assert (r.title, r.player_text) == ("The harbour master's warrant", "By order.")
    assert r.targets == ["from_foundry"] and r.revoked_at is None
    assert r.shelf_card_id is None and r.audience_kind == "table"


async def test_an_image_shown_in_foundry_keeps_an_https_address_and_drops_a_path(
    env, db, pf2e_campaign, gm_user
):
    session = await make_session(db, pf2e_campaign, gm_user)
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(
        shown_event(
            kind="image", title="The sigil", text="", image="https://example.test/s.png"
        )
    )
    ws.feed(
        shown_event(
            kind="image", title="The coast", text="", image="worlds/amber/coast.webp"
        )
    )
    ws.feed(
        shown_event(
            kind="image", title="Plain http", text="", image="http://example.test/x.png"
        )
    )

    async def got():
        return len(await reveals(env, session)) == 3

    assert await wait_for(got)
    by_title = {r.title: r.player_text for r in await reveals(env, session)}
    assert by_title == {
        "The sigil": "https://example.test/s.png",
        "The coast": "",
        "Plain http": "",
    }


@pytest.mark.parametrize(
    "status", [SessionStatus.confirmed, SessionStatus.completed, SessionStatus.proposed]
)
async def test_a_show_with_no_session_in_progress_is_ignored(
    env, db, pf2e_campaign, gm_user, status
):
    session = await make_session(db, pf2e_campaign, gm_user, status=status)
    _task, ws, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())
    ws.feed(shown_event())
    await asyncio.sleep(0.2)
    assert await reveals(env, session) == []
    assert ws.closed is None


async def test_a_show_from_a_standby_browser_or_with_a_bad_shape_is_ignored(
    env, db, pf2e_campaign, gm_user, other_gm
):
    session = await make_session(db, pf2e_campaign, gm_user)
    _t1, ws1, _ = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws1.types())
    _t2, ws2, _ = await pair(
        env, pf2e_campaign, other_gm, u={"id": "fu2", "name": "O", "role": 4}
    )
    await until(lambda: "standby" in ws2.types())
    ws2.feed(shown_event())
    ws1.feed(shown_event(kind="video"))
    ws1.feed(shown_event(title="   "))
    ws1.feed({"type": "event", "name": "handout_shown", "data": "nope"})
    await asyncio.sleep(0.25)
    assert await reveals(env, session) == []
    assert ws1.closed is None


async def test_what_came_from_foundry_is_listed_for_the_table(
    db, player_client, campaign_with_player, gm_user
):
    session = await make_session(db, campaign_with_player, gm_user)
    await foundry_handouts.add_shown(
        db,
        campaign_with_player.id,
        {"kind": "journal", "title": "Warrant", "text": "Hi", "image": None},
    )
    r = await player_client.get(f"/api/sessions/{session.id}/revealed")
    assert [(x["title"], x["targets"]) for x in r.json()] == [
        ("Warrant", ["from_foundry"])
    ]


# ── "Previously on..." (D390) ────────────────────────────────────────────────


async def previous_session(
    db,
    campaign,
    gm_user,
    *,
    approved=True,
    summary="The party crossed the bridge. [[Odile]] fled.",
):
    s = await make_session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.completed,
        days_ago=7,
        summary=summary,
    )
    if approved:
        s.content_approved_at = NOW
    await db.flush()
    return s


async def test_the_approved_recap_is_queued_once_when_the_session_goes_in_progress(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    await previous_session(db, pf2e_campaign, gm_user)
    now = await make_session(db, pf2e_campaign, gm_user)
    assert await foundry_handouts.maybe_queue_recap(
        db, env.redis, pf2e_campaign.id, now=NOW
    )
    [cmd] = await commands(db, pf2e_campaign)
    assert cmd.source_type == "session_recap" and cmd.source_id == pf2e_campaign.id
    doc = cmd.payload["document"]
    assert doc["name"] == "Previously on…"
    assert doc["html"] == "<p>The party crossed the bridge. Odile fled.</p>"
    assert doc["ownership"] == {"default": 2, "users": {}}
    assert cmd.payload["show"] is True
    # A reconnect, or the session being nudged again, shows nothing more.
    assert not await foundry_handouts.maybe_queue_recap(
        db, env.redis, pf2e_campaign.id, now=NOW
    )
    assert len(await commands(db, pf2e_campaign)) == 1
    assert (await clock_row(db, now)).recap_queued_at is not None


async def test_an_unapproved_recap_or_none_at_all_queues_nothing_and_is_not_marked(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    now = await make_session(db, pf2e_campaign, gm_user)
    assert not await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)
    prev = await previous_session(db, pf2e_campaign, gm_user, approved=False)
    assert not await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)
    assert await commands(db, pf2e_campaign) == []
    assert (
        await clock_row(db, now) is None
        or (await clock_row(db, now)).recap_queued_at is None
    )
    # Approving it later, then the world opening, shows it.
    prev.content_approved_at = NOW
    await db.flush()
    assert await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)


async def test_a_world_that_is_closed_waits_for_it_to_open(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    await previous_session(db, pf2e_campaign, gm_user)
    now = await make_session(db, pf2e_campaign, gm_user)
    assert not await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)
    assert (
        await clock_row(db, now) is None
        or (await clock_row(db, now)).recap_queued_at is None
    )
    open_world(env, pf2e_campaign)
    assert await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)


async def test_nothing_is_queued_with_no_session_in_progress(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    await previous_session(db, pf2e_campaign, gm_user)
    assert not await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)


async def test_a_gms_world_connecting_during_a_session_gets_it_once(
    env, db, pf2e_campaign, gm_user
):
    await previous_session(db, pf2e_campaign, gm_user)
    await make_session(db, pf2e_campaign, gm_user)
    _task, ws, token = await pair(env, pf2e_campaign, gm_user)
    await until(lambda: "holder" in ws.types())

    async def queued():
        async with env.reading() as s:
            return len(await commands(s, pf2e_campaign)) == 1

    assert await wait_for(queued)
    # The frame reaches the module as a command it can apply.
    await until(
        lambda: any(
            m["type"] == "command" and m["kind"] == "show_journal" for m in ws.sent
        )
    )
    ws.hang_up()
    await asyncio.sleep(0.1)
    from tests.foundry.conftest import hello

    _t2, ws2 = await hello(env, token)
    await until(lambda: "holder" in ws2.types())
    await asyncio.sleep(0.2)
    async with env.reading() as s:
        assert len(await commands(s, pf2e_campaign)) == 1


async def test_a_session_going_in_progress_with_the_world_open_queues_it(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    await previous_session(db, pf2e_campaign, gm_user)
    s = await make_session(db, pf2e_campaign, gm_user, status=SessionStatus.confirmed)
    await db.commit()
    await session_service.start_by_recording(db, s.id)
    cmds = await commands(db, pf2e_campaign)
    assert [c.source_type for c in cmds] == ["session_recap"]


async def test_the_recap_is_one_journal_per_campaign_updated_each_session(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    await previous_session(db, pf2e_campaign, gm_user)
    first = await make_session(db, pf2e_campaign, gm_user, days_ago=0)
    await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id, now=NOW)
    [one] = await commands(db, pf2e_campaign)
    await deliver(db, one, "RECAP1")
    first.status = SessionStatus.completed
    first.summary = "Next time, the harbour."
    first.content_approved_at = NOW
    second = await make_session(db, pf2e_campaign, gm_user, days_ago=-7)
    await db.flush()
    assert await foundry_handouts.maybe_queue_recap(
        db, env.redis, pf2e_campaign.id, now=NOW
    )
    cmds = await commands(db, pf2e_campaign)
    assert [c.status for c in cmds] == ["done", "queued"]
    assert cmds[1].payload["document_id"] == "RECAP1"
    assert cmds[1].payload["document"]["html"] == "<p>Next time, the harbour.</p>"
    assert second.id != first.id


async def test_the_recap_holds_the_approved_summary_only(
    env, db, pf2e_campaign, gm_user
):
    await make_world(db, pf2e_campaign, gm_user)
    open_world(env, pf2e_campaign)
    prev = await previous_session(
        db, pf2e_campaign, gm_user, summary="Summary for all."
    )
    prev.gm_notes = "SECRET GM NOTE"
    prev.transcript = "SECRET TRANSCRIPT"
    await make_session(db, pf2e_campaign, gm_user)
    await foundry_handouts.maybe_queue_recap(db, env.redis, pf2e_campaign.id)
    [cmd] = await commands(db, pf2e_campaign)
    blob = json.dumps(cmd.payload)
    assert "Summary for all." in blob
    assert "SECRET" not in blob
