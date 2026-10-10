"""Tests for standing availability, absences, and session-at-risk warnings.

The correctness core is timezone handling: a user's weekly windows and absences
live in the USER's own zone, so verdicts must convert the session's absolute UTC
instant into that zone before comparing weekday/time or date.
"""

from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_at_risk_notified import SessionAtRiskNotified
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.vote import Availability, Vote
from app.services import availability_service

# 2026-04-07 is a Tuesday (weekday 1); used across the timezone tests.
TUE = date(2026, 4, 7)


async def _add_member(
    db: AsyncSession,
    campaign: Campaign,
    *,
    tz: str | None,
    name: str,
    role: MemberRole = MemberRole.player,
) -> User:
    user = User(
        oidc_sub=f"{name}-{datetime.now().timestamp()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        timezone=tz,
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()
    return user


# ── Timezone-correct weekly availability ────────────────────────────────────────


async def test_weekly_window_respects_user_timezone(
    db: AsyncSession, campaign: Campaign
):
    """A Tokyo user free Tue 18:00–22:00 local is available at Tue 20:00 Tokyo,
    but NOT at a 'Tue 20:00' wall-clock in a different zone (which is a different
    instant, landing outside their Tokyo window)."""
    tokyo = await _add_member(db, campaign, tz="Asia/Tokyo", name="Tokyo Player")
    db.add(
        UserWeeklyAvailability(
            user_id=tokyo.id,
            weekday=1,  # Tuesday
            start_time=time(18, 0),
            end_time=time(22, 0),
        )
    )
    await db.flush()

    # Tue 20:00 Tokyo (UTC+9) == 11:00 UTC on the same date.
    tue_2000_tokyo = datetime(2026, 4, 7, 11, 0, tzinfo=timezone.utc)
    # Tue 20:00 America/New_York (UTC-4 in April) == 00:00 UTC next day,
    # which in Tokyo is Wednesday 09:00 — outside the user's window.
    tue_2000_ny = datetime(2026, 4, 8, 0, 0, tzinfo=timezone.utc)

    verdicts = await availability_service.availability_for_times(
        db, campaign.id, [tue_2000_tokyo, tue_2000_ny]
    )
    by_user = {v.user_id: v for v in verdicts}
    assert by_user[tokyo.id].verdicts == [
        availability_service.AVAILABLE,
        availability_service.UNAVAILABLE,
    ]


async def test_no_windows_is_unknown_not_unavailable(
    db: AsyncSession, campaign: Campaign
):
    """A user with no weekly availability rows imposes no constraint → unknown."""
    user = await _add_member(db, campaign, tz="UTC", name="No Prefs")
    instant = datetime(2026, 4, 7, 11, 0, tzinfo=timezone.utc)

    verdicts = await availability_service.availability_for_times(
        db, campaign.id, [instant]
    )
    by_user = {v.user_id: v for v in verdicts}
    assert by_user[user.id].verdicts == [availability_service.UNKNOWN]


async def test_has_windows_but_none_match_is_unavailable(
    db: AsyncSession, campaign: Campaign
):
    user = await _add_member(db, campaign, tz="UTC", name="Mon Only")
    db.add(
        UserWeeklyAvailability(
            user_id=user.id, weekday=0, start_time=time(9, 0), end_time=time(17, 0)
        )
    )
    await db.flush()
    # A Tuesday instant — user only declared Monday availability.
    instant = datetime(2026, 4, 7, 11, 0, tzinfo=timezone.utc)

    verdicts = await availability_service.availability_for_times(
        db, campaign.id, [instant]
    )
    by_user = {v.user_id: v for v in verdicts}
    assert by_user[user.id].verdicts == [availability_service.UNAVAILABLE]


# ── Absences ────────────────────────────────────────────────────────────────────


async def test_absence_overlap_marks_absent(db: AsyncSession, campaign: Campaign):
    """An absence covering the session's local date wins over weekly windows."""
    user = await _add_member(db, campaign, tz="UTC", name="Away Player")
    db.add(
        UserWeeklyAvailability(
            user_id=user.id, weekday=1, start_time=time(0, 0), end_time=time(23, 59)
        )
    )
    db.add(
        UserAbsence(
            user_id=user.id,
            start_date=TUE,
            end_date=TUE + timedelta(days=3),
        )
    )
    await db.flush()

    inside = datetime(2026, 4, 7, 11, 0, tzinfo=timezone.utc)  # within absence
    outside = datetime(2026, 4, 14, 11, 0, tzinfo=timezone.utc)  # week later

    verdicts = await availability_service.availability_for_times(
        db, campaign.id, [inside, outside]
    )
    by_user = {v.user_id: v for v in verdicts}
    assert by_user[user.id].verdicts[0] == availability_service.ABSENT
    # Outside the absence the wide Tuesday window applies → available.
    assert by_user[user.id].verdicts[1] == availability_service.AVAILABLE


# ── evaluate_session_at_risk ────────────────────────────────────────────────────


async def _confirmed_session(
    db: AsyncSession, campaign: Campaign, creator: User, when: datetime
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="At Risk Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=when,
        created_by=creator.id,
    )
    db.add(s)
    await db.flush()
    return s


async def test_evaluate_counts_absent_and_no_votes(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.quorum_min_players = 4
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    # gm + 3 players = 4 members.
    absent_player = await _add_member(db, campaign, tz="UTC", name="Absent")
    no_voter = await _add_member(db, campaign, tz="UTC", name="Decliner")
    await _add_member(db, campaign, tz="UTC", name="Keen")

    # absent_player is away over the session date.
    db.add(
        UserAbsence(
            user_id=absent_player.id,
            start_date=when.date(),
            end_date=when.date(),
        )
    )
    # no_voter votes "no" on the confirmed slot.
    slot = TimeSlot(session_id=session.id, proposed_time=when)
    db.add(slot)
    await db.flush()
    db.add(
        Vote(time_slot_id=slot.id, user_id=no_voter.id, availability=Availability.no)
    )
    await db.flush()

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )
    assert quorum == 4
    # 4 members − {absent, decliner} = 2 likely.
    assert likely == 2
    assert at_risk is True


# ── RSVPs feed the same judgement (#525) ────────────────────────────────────
#
# A slot vote chose a date, weeks before the evening. An RSVP answers "are you
# coming to this session", days before it. Where both exist the later answer is
# the one the warning should reflect.


async def _rsvp(db: AsyncSession, session: Session, user: User, status: RsvpStatus):
    db.add(
        SessionAttendance(session_id=session.id, user_id=user.id, rsvp_status=status)
    )
    await db.flush()


async def test_a_session_is_at_risk_on_rsvps_alone(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """No absences, no votes — three of five have simply said no."""
    campaign.quorum_min_players = 4
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    for name in ("A", "B", "C"):
        member = await _add_member(db, campaign, tz="UTC", name=name)
        await _rsvp(db, session, member, RsvpStatus.no)
    await _add_member(db, campaign, tz="UTC", name="Keen")

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert quorum == 4
    assert likely == 2, "gm + Keen"
    assert at_risk is True


async def test_a_maybe_costs_half_a_person(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The reading that survives a GM looking at the same screen.

    Two maybes out of four is one person's worth of doubt: enough to drop below
    a quorum of four, where counting them as attending would not have been.
    """
    campaign.quorum_min_players = 4
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    for name in ("A", "B"):
        member = await _add_member(db, campaign, tz="UTC", name=name)
        await _rsvp(db, session, member, RsvpStatus.maybe)
    await _add_member(db, campaign, tz="UTC", name="Keen")

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert quorum == 4
    assert likely == 3, "4 members - 2 maybes at half each = 3.0"
    assert at_risk is True


async def test_one_maybe_is_reported_rounded_down_but_judged_exactly(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """3.5 is not a number of people, and the figure shown must not flatter.

    Quorum 3: 3.5 clears it, so no warning — while the reported figure reads 3,
    which is the conservative direction to round in when a player sees it in a
    Discord message.
    """
    campaign.quorum_min_players = 3
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    maybe_member = await _add_member(db, campaign, tz="UTC", name="Wavering")
    await _rsvp(db, session, maybe_member, RsvpStatus.maybe)
    await _add_member(db, campaign, tz="UTC", name="Keen")
    await _add_member(db, campaign, tz="UTC", name="Also Keen")

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert quorum == 3
    assert likely == 3, "3.5 floored"
    assert at_risk is False, "judged on 3.5, which clears a quorum of 3"


async def test_a_yes_rsvp_supersedes_an_older_no_vote(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Otherwise a member who changed their mind is counted absent forever."""
    campaign.quorum_min_players = 3
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    changed_mind = await _add_member(db, campaign, tz="UTC", name="Changed Mind")
    await _add_member(db, campaign, tz="UTC", name="Keen")

    slot = TimeSlot(session_id=session.id, proposed_time=when)
    db.add(slot)
    await db.flush()
    db.add(
        Vote(
            time_slot_id=slot.id,
            user_id=changed_mind.id,
            availability=Availability.no,
        )
    )
    await db.flush()
    await _rsvp(db, session, changed_mind, RsvpStatus.yes)

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert likely == 3, "gm + Keen + the member who said yes"
    assert at_risk is False


async def test_an_absence_is_not_overridden_by_a_yes_rsvp(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """An absence is a recorded fact about the calendar, not an opinion.

    Saying yes to a session you are recorded as away for does not make you
    there; the two disagreeing is worth a GM's attention, not silent
    resolution in favour of the cheerier one.
    """
    campaign.quorum_min_players = 3
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    away = await _add_member(db, campaign, tz="UTC", name="Away")
    await _add_member(db, campaign, tz="UTC", name="Keen")
    db.add(UserAbsence(user_id=away.id, start_date=when.date(), end_date=when.date()))
    await db.flush()
    await _rsvp(db, session, away, RsvpStatus.yes)

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert likely == 2, "gm + Keen; the away member still does not count"
    assert at_risk is True


async def test_an_unanswered_rsvp_leaves_the_old_behaviour_alone(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """NULL means "has not answered", so the slot vote still decides."""
    campaign.quorum_min_players = 3
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    silent = await _add_member(db, campaign, tz="UTC", name="Silent")
    await _add_member(db, campaign, tz="UTC", name="Keen")

    slot = TimeSlot(session_id=session.id, proposed_time=when)
    db.add(slot)
    await db.flush()
    db.add(Vote(time_slot_id=slot.id, user_id=silent.id, availability=Availability.no))
    # A row exists but the RSVP was never given.
    db.add(SessionAttendance(session_id=session.id, user_id=silent.id))
    await db.flush()

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )

    assert likely == 2, "the no vote still counts"
    assert at_risk is True


async def test_quorum_off_is_never_at_risk(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.quorum_min_players = None
    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _confirmed_session(db, campaign, gm_user, when)

    at_risk, likely, quorum = await availability_service.evaluate_session_at_risk(
        db, session
    )
    assert quorum is None
    assert at_risk is False


# ── poll_session_at_risk idempotency ────────────────────────────────────────────


async def _setup_at_risk_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User, when: datetime
) -> Session:
    """Bot-connected campaign, quorum 3, one absent member → likely 2 < 3."""
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    campaign.quorum_min_players = 3
    await db.flush()

    session = await _confirmed_session(db, campaign, gm_user, when)
    absent_player = await _add_member(db, campaign, tz="UTC", name="Absent")
    await _add_member(db, campaign, tz="UTC", name="Present")
    db.add(
        UserAbsence(
            user_id=absent_player.id,
            start_date=when.date(),
            end_date=when.date(),
        )
    )
    await db.flush()
    return session


async def test_at_risk_task_notifies_once_per_confirmed_time(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """One warning per (session, confirmed_time); a repeat run does not re-notify.

    The second run takes the already-warned path, which undoes the marker's
    insert alone (a savepoint, #1115), so the first run's marker is still
    there afterwards. On this test's own never-committed transaction that path
    could not show the fault it had; ``test_poll_marker_claims`` runs it on
    committed rows.
    """
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _setup_at_risk_campaign(db, campaign, gm_user, when)

    async def _run():
        with patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
            await _poll_session_at_risk_async()
            return mock_publish

    # First run warns exactly once and records one marker.
    mock1 = await _run()
    assert mock1.call_count == 1
    payload = mock1.call_args.args[0]
    assert payload["event_type"] == "session_at_risk"
    assert payload["channel_id"] == "999888777666555444"
    assert payload["extra"]["likely_attendance"] == 2
    assert payload["extra"]["quorum"] == 3

    markers = (
        (
            await db.execute(
                select(SessionAtRiskNotified).where(
                    SessionAtRiskNotified.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(markers) == 1

    # Second run: marker already present → no second notification.
    mock2 = await _run()
    assert mock2.call_count == 0
    assert (
        await db.scalar(
            select(SessionAtRiskNotified.id).where(
                SessionAtRiskNotified.session_id == session.id
            )
        )
    ) is not None


async def test_at_risk_task_rearms_on_reschedule(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """A new confirmed_time is a new dedup key → exactly one further warning."""
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    when = datetime.now(timezone.utc) + timedelta(days=2)
    session = await _setup_at_risk_campaign(db, campaign, gm_user, when)

    async def _run():
        with patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
            await _poll_session_at_risk_async()
            return mock_publish

    assert (await _run()).call_count == 1

    # Reschedule to a new time and move the absence to keep it at risk. Because
    # the dedup key includes confirmed_time, the new time re-arms cleanly (the
    # marker insert succeeds, so this run does not hit the rollback path).
    new_time = when + timedelta(days=1)
    session.confirmed_time = new_time
    absence = (
        (await db.execute(select(UserAbsence).where(UserAbsence.note.is_(None))))
        .scalars()
        .first()
    )
    absence.start_date = new_time.date()
    absence.end_date = new_time.date()
    await db.flush()

    assert (await _run()).call_count == 1

    markers = (
        (
            await db.execute(
                select(SessionAtRiskNotified).where(
                    SessionAtRiskNotified.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(markers) == 2


async def test_at_risk_task_ignores_campaign_without_quorum(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    when = datetime.now(timezone.utc) + timedelta(days=2)
    await _setup_at_risk_campaign(db, campaign, gm_user, when)
    campaign.quorum_min_players = None  # quorum off
    await db.flush()

    with patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        await _poll_session_at_risk_async()

    assert mock_publish.call_count == 0
