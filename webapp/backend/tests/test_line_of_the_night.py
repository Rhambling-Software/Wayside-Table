"""The line of the night: the GM picks, or the table votes (#1191)."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.main import app
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_highlight import (
    HighlightKind,
    LineOfTheNightVote,
    SessionHighlight,
)
from app.models.user import User
from app.tasks import reminder_tasks
from tests.import_answer import import_answer

NOW = datetime.now(timezone.utc)


@pytest_asyncio.fixture
async def acting(db: AsyncSession):
    """One client whose signed-in user a test switches between calls.

    The auth override is global to the app (see conftest), so a test that needs
    several people changes who is signed in rather than holding several clients.
    """

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:

        def as_user(user: User) -> AsyncClient:
            async def _u():
                return user

            app.dependency_overrides[get_current_user] = _u
            return client

        yield as_user
    app.dependency_overrides.clear()


async def _user(db: AsyncSession, name: str, campaign: Campaign | None, role=None):
    u = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name}-{uuid.uuid4().hex[:6]}@test.example",
    )
    db.add(u)
    await db.flush()
    if campaign is not None:
        db.add(
            CampaignMember(
                campaign_id=campaign.id, user_id=u.id, role=role or MemberRole.player
            )
        )
        await db.flush()
    return u


async def _session(db, campaign, gm, *, approved_ago: timedelta | None = None):
    s = Session(
        campaign_id=campaign.id,
        title="Night",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        summary="A summary.",
        content_approved_at=(NOW - approved_ago) if approved_ago is not None else None,
    )
    db.add(s)
    await db.flush()
    return s


async def _highlight(
    db, session, text="A line.", approved=True, kind=HighlightKind.quote
):
    h = SessionHighlight(
        session_id=session.id,
        campaign_id=session.campaign_id,
        kind=kind,
        speaker="Alice" if kind == HighlightKind.quote else None,
        text=text,
        approved=approved,
    )
    db.add(h)
    await db.flush()
    return h


def _url(session, tail=""):
    return f"/api/sessions/{session.id}/line-of-the-night{tail}"


@pytest.fixture
def vote_campaign(campaign):
    campaign.line_of_the_night_mode = "vote"
    return campaign


# ── GM mode ─────────────────────────────────────────────────────────────────────


async def test_the_default_is_the_gm(campaign: Campaign):
    assert campaign.line_of_the_night_mode == "gm"


async def test_gm_marks_moves_and_clears_one(acting, db, campaign, gm_user):
    s = await _session(db, campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s, "First.")
    b = await _highlight(db, s, "Second.")
    client = acting(gm_user)

    r = await client.put(_url(s), json={"highlight_id": str(a.id)})
    assert r.status_code == 200
    assert r.json()["best_highlight_id"] == str(a.id)
    assert r.json()["state"] == "gm" and r.json()["can_pick"] is True

    r = await client.put(_url(s), json={"highlight_id": str(b.id)})
    assert r.json()["best_highlight_id"] == str(b.id)
    await db.refresh(s)
    assert s.best_highlight_id == b.id  # one column: moved, not added

    listed = (await client.get(f"/api/sessions/{s.id}/highlights")).json()
    assert [h["is_best"] for h in listed if h["id"] == str(a.id)] == [False]
    assert [h["is_best"] for h in listed if h["id"] == str(b.id)] == [True]

    r = await client.put(_url(s), json={"highlight_id": None})
    assert r.json()["best_highlight_id"] is None
    await db.refresh(s)
    assert s.best_highlight_id is None


async def test_the_gm_may_pick_a_draft_before_approving(acting, db, campaign, gm_user):
    """#1530: in GM mode the line is chosen before approval, so the post that
    approval sends can carry it."""
    s = await _session(db, campaign, gm_user)  # not approved
    draft = await _highlight(db, s, "Draft.", approved=False)
    r = await acting(gm_user).put(_url(s), json={"highlight_id": str(draft.id)})
    assert r.status_code == 200, r.text
    assert r.json()["best_highlight_id"] == str(draft.id)
    await db.refresh(s)
    assert s.best_highlight_id == draft.id


async def test_players_learn_a_pre_approval_pick_only_on_approval(
    acting, db, campaign_with_player, gm_user, player_user
):
    s = await _session(db, campaign_with_player, gm_user)  # not approved
    draft = await _highlight(db, s, "Draft.", approved=False)
    assert (
        await acting(gm_user).put(_url(s), json={"highlight_id": str(draft.id)})
    ).status_code == 200
    r = await acting(player_user).get(_url(s))
    assert r.status_code == 200 and r.json()["best_highlight_id"] is None
    # The GM still sees their own pick.
    r = await acting(gm_user).get(_url(s))
    assert r.json()["best_highlight_id"] == str(draft.id)


async def test_a_vote_winner_is_never_a_draft(acting, db, vote_campaign, gm_user):
    """Where the table votes, the GM's fallback pick is from what the table saw."""
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=4))
    draft = await _highlight(db, s, "Draft.", approved=False)
    r = await acting(gm_user).put(_url(s), json={"highlight_id": str(draft.id)})
    assert r.status_code == 409
    assert "detail" in r.json()


