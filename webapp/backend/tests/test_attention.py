"""The "Needs you" aggregate (#368).

The thing worth testing here is not that each kind can be produced — it is that
each kind appears for the person it is waiting on and for nobody else, that
answering makes it go away, and that an empty list is a shape rather than an
error.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote

ENDPOINT = "/api/me/attention"


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    title: str = "A Session",
    status: SessionStatus = SessionStatus.confirmed,
    mode: SchedulingMode = SchedulingMode.direct,
    confirmed_in: timedelta | None = timedelta(days=3),
    **kwargs,
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=mode,
        status=status,
        confirmed_time=(
            datetime.now(timezone.utc) + confirmed_in if confirmed_in else None
        ),
        created_by=gm_user.id,
        **kwargs,
    )
    db.add(s)
    await db.flush()
    return s


def _kinds(body: dict) -> list[str]:
    return [item["kind"] for item in body["items"]]


def _of_kind(body: dict, kind: str) -> list[dict]:
    return [item for item in body["items"] if item["kind"] == kind]


# ── The empty case ────────────────────────────────────────────────────────────


async def test_a_user_with_nothing_pending_gets_an_empty_list(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    """Not an error, not a 204, not a null — the ordinary answer with a shape."""
    resp = await player_client.get(ENDPOINT)

    assert resp.status_code == 200
    assert resp.json() == {"items": []}


async def test_a_user_in_no_campaigns_gets_an_empty_list(player_client: AsyncClient):
    resp = await player_client.get(ENDPOINT)

    assert resp.status_code == 200
    assert resp.json()["items"] == []


async def test_the_endpoint_requires_a_signed_in_user(anon_client: AsyncClient):
    resp = await anon_client.get(ENDPOINT)

    assert resp.status_code == 401


# ── Open votes ────────────────────────────────────────────────────────────────


async def test_an_open_vote_the_user_has_not_answered_appears(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    s = await _session(
        db,
        campaign_with_player,
        gm_user,
        title="Pick a night",
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    db.add(
        TimeSlot(
            session_id=s.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=5),
        )
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    votes = _of_kind(body, "vote")
    assert len(votes) == 1
    assert votes[0]["title"] == "Pick a night"
    assert votes[0]["session_id"] == str(s.id)
    assert votes[0]["href"] == f"/sessions/{s.id}"
    assert votes[0]["campaign_name"] == campaign_with_player.name
    # The earliest proposed slot, so the row can be sorted by urgency.
    assert votes[0]["when"] is not None


async def test_a_vote_the_user_has_already_cast_does_not_appear(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    s = await _session(
        db,
        campaign_with_player,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    slot = TimeSlot(
        session_id=s.id, proposed_time=datetime.now(timezone.utc) + timedelta(days=5)
    )
    db.add(slot)
    await db.flush()
    db.add(
        Vote(
            time_slot_id=slot.id,
            user_id=player_user.id,
            availability=Availability.maybe,
        )
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "vote") == []


async def test_a_vote_in_a_campaign_the_user_is_not_in_does_not_appear(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """`campaign`, not `campaign_with_player` — player_user is not a member."""
    s = await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    db.add(
        TimeSlot(
            session_id=s.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=5),
        )
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["items"] == []


# ── Missing RSVPs ─────────────────────────────────────────────────────────────


async def test_a_soon_confirmed_session_with_no_rsvp_appears(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    s = await _session(db, campaign_with_player, gm_user, title="Friday game")

    body = (await player_client.get(ENDPOINT)).json()

    rsvps = _of_kind(body, "rsvp")
    assert len(rsvps) == 1
    assert rsvps[0]["title"] == "Friday game"
    assert rsvps[0]["href"] == f"/sessions/{s.id}"


async def test_answering_the_rsvp_removes_the_item(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    s = await _session(db, campaign_with_player, gm_user)
    db.add(
        SessionAttendance(
            session_id=s.id,
            user_id=player_user.id,
            rsvp_status=RsvpStatus.no,
            rsvp_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "rsvp") == []


async def test_an_attendance_row_without_an_rsvp_does_not_count_as_answering(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """The GM marking somebody present is not that person having answered — the
    nullable rsvp_status from #370 is what makes the two distinguishable."""
    s = await _session(db, campaign_with_player, gm_user)
    db.add(SessionAttendance(session_id=s.id, user_id=player_user.id, attended=True))
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert len(_of_kind(body, "rsvp")) == 1


