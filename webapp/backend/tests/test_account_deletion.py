"""Tests for self-service and admin account deletion (#117).

Covers the deletion cascade (``account_deletion_service.delete_user_account``),
the campaign-owner 409 gate (#644), tombstone anonymization, the DELETE endpoints and their
authz, audit logging, and local-only OIDC re-login behaviour.

All operations run in the per-test transactional ``db`` session (``commit`` is
patched to ``flush`` by conftest), so service mutations and endpoint reads share
one connection and no orphaned FK can hide behind a separate transaction.
"""

import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreRelationship,
    LoreType,
)
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.milestone import Milestone
from app.models.npc import NPC
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.session_note import NOTE_MINE, NOTE_TABLE, SessionNote
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.session_summary_version import SessionSummaryVersion
from app.models.timeslot import TimeSlot
from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating
from app.models.notification import Notification
from app.models.user import TOMBSTONE_USER_ID, User
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.vote import Availability, Vote
from app.schemas.user import UserResponse
from app.services import account_deletion_service


# ── Seed helpers ────────────────────────────────────────────────────────────────


async def _add_second_gm(db, campaign):
    other = User(
        oidc_sub=f"cogm-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Co GM",
    )
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=other.id, role=MemberRole.gm)
    )
    await db.flush()
    return other


async def _transfer_to_second_gm(db, campaign):
    """What unblocks a deletion since #644: someone else owning the campaign."""
    other = await _add_second_gm(db, campaign)
    campaign.owner_id = other.id
    await db.flush()
    return other


