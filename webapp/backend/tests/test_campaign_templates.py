"""Starting a campaign from something: templates and the one-shot (#727).

What is worth testing here is not that each preset writes its values — that is
a dict — but the three claims around it: that a request naming neither behaves
exactly as it did before, that "the setup of one of yours" copies settings and
*nothing* from the story, and that the one-shot's session is a real session
rather than a row inserted alongside one.

The #743 fix rides along, and has its own section at the foot.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import (
    Campaign,
    CampaignMember,
    DEFAULT_SCHEDULING_MODES,
    MemberRole,
)
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_feedback import MAX_FEEDBACK_LENGTH
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.services import campaign_service

ENDPOINT = "/api/campaigns"


async def _sessions_of(db: AsyncSession, campaign_id) -> list[Session]:
    rows = await db.execute(
        select(Session).where(Session.campaign_id == uuid.UUID(str(campaign_id)))
    )
    return list(rows.scalars().all())


# ── Neither: today's behaviour, exactly ───────────────────────────────────────


async def test_a_plain_create_is_untouched(gm_client: AsyncClient):
    """No template and no one_shot must leave every new field at its default."""
    resp = await gm_client.post(ENDPOINT, json={"name": "Tidewater Nights"})

    assert resp.status_code == 201
    body = resp.json()
    assert body["is_one_shot"] is False
    assert body["default_scheduling_mode"] is None
    assert body["reminder_offsets_minutes"] is None
    assert body["vote_auto_close_hours"] is None


# ── The two named templates ───────────────────────────────────────────────────


async def test_weekly_sets_two_reminders_and_a_direct_default(gm_client: AsyncClient):
    """The template's own words: a reminder the day before and two hours before."""
    resp = await gm_client.post(
        ENDPOINT, json={"name": "Tidewater Nights", "template": "weekly"}
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["reminder_offsets_minutes"] == [1440, 120]
    assert body["default_scheduling_mode"] == "direct"
    assert body["is_one_shot"] is False


async def test_weekly_does_not_create_the_series_or_any_session(
    gm_client: AsyncClient, db: AsyncSession
):
    """The template says how; a series needs a day and a time nobody asked for."""
    resp = await gm_client.post(
        ENDPOINT, json={"name": "Tidewater Nights", "template": "weekly"}
    )
    campaign_id = resp.json()["id"]

    assert await _sessions_of(db, campaign_id) == []

    from app.models.session_series import SessionSeries

    series = await db.execute(
        select(SessionSeries).where(SessionSeries.campaign_id == uuid.UUID(campaign_id))
    )
    assert series.scalars().all() == []


async def test_biweekly_vote_sets_one_reminder_and_closes_the_vote_itself(
    gm_client: AsyncClient,
):
    """A vote that never closes is a vote that never becomes a session."""
    resp = await gm_client.post(
        ENDPOINT, json={"name": "Tidewater Nights", "template": "biweekly_vote"}
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["reminder_offsets_minutes"] == [1440]
    assert body["default_scheduling_mode"] == "vote"
    assert body["vote_auto_close_hours"] == (
        campaign_service.VOTE_AUTO_CLOSE_DEFAULT_HOURS
    )


async def test_an_unknown_template_name_is_refused(gm_client: AsyncClient):
    resp = await gm_client.post(
        ENDPOINT, json={"name": "Nope", "template": "fortnightly_ish"}
    )

    assert resp.status_code == 422


async def test_a_field_named_in_the_request_beats_the_template(gm_client: AsyncClient):
    """The preset is a starting point. A field you send is a field you get."""
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": "weekly",
            "reminder_offsets_minutes": [60],
        },
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["reminder_offsets_minutes"] == [60]
    # …and the rest of the template still applies.
    assert body["default_scheduling_mode"] == "direct"


async def test_a_template_and_a_one_shot_together_are_refused(gm_client: AsyncClient):
    """Radio buttons, not checkboxes: there is no one-shot weekly campaign."""
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "Both", "template": "weekly", "one_shot": {"when_text": "soon"}},
    )

    assert resp.status_code == 422


# ── The one-shot preset ───────────────────────────────────────────────────────


async def test_a_one_shot_is_flagged_and_stripped_back(gm_client: AsyncClient):
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "The Salt Chapel", "one_shot": {"when_text": "Sat 4 Oct"}},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["is_one_shot"] is True
    assert body["reminder_offsets_minutes"] == [1440]
    assert body["journal_entry_enabled"] is False