async def test_approval_posts_the_line_picked_from_a_draft(
    acting, db, campaign, gm_user
):
    """#1530 end to end: pick a draft quote, approve, and the one Discord post
    names it as the line of the night rather than the first quote."""
    from unittest.mock import AsyncMock, patch

    campaign.guild_id = "guild-1530"
    campaign.notification_channel_id = "channel-1530"
    campaign.highlights_in_discord = True
    s = await _session(db, campaign, gm_user)
    s.summary = "The bears took the honey."
    await _highlight(db, s, "First, but not best.", approved=False)
    best = await _highlight(db, s, "Best of the night.", approved=False)
    await db.flush()
    gm = acting(gm_user)
    assert (
        await gm.put(_url(s), json={"highlight_id": str(best.id)})
    ).status_code == 200
    with (
        patch(
            "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
        ) as publish,
        patch("app.tasks.reminder_tasks.generate_lore_proposals"),
    ):
        r = await gm.post(f"/api/sessions/{s.id}/approve")
    assert r.status_code == 200, r.text
    posts = [c.args[0] for c in publish.call_args_list]
    approved = [p for p in posts if p["event_type"] == "session_summary_approved"]
    assert len(approved) == 1
    quote = approved[0]["extra"]["top_quote"]
    assert quote["text"] == "Best of the night."
    assert quote["is_best"] is True


async def test_a_highlight_of_another_session_is_not_found(
    acting, db, campaign, gm_user
):
    s = await _session(db, campaign, gm_user)
    other = await _session(db, campaign, gm_user)
    h = await _highlight(db, other)
    r = await acting(gm_user).put(_url(s), json={"highlight_id": str(h.id)})
    assert r.status_code == 404


async def test_a_player_cannot_pick_or_close(
    acting, db, campaign_with_player, gm_user, player_user
):
    s = await _session(
        db, campaign_with_player, gm_user, approved_ago=timedelta(hours=1)
    )
    h = await _highlight(db, s)
    client = acting(player_user)
    assert (
        await client.put(_url(s), json={"highlight_id": str(h.id)})
    ).status_code == 403
    assert (await client.post(_url(s, "/close"))).status_code == 403
    r = await client.get(_url(s))
    assert r.status_code == 200 and r.json()["can_pick"] is False


async def test_a_non_member_sees_nothing(acting, db, campaign, gm_user):
    s = await _session(db, campaign, gm_user, approved_ago=timedelta(hours=1))
    h = await _highlight(db, s)
    stranger = await _user(db, "stranger", None)
    client = acting(stranger)
    assert (await client.get(_url(s))).status_code == 403
    assert (
        await client.put(_url(s, "/vote"), json={"highlight_id": str(h.id)})
    ).status_code == 403


async def test_players_see_the_gms_pick(
    acting, db, campaign_with_player, gm_user, player_user
):
    s = await _session(
        db, campaign_with_player, gm_user, approved_ago=timedelta(hours=1)
    )
    h = await _highlight(db, s)
    s.best_highlight_id = h.id
    await db.flush()
    r = await acting(player_user).get(_url(s))
    assert r.json()["best_highlight_id"] == str(h.id)
    assert r.json()["can_vote"] is False
    # Nobody can vote in the GM's mode.
    r = await acting(player_user).put(
        _url(s, "/vote"), json={"highlight_id": str(h.id)}
    )
    assert r.status_code == 409