async def _seed_member_contributions(db, campaign, gm_user, member):
    """Give ``member`` a rich set of rows spanning delete + anonymize buckets."""
    # Vote-mode session with two slots; member votes on one.
    vote_sess = Session(
        campaign_id=campaign.id,
        title="Vote Session",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(vote_sess)
    await db.flush()
    slot = TimeSlot(
        session_id=vote_sess.id,
        proposed_time=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(slot)
    await db.flush()
    vote = Vote(time_slot_id=slot.id, user_id=member.id, availability=Availability.yes)

    # A completed session AUTHORED BY the member (created_by anonymizes).
    authored = Session(
        campaign_id=campaign.id,
        title="Authored Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=member.id,
    )
    db.add(authored)
    await db.flush()

    attendance = SessionAttendance(
        session_id=authored.id, user_id=member.id, attended=True
    )
    private_note = SessionNote(
        session_id=authored.id,
        user_id=member.id,
        content="my secret note",
        visibility=NOTE_MINE,
    )
    shared_note = SessionNote(
        session_id=authored.id,
        user_id=member.id,
        content="party-visible note",
        visibility=NOTE_TABLE,
        updated_by_id=member.id,
    )
    link = PlatformLink(
        user_id=member.id,
        platform=PlatformType.discord,
        platform_user_id=f"discord-{uuid.uuid4()}",
        verified_at=datetime.now(timezone.utc),
    )
    feedback = TranscriptFeedback(
        session_id=authored.id, user_id=member.id, rating=TranscriptRating.accurate
    )
    weekly = UserWeeklyAvailability(
        user_id=member.id,
        weekday=2,
        start_time=datetime.now(timezone.utc).time(),
        end_time=datetime.now(timezone.utc).time(),
    )
    absence = UserAbsence(
        user_id=member.id,
        start_date=datetime.now(timezone.utc).date(),
        end_date=datetime.now(timezone.utc).date(),
    )
    milestone = Milestone(
        campaign_id=campaign.id, title="Slew the dragon", created_by=member.id
    )
    loot = LootEntry(
        campaign_id=campaign.id,
        name="Sword of Testing",
        holder_user_id=member.id,
        created_by_id=member.id,
    )
    # Wiki ownership of a PC entry (anonymizes to tombstone owner).
    lore = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Thoradin",
        body="A dwarf.",
        created_by=member.id,
    )
    db.add_all(
        [
            vote,
            attendance,
            private_note,
            shared_note,
            link,
            feedback,
            weekly,
            absence,
            milestone,
            loot,
            lore,
        ]
    )
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=lore.id,
            user_id=member.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    return {
        "vote_sess": vote_sess,
        "slot": slot,
        "authored": authored,
        "lore": lore,
    }


# ── 1. Campaign-owner gate (#644) ───────────────────────────────────────────────


async def test_owner_block_service_no_mutation(db, campaign, gm_user):
    """gm_user owns `campaign` → CampaignOwnerError, and nothing mutates (#644)."""
    with pytest.raises(account_deletion_service.CampaignOwnerError) as exc_info:
        await account_deletion_service.delete_user_account(
            db, gm_user, actor_id=gm_user.id
        )
    blocking = exc_info.value.campaigns
    assert [cid for cid, _ in blocking] == [campaign.id]

    # User and their membership are untouched.
    assert await db.get(User, gm_user.id) is not None
    membership = await db.scalar(
        select(CampaignMember).where(CampaignMember.user_id == gm_user.id)
    )
    assert membership is not None
    # No tombstone was created either (gate ran before any mutation).
    assert await db.get(User, TOMBSTONE_USER_ID) is None


async def test_a_co_gm_does_not_unblock_an_owner_but_a_transfer_does(
    db, campaign, gm_user
):
    """Ownership is what blocks since #644, not being the only GM.

    Before #644 adding a second GM was the way through; now the owner still
    owns the campaign however many GMs it has, and only transferring ownership
    lets the account go.
    """
    other = await _add_second_gm(db, campaign)
    with pytest.raises(account_deletion_service.CampaignOwnerError):
        await account_deletion_service.delete_user_account(
            db, gm_user, actor_id=gm_user.id
        )

    campaign.owner_id = other.id
    await db.flush()
    counts = await account_deletion_service.delete_user_account(
        db, gm_user, actor_id=gm_user.id
    )
    assert counts["campaign_memberships"] == 1
    assert await db.get(User, gm_user.id) is None


async def test_a_sole_gm_who_is_not_the_owner_can_delete_their_account(
    db, campaign_with_player, gm_user, player_user
):
    """The dead end #644 removed: the last GM leaves, the campaign keeps its owner."""
    campaign_with_player.owner_id = player_user.id
    await db.flush()

    await account_deletion_service.delete_user_account(db, gm_user, actor_id=gm_user.id)

    assert await db.get(User, gm_user.id) is None
    gms = await db.scalar(
        select(func.count())
        .select_from(CampaignMember)
        .where(
            CampaignMember.campaign_id == campaign_with_player.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    assert gms == 0


async def test_a_trashed_campaign_still_blocks_its_owner(db, campaign, gm_user):
    """The row is still there and owner_id is RESTRICT, so the trash counts too.

    Leaving trashed campaigns out would trade a 409 naming the campaign for an
    IntegrityError halfway through the deletion.
    """
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    with pytest.raises(account_deletion_service.CampaignOwnerError) as exc_info:
        await account_deletion_service.delete_user_account(
            db, gm_user, actor_id=gm_user.id
        )
    assert [cid for cid, _ in exc_info.value.campaigns] == [campaign.id]


async def test_owner_block_endpoint_409(gm_client, db, campaign, gm_user):
    resp = await gm_client.delete("/api/me")
    assert resp.status_code == 409
    body = resp.json()
    # Same shape as the sole-GM 409 it replaced, so the frontend's list renders.
    assert "Transfer ownership" in body["detail"]
    assert body["campaigns"] == [
        {
            "id": str(campaign.id),
            "name": campaign.name,
            "other_members": 0,
            "in_trash": False,
        }
    ]
    assert body["trash_days"] >= 7
    # Still there.
    assert await db.get(User, gm_user.id) is not None


# ── 2. Cascade correctness / no orphans ─────────────────────────────────────────


async def test_cascade_repoints_and_deletes(
    db, campaign_with_player, gm_user, player_user
):
    campaign = campaign_with_player
    seeded = await _seed_member_contributions(db, campaign, gm_user, player_user)

    counts = await account_deletion_service.delete_user_account(
        db, player_user, actor_id=player_user.id
    )

    # User row gone.
    assert await db.get(User, player_user.id) is None
    tombstone = await db.get(User, TOMBSTONE_USER_ID)
    assert tombstone is not None and tombstone.is_system is True

    # Personal rows deleted.
    for model, col in [
        (PlatformLink, PlatformLink.user_id),
        (TranscriptFeedback, TranscriptFeedback.user_id),
        (UserWeeklyAvailability, UserWeeklyAvailability.user_id),
        (UserAbsence, UserAbsence.user_id),
    ]:
        assert (
            await db.scalar(
                select(func.count()).select_from(model).where(col == player_user.id)
            )
        ) == 0
    # Membership gone.
    assert (
        await db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(CampaignMember.user_id == player_user.id)
        )
    ) == 0
    # Private note deleted; shared note repointed.
    assert (
        await db.scalar(
            select(func.count())
            .select_from(SessionNote)
            .where(SessionNote.visibility == NOTE_MINE)
            .where(SessionNote.user_id == player_user.id)
        )
    ) == 0
    shared = await db.scalar(
        select(SessionNote).where(SessionNote.visibility == NOTE_TABLE)
    )
    assert shared is not None and shared.user_id == TOMBSTONE_USER_ID
    # The text stays; who saved it last is forgotten (D97).
    assert shared.content == "party-visible note"
    assert shared.updated_by_id is None

    # Historical rows repointed to the tombstone (still present).
    vote = await db.scalar(select(Vote).where(Vote.time_slot_id == seeded["slot"].id))
    assert vote is not None and vote.user_id == TOMBSTONE_USER_ID
    att = await db.scalar(select(SessionAttendance))
    assert att is not None and att.user_id == TOMBSTONE_USER_ID
    await db.refresh(seeded["authored"])
    assert seeded["authored"].created_by == TOMBSTONE_USER_ID
    owner = await db.scalar(select(LoreEntryOwner))
    assert owner is not None and owner.user_id == TOMBSTONE_USER_ID
    loot = await db.scalar(select(LootEntry))
    assert loot.holder_user_id == TOMBSTONE_USER_ID
    assert loot.created_by_id == TOMBSTONE_USER_ID
    milestone = await db.scalar(select(Milestone))
    assert milestone.created_by == TOMBSTONE_USER_ID

    assert counts["votes"] == 1
    assert counts["attendance"] == 1
    assert counts["shared_notes"] == 1
    assert counts["private_notes_deleted"] == 1
    assert counts["authored_sessions"] == 1


async def test_remaining_member_reads_after_deletion(
    gm_client, db, campaign_with_player, gm_user, player_user
):
    """A remaining GM can read votes/attendance/session/members with no orphan FK."""
    campaign = campaign_with_player
    seeded = await _seed_member_contributions(db, campaign, gm_user, player_user)
    # Capture ids as plain strings BEFORE the delete + detach, so the assertions
    # never touch (and lazily reload) ORM objects.
    vote_sess_id = str(seeded["vote_sess"].id)
    authored_id = str(seeded["authored"].id)

    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=player_user.id
    )
    # The cascade uses bulk UPDATEs (synchronize_session=False) and this test
    # shares one session with the HTTP client. Detach the identity map so the
    # client's queries re-fetch the repointed rows from the DB (a real request
    # runs its own session and reads fresh anyway).
    db.expunge_all()

    # Votes list (surfaces the repointed voter by id — no join to a missing row).
    votes_resp = await gm_client.get(f"/api/sessions/{vote_sess_id}/votes")
    assert votes_resp.status_code == 200
    assert any(v["user_id"] == str(TOMBSTONE_USER_ID) for v in votes_resp.json())

    # Attendance grid (iterates members — deleted user simply absent, no error).
    att_resp = await gm_client.get(f"/api/sessions/{authored_id}/attendance")
    assert att_resp.status_code == 200

    # Session detail: created_by resolves to the tombstone id, not a dangling FK.
    sess_resp = await gm_client.get(f"/api/sessions/{authored_id}")
    assert sess_resp.status_code == 200
    assert sess_resp.json()["created_by"] == str(TOMBSTONE_USER_ID)


# ── 3. Tombstone rendering resolves to "Deleted user" via the schema path ───────


async def test_tombstone_resolves_to_deleted_user(
    db, campaign_with_player, gm_user, player_user
):
    seeded = await _seed_member_contributions(
        db, campaign_with_player, gm_user, player_user
    )
    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=player_user.id
    )

    tombstone = await db.get(User, TOMBSTONE_USER_ID)
    # Same computed property every user-display endpoint serializes through.
    rendered = UserResponse.model_validate(tombstone)
    assert rendered.effective_display_name == "Deleted user"

    # The repointed vote/attendance/author all point at that tombstone row.
    vote = await db.scalar(select(Vote).where(Vote.time_slot_id == seeded["slot"].id))
    assert vote.user_id == tombstone.id
    await db.refresh(seeded["authored"])
    assert seeded["authored"].created_by == tombstone.id


