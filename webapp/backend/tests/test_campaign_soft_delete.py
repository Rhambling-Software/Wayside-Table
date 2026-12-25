"""Deleting a campaign no longer destroys everything under it (#405).

`delete_campaign` was `db.delete(campaign)` and a commit, and 17 tables cascade
from `campaigns.id`. Every session, transcript, summary, wiki entry, note, NPC
and ledger row a group had built over months went in one statement, behind one
native `confirm()`, available to any GM on the campaign rather than only its
creator.

The gate is shaped differently from the wiki trash (#408). A lore entry is only
ever reached by selecting one, so filtering each read works. A campaign has
children that are routinely selected without the query mentioning `Campaign` at
all, so the suppression lives at the four authorisation dependencies every
campaign- and session-scoped route passes through, plus explicit filters on the
four doors that do not take a session cookie: the public analytics link, the
bot's guild lookup, the invite-code join, and the scheduled tasks.

That makes the interesting tests the ones that prove each *door* is shut, not
one test for the flag — so there is a test per door here.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import dependencies
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignInvite
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session
from app.models.user import User
from app.services import audit_service, campaign_service
from app.tasks.reminder_tasks import _purge_trashed_campaigns_async
from tests.test_retention_cap import _cleanup, _seed_campaign

# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


async def _trash(db, campaign: Campaign, *, days_ago: float = 0.0) -> Campaign:
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    await db.flush()
    return campaign


async def _lore(db, campaign: Campaign, title: str = "The Sunken Vault") -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title=title,
        body="Beneath the harbour.",
    )
    db.add(entry)
    await db.flush()
    return entry


# ── Delete keeps the campaign and everything under it ─────────────────────────


async def test_deleting_a_campaign_keeps_its_sessions_and_wiki(
    gm_client: AsyncClient, db, campaign: Campaign, confirmed_session: Session
):
    """The whole point: the cascade used to take all of this in one statement."""
    entry = await _lore(db, campaign)
    session_id = confirmed_session.id
    entry_id = entry.id
    await db.commit()

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}", params={"confirm_name": campaign.name}
    )
    assert resp.status_code == 204

    await db.refresh(campaign)
    assert campaign.deleted_at is not None
    # Children still there. Under the old cascade both of these were gone.
    assert await db.scalar(select(Session).where(Session.id == session_id)) is not None
    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == entry_id))


async def test_delete_records_who_did_it(
    gm_client: AsyncClient, db, campaign: Campaign, gm_user: User
):
    await gm_client.delete(
        f"/api/campaigns/{campaign.id}", params={"confirm_name": campaign.name}
    )
    await db.refresh(campaign)
    assert campaign.deleted_by_id == gm_user.id


async def test_a_second_delete_does_not_restart_the_countdown(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """A double-submit must not buy the row another full grace period."""
    await _trash(db, campaign, days_ago=20)
    await db.commit()
    original = campaign.deleted_at

    await campaign_service.delete_campaign(db, campaign)

    await db.refresh(campaign)
    assert campaign.deleted_at == original


# ── The typed-name confirmation ───────────────────────────────────────────────


async def test_delete_requires_the_campaign_name(
    gm_client: AsyncClient, db, campaign: Campaign
):
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}", params={"confirm_name": "not the name"}
    )
    assert resp.status_code == 400

    await db.refresh(campaign)
    assert campaign.deleted_at is None


async def test_delete_confirmation_is_case_sensitive(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """A name differing only by case means the GM is looking at another campaign."""
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}",
        params={"confirm_name": campaign.name.swapcase()},
    )
    assert resp.status_code == 400

    await db.refresh(campaign)
    assert campaign.deleted_at is None


async def test_delete_confirmation_ignores_surrounding_whitespace(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Trailing space from a paste is not the mistake being guarded against."""
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}",
        params={"confirm_name": f"  {campaign.name} "},
    )
    assert resp.status_code == 204


# ── Door 1: the authenticated HTTP surface (the dependency gate) ──────────────


async def test_a_trashed_campaign_is_gone_from_its_own_detail_route(
    gm_client: AsyncClient, db, campaign: Campaign
):
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 404