async def test_deleting_the_chosen_highlight_clears_the_line(
    acting, db, campaign, gm_user
):
    s = await _session(db, campaign, gm_user, approved_ago=timedelta(hours=1))
    h = await _highlight(db, s)
    client = acting(gm_user)
    await client.put(_url(s), json={"highlight_id": str(h.id)})
    assert (
        await client.delete(f"/api/sessions/{s.id}/highlights/{h.id}")
    ).status_code == 204
    await db.refresh(s)
    assert s.best_highlight_id is None


# ── Voting ──────────────────────────────────────────────────────────────────────


async def test_voting_is_not_open_before_the_summary_is_approved(
    acting, db, vote_campaign, gm_user
):
    s = await _session(db, vote_campaign, gm_user)  # not approved
    h = await _highlight(db, s)
    client = acting(gm_user)
    r = await client.get(_url(s))
    assert r.json()["state"] == "waiting" and r.json()["can_vote"] is False
    assert r.json()["closes_at"] is None
    r = await client.put(_url(s, "/vote"), json={"highlight_id": str(h.id)})
    assert r.status_code == 409


async def test_approving_opens_voting_for_three_days(
    acting, db, vote_campaign, gm_user, monkeypatch
):
    s = await _session(db, vote_campaign, gm_user)
    await _highlight(db, s)
    client = acting(gm_user)
    # The approval route does the rest of approving; keep it away from the
    # network and the worker.
    monkeypatch.setattr(
        "app.routers.sessions.enqueue", lambda *a, **k: None, raising=False
    )
    r = await client.post(f"/api/sessions/{s.id}/approve")
    assert r.status_code == 200, r.text
    r = await client.get(_url(s))
    body = r.json()
    assert body["state"] == "open" and body["can_vote"] is True
    opened = datetime.fromisoformat(body["closes_at"]) - timedelta(days=3)
    assert abs((opened - datetime.now(timezone.utc)).total_seconds()) < 120


async def test_every_member_votes_once_gm_included_and_can_change(
    acting, db, vote_campaign, gm_user
):
    p1 = await _user(db, "p1", vote_campaign)
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=2))
    a = await _highlight(db, s, "A.")
    b = await _highlight(db, s, "B.")

    r = await acting(p1).put(_url(s, "/vote"), json={"highlight_id": str(a.id)})
    assert r.status_code == 200 and r.json()["my_vote_highlight_id"] == str(a.id)
    r = await acting(p1).put(_url(s, "/vote"), json={"highlight_id": str(b.id)})
    assert r.json()["my_vote_highlight_id"] == str(b.id)
    r = await acting(gm_user).put(_url(s, "/vote"), json={"highlight_id": str(b.id)})
    assert r.status_code == 200

    votes = (await db.execute(select(LineOfTheNightVote))).scalars().all()
    assert len(votes) == 2  # one per voter
    assert {v.voter_id for v in votes} == {p1.id, gm_user.id}

    r = await acting(p1).delete(_url(s, "/vote"))
    assert r.json()["my_vote_highlight_id"] is None
    assert len((await db.execute(select(LineOfTheNightVote))).scalars().all()) == 1


async def test_only_approved_highlights_can_be_voted_on(
    acting, db, vote_campaign, gm_user
):
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=1))
    draft = await _highlight(db, s, approved=False)
    r = await acting(gm_user).put(
        _url(s, "/vote"), json={"highlight_id": str(draft.id)}
    )
    assert r.status_code == 409