# ── 4. Local-only OIDC re-login yields a NEW empty user ─────────────────────────


async def test_oidc_relogin_creates_new_empty_user(db, campaign, gm_user):
    """Deleting is local only: re-login with the same (sub, issuer) is a new user."""
    await _transfer_to_second_gm(db, campaign)  # unblock the owner gate (#644)
    sub, issuer = gm_user.oidc_sub, gm_user.oidc_issuer
    old_id = gm_user.id

    await account_deletion_service.delete_user_account(db, gm_user, actor_id=gm_user.id)

    # The get-or-create path the callback runs: select by (sub, issuer) → None.
    existing = await db.scalar(
        select(User).where(User.oidc_sub == sub, User.oidc_issuer == issuer)
    )
    assert existing is None

    new_user = User(oidc_sub=sub, oidc_issuer=issuer, display_name="Returning Player")
    db.add(new_user)
    await db.flush()

    assert new_user.id != old_id
    memberships = await db.scalar(
        select(func.count())
        .select_from(CampaignMember)
        .where(CampaignMember.user_id == new_user.id)
    )
    assert memberships == 0


# ── 5. Audit: exactly one user.deleted with actor + counts ──────────────────────


async def test_audit_self_service(db, campaign, gm_user):
    await _transfer_to_second_gm(db, campaign)
    await account_deletion_service.delete_user_account(db, gm_user, actor_id=gm_user.id)
    entries = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.event == "user.deleted",
                    AuditLog.target_id == str(gm_user.id),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(entries) == 1
    entry = entries[0]
    assert entry.target_type == "user"
    assert entry.actor_id == gm_user.id  # self-service actor
    assert "campaign_memberships" in entry.context