async def test_a_trashed_campaigns_member_list_is_gone(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Isolates `require_campaign_member` — nothing else here would 404.

    The detail route above is defended twice (the gate, and `get_campaign`
    filtering), so it cannot tell which one is working. This route reads
    `campaign_members` and never selects a `Campaign` at all, which is exactly
    the shape per-read filtering would have missed: only the gate stops it.
    """
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/members")
    assert resp.status_code == 404


async def test_a_trashed_campaign_is_gone_from_a_gm_only_route(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """`require_gm`, the other half of the gate — the GM is still a member."""
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 404


async def test_a_trashed_campaigns_sessions_are_gone_too(
    gm_client: AsyncClient, db, campaign: Campaign, confirmed_session: Session
):
    """Session-scoped routes resolve the campaign from the session, and gate on it.

    This is the case per-read filtering would have missed: nothing in this
    request path mentions `Campaign` until the dependency does.
    """
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    assert resp.status_code == 404


async def test_a_trashed_campaign_leaves_the_dashboard(
    gm_client: AsyncClient, db, campaign: Campaign, gm_user: User
):
    """Seeds a live campaign too, so dropping the filter actually changes something."""
    live = Campaign(name="Still Running", owner_id=gm_user.id)
    db.add(live)
    await db.flush()
    db.add(CampaignMember(campaign_id=live.id, user_id=gm_user.id, role=MemberRole.gm))
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    names = {c["name"] for c in resp.json()}
    assert "Still Running" in names
    assert campaign.name not in names


# ── Door 2: the invite code ───────────────────────────────────────────────────


async def test_a_trashed_campaigns_invite_code_stops_working(
    player_client: AsyncClient, db, campaign: Campaign
):
    db.add(CampaignInvite(campaign_id=campaign.id, code="trashed-invite"))
    await _trash(db, campaign)
    await db.commit()

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "trashed-invite"}
    )
    unknown = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "never-issued"}
    )
    assert resp.status_code == 400
    # Says the same thing an unknown code says — "this campaign was deleted"
    # would tell a stranger holding an old link that it once existed.
    assert resp.json() == unknown.json()


# ── Door 3: the unauthenticated public analytics link ─────────────────────────


async def test_a_trashed_campaigns_public_analytics_link_stops_working(
    anon_client: AsyncClient, db, campaign: Campaign
):
    """No session cookie here, so the dependency gate never runs."""
    campaign.analytics_share_token = "share-me-not"
    await _trash(db, campaign)
    await db.commit()

    resp = await anon_client.get("/public/analytics/share-me-not")
    assert resp.status_code == 404


# ── Door 4: the bot ───────────────────────────────────────────────────────────


async def test_the_bot_cannot_resolve_a_trashed_campaigns_guild(
    bot_client: AsyncClient, db, campaign: Campaign
):
    """The bot authenticates with X-Bot-Key, so it never passes the gate either."""
    campaign.guild_id = "9876543210"
    await _trash(db, campaign)
    await db.commit()

    resp = await bot_client.get("/api/bot/guilds/9876543210/gms")
    assert resp.status_code == 404


# ── Door 5: the scheduled tasks ───────────────────────────────────────────────


async def test_tasks_resolve_a_trashed_campaign_as_absent(db, campaign: Campaign):
    """`get_live_campaign` is what makes the tasks' existing skip path fire.

    Every Beat task that fans out over sessions already does
    `if not campaign: continue`; this is what puts a trashed campaign into it,
    so its GM stops getting Discord pings for a campaign they deleted.
    """
    assert await campaign_service.get_live_campaign(db, campaign.id) is not None

    await _trash(db, campaign)
    await db.flush()

    assert await campaign_service.get_live_campaign(db, campaign.id) is None


@pytest.mark.parametrize(
    "gate, kwarg",
    [
        (dependencies.require_campaign_member, "campaign_id"),
        (dependencies.require_gm, "campaign_id"),
        (dependencies.require_owner, "campaign_id"),
        (dependencies.require_owner_or_admin, "campaign_id"),
        (dependencies.require_membership_manager, "campaign_id"),
        (dependencies.get_session_for_member, "session_id"),
        (dependencies.get_session_for_gm, "session_id"),
    ],
    ids=lambda v: getattr(v, "__name__", v),
)
async def test_every_campaign_gate_refuses_a_trashed_campaign(
    db, campaign, confirmed_session, gm_user, gate, kwarg
):
    """#1600: one unguarded dependency leaves a deleted campaign editable."""
    ids = {"campaign_id": campaign.id, "session_id": confirmed_session.id}
    call = {kwarg: ids[kwarg], "current_user": gm_user, "db": db}
    assert await gate(**call)

    await _trash(db, campaign)

    with pytest.raises(HTTPException) as refused:
        await gate(**call)
    assert refused.value.status_code == 404


# ── The trash view and restore ────────────────────────────────────────────────


async def test_the_trash_lists_the_campaign_with_a_purge_date(
    gm_client: AsyncClient, db, campaign: Campaign, gm_user: User
):
    """Seeds a live campaign too — otherwise 'the trash' and 'everything' agree.

    That is the mistake #408's trash-list test made and only caught on mutation:
    with a single trashed row, dropping the filter changes nothing and the test
    passes for the wrong reason.
    """
    live = Campaign(name="Not Deleted", owner_id=gm_user.id)
    db.add(live)
    await db.flush()
    db.add(CampaignMember(campaign_id=live.id, user_id=gm_user.id, role=MemberRole.gm))
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.get("/api/campaigns/trash/mine")
    assert resp.status_code == 200
    body = resp.json()

    names = {c["name"] for c in body}
    assert campaign.name in names
    assert "Not Deleted" not in names

    row = next(c for c in body if c["name"] == campaign.name)
    assert row["purge_at"] is not None
    assert row["deleted_at"] is not None


async def test_the_trash_does_not_leak_other_peoples_campaigns(
    player_client: AsyncClient, db, campaign: Campaign
):
    """The rows are still there, so an unscoped query would hand these out."""
    await _trash(db, campaign)
    await db.commit()

    resp = await player_client.get("/api/campaigns/trash/mine")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_restoring_brings_the_campaign_back_intact(
    gm_client: AsyncClient, db, campaign: Campaign, confirmed_session: Session
):
    entry = await _lore(db, campaign)
    entry_id = entry.id
    session_id = confirmed_session.id
    await _trash(db, campaign, days_ago=5)
    await db.commit()

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/undelete")
    assert resp.status_code == 200

    await db.refresh(campaign)
    assert campaign.deleted_at is None
    assert campaign.deleted_by_id is None

    # Reachable again through the gate that was 404ing a moment ago.
    assert (await gm_client.get(f"/api/campaigns/{campaign.id}")).status_code == 200
    assert await db.scalar(select(Session).where(Session.id == session_id))
    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == entry_id))