async def test_counts_and_winner_are_hidden_while_open(
    acting, db, vote_campaign, gm_user, player_user
):
    db.add(
        CampaignMember(
            campaign_id=vote_campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s)
    await acting(player_user).put(_url(s, "/vote"), json={"highlight_id": str(a.id)})
    for who in (player_user, gm_user):
        body = (await acting(who).get(_url(s))).json()
        assert body["vote_counts"] is None and body["total_votes"] is None
        assert body["best_highlight_id"] is None
        listed = (await acting(who).get(f"/api/sessions/{s.id}/highlights")).json()
        assert not any(h["is_best"] for h in listed)


async def test_the_window_ends_three_days_after_approval(
    acting, db, vote_campaign, gm_user
):
    inside = await _session(
        db, vote_campaign, gm_user, approved_ago=timedelta(days=2, hours=23)
    )
    outside = await _session(
        db, vote_campaign, gm_user, approved_ago=timedelta(days=3, minutes=1)
    )
    h_in = await _highlight(db, inside)
    h_out = await _highlight(db, outside)
    client = acting(gm_user)
    assert (await client.get(_url(inside))).json()["state"] == "open"
    assert (await client.get(_url(outside))).json()["state"] == "closed"
    assert (
        await client.put(_url(inside, "/vote"), json={"highlight_id": str(h_in.id)})
    ).status_code == 200
    assert (
        await client.put(_url(outside, "/vote"), json={"highlight_id": str(h_out.id)})
    ).status_code == 409


async def test_most_votes_wins_once_closed_and_counts_show(
    acting, db, vote_campaign, gm_user
):
    p1 = await _user(db, "p1", vote_campaign)
    p2 = await _user(db, "p2", vote_campaign)
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s, "A.")
    b = await _highlight(db, s, "B.")
    for who, pick in ((p1, b), (p2, b), (gm_user, a)):
        await acting(who).put(_url(s, "/vote"), json={"highlight_id": str(pick.id)})

    r = await acting(gm_user).post(_url(s, "/close"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "closed"
    assert body["best_highlight_id"] == str(b.id)
    assert body["vote_counts"] == {str(a.id): 1, str(b.id): 2}
    assert body["total_votes"] == 3
    await db.refresh(s)
    assert s.best_highlight_id == b.id and s.line_vote_closed_at is not None

    # Players read the same.
    body = (await acting(p1).get(_url(s))).json()
    assert body["best_highlight_id"] == str(b.id) and body["needs_gm_pick"] is False
    listed = (await acting(p1).get(f"/api/sessions/{s.id}/highlights")).json()
    assert [h["id"] for h in listed if h["is_best"]] == [str(b.id)]
    # Voting is over.
    r = await acting(p1).put(_url(s, "/vote"), json={"highlight_id": str(a.id)})
    assert r.status_code == 409
    # And it cannot be closed twice.
    assert (await acting(gm_user).post(_url(s, "/close"))).status_code == 409


async def test_a_tie_falls_to_the_gm_who_can_then_pick(
    acting, db, vote_campaign, gm_user
):
    p1 = await _user(db, "p1", vote_campaign)
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s, "A.")
    b = await _highlight(db, s, "B.")
    await acting(p1).put(_url(s, "/vote"), json={"highlight_id": str(a.id)})
    await acting(gm_user).put(_url(s, "/vote"), json={"highlight_id": str(b.id)})
    # While open the GM may not override the table.
    r = await acting(gm_user).put(_url(s), json={"highlight_id": str(a.id)})
    assert r.status_code == 409

    body = (await acting(gm_user).post(_url(s, "/close"))).json()
    assert body["best_highlight_id"] is None
    assert body["needs_gm_pick"] is True and body["can_pick"] is True
    assert (await acting(p1).get(_url(s))).json()["needs_gm_pick"] is False

    r = await acting(gm_user).put(_url(s), json={"highlight_id": str(b.id)})
    assert r.json()["best_highlight_id"] == str(b.id)
    assert r.json()["needs_gm_pick"] is False


async def test_no_votes_falls_to_the_gm(acting, db, vote_campaign, gm_user):
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=4))
    await _highlight(db, s)
    body = (await acting(gm_user).get(_url(s))).json()
    assert body["state"] == "closed"
    assert body["best_highlight_id"] is None and body["needs_gm_pick"] is True
    assert body["total_votes"] == 0


async def test_a_get_shows_the_winner_before_the_sweep_has_stored_it(
    acting, db, vote_campaign, gm_user
):
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=4))
    a = await _highlight(db, s)
    db.add(LineOfTheNightVote(session_id=s.id, highlight_id=a.id, voter_id=gm_user.id))
    await db.flush()
    body = (await acting(gm_user).get(_url(s))).json()
    assert body["best_highlight_id"] == str(a.id)
    await db.refresh(s)
    assert s.best_highlight_id is None  # the GET wrote nothing