async def test_audit_admin_actor(db, campaign_with_player, admin_user, player_user):
    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=admin_user.id
    )
    entry = await db.scalar(
        select(AuditLog).where(
            AuditLog.event == "user.deleted",
            AuditLog.target_id == str(player_user.id),
        )
    )
    assert entry is not None
    assert entry.actor_id == admin_user.id  # admin actor, not self


# ── 6. Admin route authz ────────────────────────────────────────────────────────


async def test_admin_delete_success(
    admin_client, db, campaign_with_player, player_user
):
    resp = await admin_client.delete(f"/api/admin/users/{player_user.id}")
    assert resp.status_code == 204
    assert await db.get(User, player_user.id) is None


async def test_admin_delete_non_admin_forbidden(player_client, db, player_user):
    other = User(
        oidc_sub=f"victim-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Victim",
    )
    db.add(other)
    await db.flush()
    resp = await player_client.delete(f"/api/admin/users/{other.id}")
    assert resp.status_code == 403
    assert await db.get(User, other.id) is not None


async def test_admin_delete_unknown_404(admin_client):
    resp = await admin_client.delete(f"/api/admin/users/{uuid.uuid4()}")
    assert resp.status_code == 404


async def test_admin_delete_system_user_400(admin_client, db):
    # Force the tombstone row to exist so the 400 guard has something to hit.
    tombstone = User(
        id=TOMBSTONE_USER_ID,
        oidc_sub="__deleted__",
        oidc_issuer="__system__",
        display_name="Deleted user",
        is_system=True,
    )
    db.add(tombstone)
    await db.flush()
    resp = await admin_client.delete(f"/api/admin/users/{TOMBSTONE_USER_ID}")
    assert resp.status_code == 400
    assert await db.get(User, TOMBSTONE_USER_ID) is not None