async def test_a_one_shot_with_a_time_pencils_in_that_time(
    gm_client: AsyncClient, db: AsyncSession
):
    when = (datetime.now(timezone.utc) + timedelta(days=12)).replace(microsecond=0)
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "The Salt Chapel", "one_shot": {"when": when.isoformat()}},
    )
    campaign_id = resp.json()["id"]

    sessions = await _sessions_of(db, campaign_id)
    assert len(sessions) == 1
    session = sessions[0]
    # Pencilled in, not fixed: tentative, so it stays proposed until confirmed.
    assert session.scheduling_mode == SchedulingMode.tentative
    assert session.status == SessionStatus.proposed
    assert session.title == "The Salt Chapel"
    slots = (
        (await db.execute(select(TimeSlot).where(TimeSlot.session_id == session.id)))
        .scalars()
        .all()
    )
    assert [s.proposed_time for s in slots] == [when]


async def test_a_one_shot_on_a_day_with_no_time_yet_holds_the_day(
    gm_client: AsyncClient, db: AsyncSession
):
    """R1-7, D107: the one-shot's "when" is a calendar date, and a time is
    optional. A day with no time is not an instant, so no slot is invented for
    it — the day is kept on the pencilled-in session, in words, until the GM
    sets the time."""
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "The Salt Chapel", "one_shot": {"day": "2026-10-03"}},
    )
    assert resp.status_code == 201
    sessions = await _sessions_of(db, resp.json()["id"])
    assert len(sessions) == 1
    session = sessions[0]
    assert session.scheduling_mode == SchedulingMode.tentative
    assert session.status == SessionStatus.proposed
    assert session.description == (
        "Pencilled in for Saturday 3 October 2026. The time is still to be set."
    )
    slots = (
        (await db.execute(select(TimeSlot).where(TimeSlot.session_id == session.id)))
        .scalars()
        .all()
    )
    assert slots == []


async def test_a_one_shot_with_a_day_and_a_time_takes_the_time(
    gm_client: AsyncClient, db: AsyncSession
):
    """Both sent (the form sends the day either way): the time is the answer,
    and the day adds no second line."""
    when = datetime(2026, 10, 4, 0, 30, tzinfo=timezone.utc)
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "The Salt Chapel",
            "timezone": "America/Chicago",
            "one_shot": {"day": "2026-10-03", "when": when.isoformat()},
        },
    )
    assert resp.status_code == 201
    assert resp.json()["timezone"] == "America/Chicago"
    session = (await _sessions_of(db, resp.json()["id"]))[0]
    assert session.description is None
    slots = (
        (await db.execute(select(TimeSlot).where(TimeSlot.session_id == session.id)))
        .scalars()
        .all()
    )
    assert [s.proposed_time for s in slots] == [when]


async def test_a_one_shot_with_only_words_keeps_the_words(
    gm_client: AsyncClient, db: AsyncSession
):
    """A free-text date is not a date; guessing one would schedule a reminder."""
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "The Salt Chapel",
            "one_shot": {"when_text": "Sat 4 Oct, afternoon"},
        },
    )
    campaign_id = resp.json()["id"]

    sessions = await _sessions_of(db, campaign_id)
    assert len(sessions) == 1
    session = sessions[0]
    assert session.scheduling_mode == SchedulingMode.tentative
    assert session.status == SessionStatus.proposed
    assert session.description == "When, roughly: Sat 4 Oct, afternoon"
    assert session.confirmed_time is None
    slots = (
        (await db.execute(select(TimeSlot).where(TimeSlot.session_id == session.id)))
        .scalars()
        .all()
    )
    assert slots == []


async def test_the_one_shot_session_goes_through_create_session(
    gm_client: AsyncClient,
):
    """The notification hook has to fire, which is why it is not a bare INSERT.

    Spying on ``notify_campaign`` rather than on a Celery ``.delay`` because on
    a brand-new campaign there is nobody to deliver to: the creator is the only
    member and ``notify`` drops the actor, so no external delivery is queued
    (asserted separately below). What this proves is that the session took the
    ordinary creation path rather than being inserted alongside one.
    """
    with patch(
        "app.services.notification_service.notify_campaign",
        new=AsyncMock(return_value=[]),
    ) as spy:
        resp = await gm_client.post(
            ENDPOINT,
            json={"name": "The Salt Chapel", "one_shot": {"when_text": "Sat 4 Oct"}},
        )

    assert resp.status_code == 201
    spy.assert_awaited_once()
    assert spy.await_args.kwargs["subject_type"] == "session"
    assert spy.await_args.kwargs["kind"].value == "session_scheduled"