async def test_the_sweep_closes_ended_votes_and_is_idempotent(
    acting, db, vote_campaign, gm_user, monkeypatch
):
    ended = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=5))
    open_ = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=1))
    a = await _highlight(db, ended)
    await _highlight(db, open_)
    db.add(
        LineOfTheNightVote(session_id=ended.id, highlight_id=a.id, voter_id=gm_user.id)
    )
    await db.flush()

    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr("app.database.task_session", lambda: _Ctx())
    assert await reminder_tasks._close_line_of_the_night_votes_async() == 1
    await db.refresh(ended)
    await db.refresh(open_)
    assert ended.best_highlight_id == a.id and ended.line_vote_closed_at is not None
    assert open_.line_vote_closed_at is None
    stamped = ended.line_vote_closed_at
    # A second run finds nothing to do and changes nothing.
    assert await reminder_tasks._close_line_of_the_night_votes_async() == 0
    await db.refresh(ended)
    assert ended.line_vote_closed_at == stamped and ended.best_highlight_id == a.id


async def test_withdrawing_the_approval_reopens_voting_next_time(
    acting, db, vote_campaign, gm_user
):
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(days=4))
    a = await _highlight(db, s)
    s.best_highlight_id = a.id
    await db.flush()
    client = acting(gm_user)
    assert (await client.post(f"/api/sessions/{s.id}/unapprove")).status_code == 200
    await db.refresh(s)
    assert s.best_highlight_id is None and s.line_vote_closed_at is None
    assert (await client.get(_url(s))).json()["state"] == "waiting"


# ── The setting ─────────────────────────────────────────────────────────────────


async def test_the_gm_sets_the_mode_and_a_bad_one_is_refused(acting, campaign, gm_user):
    client = acting(gm_user)
    r = await client.patch(
        f"/api/campaigns/{campaign.id}", json={"line_of_the_night_mode": "vote"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["line_of_the_night_mode"] == "vote"
    for bad in ("table", None):
        r = await client.patch(
            f"/api/campaigns/{campaign.id}", json={"line_of_the_night_mode": bad}
        )
        assert r.status_code == 422


async def test_a_player_cannot_set_the_mode(acting, campaign_with_player, player_user):
    r = await acting(player_user).patch(
        f"/api/campaigns/{campaign_with_player.id}",
        json={"line_of_the_night_mode": "vote"},
    )
    assert r.status_code == 403


async def test_switching_to_vote_leaves_an_approved_session_with_the_gms_pick(
    acting, db, campaign, gm_user
):
    old = await _session(db, campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, old, "Picked.")
    await _highlight(db, old, "Other.")
    old.best_highlight_id = a.id
    unapproved = await _session(db, campaign, gm_user)
    await db.flush()
    client = acting(gm_user)

    r = await client.patch(
        f"/api/campaigns/{campaign.id}", json={"line_of_the_night_mode": "vote"}
    )
    assert r.status_code == 200, r.text

    body = (await client.get(_url(old))).json()
    assert body["state"] == "gm" and body["can_vote"] is False
    assert body["best_highlight_id"] == str(a.id)
    assert body["closes_at"] is None and body["can_pick"] is True
    # A session not yet approved at the switch is voted on once it is.
    assert (await client.get(_url(unapproved))).json()["state"] == "waiting"
    assert (
        await client.post(f"/api/sessions/{unapproved.id}/approve")
    ).status_code in (
        200,
        204,
    )
    assert (await client.get(_url(unapproved))).json()["state"] == "open"


async def test_switching_back_to_gm_keeps_the_votes_already_cast(
    acting, db, vote_campaign, gm_user
):
    s = await _session(db, vote_campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s)
    db.add(LineOfTheNightVote(session_id=s.id, highlight_id=a.id, voter_id=gm_user.id))
    await db.flush()
    client = acting(gm_user)
    assert (await client.get(_url(s))).json()["state"] == "open"

    for mode in ("gm", "vote"):
        r = await client.patch(
            f"/api/campaigns/{vote_campaign.id}", json={"line_of_the_night_mode": mode}
        )
        assert r.status_code == 200, r.text
    votes = (
        await db.scalars(
            select(LineOfTheNightVote).where(LineOfTheNightVote.session_id == s.id)
        )
    ).all()
    assert len(votes) == 1


# ── The quote board ─────────────────────────────────────────────────────────────


async def test_the_quote_board_marks_the_line_and_can_filter_to_it(
    acting, db, campaign, gm_user
):
    s = await _session(db, campaign, gm_user, approved_ago=timedelta(hours=1))
    a = await _highlight(db, s, "A.")
    await _highlight(db, s, "B.")
    s.best_highlight_id = a.id
    await db.flush()
    client = acting(gm_user)
    board = (await client.get(f"/api/campaigns/{campaign.id}/highlights")).json()
    assert {h["text"]: h["is_best"] for h in board} == {"A.": True, "B.": False}
    only = (
        await client.get(f"/api/campaigns/{campaign.id}/highlights?best_only=true")
    ).json()
    assert [h["text"] for h in only] == ["A."]


# ── Export and import ───────────────────────────────────────────────────────────


async def test_export_carries_the_line_and_the_setting_and_import_restores_them(
    acting, db, campaign, gm_user
):
    campaign.line_of_the_night_mode = "vote"
    s = await _session(db, campaign, gm_user, approved_ago=timedelta(days=4))
    a = await _highlight(db, s, "Said at the table.")
    s.best_highlight_id = a.id
    await db.flush()
    client = acting(gm_user)

    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    data = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("data.json"))
    assert data["campaign"]["line_of_the_night_mode"] == "vote"
    line = data["sessions"][0]["line_of_the_night"]
    assert line["text"] == "Said at the table." and line["speaker"] == "Alice"
    assert str(a.id) not in json.dumps(data)  # by words, never by id

    resp = import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", resp.content, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_id = uuid.UUID(resp.json()["id"])
    new = await db.get(Campaign, new_id)
    assert new.line_of_the_night_mode == "vote"
    imported = (
        await db.execute(select(Session).where(Session.campaign_id == new_id))
    ).scalar_one()
    best = await db.get(SessionHighlight, imported.best_highlight_id)
    assert best.text == "Said at the table." and best.campaign_id == new_id
    # Imported words wait for this campaign's GM, whoever approved them there.
    assert best.approved is False and imported.content_approved_at is None


async def test_import_accepts_a_file_without_the_line_or_the_setting(
    acting, db, campaign, gm_user
):
    await _session(db, campaign, gm_user)
    client = acting(gm_user)
    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(z.read("data.json"))
    del data["campaign"]["line_of_the_night_mode"]
    for s in data["sessions"]:
        s.pop("line_of_the_night", None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zo:
        for name in z.namelist():
            zo.writestr(name, json.dumps(data) if name == "data.json" else z.read(name))
    resp = import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", out.getvalue(), "application/zip")},
        )
    )
    assert resp.status_code == 201
    new = await db.get(Campaign, uuid.UUID(resp.json()["id"]))
    assert new.line_of_the_night_mode == "gm"


