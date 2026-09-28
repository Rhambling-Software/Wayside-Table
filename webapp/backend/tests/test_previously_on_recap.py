"""Tests for the "Previously on..." pre-session recap block (#110).

Covers the _build_reminder_recap helper directly (excerpt selection,
truncation, open-threads filtering, player_visible leak prevention) and its
wiring into _poll_session_reminders_async (final-offset-only attachment,
recap_in_reminder opt-out).

`same_task_session` (patches `app.database.task_session`) is shared via
conftest.py — see #457.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks.reminder_tasks import _build_reminder_recap, _truncate_recap_excerpt


async def _quest(
    db: AsyncSession,
    campaign: Campaign,
    title: str,
    status: QuestStatus,
    *,
    player_visible: bool,
) -> LoreEntry:
    """A quest page (lane 8 PR 4) — the old ``PlotThread`` scenery this file
    used before quests became pages. *player_visible* is the page's
    audience: ``table`` lets the whole campaign read it, ``gm`` nobody else."""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title=title,
        body="",
        audience_kind="table" if player_visible else "gm",
    )
    db.add(entry)
    await db.flush()
    db.add(QuestDetails(lore_entry_id=entry.id, status=status))
    await db.flush()
    return entry


# ── _truncate_recap_excerpt ─────────────────────────────────────────────────


def test_truncate_recap_excerpt_leaves_short_text_untouched():
    text = "The party defeated the goblin ambush."
    assert _truncate_recap_excerpt(text) == text


def test_truncate_recap_excerpt_breaks_on_word_boundary():
    text = "word " * 400  # far over the 1024 limit
    truncated = _truncate_recap_excerpt(text)
    assert len(truncated) <= 1024
    assert truncated.endswith("…")
    # Never chops a word in half — the char before the ellipsis is either a
    # full word or whitespace, not a partial "wor".
    assert not truncated[:-1].endswith("wor")


# ── _build_reminder_recap — excerpt selection ───────────────────────────────


async def _make_session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    audio_processing_status: AudioProcessingStatus | None,
    summary: str | None,
    confirmed_time: datetime | None = None,
    created_at: datetime | None = None,
    approved: bool | None = None,
    posted: bool = False,
) -> Session:
    """A past session. ``approved`` is the GM's sign-off (``content_approved_at``),
    which is what the recap selects on since D96. Left unset, it follows the
    audio status these tests were written against — ``approved`` and
    ``trashed`` were the old stand-in for sign-off — so each older test still
    describes the session it meant to."""
    if approved is None:
        approved = audio_processing_status in (
            AudioProcessingStatus.approved,
            AudioProcessingStatus.trashed,
        )
    s = Session(
        campaign_id=campaign.id,
        title="Past Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_processing_status=audio_processing_status,
        summary=summary,
        confirmed_time=confirmed_time,
        content_approved_at=datetime.now(timezone.utc) if approved else None,
        content_approved_by_id=gm_user.id if approved else None,
        # A draft the bot posted before D96 — public already, so cleared.
        summary_discord_message_id="555444333222111000" if posted else None,
    )
    if created_at is not None:
        s.created_at = created_at
    db.add(s)
    await db.flush()
    return s


async def test_recap_returns_empty_when_no_approved_summary_exists(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    # A "ready" (pre-approval) session with a summary must be skipped.
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="Not yet approved.",
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap == {}


async def test_recap_uses_latest_approved_side_summary(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    now = datetime.now(timezone.utc)
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="Older approved summary.",
        confirmed_time=now - timedelta(days=14),
    )
    newest = await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.trashed,
        summary="Newest approved-side summary.",
        confirmed_time=now - timedelta(days=7),
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap["recap_excerpt"] == newest.summary


async def test_recap_excludes_ready_and_empty_summary_sessions(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="Awaiting GM approval.",
    )
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="",  # empty summary, must be skipped
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap == {}


async def test_recap_skips_a_summary_whose_audio_was_binned_but_not_approved(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """D96. "Bin it once transcribed" trashes the audio the moment processing
    finishes, so ``trashed`` no longer means the GM has looked. The summary is
    unreviewed, and must not open the next session's reminder in Discord."""
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.trashed,
        summary="Unreviewed: the accord was signed at the amber gate.",
        approved=False,
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap == {}