async def test_the_one_shot_tells_nobody_because_there_is_nobody(
    gm_client: AsyncClient,
):
    """A campaign one second old has one member, and it is the person who made it."""
    with patch("app.tasks.notifications.deliver_notification") as task:
        resp = await gm_client.post(
            ENDPOINT,
            json={"name": "The Salt Chapel", "one_shot": {"when_text": "Sat 4 Oct"}},
        )

    assert resp.status_code == 201
    task.delay.assert_not_called()


# ── "The setup of one of yours" ───────────────────────────────────────────────


@pytest.fixture
async def furnished_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User, player_user: User
) -> Campaign:
    """A campaign with settings worth copying and a story that must not be."""
    campaign.timezone = "Europe/Lisbon"
    campaign.reminder_offsets_minutes = [2880, 30]
    campaign.default_scheduling_mode = "vote"
    campaign.vote_notification_mode = "all_voted"
    campaign.vote_auto_close_hours = 12
    campaign.quorum_min_players = 3
    campaign.recap_email_enabled = True
    campaign.journal_entry_enabled = True
    campaign.narrative_style = "wry"
    campaign.transcription_language = "en"
    campaign.recap_in_reminder = False
    campaign.players_can_add_loot = True
    campaign.highlights_max_quotes = 9
    campaign.highlights_in_discord = False
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 14
    campaign.recording_start_window_minutes = 45
    campaign.advancement = "milestone"
    # …and the things that must stay behind.
    campaign.description = "A drowned city and the people who sold it"
    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/abc"
    campaign.guild_id = "123456789"
    campaign.notification_channel_id = "987654321"
    campaign.analytics_share_token = "share-me-not"
    campaign.is_one_shot = True
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    db.add(
        Session(
            campaign_id=campaign.id,
            title="Session 12",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm_user.id,
        )
    )
    await db.flush()
    return campaign


async def test_from_one_of_yours_copies_the_settings(
    gm_client: AsyncClient, furnished_campaign: Campaign, db: AsyncSession
):
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": {"from_campaign_id": str(furnished_campaign.id)},
        },
    )

    assert resp.status_code == 201
    new = await db.get(Campaign, uuid.UUID(resp.json()["id"]))
    for field in campaign_service.SETTINGS_COPIED_FROM_TEMPLATE:
        assert getattr(new, field) == getattr(furnished_campaign, field), field


async def test_from_one_of_yours_copies_nothing_else(
    gm_client: AsyncClient, furnished_campaign: Campaign, db: AsyncSession
):
    """Nothing from its story comes with it — nor its wiring, nor its people."""
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": {"from_campaign_id": str(furnished_campaign.id)},
        },
    )
    new_id = uuid.UUID(resp.json()["id"])
    new = await db.get(Campaign, new_id)

    assert new.name == "Tidewater Nights"
    assert new.description is None
    assert new.discord_webhook_url is None
    assert new.guild_id is None
    assert new.notification_channel_id is None
    assert new.analytics_share_token is None
    # A new campaign is new, whatever the source happened to be.
    assert new.is_one_shot is False
    assert await _sessions_of(db, new_id) == []
    members = (
        (
            await db.execute(
                select(CampaignMember).where(CampaignMember.campaign_id == new_id)
            )
        )
        .scalars()
        .all()
    )
    assert [m.user_id for m in members] == [new.owner_id]


async def test_the_copied_list_is_not_the_same_list(
    gm_client: AsyncClient, furnished_campaign: Campaign, db: AsyncSession
):
    """Two campaigns must not share one JSONB list object.

    The same trap as the module-level presets: an in-place edit to either
    campaign's reminder offsets would otherwise quietly rewrite the other's.
    """
    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": {"from_campaign_id": str(furnished_campaign.id)},
        },
    )
    new = await db.get(Campaign, uuid.UUID(resp.json()["id"]))

    assert new.reminder_offsets_minutes == furnished_campaign.reminder_offsets_minutes
    assert (
        new.reminder_offsets_minutes is not furnished_campaign.reminder_offsets_minutes
    )