async def test_a_session_beyond_the_horizon_does_not_appear(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(db, campaign_with_player, gm_user, confirmed_in=timedelta(days=40))

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "rsvp") == []


async def test_a_session_already_past_does_not_appear(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(db, campaign_with_player, gm_user, confirmed_in=timedelta(days=-1))

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "rsvp") == []


# ── Time zone (#727) ──────────────────────────────────────────────────────────


async def test_a_row_carries_its_campaigns_timezone(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """So a client can render the same instant the campaign card does — the
    zone the table agreed on, not the reader's own."""
    campaign_with_player.timezone = "America/Chicago"
    await _session(db, campaign_with_player, gm_user, title="Friday game")
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    rsvps = _of_kind(body, "rsvp")
    assert len(rsvps) == 1
    assert rsvps[0]["timezone"] == "America/Chicago"


async def test_a_campaign_with_no_timezone_still_appears(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """A campaign that has never set a zone is not dropped from the list; the
    field is simply absent, and the client falls back the way the card does."""
    assert campaign_with_player.timezone is None
    await _session(db, campaign_with_player, gm_user, title="Friday game")

    body = (await player_client.get(ENDPOINT)).json()

    rsvps = _of_kind(body, "rsvp")
    assert len(rsvps) == 1
    assert rsvps[0]["timezone"] is None


# ── In progress ───────────────────────────────────────────────────────────────


async def test_a_session_in_progress_appears_for_every_member(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    s = await _session(
        db,
        campaign_with_player,
        gm_user,
        title="Tonight",
        status=SessionStatus.in_progress,
    )

    body = (await player_client.get(ENDPOINT)).json()

    live = _of_kind(body, "in_progress")
    assert len(live) == 1
    assert live[0]["href"] == f"/sessions/{s.id}"
    # It leads, because it is the only one of the five happening right now.
    assert _kinds(body)[0] == "in_progress"


# ── GM-only kinds ─────────────────────────────────────────────────────────────


async def test_a_transcript_awaiting_approval_appears_for_the_gm(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    s = await _session(
        db,
        campaign,
        gm_user,
        title="Last week",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-7),
        audio_processing_status=AudioProcessingStatus.ready,
        summary="They won.",
    )

    body = (await gm_client.get(ENDPOINT)).json()

    approvals = _of_kind(body, "approve_transcript")
    assert len(approvals) == 1
    # The GM's Review tab, where approving is done (#730).
    assert approvals[0]["href"] == f"/sessions/{s.id}/review"


async def test_a_transcript_awaiting_approval_does_not_appear_for_a_player(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(
        db,
        campaign_with_player,
        gm_user,
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-7),
        audio_processing_status=AudioProcessingStatus.ready,
        summary="They won.",
    )

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "approve_transcript") == []


async def test_an_already_approved_transcript_does_not_appear(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-7),
        audio_processing_status=AudioProcessingStatus.approved,
        summary="They won.",
    )

    body = (await gm_client.get(ENDPOINT)).json()

    assert _of_kind(body, "approve_transcript") == []


async def test_a_summary_binned_on_transcription_still_waits_for_its_gm(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """The instance default, "bin once transcribed", moves the audio to the
    bin the moment the transcript is saved (#427), so a summary nobody has
    approved is `trashed`, not `ready`. Approval is about the content, not the
    file (D96): it is still the GM's to review, and the bell already says so
    (`transcript_ready`). Found by J5 (#730).
    """
    now = datetime.now(timezone.utc)
    s = await _session(
        db,
        campaign,
        gm_user,
        title="Binned on transcription",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-2),
        audio_processing_status=AudioProcessingStatus.trashed,
        audio_trashed_at=now,
        transcript="[00:00:02] Dana: The customs house floods.",
        transcript_updated_at=now,
        summary="They found the pages.",
    )

    body = (await gm_client.get(ENDPOINT)).json()

    approvals = _of_kind(body, "approve_transcript")
    assert [a["session_id"] for a in approvals] == [str(s.id)]
    assert approvals[0]["href"] == f"/sessions/{s.id}/review"


async def test_an_approved_summary_in_the_bin_does_not_wait(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    now = datetime.now(timezone.utc)
    await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-2),
        audio_processing_status=AudioProcessingStatus.trashed,
        audio_trashed_at=now,
        summary="They found the pages.",
        content_approved_at=now,
    )

    body = (await gm_client.get(ENDPOINT)).json()

    assert _of_kind(body, "approve_transcript") == []


