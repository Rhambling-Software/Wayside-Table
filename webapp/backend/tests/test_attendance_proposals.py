"""Tests for attendance auto-fill from recording speakers (#114).

Covers the proposal-generation service (``generate_attendance_proposals``) and
the GM review endpoints (get / apply / dismiss). THE INVARIANT — a pre-existing
manual ``SessionAttendance`` row is never overwritten — is asserted explicitly
for both the ``apply`` endpoint and the ``auto_apply`` pipeline path.
"""

import uuid
from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance_proposal import (
    AttendanceProposal,
    AttendanceProposalSource,
)
from app.models.campaign import (
    AttendanceAutofillMode,
    Campaign,
    CampaignMember,
    MemberRole,
)
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.user import User
from app.services import attendance_service


# ── Helpers ─────────────────────────────────────────────────────────────────────


async def _add_member(
    db: AsyncSession,
    campaign: Campaign,
    name: str,
    discord_id: str | None,
    *,
    verified: bool = True,
    role: MemberRole = MemberRole.player,
) -> User:
    """Create a user, add them to the campaign, and optionally link a Discord id."""
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name}@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    if discord_id is not None:
        db.add(
            PlatformLink(
                user_id=user.id,
                platform=PlatformType.discord,
                platform_user_id=discord_id,
                verified_at=datetime.now(timezone.utc) if verified else None,
            )
        )
    await db.flush()
    return user


async def _make_session(db: AsyncSession, campaign: Campaign, creator: User) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Recorded Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=creator.id,
    )
    db.add(s)
    await db.flush()
    return s


async def _proposals(
    db: AsyncSession, session_id: uuid.UUID
) -> list[AttendanceProposal]:
    rows = await db.execute(
        select(AttendanceProposal).where(AttendanceProposal.session_id == session_id)
    )
    return list(rows.scalars().all())


# ── Generation ──────────────────────────────────────────────────────────────────


async def test_generation_splits_spoke_silent_and_unmatched(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    alice = await _add_member(db, campaign, "Alice", "d-alice")
    bob = await _add_member(db, campaign, "Bob", "d-bob")
    carol = await _add_member(db, campaign, "Carol", "d-carol")  # silent member
    session = await _make_session(db, campaign, gm_user)

    speakers = {"d-alice": "Alice", "d-bob": "Bob", "d-ghost": "Ghost"}
    uncaptured = ["d-carol"]

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, speakers, uncaptured
    )

    assert counts == {
        "spoke": 2,
        "in_channel_silent": 1,
        "unmatched": 1,
        "auto_applied": 0,
    }

    props = {p.user_id: p.source for p in await _proposals(db, session.id)}
    assert props == {
        alice.id: AttendanceProposalSource.spoke,
        bob.id: AttendanceProposalSource.spoke,
        carol.id: AttendanceProposalSource.in_channel_silent,
    }
    # The unlinked speaker surfaces as an unmatched name, not a proposal.
    assert session.attendance_unmatched_speakers == ["Ghost"]


async def test_unverified_link_is_not_matched(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _add_member(db, campaign, "Dana", "d-dana", verified=False)
    session = await _make_session(db, campaign, gm_user)

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-dana": "Dana"}, []
    )

    # An unverified link must never drive attendance; the speaker is unmatched.
    assert counts["spoke"] == 0
    assert counts["unmatched"] == 1
    assert await _proposals(db, session.id) == []
    assert session.attendance_unmatched_speakers == ["Dana"]


async def test_generation_is_idempotent(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    await _add_member(db, campaign, "Alice", "d-alice")
    session = await _make_session(db, campaign, gm_user)
    speakers = {"d-alice": "Alice"}

    await attendance_service.generate_attendance_proposals(
        db, session, campaign, speakers, []
    )
    await attendance_service.generate_attendance_proposals(
        db, session, campaign, speakers, []
    )

    # Re-running never duplicates: exactly one proposal survives.
    assert len(await _proposals(db, session.id)) == 1


async def test_off_mode_generates_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.off
    await _add_member(db, campaign, "Alice", "d-alice")
    session = await _make_session(db, campaign, gm_user)

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-alice": "Alice", "d-ghost": "Ghost"}, []
    )

    assert counts == {
        "spoke": 0,
        "in_channel_silent": 0,
        "unmatched": 0,
        "auto_applied": 0,
    }
    assert await _proposals(db, session.id) == []
    assert session.attendance_unmatched_speakers is None
    att = await db.execute(
        select(SessionAttendance).where(SessionAttendance.session_id == session.id)
    )
    assert list(att.scalars().all()) == []


# ── THE INVARIANT — existing rows win ────────────────────────────────────────────