async def test_restoring_keeps_the_archive_state_the_gm_chose(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Archive and delete are different states; restoring must not conflate them."""
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await _trash(db, campaign)
    await db.commit()

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/undelete")
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is True


async def test_restoring_a_live_campaign_is_a_conflict(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/undelete")
    assert resp.status_code == 409


async def test_only_a_gm_can_restore(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    await _trash(db, campaign_with_player)
    await db.commit()

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/undelete"
    )
    assert resp.status_code == 403


# ── The purge ─────────────────────────────────────────────────────────────────


async def test_the_purge_leaves_a_campaign_still_inside_its_grace(
    db, campaign: Campaign, same_task_session
):
    await _trash(db, campaign, days_ago=3)
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 0
    assert await db.scalar(select(Campaign).where(Campaign.id == campaign.id))


async def test_the_purge_never_touches_a_live_campaign(
    db, campaign: Campaign, same_task_session
):
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    assert counts["considered"] == 0
    assert counts["purged"] == 0
    assert await db.scalar(select(Campaign).where(Campaign.id == campaign.id))


async def test_the_purge_deletes_a_campaign_past_its_grace(
    db, campaign: Campaign, confirmed_session: Session, same_task_session
):
    """And only now does the cascade that used to be inline actually run."""
    entry = await _lore(db, campaign)
    entry_id = entry.id
    session_id = confirmed_session.id
    campaign_id = campaign.id
    await _trash(db, campaign, days_ago=45)
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 1
    assert await db.scalar(select(Campaign).where(Campaign.id == campaign_id)) is None
    # The cascade the grace period was deferring.
    assert await db.scalar(select(Session).where(Session.id == session_id)) is None
    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == entry_id)) is None


async def test_the_purge_takes_only_the_campaign_that_is_due(
    db, campaign: Campaign, gm_user: User, media_root, same_task_session
):
    """#1600: one due campaign must not take the rest of the trash with it."""
    waiting = Campaign(name="Still Waiting", owner_id=gm_user.id)
    db.add(waiting)
    await db.flush()
    await _trash(db, campaign, days_ago=45)
    await _trash(db, waiting, days_ago=3)
    due_id, waiting_id = campaign.id, waiting.id
    files = {
        cid: media_root / "private" / "campaigns" / str(cid) / "a.pdf"
        for cid in (due_id, waiting_id)
    }
    for path in files.values():
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x")
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 1
    assert not files[due_id].exists()
    assert files[waiting_id].exists()
    assert await db.scalar(select(Campaign.id).where(Campaign.id == waiting_id))


@pytest.fixture
async def due_on_disk(engine, media_root):
    """A due campaign really committed, with a file, for what another
    connection sees of the purge."""
    async with AsyncSessionLocal() as db:
        user, campaign = await _seed_campaign(
            db, deleted_at=datetime.now(timezone.utc) - timedelta(days=45)
        )
        await db.commit()
    path = media_root / "private" / "campaigns" / str(campaign.id) / "a.pdf"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")
    yield campaign.id, path
    await _cleanup(campaign.id, user.id)
    async with AsyncSessionLocal() as db:
        await db.execute(
            sa_delete(AuditLog).where(AuditLog.event == "campaign.trash_purged")
        )
        await db.commit()


@pytest.mark.parametrize("commit_fails", [False, True])
async def test_a_campaigns_files_go_only_once_the_purge_is_saved(
    due_on_disk, monkeypatch, commit_fails
):
    """#1600: a purge that didn't save must not have lost a campaign's files."""
    campaign_id, path = due_on_disk
    if commit_fails:
        real_log, real_commit = audit_service.log_event, AsyncSession.commit
        purging = []

        async def log_event(*args, **kwargs):
            await real_log(*args, **{**kwargs, "commit": False})
            purging.append(True)

        async def commit(session):
            if purging:
                raise RuntimeError("the database went away")
            await real_commit(session)

        monkeypatch.setattr(audit_service, "log_event", log_event)
        monkeypatch.setattr(AsyncSession, "commit", commit)

    await _purge_trashed_campaigns_async()

    monkeypatch.undo()
    async with AsyncSessionLocal() as other:
        row = await other.scalar(select(Campaign.id).where(Campaign.id == campaign_id))
    assert (row is not None) is commit_fails
    assert path.exists() is commit_fails


async def test_the_purge_records_what_it_destroyed(
    db, campaign: Campaign, same_task_session
):
    """After the commit this audit row is the only record the campaign existed."""
    from app.models.audit_log import AuditLog

    name = campaign.name
    await _trash(db, campaign, days_ago=45)
    await db.commit()

    await _purge_trashed_campaigns_async()

    row = await db.scalar(
        select(AuditLog).where(AuditLog.event == "campaign.trash_purged")
    )
    assert row is not None
    assert name in row.context["campaign_names"]


async def test_the_grace_period_is_a_floor_not_a_default(
    db, campaign: Campaign, same_task_session
):
    """A stored value below the minimum is clamped up, not honoured.

    Same treatment the audio trash (#427) and the wiki trash (#408) get, and
    here for the strongest version of the reason: a purged campaign takes every
    session, transcript and wiki entry with it.
    """
    from app.services.settings_service import KEY_TRASH_RETENTION_DAYS, set_setting

    await set_setting(db, KEY_TRASH_RETENTION_DAYS, {"days": 1})
    await _trash(db, campaign, days_ago=3)
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    # 3 days > the 1 day configured, but < the 7-day floor.
    assert counts["purged"] == 0
    assert await db.scalar(select(Campaign).where(Campaign.id == campaign.id))


async def test_the_campaign_reports_the_default_trash_retention(
    gm_client: AsyncClient, campaign: Campaign
):
    """The Archive & delete page reads this rather than assuming thirty days."""
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.status_code == 200
    assert resp.json()["trash_retention_days"] == 30


async def test_the_campaign_reports_a_configured_trash_retention_floored(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """A configured value below the 7-day floor is clamped, same as the purge
    task itself honours (`test_the_grace_period_is_a_floor_not_a_default`) —
    the two must never disagree about what "the grace period" is."""
    from app.services.settings_service import KEY_TRASH_RETENTION_DAYS, set_setting

    await set_setting(db, KEY_TRASH_RETENTION_DAYS, {"days": 1})
    await db.commit()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.status_code == 200
    assert resp.json()["trash_retention_days"] == 7