async def test_admin_delete_owner_409(admin_client, db, campaign, gm_user):
    resp = await admin_client.delete(f"/api/admin/users/{gm_user.id}")
    assert resp.status_code == 409
    assert [c["id"] for c in resp.json()["campaigns"]] == [str(campaign.id)]
    assert await db.get(User, gm_user.id) is not None


async def test_the_deletion_is_committed(db, gm_user, player_user, monkeypatch):
    """The test session only flushes, so a lost commit would go unseen (#1586)."""
    user_id = player_user.id
    gone_at_commit = []

    async def commit():
        await db.flush()
        gone_at_commit.append(
            await db.scalar(select(User.id).where(User.id == user_id)) is None
        )

    monkeypatch.setattr(db, "commit", commit)

    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=user_id
    )

    assert gone_at_commit == [True]


async def test_every_authorship_column_passes_to_the_tombstone(
    db, campaign_with_player, gm_user, player_user
):
    """A missed column shows no author, blocks the deletion, or hands their gold
    to the party fund (#1586)."""
    campaign, uid = campaign_with_player, player_user.id
    session = Session(
        campaign_id=campaign.id,
        title="Trashed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_trashed_by_id=uid,
    )
    entry, other = (
        LoreEntry(
            campaign_id=campaign.id, entry_type=LoreType.npc, title=title, body=""
        )
        for title in ("The Gate", "The Key")
    )
    entry.created_by = uid
    db.add_all([session, entry, other])
    await db.flush()
    thread = DiscussionThread(
        campaign_id=campaign.id,
        kind="rumour",
        title="A thread",
        audience_kind="table",
        locked_at=datetime.now(timezone.utc),
        locked_by=uid,
        verdict="confirmed",
        verdict_by=uid,
        verdict_at=datetime.now(timezone.utc),
    )
    db.add(thread)
    await db.flush()
    authored = [
        (session, "audio_trashed_by_id"),
        (entry, "created_by"),
        (thread, "locked_by"),
        (thread, "verdict_by"),
    ]
    post = DiscussionPost(
        thread_id=thread.id,
        body="A post",
        edited_by=uid,
        hidden_by=uid,
        canon_by=uid,
    )
    rows = [
        (post, "edited_by", "hidden_by", "canon_by"),
        (
            LoreRelationship(
                campaign_id=campaign.id,
                from_entry_id=entry.id,
                to_entry_id=other.id,
                relation_label="opens",
                created_by=uid,
            ),
            "created_by",
        ),
        (
            LoreEntryVersion(
                lore_entry_id=entry.id,
                entry_type="npc",
                title="The Gate",
                body="",
                edited_by=uid,
            ),
            "edited_by",
        ),
        (
            SessionSummaryVersion(
                session_id=session.id, source="gm_edit", text="S", created_by=uid
            ),
            "created_by",
        ),
        (
            LoreEntryDraft(
                lore_entry_id=entry.id,
                status=LoreDraftStatus.ready,
                mode=LoreDraftMode.rephrase,
                current_title="The Gate",
                requested_by=uid,
            ),
            "requested_by",
        ),
        (NPC(campaign_id=campaign.id, name="Keeper", created_by=uid), "created_by"),
        (
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.moment,
                text="M",
                edited_by_id=uid,
            ),
            "edited_by_id",
        ),
        (
            SessionSeries(
                campaign_id=campaign.id,
                cadence=SeriesCadence.weekly,
                weekday=2,
                time_of_day=time(19, 0),
                start_date=date(2026, 1, 7),
                default_duration_minutes=180,
                created_by=uid,
            ),
            "created_by",
        ),
        (
            XpAward(
                campaign_id=campaign.id,
                amount=10,
                scope=XpAwardScope.member,
                member_user_id=uid,
                created_by_id=uid,
            ),
            "member_user_id",
            "created_by_id",
        ),
        (
            GoldLedgerEntry(
                campaign_id=campaign.id,
                amount=Decimal(5),
                member_user_id=uid,
                created_by_id=uid,
            ),
            "member_user_id",
            "created_by_id",
        ),
    ]
    db.add_all([row[0] for row in rows])
    await db.flush()
    authored += [(row, column) for row, *columns in rows for column in columns]

    await account_deletion_service.delete_user_account(db, player_user, actor_id=uid)

    left = {}
    for row, column in authored:
        await db.refresh(row, [column])
        left[f"{type(row).__name__}.{column}"] = getattr(row, column)
    assert len(left) == 18
    assert left == dict.fromkeys(left, TOMBSTONE_USER_ID)