async def test_recap_uses_an_approved_summary_whatever_the_audio_did(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The sign-off is the test, not the audio: a summary the GM wrote by hand
    and approved (no recording at all) is as good as a transcribed one."""
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    approved = await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=None,
        summary="Approved: Ossian Vale kept the second copy.",
        approved=True,
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap["recap_excerpt"] == approved.summary


async def test_recap_uses_a_summary_already_posted_before_d96(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Its draft is in the channel already, so it is cleared for Discord
    without an approval (the owner's call on D96)."""
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    posted = await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="Posted: the accord was read aloud at the amber gate.",
        approved=False,
        posted=True,
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap["recap_excerpt"] == posted.summary


async def test_recap_excerpt_is_truncated_to_1024_chars(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    long_summary = "The party " + ("adventured through the dungeon " * 60)
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary=long_summary,
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert len(recap["recap_excerpt"]) <= 1024
    assert recap["recap_excerpt"].endswith("…")


# ── _build_reminder_recap — open_threads filtering ──────────────────────────


async def test_recap_open_threads_filters_player_visible_and_status(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="Something happened.",
    )

    await _quest(
        db, campaign, "The Missing Heir", QuestStatus.active, player_visible=True
    )
    await _quest(
        db, campaign, "Rumors of a Dragon", QuestStatus.rumored, player_visible=True
    )
    await _quest(
        db,
        campaign,
        "Secret Villain Identity",
        QuestStatus.active,
        player_visible=False,  # must never leak to players
    )
    await _quest(
        db,
        campaign,
        "Already Resolved Quest",
        QuestStatus.completed,
        player_visible=True,
    )

    recap = await _build_reminder_recap(db, campaign, upcoming.id)

    assert set(recap["open_threads"]) == {"The Missing Heir", "Rumors of a Dragon"}
    assert "Secret Villain Identity" not in recap["open_threads"]
    assert "Already Resolved Quest" not in recap["open_threads"]


async def test_recap_open_threads_capped_at_five(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    for i in range(8):
        await _quest(
            db, campaign, f"Quest {i}", QuestStatus.active, player_visible=True
        )

    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert len(recap["open_threads"]) == 5


async def test_recap_omits_open_threads_key_when_none_match(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    await _quest(
        db, campaign, "GM Private Thread", QuestStatus.active, player_visible=False
    )

    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert "open_threads" not in recap


# ── Wiring into _poll_session_reminders_async ───────────────────────────────


async def test_recap_attaches_only_on_final_offset(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-123"
    campaign.reminder_offsets_minutes = [24 * 60, 60]
    campaign.recap_in_reminder = True

    now = datetime.now(timezone.utc)
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="Last time, the party stormed the keep.",
    )

    upcoming = Session(
        campaign_id=campaign.id,
        title="Next Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(minutes=60, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(upcoming)
    await db.flush()

    published = []

    def _capture(payload):
        published.append(payload)

    with patch("app.tasks.reminder_tasks.publish_bot_event", side_effect=_capture):
        await _poll_session_reminders_async()

    assert len(published) == 1
    extra = published[0]["extra"]
    assert extra["hours_until"] == 1.0
    assert "recap_excerpt" in extra
    assert extra["recap_excerpt"] == "Last time, the party stormed the keep."


async def test_recap_absent_on_non_final_offset(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-123"
    campaign.reminder_offsets_minutes = [24 * 60, 60]
    campaign.recap_in_reminder = True

    now = datetime.now(timezone.utc)
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="Last time, the party stormed the keep.",
    )

    upcoming = Session(
        campaign_id=campaign.id,
        title="Next Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(minutes=24 * 60, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(upcoming)
    await db.flush()

    published = []

    def _capture(payload):
        published.append(payload)

    with patch("app.tasks.reminder_tasks.publish_bot_event", side_effect=_capture):
        await _poll_session_reminders_async()

    assert len(published) == 1
    extra = published[0]["extra"]
    assert extra["hours_until"] == 24.0
    assert "recap_excerpt" not in extra
    assert "open_threads" not in extra


async def test_recap_disabled_via_campaign_setting(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-123"
    campaign.reminder_offsets_minutes = [60]
    campaign.recap_in_reminder = False

    now = datetime.now(timezone.utc)
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="Last time, the party stormed the keep.",
    )

    upcoming = Session(
        campaign_id=campaign.id,
        title="Next Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(minutes=60, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(upcoming)
    await db.flush()

    published = []

    def _capture(payload):
        published.append(payload)

    with patch("app.tasks.reminder_tasks.publish_bot_event", side_effect=_capture):
        await _poll_session_reminders_async()

    assert len(published) == 1
    extra = published[0]["extra"]
    assert "recap_excerpt" not in extra
    assert "open_threads" not in extra