async def test_a_recording_that_failed_into_the_bin_is_not_a_review(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """No summary: there is nothing to approve, whatever the bin holds."""
    await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-2),
        audio_processing_status=AudioProcessingStatus.trashed,
        audio_trashed_at=datetime.now(timezone.utc),
        audio_processing_error="The transcriber did not answer.",
    )

    body = (await gm_client.get(ENDPOINT)).json()

    assert _of_kind(body, "approve_transcript") == []


async def test_restored_audio_of_an_approved_summary_does_not_wait(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """An admin restoring audio from the bin puts it back to `ready`; the
    summary it belongs to is still approved, and nothing is waiting."""
    await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-2),
        audio_processing_status=AudioProcessingStatus.ready,
        summary="They found the pages.",
        content_approved_at=datetime.now(timezone.utc),
    )

    body = (await gm_client.get(ENDPOINT)).json()

    assert _of_kind(body, "approve_transcript") == []


async def test_pending_wiki_suggestions_are_counted_for_the_gm(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
):
    for i in range(3):
        db.add(
            LoreEntry(
                campaign_id=campaign.id,
                title=f"Proposal {i}",
                entry_type=LoreType.npc,
                body="A proposed entry.",
                proposed_by_bot=True,
            )
        )
    # A trashed proposal is not on the page the link goes to, so it must not be
    # in the number either.
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            title="Binned",
            entry_type=LoreType.npc,
            body="A proposed entry.",
            proposed_by_bot=True,
            deleted_at=datetime.now(timezone.utc),
        )
    )
    # Nor is an ordinary, GM-authored entry.
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            title="Canon",
            entry_type=LoreType.npc,
            body="Written by the GM.",
        )
    )
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    suggestions = _of_kind(body, "wiki_suggestions")
    assert len(suggestions) == 1
    assert suggestions[0]["count"] == 3
    assert suggestions[0]["session_id"] is None
    assert suggestions[0]["href"] == f"/campaigns/{campaign.id}/wiki/proposals"