async def test_two_campaigns_from_one_template_do_not_share_a_list(
    gm_client: AsyncClient, db: AsyncSession
):
    first = await gm_client.post(ENDPOINT, json={"name": "One", "template": "weekly"})
    second = await gm_client.post(ENDPOINT, json={"name": "Two", "template": "weekly"})

    a = await db.get(Campaign, uuid.UUID(first.json()["id"]))
    b = await db.get(Campaign, uuid.UUID(second.json()["id"]))
    assert a.reminder_offsets_minutes == b.reminder_offsets_minutes
    assert a.reminder_offsets_minutes is not b.reminder_offsets_minutes
    assert (
        a.reminder_offsets_minutes
        is not campaign_service.TEMPLATE_PRESETS["weekly"]["reminder_offsets_minutes"]
    )


async def test_from_a_strangers_campaign_is_refused(
    player_client: AsyncClient, campaign: Campaign
):
    """Not a member, not the owner, not a GM — 403, and nothing is created."""
    resp = await player_client.post(
        ENDPOINT,
        json={
            "name": "Borrowed",
            "template": {"from_campaign_id": str(campaign.id)},
        },
    )

    assert resp.status_code == 403


async def test_from_a_campaign_you_only_play_in_is_refused(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    """A player has never been shown most of these settings."""
    resp = await player_client.post(
        ENDPOINT,
        json={
            "name": "Borrowed",
            "template": {"from_campaign_id": str(campaign_with_player.id)},
        },
    )

    assert resp.status_code == 403


async def test_from_a_campaign_you_own_but_only_play_in_is_allowed(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
):
    """Ownership is a claim on the setup even when the role is not (#644)."""
    campaign_with_player.owner_id = player_user.id
    campaign_with_player.reminder_offsets_minutes = [999]
    await db.flush()

    resp = await player_client.post(
        ENDPOINT,
        json={
            "name": "Mine",
            "template": {"from_campaign_id": str(campaign_with_player.id)},
        },
    )

    assert resp.status_code == 201
    assert resp.json()["reminder_offsets_minutes"] == [999]


async def test_from_a_campaign_that_does_not_exist_is_a_404(gm_client: AsyncClient):
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "Ghost", "template": {"from_campaign_id": str(uuid.uuid4())}},
    )

    assert resp.status_code == 404


async def test_from_a_trashed_campaign_is_a_404(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """To everything outside the trash view, a deleted campaign does not exist."""
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "Ghost", "template": {"from_campaign_id": str(campaign.id)}},
    )

    assert resp.status_code == 404


# ── #743: the eight settings that were declared and dropped ───────────────────


async def test_every_setting_the_create_body_declares_is_applied(
    gm_client: AsyncClient,
):
    """#743. ``CampaignCreate`` declared these, validated them, then binned them.

    They are honoured rather than removed because the validation was already
    there and is already the same code ``PATCH`` runs — the module-level
    ``_validate_*`` functions in ``app.schemas.campaign`` are shared between the
    two models, so there was nothing to duplicate.
    """
    body = {
        "name": "Everything",
        "guild_id": "111222333444555666",
        "notification_channel_id": "666555444333222111",
        "vote_notification_mode": "each_vote",
        "vote_auto_close_hours": 36,
        "recap_email_enabled": True,
        "journal_entry_enabled": True,
        "narrative_style": "gothic",
        "transcription_language": "en",
    }
    resp = await gm_client.post(ENDPOINT, json=body)

    assert resp.status_code == 201
    got = resp.json()
    for field, expected in body.items():
        assert got[field] == expected, field


async def test_an_invalid_setting_is_still_refused_at_the_boundary(
    gm_client: AsyncClient,
):
    """Honouring them does not mean trusting them."""
    resp = await gm_client.post(
        ENDPOINT, json={"name": "Bad", "vote_notification_mode": "whenever"}
    )

    assert resp.status_code == 422


async def test_the_booleans_keep_their_defaults_when_sent_as_null(
    gm_client: AsyncClient,
):
    """Their columns are NOT NULL, so an explicit null means "I did not choose"."""
    resp = await gm_client.post(
        ENDPOINT,
        json={"name": "Nulls", "recap_email_enabled": None, "template": "weekly"},
    )

    assert resp.status_code == 201
    assert resp.json()["recap_email_enabled"] is False


# ── The flag on the way back out ──────────────────────────────────────────────