async def test_auto_apply_never_overwrites_existing_row(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.auto_apply
    alice = await _add_member(db, campaign, "Alice", "d-alice")
    bob = await _add_member(db, campaign, "Bob", "d-bob")
    session = await _make_session(db, campaign, gm_user)

    # Alice was manually marked ABSENT by the GM before processing.
    await attendance_service.upsert_attendance(db, session.id, alice.id, False)

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-alice": "Alice", "d-bob": "Bob"}, []
    )

    # Only Bob (no prior row) is auto-applied; Alice's manual row is untouched.
    assert counts["auto_applied"] == 1

    alice_row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session.id,
            SessionAttendance.user_id == alice.id,
        )
    )
    assert alice_row.attended is False  # manual value survives

    bob_row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session.id,
            SessionAttendance.user_id == bob.id,
        )
    )
    assert bob_row is not None and bob_row.attended is True


async def test_an_rsvp_does_not_stop_the_recording_marking_somebody_present(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """#1634: an RSVP made the row, and the row used to count as decided."""
    campaign.attendance_autofill = AttendanceAutofillMode.auto_apply
    session = await _make_session(db, campaign, gm_user)
    people = {
        answer: await _add_member(db, campaign, answer.value, f"d-{answer.value}")
        for answer in RsvpStatus
    }
    for answer, user in people.items():
        await attendance_service.upsert_rsvp(db, session.id, user.id, answer)

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, {f"d-{a.value}": a.value for a in RsvpStatus}, []
    )
    await db.flush()

    assert counts["auto_applied"] == 3
    rows = {
        r.user_id: r
        for r in await db.scalars(
            select(SessionAttendance).where(SessionAttendance.session_id == session.id)
        )
    }
    for answer, user in people.items():
        assert rows[user.id].attended is True
        assert rows[user.id].attended_set_at is not None
        assert rows[user.id].rsvp_status is answer


async def test_who_was_there_falls_back_to_the_rsvps(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Until anybody is marked as attended, "yes" stands in for it."""
    session = await _make_session(db, campaign, gm_user)
    coming = await _add_member(db, campaign, "Coming", None)
    unsure = await _add_member(db, campaign, "Unsure", None)
    no_show = await _add_member(db, campaign, "NoShow", None)
    await attendance_service.upsert_rsvp(db, session.id, coming.id, RsvpStatus.yes)
    await attendance_service.upsert_rsvp(db, session.id, unsure.id, RsvpStatus.maybe)
    await attendance_service.upsert_rsvp(db, session.id, no_show.id, RsvpStatus.yes)
    await attendance_service.upsert_attendance(db, session.id, no_show.id, False)

    async def there():
        return set(
            await db.scalars(
                select(SessionAttendance.user_id).where(
                    attendance_service.was_there(session.id)
                )
            )
        )

    assert await there() == {coming.id}
    await attendance_service.upsert_attendance(db, session.id, unsure.id, True)
    assert await there() == {unsure.id}


async def test_who_was_there_leaves_out_people_who_are_not_in_the_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Attended and then left, or answered on Discord without ever joining."""
    session = await _make_session(db, campaign, gm_user)
    here = await _add_member(db, campaign, "Here", None)
    left = await _add_member(db, campaign, "Left", None)
    await attendance_service.upsert_rsvp(db, session.id, here.id, RsvpStatus.yes)
    await attendance_service.upsert_rsvp(db, session.id, left.id, RsvpStatus.yes)
    await db.execute(
        delete(CampaignMember).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == left.id,
        )
    )

    async def there():
        return set(
            await db.scalars(
                select(SessionAttendance.user_id).where(
                    attendance_service.was_there(session.id)
                )
            )
        )

    assert await there() == {here.id}
    await attendance_service.upsert_attendance(db, session.id, here.id, True)
    await attendance_service.upsert_attendance(db, session.id, left.id, True)
    assert await there() == {here.id}


# ── Endpoints ────────────────────────────────────────────────────────────────────


