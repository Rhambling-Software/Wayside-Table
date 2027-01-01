"""The bell, its settings, and who is allowed to hear what (#655).

The thing worth testing here is not that a row can be written. It is that a row
only ever reaches somebody the event was for, that it stops being readable the
moment they lose access to what it is about, and that turning today's one email
opt-in into a grid changes nobody's mail.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import (
    NOTIFICATION_CATEGORIES,
    NOTIFICATION_CHANNELS,
    NOTIFICATION_KINDS,
    CampaignMute,
    Notification,
    NotificationDelivery,
    NotificationKind,
    NotificationSetting,
)
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.services import notification_service, notification_settings_service

BELL = "/api/me/notifications"
SETTINGS = "/api/me/notification-settings"


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _row(
    db: AsyncSession,
    user: User,
    *,
    kind: NotificationKind = NotificationKind.session_confirmed,
    campaign: Campaign | None = None,
    subject_type: str = "session",
    subject_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
) -> Notification:
    notification = Notification(
        user_id=user.id,
        campaign_id=campaign.id if campaign else None,
        kind=kind.value,
        subject_type=subject_type,
        subject_id=subject_id or uuid.uuid4(),
    )
    if created_at is not None:
        notification.created_at = created_at
    db.add(notification)
    await db.flush()
    return notification


async def _smtp(db: AsyncSession) -> None:
    from app.services import settings_service

    await settings_service.set_setting(
        db,
        settings_service.KEY_SMTP,
        {
            "host": "smtp.test.example",
            "port": 587,
            "username": "",
            "password": "",
            "from_address": "noreply@test.example",
            "use_tls": False,
        },
    )
    await db.flush()


async def _bot(db: AsyncSession) -> None:
    """A configured bot: both halves, because availability wants both."""
    from app.services import settings_service

    await settings_service.set_setting(
        db, settings_service.KEY_BOT_URL, {"url": "http://bot:8080"}
    )
    await settings_service.set_setting(
        db, settings_service.KEY_BOT_API_KEY, {"key": "bot-key-for-tests"}
    )
    await db.flush()


# ── The enum is one list, in three places ─────────────────────────────────────


_VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"
_MIGRATION = _VERSIONS / "f5a6b7c8d9eb_notifications.py"
_RECAPS_MIGRATION = _VERSIONS / "b8c9d0e1f2a3_recaps_notification_category.py"
_FAILED_KIND_MIGRATION = _VERSIONS / "d6e7f8a9b1c2_notification_transcript_failed.py"


def _module(path: Path, name: str):
    from importlib import util

    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration_module():
    return _module(_MIGRATION, "f5a6b7c8d9eb")


def _recaps_migration_module():
    return _module(_RECAPS_MIGRATION, "b8c9d0e1f2a3")


def _failed_kind_migration_module():
    return _module(_FAILED_KIND_MIGRATION, "d6e7f8a9b1c2")


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def test_the_checks_in_the_migration_are_the_lists_in_the_model():
    """The CHECK is what constrains the column, so the model's tuple has to be
    the same list or one of the two is lying about what a kind can be.

    Categories are checked against ``b8c9d0e1f2a3`` and kinds against
    ``d6e7f8a9b1c2`` rather than here, because those migrations widened the
    CHECKs and their lists are the ones in force; ``f5a6b7c8d9eb``'s are
    historical facts and are asserted as such below.
    """
    module = _migration_module()

    assert _values(module.CHANNELS_SQL) == NOTIFICATION_CHANNELS


def test_the_widened_kind_check_is_the_list_in_the_model():
    """``transcript_failed`` exists in both places or in neither (D96).

    ``d6e7f8a9b1c2``'s list was the one in force until ``7e5afe7a1b2c`` widened
    it again with ``safety_waiting`` (lane 7), then ``f1a3c5e7b9d2`` (lane 9 A)
    with the server-owner kinds, then ``7f2d0c1a3b4e`` (lane 7 PR 2) with the
    discussion kinds, then ``10a1b2c3d4e5`` (lane 10 PR 2) with its four, then
    ``10b2c3d4e5f6`` (lane 10 PR 4b, O10) with ``reveal_taken_back``, then
    ``8a7b8c9d0e1f`` (lane 8 PR 5, D61) with ``handout_shown``;
    ``tests/wiki/test_handouts_migration`` holds that last one, the union, to
    the model. This one is a historical fact: the model's list as it was,
    without any kind added since.
    """
    widened = _failed_kind_migration_module()

    later = {
        "safety_waiting",
        "server_ownership_offer",
        "campaign_handed_on",
        "thread_started",
        "thread_reply",
        "rumour_decided",
        "thread_widened",
        "session_reminder",
        "session_at_risk",
        "audio_deletion_pending",
        "feedback_requested",
        "reveal_taken_back",
        "handout_shown",
        # ``c1007a1b2c3d`` (#1007, D255);
        # ``tests/sheets/test_level_waiting_migration`` holds the union in
        # force to the model now.
        "level_waiting",
        # ``a125c0b1e5e1`` (#125, Q190).
        "campaign_invitation",
        # ``e1541a1b2c3d`` (#1541).
        "voices_to_name",
        "backup_failed",  # ``f1602a1b2c3d`` (#1602)
        "erasure_finished",  # ``f1582a1b2c3d`` (#1582)
        "erasure_incomplete",
        "vote_undecided",  # ``f1636a1b2c3d`` (#1636)
        "admin_processing_again",
        "admin_new_summary",
        "admin_stopped_processing",
        "admin_wiki_suggestions",
        "ai_turned_on",  # ``a1857b2c3d4e`` (#1857)
        "ai_turned_off",
        "server_filling_up",  # ``a1152b2c3d4e`` (#1152)
        "added_to_campaign",  # ``a1151b2c3d4e`` (#1151)
    }
    assert _values(widened.KINDS_SQL) == tuple(
        k for k in NOTIFICATION_KINDS if k not in later
    )
    # What a downgrade narrows back to is exactly what the older one wrote.
    assert _values(widened.KINDS_SQL_BEFORE) == _values(_migration_module().KINDS_SQL)


def test_the_widened_category_check_is_a_historical_fact():
    """``recaps`` exists in both places or in neither (#727, D48).

    ``b8c9d0e1f2a3``'s list was the one in force until ``10d4e5f6a7b8`` (D232,
    lane 10 PR 3) widened it again with ``session_feedback`` —
    ``test_session_feedback_category_migration`` holds that one, the list
    actually in force, to the model. This one is a historical fact: the list
    as it was, without ``session_feedback``.
    """
    widened = _recaps_migration_module()

    assert _values(widened.CATEGORIES_SQL) == (
        "sessions",
        "recaps",
        "discussions",
        "wiki",
        "gm_tasks",
    )
    # And what it narrows back to on a downgrade is what the older migration
    # wrote, so the two halves of the chain agree about the way out.
    assert _values(widened.CATEGORIES_SQL_BEFORE) == _values(
        _migration_module().CATEGORIES_SQL
    )


def test_this_migration_is_still_in_the_chain():
    """Where these revisions sit.

    The "one head" assertion follows the newest migration by convention: it
    lived here while ``f5a6b7c8d9eb`` was the tip, moved to
    ``test_campaign_templates`` when ``a6b7c8d9ebfc`` landed on top, came back
    with ``b8c9d0e1f2a3``, moved to ``test_backup_log_migration`` when
    ``d0e1f2a3b4c5`` (#753) landed on top of that, on to
    ``test_audio_processed_at_migration`` with ``e1f2a3b4c5d6`` (#791), and on
    to ``test_session_number`` with ``f3a4b5c6d7e8`` (#760), and on to
    ``test_review_tables_migration`` with ``c5d6e7f8a9b1`` (lane 4), and on to
    ``test_cancel_reason_migration`` with ``d7e8f9a0b1c3`` (D101), and on to
    ``test_summary_on_approval`` with ``d6e7f8a9b1c2`` (D96), and on to
    ``test_notes_migration`` with ``e9a0b1c2d3f4`` (D97), and on to
    ``test_audio_deleted_at_migration`` with ``a9b0c1d2e3f5`` (SESS-3, #730),
    and on to ``test_scenes_migration`` with ``b2c4d6e8f0a1`` (#689, lane 5),
    and on to ``test_shelf_cards_migration`` with ``c3d5e7f9a1b2`` (lane 5),
    and on to ``test_started_at_quick_note_migration`` with ``d4e6f8a0b2c3``
    (D116, #731), and on to ``test_safety_migration`` with ``7e5afe7a1b2c``
    (lane 7), and on to ``test_drop_scene_text_migration`` with ``e5f7a9b1c3d4``
    (lane 5 PR 4b, re-chained at merge), and on to
    ``test_backup_archive_paths_migration`` with ``a2c4e6f8b0d1`` (#795), and on
    to ``test_discord_webhook_fallback_removal_migration`` with ``c4e6a8b0d2f1``
    (lane 9 B1, D67, re-chained at merge), and on to
    ``test_server_owner_migration`` with ``f1a3c5e7b9d2`` (lane 9 A, D68), and
    on to ``test_media_archive_path_and_bot_token_removal_migration`` with
    ``b3d5f7a9c1e4`` (lane 9 B2, #795, IS-396, D139, A2, re-chained at merge),
    and on to ``test_prep_sheets_migration`` with ``b8c0d2e4f6a7`` (lane 6,
    re-chained onto ``e5f7a9b1c3d4``, then ``c4e6a8b0d2f1`` and then
    ``b3d5f7a9c1e4`` at merges), and on to
    ``test_generation_history_migration`` with ``f6a8b0c2d4e5`` (lane 6 PR 2),
    and on to ``test_planning_migration`` with ``a7b9c1d3e5f6`` (lane 6 PR 3),
    and on to ``test_drop_generation_pinned_migration`` with ``d6f8b0c2e4a7``
    (lane 6, P12), and on to ``test_discussions_migration`` with
    ``7d15c0a1b2e3`` (lane 7, re-chained onto ``e5f7a9b1c3d4`` and then onto
    ``d6f8b0c2e4a7`` at merges), and on to
    ``test_discussion_notifications_migration`` with ``7f2d0c1a3b4e`` (lane 7
    PR 2, whose kind CHECK is the union of everything before it), and on to
    ``tests/wiki/test_wiki_migration`` with ``8a1b2c3d4e5f`` (lane 8 PR 1:
    page audiences, and the notes moved into the text), and on to
    ``test_outbound_notifications_migration`` with ``10a1b2c3d4e5`` (lane 10
    PR 2, #736: written on ``c4e6a8b0d2f1``, re-chained onto ``8a1b2c3d4e5f``
    at merge; its kind CHECK is the union of everything before it), and on to
    ``test_recording_tests_migration`` with ``10c3d4e5f6a7`` (lane 10 PR 6,
    D124: written on ``c4e6a8b0d2f1``, re-chained onto ``10a1b2c3d4e5`` at
    merge), and on to ``test_session_feedback_category_migration`` with
    ``10d4e5f6a7b8`` (lane 10 PR 3, D232: the star-and-wish ask's own row), and
    on to ``test_reveal_discord_message_migration`` with ``10b2c3d4e5f6``
    (lane 10 PR 4b, O10: taking a reveal back down takes its Discord post with
    it; its kind CHECK is the union of everything before it), and on to
    ``tests/wiki/test_wiki_links_migration`` with ``8b2c3d4e5f6a`` (lane 8 PR
    2a: links, references, names, one Save and who may edit; written on
    ``10c3d4e5f6a7``, re-chained onto ``10b2c3d4e5f6`` at merge; it touches no
    notification CHECK), and on to ``tests/wiki/test_parties_migration`` with
    ``8d4e5f6a7b8c`` (lane 8 PR 3: parties, items, reputation and downtime; it
    touches no notification CHECK either), and on to
    ``tests/wiki/test_wiki_events_migration`` with ``8c3d4e5f6a7b`` (lane 8 PR
    2b: wiki events, personal notes and the NPC tracker fold; it touches no
    notification CHECK either), and on to ``tests/wiki/test_quest_migration``
    with ``8f6a7b8c9d0e`` (lane 8 PR 4: quests as pages, chained on
    ``8e5f6a7b8c9d``, which only adds the ``quest`` value to the ``loretype``
    enum in its own transaction; neither touches a notification CHECK), and on
    to ``tests/wiki/test_handouts_migration`` with ``8a7b8c9d0e1f`` (lane 8 PR
    5: handouts, private files and "Make it ours"; its ``ck_notifications_kind``
    gains ``handout_shown`` on top of ``10b2c3d4e5f6``'s union, the last kind
    widen before it on the chain, and its ``ck_notifications_subject_type``
    gains ``lore_entry`` on top of ``7f2d0c1a3b4e``'s, the last subject-type
    widen), and on to ``tests/wiki/test_maps_migration`` with ``8b8c9d0e1f2a``
    (lane 8 PR 6: atlases, maps, markers, links and trail stops; it touches
    no notification CHECK — a map reveal is on-screen only, so the union in
    force is still ``8a7b8c9d0e1f``'s), and on to
    ``tests/wiki/test_handout_reveal_messages_migration`` with
    ``8c9d0e1f2a3b`` (#896: a DMed handout reveal's messages, one row per
    DM; it touches no notification CHECK either — taking a handout back
    down reuses ``reveal_taken_back`` and ``lore_entry``, both already
    widened into the union by ``8a7b8c9d0e1f``), and on to
    ``test_test_usage_migration`` with ``10e5f6a7b8c9`` (D227: a test's AI use
    counts in the campaign's usage and credits, marked as a test;
    ``session_usage.session_id`` becomes nullable and gains
    ``recording_test_id``/``purpose``; it touches no notification CHECK
    either).
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("b8c9d0e1f2a3").down_revision == "a6b7c8d9ebfc"
    assert scripts.get_revision("f5a6b7c8d9eb").down_revision == "e4f5a6b7c8da"


def test_the_migration_follows_the_house_style():
    for path in (_MIGRATION, _RECAPS_MIGRATION, _FAILED_KIND_MIGRATION):
        source = path.read_text(encoding="utf-8")
        assert "op.create_table(" not in source
        assert "op.add_column(" not in source
        assert "sa.Enum(" not in source


def test_the_recaps_migration_moves_only_the_carried_over_rows():
    """The ``WHERE`` is the whole of the safety argument, so it is read here.

    Every ``(sessions, email)`` row is the recap opt-in under its old name:
    the only writers were ``f5a6b7c8d9eb``'s backfill and ``PATCH /api/me
    {recap_email_opt_in}``. A migration that moved more than that would be
    changing what people had asked for.
    """
    source = _RECAPS_MIGRATION.read_text(encoding="utf-8")

    assert "SET category = 'recaps'" in source
    assert "WHERE category = 'sessions' AND channel = 'email'" in source
    # Nothing else is touched: no delete, no insert, no other channel.
    assert "DELETE FROM notification_settings" in source.split("def downgrade")[1]
    assert "DELETE FROM" not in source.split("def downgrade")[0]


def test_every_kind_has_a_category():
    for kind in NotificationKind:
        assert notification_settings_service.category_of(kind)


# ── The bell ──────────────────────────────────────────────────────────────────


async def test_the_bell_needs_a_signed_in_person(anon_client: AsyncClient):
    assert (await anon_client.get(BELL)).status_code == 401
    assert (await anon_client.get(f"{BELL}/unread")).status_code == 401


async def test_a_person_sees_their_own_rows_and_nobody_elses(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
    confirmed_session: Session,
):
    await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )
    await _row(
        db, gm_user, campaign=campaign_with_player, subject_id=confirmed_session.id
    )

    body = (await player_client.get(BELL)).json()
    assert len(body["items"]) == 1
    assert body["unread"] == 1
    assert body["items"][0]["unread"] is True
    assert body["items"][0]["href"] == f"/sessions/{confirmed_session.id}"
    assert body["items"][0]["campaign_id"] == str(campaign_with_player.id)


async def test_the_unread_count_is_its_own_cheap_endpoint(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    for _ in range(3):
        await _row(
            db,
            player_user,
            campaign=campaign_with_player,
            subject_id=confirmed_session.id,
        )
    assert (await player_client.get(f"{BELL}/unread")).json() == {"unread": 3}


async def test_marking_one_read_takes_it_off_the_badge(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )
    response = await player_client.post(f"{BELL}/{notification.id}/read")
    assert response.status_code == 204
    assert (await player_client.get(f"{BELL}/unread")).json()["unread"] == 0
    # Idempotent.
    assert (
        await player_client.post(f"{BELL}/{notification.id}/read")
    ).status_code == 204


async def test_marking_somebody_elses_row_read_is_a_404(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    confirmed_session: Session,
):
    notification = await _row(
        db, gm_user, campaign=campaign_with_player, subject_id=confirmed_session.id
    )
    response = await player_client.post(f"{BELL}/{notification.id}/read")
    assert response.status_code == 404
    assert (
        response.json()["detail"]
        == "Wayside Table can't find that notification. Check the link and try again."
    )


async def test_read_all_says_how_many_it_marked(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    for _ in range(2):
        await _row(
            db,
            player_user,
            campaign=campaign_with_player,
            subject_id=confirmed_session.id,
        )
    assert (await player_client.post(f"{BELL}/read-all")).json() == {"marked": 2}
    assert (await player_client.post(f"{BELL}/read-all")).json() == {"marked": 0}


async def test_the_page_hands_back_where_the_next_one_starts(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    now = datetime.now(timezone.utc)
    for minutes in range(3):
        await _row(
            db,
            player_user,
            campaign=campaign_with_player,
            subject_id=confirmed_session.id,
            created_at=now - timedelta(minutes=minutes),
        )

    first = (await player_client.get(BELL, params={"limit": 2})).json()
    assert len(first["items"]) == 2
    assert first["next_before"] is not None

    second = (
        await player_client.get(
            BELL, params={"limit": 2, "before": first["next_before"]}
        )
    ).json()
    assert len(second["items"]) == 1
    assert second["next_before"] is None


# ── The audience ──────────────────────────────────────────────────────────────


async def test_a_player_never_receives_a_gm_only_kind(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
    ready_audio_session: Session,
):
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.transcript_ready,
        campaign_id=campaign_with_player.id,
        subject_type="session",
        subject_id=ready_audio_session.id,
        gm_only=True,
    )
    recipients = set((await db.execute(select(Notification.user_id))).scalars().all())
    assert recipients == {gm_user.id}


async def test_a_member_of_another_campaign_receives_nothing(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
):
    other = Campaign(name="Somebody Else's Table", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()

    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.session_confirmed,
        campaign_id=campaign.id,
        subject_type="session",
        subject_id=confirmed_session.id,
    )
    recipients = set((await db.execute(select(Notification.user_id))).scalars().all())
    assert recipients == {gm_user.id}
    assert player_user.id not in recipients


async def test_nobody_is_told_about_their_own_action(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
):
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.session_confirmed,
        campaign_id=campaign_with_player.id,
        subject_type="session",
        subject_id=confirmed_session.id,
        actor_id=gm_user.id,
    )
    recipients = set((await db.execute(select(Notification.user_id))).scalars().all())
    assert recipients == {player_user.id}


async def test_one_call_writes_at_most_one_row_per_person(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    rows = await notification_service.notify(
        db,
        kind=NotificationKind.session_confirmed,
        subject_type="session",
        subject_id=confirmed_session.id,
        recipients=[player_user.id, player_user, player_user.id],
        campaign_id=campaign_with_player.id,
    )
    assert len(rows) == 1


# ── No longer available ───────────────────────────────────────────────────────


async def test_leaving_the_campaign_makes_a_notification_unavailable(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )
    membership = await db.get(CampaignMember, (campaign_with_player.id, player_user.id))
    await db.delete(membership)
    await db.flush()

    item = (await player_client.get(BELL)).json()["items"][0]
    assert item["unavailable"] is True
    assert item["what"] == "No longer available"
    assert item["href"] is None
    # The campaign's name is not a secret from somebody who was in it.
    assert item["meta"] == campaign_with_player.name


async def test_a_trashed_campaign_makes_its_notifications_unavailable(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    confirmed_session: Session,
):
    await _row(db, gm_user, campaign=campaign, subject_id=confirmed_session.id)
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    item = (await gm_client.get(BELL)).json()["items"][0]
    assert item["unavailable"] is True
    assert item["meta"] is None


async def test_a_vanished_subject_makes_it_unavailable(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
):
    await _row(db, gm_user, campaign=campaign, subject_id=uuid.uuid4())
    item = (await gm_client.get(BELL)).json()["items"][0]
    assert item["unavailable"] is True


async def test_a_gm_who_became_a_player_loses_the_gm_only_rows(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    ready_audio_session: Session,
):
    await _row(
        db,
        gm_user,
        kind=NotificationKind.transcript_ready,
        campaign=campaign,
        subject_id=ready_audio_session.id,
    )
    membership = await db.get(CampaignMember, (campaign.id, gm_user.id))
    membership.role = MemberRole.player
    await db.flush()

    item = (await gm_client.get(BELL)).json()["items"][0]
    assert item["unavailable"] is True


# ── render() ──────────────────────────────────────────────────────────────────


async def test_every_kind_renders_a_sentence(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """One sentence per kind, for a reader who may see all of it.

    The GM is the reader because four kinds are GM-only; the sentences are
    asserted on for shape rather than character-for-character, except where the
    wording *is* the contract (the counts, the "is on:" date).
    """
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign_with_player.id,
        # Numbered by hand so the sentences read the way a long campaign's do.
        number=14,
        title="The Amberwake Council",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        confirmed_time=now + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    for days in (1, 2, 3):
        db.add(
            TimeSlot(session_id=session.id, proposed_time=now + timedelta(days=days))
        )
    for n in range(2):
        db.add(
            LoreEntry(
                campaign_id=campaign_with_player.id,
                entry_type=LoreType.npc,
                title=f"A suggestion {n}",
                body="Proposed.",
                linked_session_id=session.id,
                proposed_by_bot=True,
            )
        )
    offer = CampaignOwnershipOffer(
        campaign_id=campaign_with_player.id,
        from_user_id=gm_user.id,
        to_user_id=player_user.id,
        created_at=now,
        expires_at=now + timedelta(days=7),
    )
    db.add(offer)
    await db.flush()
    # Lane 7's discussions: a question the player asked the table, a reply to
    # it, and a rumour the GM confirmed.
    from app.models.discussion import DiscussionPost, DiscussionThread

    question = DiscussionThread(
        campaign_id=campaign_with_player.id,
        kind="question",
        title="Can I bring a guest?",
        started_by=player_user.id,
        audience_kind="table",
        created_at=now,
        last_post_at=now,
    )
    rumour = DiscussionThread(
        campaign_id=campaign_with_player.id,
        kind="rumour",
        title="Quill was in Kettlebridge",
        started_by=player_user.id,
        audience_kind="table",
        verdict="confirmed",
        created_at=now,
        last_post_at=now,
    )
    db.add_all([question, rumour])
    await db.flush()
    reply = DiscussionPost(
        thread_id=question.id, author_id=player_user.id, body="Please?", created_at=now
    )
    db.add(reply)
    await db.flush()

    from app.models.campaign_invite import CampaignInvite

    invite = CampaignInvite(
        campaign_id=campaign_with_player.id,
        code="a-live-code",
        created_by=gm_user.id,
        expires_at=now + timedelta(days=7),
        max_uses=1,
    )
    db.add(invite)
    await db.flush()

    subjects = {
        "campaign_invitation": ("campaign_invite", invite.id),
        "ownership_offer": ("ownership_offer", offer.id),
        "ownership_answered": ("ownership_offer", offer.id),
        "member_joined": ("membership", player_user.id),
        "safety_waiting": ("campaign", campaign_with_player.id),
        "thread_started": ("discussion_thread", question.id),
        "thread_widened": ("discussion_thread", question.id),
        "rumour_decided": ("discussion_thread", rumour.id),
        "thread_reply": ("discussion_post", reply.id),
    }
    sentences: dict[str, str] = {}
    hrefs: dict[str, str] = {}
    for kind in NotificationKind:
        subject_type, subject_id = subjects.get(kind.value, ("session", session.id))
        notification = await _row(
            db,
            gm_user,
            kind=kind,
            campaign=campaign_with_player,
            subject_type=subject_type,
            subject_id=subject_id,
        )
        rendered = await notification_service.render(db, notification, gm_user)
        assert not rendered.unavailable, kind
        assert rendered.what and not rendered.what.endswith("!"), kind
        assert rendered.href, kind
        assert campaign_with_player.name in (rendered.meta or ""), kind
        sentences[kind.value] = rendered.what
        hrefs[kind.value] = rendered.href
        # The number rides alongside the sentence for every row about a
        # session, and only for those (#760).
        expected = 14 if subject_type == "session" else None
        assert rendered.session_number == expected, kind

    # A bell row names a session by its number (#760, D86) — the drawing's
    # "3 wiki suggestions are waiting from Session 13". The one exception is a
    # new session, whose title is the news.
    assert (
        sentences["session_scheduled"]
        == "A new session: Session 14 · The Amberwake Council"
    )
    assert sentences["session_confirmed"].startswith("Session 14 is confirmed: ")
    assert sentences["session_cancelled"] == "Session 14 is canceled"
    assert sentences["vote_opened"] == "A time vote opened for Session 14: 3 options"
    assert sentences["rsvp_requested"].startswith("Are you in? Session 14, ")
    assert sentences["transcript_ready"] == "A transcript to review · Session 14"
    # Straight to the GM's Review tab, where approving is done (SESS-4, #730),
    # as Home's "approve the transcript" item is.
    assert hrefs["transcript_ready"] == f"/sessions/{session.id}/review"
    assert hrefs["summary_ready"] == f"/sessions/{session.id}"
    assert sentences["transcript_failed"] == (
        "Wayside Table couldn't transcribe a recording · Session 14"
    )
    # Try again lives on the Review tab (#730, lane 4).
    assert hrefs["transcript_failed"] == f"/sessions/{session.id}/review"
    assert sentences["summary_ready"] == "Session 14's recap is ready"
    assert (
        sentences["wiki_suggestions"]
        == "2 wiki suggestions are waiting from Session 14"
    )
    assert sentences["calendar_invite"] == "A calendar invite for Session 14"
    assert sentences["campaign_invitation"] == (
        f"{gm_user.effective_display_name} invited you to "
        f"{campaign_with_player.name}."
    )
    assert hrefs["campaign_invitation"] == "/join/a-live-code"
    # Nothing of what was sent, nor by whom (#121).
    assert sentences["safety_waiting"] == "Something is waiting in Table rules & safety"
    assert hrefs["safety_waiting"] == f"/campaigns/{campaign_with_player.id}/safety"
    assert sentences["member_joined"] == (
        f"{player_user.effective_display_name} joined {campaign_with_player.name}"
    )
    assert sentences["ownership_offer"] == (
        f"{gm_user.effective_display_name} has offered you this campaign"
    )
    assert sentences["ownership_answered"].endswith("was withdrawn")
    # Discussions (lane 7): the person is the thread's or the post's own.
    thread_href = f"/campaigns/{campaign_with_player.id}/discussions/{question.id}"
    name = player_user.effective_display_name
    assert (
        sentences["thread_started"] == f"{name} asked a question: Can I bring a guest?"
    )
    assert hrefs["thread_started"] == thread_href
    assert sentences["thread_reply"] == f"{name} replied to Can I bring a guest?"
    assert hrefs["thread_reply"] == f"{thread_href}#post-{reply.id}"
    assert sentences["rumour_decided"] == "Confirmed: Quill was in Kettlebridge"
    assert sentences["thread_widened"] == "More people can see Can I bring a guest? now"


async def test_the_sentence_is_in_the_readers_own_time(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    session = Session(
        campaign_id=campaign.id,
        title="Nightfall",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime(2026, 9, 21, 19, 0, tzinfo=timezone.utc),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    notification = await _row(
        db,
        gm_user,
        kind=NotificationKind.session_confirmed,
        campaign=campaign,
        subject_id=session.id,
    )

    gm_user.timezone = "America/New_York"
    rendered = await notification_service.render(db, notification, gm_user)
    assert (
        rendered.what
        == f"Session {session.number} is confirmed: Mon 21 Sep, 3:00 PM EDT"
    )

    gm_user.timezone = "Europe/London"
    rendered = await notification_service.render(db, notification, gm_user)
    assert (
        rendered.what
        == f"Session {session.number} is confirmed: Mon 21 Sep, 8:00 PM BST"
    )


# ── Settings ──────────────────────────────────────────────────────────────────


async def test_the_grid_starts_with_every_external_channel_off_but_one(
    player_client: AsyncClient,
):
    """Everything off, except GM tasks by Discord DM (D151, #736): on by
    default, so it is on the day a GM links Discord."""
    body = (await player_client.get(SETTINGS)).json()
    assert body["categories"] == list(NOTIFICATION_CATEGORIES)
    assert {c["id"] for c in body["channels"]} == set(NOTIFICATION_CHANNELS)
    on = {
        (category, channel)
        for category, channels in body["grid"].items()
        for channel, enabled in channels.items()
        if enabled
    }
    assert on == {("gm_tasks", "discord_dm")}
    assert body["mutes"] == []


async def test_the_grid_has_a_row_for_session_recaps(player_client: AsyncClient):
    """D48's rows, plus D232's ``session_feedback``. Order is the drawing's:
    the star-and-wish ask sits right under Sessions, as its sub-row."""
    body = (await player_client.get(SETTINGS)).json()
    assert body["categories"] == [
        "sessions",
        "session_feedback",
        "recaps",
        "discussions",
        "wiki",
        "gm_tasks",
    ]


async def test_an_existing_recap_opt_in_arrives_as_recaps_email_on(
    db: AsyncSession,
    player_client: AsyncClient,
    player_user: User,
):
    """The migration's carry-over, asserted the way an upgraded instance sees it.

    The test harness builds its schema with ``create_all`` and never runs the
    migration, so what is checked here is the fallback that makes the two agree:
    an old column with no explicit row reads as the grid cell being on. The cell
    is ``(recaps, email)`` since D48 gave the recap its own row; nothing else
    the column ever meant has moved with it, which is why session mail stays
    off.
    """
    player_user.recap_email_opt_in = True
    await db.flush()

    body = (await player_client.get(SETTINGS)).json()
    assert body["grid"]["recaps"]["email"] is True
    assert body["grid"]["sessions"]["email"] is False
    assert body["grid"]["wiki"]["email"] is False


@pytest.fixture
def dm_deliverable(monkeypatch):
    """A bot that says it can send DMs (lane 10, #736).

    Its ``/identity`` lists ``dm``; without that the DM channel is not offered
    whatever else is true, so the bot and link checks behind it can only be
    seen with it.
    """
    from app.services import bot_features

    async def _can_dm(*_args, **_kwargs):
        return frozenset({"dm"})

    bot_features.reset_cache()
    monkeypatch.setattr(bot_features, "_fetch", _can_dm)


async def test_the_channel_says_why_it_cannot_be_used(player_client: AsyncClient):
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["email"]["available"] is False
    assert channels["email"]["why"] == "No mail server is configured"
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "The bot is not configured"


async def test_a_channel_this_build_cannot_send_is_never_offered(
    db: AsyncSession,
    player_client: AsyncClient,
    discord_link,
    dm_deliverable,
    monkeypatch,
):
    """D36 applied to the switch as well as to the column.

    ``CHANNELS_NOT_DELIVERED_YET`` is empty since lane 10, but it is still the
    switch that outranks everything: with a channel in it, the answer is no
    even with the bot able and the link verified. A control that does nothing
    is worse than no control: it reads as a setting somebody made.
    """
    monkeypatch.setattr(
        notification_settings_service,
        "CHANNELS_NOT_DELIVERED_YET",
        frozenset({"discord_dm"}),
    )
    await _bot(db)
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "Discord DMs arrive with a later release."


async def test_an_older_bot_says_it_needs_updating(
    db: AsyncSession, player_client: AsyncClient, discord_link, monkeypatch
):
    """A bot whose ``/identity`` has no ``features`` (or 404s) predates DMs."""
    from app.services import bot_features

    async def _old_bot(*_args, **_kwargs):
        return frozenset()

    monkeypatch.setattr(bot_features, "_fetch", _old_bot)
    await _bot(db)
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "The bot needs updating to send DMs"


async def test_a_bot_that_never_answered_says_so(
    db: AsyncSession, player_client: AsyncClient, discord_link
):
    await _bot(db)
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "The bot isn't answering"


async def test_it_cannot_be_switched_on_either(
    db: AsyncSession, player_client: AsyncClient, discord_link
):
    """Unavailable is unavailable: the PUT refuses it with the same sentence."""
    await _bot(db)
    response = await player_client.put(
        SETTINGS, json={"grid": {"sessions": {"discord_dm": True}}}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "The bot isn't answering"


async def test_a_discord_dm_needs_the_bot_and_a_verified_link(
    db: AsyncSession,
    player_client: AsyncClient,
    unverified_discord_link,
    dm_deliverable,
):
    """D36, said per person: the column appears only where it could work.

    With something able to send one and the bot configured, but the link
    unverified, the answer is still no — verification is the bot saying the two
    accounts are the same person — and the reason names the place on Profile
    where it is fixed (SH-157).
    """
    await _bot(db)
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "Link your Discord under Connected accounts"


async def test_an_unconfigured_bot_is_its_own_reason(
    player_client: AsyncClient, discord_link, dm_deliverable
):
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is False
    assert channels["discord_dm"]["why"] == "The bot is not configured"


async def test_a_verified_discord_link_and_a_bot_that_can_dm_is_the_column(
    db: AsyncSession,
    player_client: AsyncClient,
    discord_link,
    dm_deliverable,
):
    """Lane 10 (#736): the DM column, with nothing to warn about."""
    await _bot(db)
    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is True
    assert channels["discord_dm"]["why"] is None
    assert channels["discord_dm"]["warning"] is None


async def test_calendar_invites_are_the_grids_mail_only_row(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    """SH-133: a row of the grid, email's alone, and only where there is mail."""
    assert (await player_client.get(SETTINGS)).json()["calendar_invites"] is None

    await _smtp(db)
    body = (await player_client.get(SETTINGS)).json()
    assert body["calendar_invites"] == {"email": False}

    response = await player_client.put(
        SETTINGS, json={"grid": {}, "calendar_invites": {"email": True}}
    )
    assert response.status_code == 200
    assert response.json()["calendar_invites"] == {"email": True}
    await db.refresh(player_user)
    assert player_user.calendar_invite_opt_in is True


async def test_calendar_invites_cannot_be_switched_on_without_mail(
    player_client: AsyncClient,
):
    response = await player_client.put(
        SETTINGS, json={"grid": {}, "calendar_invites": {"email": True}}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "No mail server is configured"


async def test_calendar_invites_are_email_only(
    db: AsyncSession, player_client: AsyncClient
):
    await _smtp(db)
    response = await player_client.put(
        SETTINGS, json={"grid": {}, "calendar_invites": {"discord_dm": True}}
    )
    assert response.status_code == 400
    assert "email only" in response.json()["detail"]


async def test_the_grid_round_trips(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    await _smtp(db)
    response = await player_client.put(
        SETTINGS, json={"grid": {"wiki": {"email": True}}}
    )
    assert response.status_code == 200
    assert response.json()["grid"]["wiki"]["email"] is True
    assert response.json()["grid"]["sessions"]["email"] is False

    assert (await player_client.get(SETTINGS)).json()["grid"]["wiki"]["email"] is True
    assert await notification_settings_service.channel_enabled(
        db, player_user.id, "wiki", "email"
    )


async def test_turning_on_a_channel_this_instance_cannot_use_is_refused(
    player_client: AsyncClient,
):
    response = await player_client.put(
        SETTINGS, json={"grid": {"sessions": {"email": True}}}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "No mail server is configured"


async def test_turning_an_unavailable_channel_off_is_always_allowed(
    player_client: AsyncClient,
):
    response = await player_client.put(
        SETTINGS, json={"grid": {"sessions": {"discord_dm": False}}}
    )
    assert response.status_code == 200


async def test_a_category_that_does_not_exist_is_refused(player_client: AsyncClient):
    response = await player_client.put(
        SETTINGS, json={"grid": {"gossip": {"email": False}}}
    )
    assert response.status_code == 400
    assert "isn't a notification category" in response.json()["detail"]


async def test_the_old_profile_toggle_writes_the_new_grid_row(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    """``recap_email_opt_in`` is the ``(recaps, email)`` cell under its old name."""
    response = await player_client.patch("/api/me", json={"recap_email_opt_in": True})
    assert response.status_code == 200
    assert response.json()["recap_email_opt_in"] is True

    row = await db.scalar(
        select(NotificationSetting.enabled).where(
            NotificationSetting.user_id == player_user.id,
            NotificationSetting.category == "recaps",
            NotificationSetting.channel == "email",
        )
    )
    assert row is True

    await player_client.patch("/api/me", json={"recap_email_opt_in": False})
    assert (await player_client.get(SETTINGS)).json()["grid"]["recaps"][
        "email"
    ] is False


async def test_pronouns_go_in_and_come_back_on_me(player_client: AsyncClient):
    assert (await player_client.get("/api/me")).json()["pronouns"] is None
    response = await player_client.patch("/api/me", json={"pronouns": "they/them"})
    assert response.status_code == 200
    assert response.json()["pronouns"] == "they/them"
    assert (await player_client.get("/api/me")).json()["pronouns"] == "they/them"


async def test_pronouns_longer_than_the_column_are_refused(
    player_client: AsyncClient,
):
    response = await player_client.patch("/api/me", json={"pronouns": "x" * 41})
    assert response.status_code == 422


# ── Mutes ─────────────────────────────────────────────────────────────────────


async def test_muting_and_unmuting_a_campaign(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    url = f"{SETTINGS}/mutes/{campaign_with_player.id}"
    assert (await player_client.put(url)).status_code == 204
    assert (await player_client.put(url)).status_code == 204  # idempotent

    body = (await player_client.get(SETTINGS)).json()
    assert len(body["mutes"]) == 1
    muted = body["mutes"][0]
    assert muted["campaign_id"] == str(campaign_with_player.id)
    assert muted["campaign_name"] == campaign_with_player.name
    # Since when, because the page says so: "Muted since Friday: only the bell".
    assert muted["muted_at"] is not None

    assert (await player_client.delete(url)).status_code == 204
    assert (await player_client.get(SETTINGS)).json()["mutes"] == []


async def test_a_campaign_you_are_not_in_cannot_be_muted(
    db: AsyncSession, player_client: AsyncClient, campaign: Campaign
):
    response = await player_client.put(f"{SETTINGS}/mutes/{campaign.id}")
    assert response.status_code == 403


async def test_a_muted_campaign_still_records_but_does_not_badge(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )
    db.add(CampaignMute(user_id=player_user.id, campaign_id=campaign_with_player.id))
    await db.flush()

    body = (await player_client.get(BELL)).json()
    assert len(body["items"]) == 1  # the history is still the truth
    assert body["unread"] == 0  # but it does not raise the badge


# ── Delivery ──────────────────────────────────────────────────────────────────


async def _deliver(notification_id: uuid.UUID) -> list[dict]:
    """Run the delivery task's body, capturing what it would have emailed."""
    from app.tasks.notifications import _deliver as deliver

    sent: list[dict] = []
    with patch(
        "app.notifications.email.email_backend.send_notification",
        side_effect=lambda **kwargs: sent.append(kwargs),
    ):
        await deliver(str(notification_id))
    return sent


async def test_an_enabled_email_channel_sends_one_short_line_and_a_link(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _smtp(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )

    sent = await _deliver(notification.id)
    assert len(sent) == 1
    assert sent[0]["to_address"] == player_user.email
    # The bell's sentence, so the session by its number (#760).
    assert sent[0]["line"].startswith(
        f"Session {confirmed_session.number} is confirmed"
    )
    assert sent[0]["url"].endswith(f"/sessions/{confirmed_session.id}")
    # Nothing of the session's content rides along.
    assert "summary" not in sent[0]["line"].lower()

    # And a retry sends nothing, because the delivery row is already there.
    assert await _deliver(notification.id) == []
    rows = (
        (
            await db.execute(
                select(NotificationDelivery).where(
                    NotificationDelivery.notification_id == notification.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_discord_dm_to_a_bot_that_cannot_send_one_claims_nothing(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link,
):
    """A bot that has not said it can DM is sent no DM and claims none.

    A row written directly is the only way to get an enabled ``discord_dm``
    cell when the PUT refuses one — which is the point: even a cell left
    behind by an older bot, or by a hand in the database, is not delivered
    and, crucially, does not *claim* a delivery. A ``notification_deliveries``
    row is permanent, so claiming one for a message nothing sends would mark
    it delivered for good.
    """
    await _bot(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "discord_dm", True
    )
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )

    assert await _deliver(notification.id) == []
    assert (
        await db.scalar(
            select(NotificationDelivery.channel).where(
                NotificationDelivery.notification_id == notification.id
            )
        )
        is None
    )


async def test_the_guard_holds_even_if_the_channel_becomes_available(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link,
    monkeypatch,
):
    """The second gate is the one that survives a mistake in the first.

    With the channel reported available but still not deliverable — the shape
    a channel built in halves would have — the task must still send nothing and
    claim nothing. This is the assertion that makes the belt-and-braces guard
    in ``app.tasks.notifications`` worth its lines.
    """
    monkeypatch.setattr(
        notification_settings_service,
        "CHANNELS_NOT_DELIVERED_YET",
        frozenset({"discord_dm"}),
    )
    await _bot(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "discord_dm", True
    )
    # Email off explicitly: this campaign has no Discord, so session news
    # would otherwise be emailed by default (D153), and this is about the DM.
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", False
    )
    monkeypatch.setattr(
        notification_settings_service,
        "available_channel_ids",
        lambda *_a, **_k: _both_channels(),
    )
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )

    assert await _deliver(notification.id) == []
    assert (
        await db.scalar(
            select(NotificationDelivery.channel).where(
                NotificationDelivery.notification_id == notification.id
            )
        )
        is None
    )


async def _both_channels() -> set[str]:
    return {"email", "discord_dm"}


async def test_a_muted_campaign_sends_nothing_at_all(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _smtp(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    db.add(CampaignMute(user_id=player_user.id, campaign_id=campaign_with_player.id))
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=confirmed_session.id,
    )
    assert await _deliver(notification.id) == []


async def test_summary_ready_is_never_emailed_twice(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    ready_audio_session: Session,
):
    """The recap email is that kind's email adapter; this must not double it."""
    await _smtp(db)
    await notification_settings_service.set_channel(
        db, player_user, "wiki", "email", True
    )
    notification = await _row(
        db,
        player_user,
        kind=NotificationKind.summary_ready,
        campaign=campaign_with_player,
        subject_id=ready_audio_session.id,
    )
    assert await _deliver(notification.id) == []


async def test_nothing_is_emailed_about_something_the_reader_cannot_see(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
):
    await _smtp(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    notification = await _row(
        db,
        player_user,
        campaign=campaign_with_player,
        subject_id=uuid.uuid4(),  # a session that is not there
    )
    assert await _deliver(notification.id) == []


async def test_a_row_that_is_not_there_yet_asks_to_be_retried(same_task_session):
    from app.tasks.notifications import _deliver as deliver

    assert await deliver(str(uuid.uuid4())) is False


# ── The hooks ─────────────────────────────────────────────────────────────────


async def test_confirming_a_session_tells_the_table(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    vote_session: Session,
):
    from app.services import session_service

    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )
    with patch("app.tasks.announcement_tasks.send_session_confirmed.delay"):
        await session_service.confirm_session(db, vote_session, slot.id)

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.session_confirmed.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert {row.user_id for row in rows} == {gm_user.id, player_user.id}
    assert all(row.subject_id == vote_session.id for row in rows)


async def _confirmed_rows(db: AsyncSession) -> set[uuid.UUID]:
    rows = await db.scalars(
        select(Notification).where(
            Notification.kind == NotificationKind.session_confirmed.value
        )
    )
    return {row.user_id for row in rows}


async def test_the_gm_who_confirms_is_not_told_they_did(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    vote_session: Session,
):
    """#887: the bell row is also the email, so the GM got both about their
    own click. The table is still told."""
    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )
    with patch("app.tasks.announcement_tasks.send_session_confirmed.delay"):
        response = await gm_client.post(
            f"/api/sessions/{vote_session.id}/confirm",
            json={"time_slot_id": str(slot.id)},
        )
    assert response.status_code == 200, response.text
    assert await _confirmed_rows(db) == {player_user.id}


async def test_the_gm_who_books_a_session_directly_is_not_told_either(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    with patch("app.tasks.announcement_tasks.send_session_confirmed.delay"):
        response = await gm_client.post(
            f"/api/campaigns/{campaign_with_player.id}/sessions",
            json={
                "title": "Booked",
                "scheduling_mode": "direct",
                "proposed_times": [future],
            },
        )
    assert response.status_code == 201, response.text
    assert await _confirmed_rows(db) == {player_user.id}


async def test_cancelling_a_session_tells_the_table(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
):
    from app.services import session_service

    with patch("app.tasks.announcement_tasks.send_session_cancelled.delay"):
        await session_service.cancel_session(db, confirmed_session)

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.session_cancelled.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert {row.user_id for row in rows} == {gm_user.id, player_user.id}


async def test_a_new_vote_asks_the_people_who_have_not_voted(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.schemas.session import SessionCreate
    from app.services import session_service

    now = datetime.now(timezone.utc)
    with patch("app.tasks.announcement_tasks.send_session_proposed.delay"):
        await session_service.create_session(
            db,
            campaign_with_player.id,
            gm_user,
            SessionCreate(
                title="Which night?",
                scheduling_mode=SchedulingMode.vote,
                proposed_times=[now + timedelta(days=3), now + timedelta(days=4)],
            ),
        )

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.vote_opened.value
                )
            )
        )
        .scalars()
        .all()
    )
    # The GM created it, so the GM is not told about it.
    assert {row.user_id for row in rows} == {player_user.id}


async def test_reopening_a_session_for_voting_asks_the_table_again(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
):
    from app.services import session_service

    now = datetime.now(timezone.utc)
    with patch("app.tasks.announcement_tasks.send_session_proposed.delay"):
        await session_service.reopen_session_for_voting(
            db,
            confirmed_session,
            [now + timedelta(days=5), now + timedelta(days=6)],
        )

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.vote_opened.value
                )
            )
        )
        .scalars()
        .all()
    )
    # Everyone: the old slots and the votes on them are gone with them.
    assert {row.user_id for row in rows} == {gm_user.id, player_user.id}


async def test_wiki_suggestions_are_one_row_for_the_whole_batch(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    ready_audio_session: Session,
):
    from app.services import lore_service

    await lore_service.create_bot_lore_proposals(
        db,
        campaign_id=campaign_with_player.id,
        session_id=ready_audio_session.id,
        proposals=[
            {
                "entry_type": "npc",
                "title": f"Somebody {n}",
                "body": "Met in the fog.",
                "linked_session_id": ready_audio_session.id,
                "proposed_for_entry_id": None,
            }
            for n in range(3)
        ],
    )

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.wiki_suggestions.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].user_id == gm_user.id
    assert rows[0].subject_type == "session"


async def test_somebody_joining_is_news_for_the_gms_only(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.services import campaign_service

    await campaign_service.add_member(
        db, campaign.id, player_user.id, actor_id=gm_user.id
    )
    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.member_joined.value
                )
            )
        )
        .scalars()
        .all()
    )
    # The GM did the adding, so nobody is told: they are the only GM.
    assert rows == []


async def test_an_ownership_offer_reaches_only_the_person_it_is_for(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.services import ownership_service

    await ownership_service.create_offer(
        db, campaign_with_player, gm_user, player_user.id
    )
    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.ownership_offer.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].user_id == player_user.id


async def test_answering_an_offer_tells_the_person_who_made_it(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.services import ownership_service

    await ownership_service.create_offer(
        db, campaign_with_player, gm_user, player_user.id
    )
    await ownership_service.decline_offer(db, campaign_with_player, player_user)

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.ownership_answered.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].user_id == gm_user.id
    rendered = await notification_service.render(db, rows[0], gm_user)
    assert rendered.what == (
        f"{player_user.effective_display_name} turned down this campaign"
    )


@pytest.mark.parametrize("path", ["/api/meta"])
async def test_the_footer_can_read_the_version_without_signing_in(
    anon_client: AsyncClient, path: str
):
    from app.version import APP_VERSION

    response = await anon_client.get(path)
    assert response.status_code == 200
    assert response.json() == {"version": APP_VERSION, "terms_url": None}