async def test_the_list_and_the_detail_both_say_whether_it_is_a_one_shot(
    gm_client: AsyncClient,
):
    created = await gm_client.post(
        ENDPOINT, json={"name": "The Salt Chapel", "one_shot": {"when_text": "Sat"}}
    )
    campaign_id = created.json()["id"]

    detail = await gm_client.get(f"{ENDPOINT}/{campaign_id}")
    assert detail.json()["is_one_shot"] is True

    listing = await gm_client.get(ENDPOINT)
    row = next(c for c in listing.json() if c["id"] == campaign_id)
    assert row["is_one_shot"] is True


# ── The migration ─────────────────────────────────────────────────────────────

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "a6b7c8d9ebfc_campaign_templates_and_session_feedback.py"
)


def _migration_module():
    from importlib import util

    spec = util.spec_from_file_location("a6b7c8d9ebfc", _MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "exactly one head" assertion travels with the newest migration and has
    moved on to ``test_notifications`` with ``b8c9d0e1f2a3`` (#727). What stays
    here is the narrower fact this file is responsible for: that the templates
    migration is still where it was put, on top of the notifications one.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("a6b7c8d9ebfc").down_revision == "f5a6b7c8d9eb"


def test_the_check_in_the_migration_is_the_tuple_in_the_model():
    """The CHECK is what constrains the column; a disagreeing model tuple is a
    lie about what the column can hold."""
    module = _migration_module()
    values = tuple(
        part.strip().strip("'") for part in module.SCHEDULING_MODES_SQL.split(",")
    )

    assert values == DEFAULT_SCHEDULING_MODES
    assert module.MAX_FEEDBACK_LENGTH == MAX_FEEDBACK_LENGTH


def test_the_check_matches_the_scheduling_modes_sessions_actually_use():
    """The campaign default has to be a mode a session can be created in."""
    assert set(DEFAULT_SCHEDULING_MODES) == {m.value for m in SchedulingMode}


def test_the_migration_follows_the_house_style():
    source = _MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


async def test_from_one_of_yours_clamps_retention_to_the_cap(
    gm_client: AsyncClient, furnished_campaign: Campaign, db: AsyncSession
):
    """A template's over-cap span does not become the new campaign's (D24, #729).

    The read clamp already means nothing is *kept* longer than the cap however
    the column got its value, so this is not about deletion. It is about the
    number a GM is shown: a clone whose Settings form said "900 days" on a
    server that deletes at 30 would be the exact confusion D24 exists to end,
    and this path never meets the check `update_campaign` applies.
    """
    from app.services import settings_service

    furnished_campaign.audio_retention_mode = "retain_indefinitely"
    furnished_campaign.audio_retention_days = 900
    await db.flush()

    await settings_service.set_audio_retention_policy(
        db, "trash_after_approval", 7, max_mode="retain_days", max_days=30
    )

    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": {"from_campaign_id": str(furnished_campaign.id)},
        },
    )
    assert resp.status_code == 201

    new = await db.get(Campaign, uuid.UUID(resp.json()["id"]))
    assert new.audio_retention_mode == "retain_days"
    assert new.audio_retention_days == 30
    # And the source is untouched: clamping a copy is not an edit of the original.
    assert furnished_campaign.audio_retention_mode == "retain_indefinitely"
    assert furnished_campaign.audio_retention_days == 900


async def test_from_one_of_yours_leaves_an_inheriting_field_inheriting(
    gm_client: AsyncClient, furnished_campaign: Campaign, db: AsyncSession
):
    """A null still means "inherit" after the clamp.

    Writing the cap into a field that was inheriting would turn an inheriting
    campaign into an overriding one, and it would then stop following the
    instance the day the default moves.
    """
    from app.services import settings_service

    furnished_campaign.transcript_retention_mode = None
    furnished_campaign.transcript_retention_months = None
    await db.flush()

    await settings_service.set_transcript_retention_policy(
        db, "retain_months", 12, max_mode="retain_months", max_months=24
    )

    resp = await gm_client.post(
        ENDPOINT,
        json={
            "name": "Tidewater Nights",
            "template": {"from_campaign_id": str(furnished_campaign.id)},
        },
    )
    assert resp.status_code == 201

    new = await db.get(Campaign, uuid.UUID(resp.json()["id"]))
    assert new.transcript_retention_mode is None
    assert new.transcript_retention_months is None