async def test_get_and_apply_endpoints(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    alice = await _add_member(db, campaign, "Alice", "d-alice")
    bob = await _add_member(db, campaign, "Bob", "d-bob")
    session = await _make_session(db, campaign, gm_user)

    # Alice already has a manual row (present); Bob has none.
    await attendance_service.upsert_attendance(db, session.id, alice.id, True)

    await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-alice": "Alice", "d-bob": "Bob", "d-x": "Xor"}, []
    )
    await db.flush()

    # GET surfaces both proposals + the unmatched speaker.
    resp = await gm_client.get(f"/api/sessions/{session.id}/attendance-proposals")
    assert resp.status_code == 200
    body = resp.json()
    assert {p["user_id"] for p in body["proposals"]} == {str(alice.id), str(bob.id)}
    assert body["unmatched_speakers"] == ["Xor"]

    # Apply: Bob is inserted, Alice is skipped (existing row wins).
    resp = await gm_client.post(
        f"/api/sessions/{session.id}/attendance-proposals/apply"
    )
    assert resp.status_code == 200
    assert resp.json() == {"applied": 1, "skipped_existing": 1}

    # Alice's manual value is unchanged.
    alice_row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session.id,
            SessionAttendance.user_id == alice.id,
        )
    )
    assert alice_row.attended is True
    bob_row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session.id,
            SessionAttendance.user_id == bob.id,
        )
    )
    assert bob_row is not None and bob_row.attended is True

    # Proposals are cleared once actioned.
    assert await _proposals(db, session.id) == []


async def test_dismiss_endpoint_clears_proposals_and_banner(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    await _add_member(db, campaign, "Alice", "d-alice")
    session = await _make_session(db, campaign, gm_user)
    await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-alice": "Alice", "d-ghost": "Ghost"}, []
    )
    await db.flush()

    resp = await gm_client.delete(f"/api/sessions/{session.id}/attendance-proposals")
    assert resp.status_code == 204

    assert await _proposals(db, session.id) == []
    await db.refresh(session)
    assert session.attendance_unmatched_speakers is None


async def test_non_gm_member_forbidden(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    session = await _make_session(db, campaign_with_player, gm_user)

    get_resp = await player_client.get(
        f"/api/sessions/{session.id}/attendance-proposals"
    )
    apply_resp = await player_client.post(
        f"/api/sessions/{session.id}/attendance-proposals/apply"
    )
    del_resp = await player_client.delete(
        f"/api/sessions/{session.id}/attendance-proposals"
    )
    assert get_resp.status_code == 403
    assert apply_resp.status_code == 403
    assert del_resp.status_code == 403


# ── #432: a backend-dropped silent track must not be proposed as "spoke" ───────


async def test_backend_dropped_silent_speaker_is_not_proposed_as_spoke(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The composition #425 never exercised.

    ``merge_uncaptured_members`` adds a backend-dropped track's owner to the
    uncaptured list correctly — and it made no difference, because the owner was
    also still in ``speakers``. This function assigns ``spoke`` to every id in
    that dict first, and the ``in_channel_silent`` loop skips anyone already
    proposed, so the person who never made a sound was reported as having
    spoken.

    #425 tested ``merge_uncaptured_members`` in isolation, where it behaves. The
    defect only exists in the pairing, which is why nothing caught it. This test
    asserts on the pairing: the caller must narrow ``speakers`` before handing
    both to this function.
    """
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    alice = await _add_member(db, campaign, "Alice", "d-alice")
    mute = await _add_member(db, campaign, "Mute", "d-mute")
    session = await _make_session(db, campaign, gm_user)

    # What process_audio passes AFTER narrowing: the dropped owner is gone from
    # `speakers` and present in `uncaptured`. Pre-#432 it was in both, and
    # `spoke` won.
    speakers = {"d-alice": "Alice"}
    uncaptured = ["d-mute"]

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, speakers, uncaptured
    )

    assert counts["spoke"] == 1
    assert counts["in_channel_silent"] == 1

    props = {p.user_id: p.source for p in await _proposals(db, session.id)}
    assert props[mute.id] == AttendanceProposalSource.in_channel_silent
    assert props[alice.id] == AttendanceProposalSource.spoke
    # And they must not also appear as an unmatched display name.
    assert session.attendance_unmatched_speakers in (None, [])


async def test_an_unnarrowed_speakers_dict_still_loses_the_silent_member(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Pins WHY the narrowing lives in the caller.

    Passing the dropped owner in both arguments — the pre-#432 shape — still
    resolves to ``spoke``, because ``uncaptured`` cannot override an id already
    proposed. This is deliberately asserting the *unfixed* behaviour of this
    function, so that if someone later makes ``uncaptured`` win here instead,
    this test fails and they are pointed at the caller-side narrowing rather
    than silently ending up with two competing fixes.
    """
    campaign.attendance_autofill = AttendanceAutofillMode.propose
    mute = await _add_member(db, campaign, "Mute", "d-mute")
    session = await _make_session(db, campaign, gm_user)

    counts = await attendance_service.generate_attendance_proposals(
        db, session, campaign, {"d-mute": "Mute"}, ["d-mute"]
    )

    assert counts["spoke"] == 1
    assert counts["in_channel_silent"] == 0
    props = {p.user_id: p.source for p in await _proposals(db, session.id)}
    assert props[mute.id] == AttendanceProposalSource.spoke