async def test_pending_wiki_suggestions_do_not_appear_for_a_player(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
):
    db.add(
        LoreEntry(
            campaign_id=campaign_with_player.id,
            title="Proposal",
            entry_type=LoreType.npc,
            body="A proposed entry.",
            proposed_by_bot=True,
        )
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert _of_kind(body, "wiki_suggestions") == []


# ── Scoping ───────────────────────────────────────────────────────────────────


async def test_an_archived_campaign_contributes_nothing(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """Archiving is how a group says it has stopped playing (#479). A dashboard
    that kept nagging about it would undo that."""
    await _session(db, campaign_with_player, gm_user, status=SessionStatus.in_progress)
    campaign_with_player.is_archived = True
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["items"] == []


async def test_a_trashed_campaign_contributes_nothing(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(db, campaign_with_player, gm_user)
    campaign_with_player.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["items"] == []


async def test_items_from_a_second_campaign_carry_their_own_campaign_name(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    other = Campaign(name="The Other Table", game_system="PF2e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=other.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    await _session(db, campaign_with_player, gm_user, title="Here")
    await _session(db, other, gm_user, title="There")

    body = (await player_client.get(ENDPOINT)).json()

    by_title = {item["title"]: item for item in body["items"]}
    assert by_title["Here"]["campaign_name"] == campaign_with_player.name
    assert by_title["There"]["campaign_name"] == "The Other Table"


async def test_every_kind_can_appear_at_once_and_is_ordered(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """One GM, one campaign, all five kinds — the shape the dashboard renders."""
    await _session(
        db, campaign, gm_user, title="Live", status=SessionStatus.in_progress
    )
    vote_session = await _session(
        db,
        campaign,
        gm_user,
        title="Vote",
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    db.add(
        TimeSlot(
            session_id=vote_session.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=6),
        )
    )
    await _session(db, campaign, gm_user, title="Rsvp")
    await _session(
        db,
        campaign,
        gm_user,
        title="Approve",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-7),
        audio_processing_status=AudioProcessingStatus.ready,
        summary="They won.",
    )
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            title="Proposal",
            entry_type=LoreType.npc,
            body="A proposed entry.",
            proposed_by_bot=True,
        )
    )
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert _kinds(body) == [
        "in_progress",
        "vote",
        "rsvp",
        "approve_transcript",
        "wiki_suggestions",
    ]
    assert all(item["campaign_id"] == str(campaign.id) for item in body["items"])


async def test_a_session_id_is_absent_only_on_the_campaign_scoped_kind(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    await _session(db, campaign, gm_user, title="Rsvp")
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            title="Proposal",
            entry_type=LoreType.npc,
            body="A proposed entry.",
            proposed_by_bot=True,
        )
    )
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    for item in body["items"]:
        if item["kind"] == "wiki_suggestions":
            assert item["session_id"] is None
        else:
            assert uuid.UUID(item["session_id"])


# ── The server itself, offered to you (D141, lane 9 page 4a) ───────────────────


async def _second_admin(db: AsyncSession, *, name: str = "Second Admin") -> User:
    user = User(
        oidc_sub=f"admin-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower().replace(' ', '-')}@test.example",
        is_admin=True,
    )
    db.add(user)
    await db.flush()
    return user


async def test_an_open_server_offer_appears_for_its_recipient(
    admin_user: User, db: AsyncSession
):
    """The recipient's turn, driven through the service directly on the
    shared ``db`` session — the same reason `test_server_owner.py` gives for
    not opening a second client per test: one client is already signed in as
    ``admin_user`` for the suite's other fixtures, and swapping the app's
    global dependency override mid-test is the thing conftest's own note
    warns is fragile."""
    from app.services import attention_service, ownership_service

    admin_user.is_server_owner = True
    recipient = await _second_admin(db)
    await ownership_service.create_server_offer(db, admin_user, recipient.id)
    await db.flush()

    items = await attention_service.get_attention_items(db, recipient.id)

    offers = [i for i in items if i.kind == "server_owner_offer"]
    assert len(offers) == 1
    assert offers[0].href == "/admin"
    assert offers[0].campaign_id is None
    assert offers[0].campaign_name is None

    # Not the owner's own list — they made the offer, they did not receive it.
    owner_items = await attention_service.get_attention_items(db, admin_user.id)
    assert [i for i in owner_items if i.kind == "server_owner_offer"] == []


async def test_no_open_offer_means_no_item(admin_client: AsyncClient):
    body = (await admin_client.get(ENDPOINT)).json()

    assert _of_kind(body, "server_owner_offer") == []


def test_home_draws_every_kind_the_server_sends():
    """Home drops a kind it has no words for, so one added here and not there
    is never seen by anybody (#1759)."""
    from app.services import attention_service

    page = Path(__file__).parents[2] / "frontend" / "src" / "pages" / "Home.jsx"
    table = re.search(
        r"^const KINDS = \{\n(.*?)^\};", page.read_text(encoding="utf-8"), re.S | re.M
    )
    assert table is not None
    drawn = re.findall(r"^  (\w+): \{", table.group(1), re.M)
    assert drawn == list(attention_service._KIND_ORDER)