# ── Together with the campaigns they own (#1872) ─────────────────────────────


async def test_a_campaign_can_go_with_its_owners_account(
    gm_client, db, campaign_with_player, gm_user, player_user
):
    campaign = campaign_with_player
    uid = gm_user.id
    refused = await gm_client.delete("/api/me")
    assert refused.json()["campaigns"][0]["other_members"] == 1

    gone = await gm_client.delete(
        "/api/me", params={"delete_campaign": [str(campaign.id)]}
    )
    assert gone.status_code == 204, gone.text
    assert await db.get(User, uid) is None
    await db.refresh(campaign)
    assert campaign.deleted_at is not None
    assert campaign.owner_id == TOMBSTONE_USER_ID
    # Its group keeps its place, for an administrator who gives it to one of them.
    left = await db.scalars(
        select(CampaignMember.user_id).where(CampaignMember.campaign_id == campaign.id)
    )
    assert list(left) == [player_user.id]


async def _owns(db, user, name="The Low Road", **fields) -> Campaign:
    row = Campaign(name=name, game_system="D&D 5e", owner_id=user.id, **fields)
    db.add(row)
    await db.flush()
    return row


async def test_a_campaign_that_wasnt_named_refuses_all_of_it(
    gm_client, db, campaign, gm_user
):
    """Another tab was given one after the list was read."""
    newer = await _owns(db, gm_user)
    refused = await gm_client.delete(
        "/api/me", params={"delete_campaign": [str(campaign.id)]}
    )
    assert refused.status_code == 409
    listed = {c["id"] for c in refused.json()["campaigns"]}
    assert listed == {str(campaign.id), str(newer.id)}
    assert campaign.deleted_at is None and campaign.owner_id == gm_user.id
    assert await db.get(User, gm_user.id) is not None


async def test_somebody_elses_campaign_cant_be_named(
    gm_client, db, campaign, gm_user, player_user
):
    theirs = await _owns(db, player_user)
    await gm_client.delete(
        "/api/me", params={"delete_campaign": [str(campaign.id), str(theirs.id)]}
    )
    await db.refresh(theirs)
    assert theirs.deleted_at is None and theirs.owner_id == player_user.id


async def test_one_in_the_trash_keeps_its_day(db, campaign, gm_user):
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    campaign.deleted_at = since
    campaign.deleted_by_id = gm_user.id
    await db.flush()
    await account_deletion_service.delete_user_account(
        db, gm_user, actor_id=gm_user.id, delete_campaigns={campaign.id}
    )
    await db.refresh(campaign)
    assert campaign.deleted_at == since
    assert campaign.deleted_by_id is None


async def test_an_administrator_restores_it_only_for_a_new_owner(
    admin_client, db, campaign_with_player, gm_user, player_user
):
    campaign = campaign_with_player
    await account_deletion_service.delete_user_account(
        db, gm_user, actor_id=gm_user.id, delete_campaigns={campaign.id}
    )
    undelete = f"/api/campaigns/{campaign.id}/undelete"
    refused = await admin_client.post(undelete)
    assert refused.status_code == 409
    assert "Choose a new owner" in refused.json()["detail"]

    given = await admin_client.put(
        f"/api/admin/campaigns/{campaign.id}/owner",
        json={"user_id": str(player_user.id)},
    )
    assert given.status_code == 200, given.text
    told = list(
        await db.scalars(
            select(Notification.user_id).where(
                Notification.kind == "campaign_handed_on"
            )
        )
    )
    assert told == [player_user.id], "nobody is left to tell on the other side"
    assert (await admin_client.post(undelete)).status_code == 200


async def test_the_administrators_own_route_still_refuses(
    admin_client, db, campaign, gm_user
):
    answer = await admin_client.delete(
        f"/api/admin/users/{gm_user.id}",
        params={"delete_campaign": [str(campaign.id)]},
    )
    assert answer.status_code == 409
    assert campaign.deleted_at is None