# ── The bot's chime switch (#1502) ──────────────────────────────────────────────


async def test_the_chime_is_on_by_default_a_gm_turns_it_off_a_player_cannot(
    acting, campaign_with_player, gm_user, player_user
):
    campaign = campaign_with_player
    assert campaign.recording_chime is True
    r = await acting(player_user).patch(
        f"/api/campaigns/{campaign.id}", json={"recording_chime": False}
    )
    assert r.status_code == 403
    r = await acting(gm_user).patch(
        f"/api/campaigns/{campaign.id}", json={"recording_chime": False}
    )
    assert r.status_code == 200, r.text
    assert r.json()["recording_chime"] is False


async def test_the_chime_travels_in_an_export_and_an_older_file_imports_as_on(
    acting, db, campaign, gm_user
):
    campaign.recording_chime = False
    await db.flush()
    client = acting(gm_user)
    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(z.read("data.json"))
    assert data["campaign"]["recording_chime"] is False

    async def _import(payload: bytes) -> Campaign:
        r = import_answer(
            await client.post(
                "/api/campaigns/import",
                files={"file": ("export.zip", payload, "application/zip")},
            )
        )
        assert r.status_code == 201
        return await db.get(Campaign, uuid.UUID(r.json()["id"]))

    assert (await _import(resp.content)).recording_chime is False

    # An older file carries neither the key nor the settings block.
    del data["campaign"]["recording_chime"], data["campaign"]["setup_settings"]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zo:
        for name in z.namelist():
            zo.writestr(name, json.dumps(data) if name == "data.json" else z.read(name))
    assert (await _import(out.getvalue())).recording_chime is True
