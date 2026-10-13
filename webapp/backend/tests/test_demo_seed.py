"""The dev demo seed (#821) still builds against the current schema.

This is the guard that a migration or model change which breaks the seed fails
CI, rather than the next person who runs it on dev. It runs the whole seed
against the test database (built with ``create_all``) and checks:

* it completes with every tripwire armed, and nothing tried to leave;
* the counts, for whatever content is written so far;
* the GM copy (#951) mirrors The Amberwake Accord row for row, under its own
  ids, with the owner and Dana in each other's seats;
* ``--reset`` twice writes exactly the same row ids, a month apart;
* no row references a user other than the invented people and the member;
* the member's own row is untouched;
* the content validator refuses a bad file by name, and the sample content
  packs read (or fail) the way the README says.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

import app.models  # noqa: F401
from app.database import Base
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.notification import Notification
from app.models.safety import SafetyEntry, SafetySubmission
from app.models.session import Session, SessionStatus
from app.models.session_feedback import SessionFeedback
from app.models.transcript_feedback import TranscriptFeedback
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Vote
from app.services import attention_service, discussion_service, notification_service
from demo import content, engine, tripwires, world
from demo.seed import run_seed

NOW = datetime(2026, 9, 25, 15, 0, tzinfo=timezone.utc)
#: The Amberwake Accord is written twice: itself, and its GM copy (#951). A
#: count of rows across the database holds each of its rows twice.
AMBERWAKES = 2
PACKS = Path(__file__).resolve().parents[1] / "demo" / "packs"


@pytest.fixture
async def member(db) -> User:
    user = User(
        id=uuid.uuid4(),
        oidc_sub="the-owner",
        oidc_issuer="https://idp.example.test",
        display_name="The Owner",
        email="owner@example.test",
        pronouns="xe/xem",
        timezone="Europe/Paris",
    )
    db.add(user)
    await db.flush()
    return user


def _row(user: User) -> dict:
    return {c.key: getattr(user, c.key) for c in User.__table__.columns}


async def _user_references(db) -> set[uuid.UUID]:
    """Every user id any row in the database points at."""
    found: set[uuid.UUID] = set()
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if any(fk.column.table.name == "users" for fk in column.foreign_keys):
                rows = await db.execute(
                    select(column).where(column.is_not(None)).distinct()
                )
                found.update(rows.scalars())
    rows = await db.execute(
        select(AuditLog.actor_id).where(AuditLog.actor_id.is_not(None)).distinct()
    )
    found.update(rows.scalars())
    return found


async def test_the_seed_builds_quietly_and_rebuilds_identically(
    db, game_systems, member, tmp_path
):
    before = _row(member)

    report = await run_seed(db, member_user_id=member.id, now=NOW)
    assert report is not None
    assert report.tripwire_attempts == []
    assert len(report.tripwires_armed) >= 10

    counts = report.counts
    played = len(world.PLAYED)
    assert played >= 20
    # + The Salt Crown, Brinewatch (#879, D145), the GM copy (#951) and
    # Hollow & Ash, the 5e table (lane 11, D248)
    assert counts["campaigns"] == 6
    assert (
        counts["sessions"]
        == AMBERWAKES * (played + len(world.CANCELLED_PAST) + len(world.UPCOMING))
        + len(world.TUESDAY_SESSIONS)
        + len(world.SALT_CROWN_SESSIONS)
        + 1
    )  # + Brinewatch
    assert counts["users"] == len(world.ALL_PEOPLE)
    assert counts["loot_entries"] >= 25
    assert counts["gold_ledger_entries"] >= played
    assert counts["xp_awards"] >= played + 5
    assert counts["plot_threads"] >= 20
    assert counts["npcs"] >= 5
    assert counts["milestones"] >= 5
    assert len(world.ARCS) + 1 == 6  # one soft-deleted
    assert counts["campaign_arcs"] == AMBERWAKES * (len(world.ARCS) + 1)
    assert counts["notifications"] >= 10
    assert counts["campaign_invites"] == AMBERWAKES * 5
    assert counts["session_notes"] >= played * 2
    assert counts["session_note_versions"] > counts["session_notes"] // 2
    assert (
        counts["lore_entries"]
        >= len(report.missing_articles) * 0 + report.articles_written
    )
    assert (
        report.articles_written + len(report.missing_articles) == len(world.WIKI) >= 100
    )
    assert report.scripts_written + len(report.missing_scripts) == played
    if report.scripts_written:
        assert counts["transcript_segments"] >= 150 * report.scripts_written
        assert counts["session_beats"] >= 5 * report.scripts_written
        assert counts["session_highlights"] >= 3 * report.scripts_written

    # The owner's account: a player here, the owner of the Tuesday campaign,
    # with things waiting on it; and the GM (and owner) of the GM copy.
    roles = dict(
        (
            await db.execute(
                select(CampaignMember.campaign_id, CampaignMember.role).where(
                    CampaignMember.user_id == member.id
                )
            )
        ).all()
    )
    assert roles == {
        engine.MAIN_ID: MemberRole.player,
        engine.TUESDAY_ID: MemberRole.player,
        engine.GM_COPY_ID: MemberRole.gm,
        engine.HOLLOW_ID: MemberRole.player,
    }
    owners = dict(
        (
            await db.execute(
                select(Campaign.id, Campaign.owner_id).where(
                    Campaign.id.in_(engine.CAMPAIGN_IDS)
                )
            )
        ).all()
    )
    assert owners[engine.MAIN_ID] != member.id
    assert owners[engine.TUESDAY_ID] == member.id
    assert owners[engine.GM_COPY_ID] == member.id
    assert owners[engine.HOLLOW_ID] == engine.did(f"user:{world.HOLLOW_GM}")
    assert not await db.scalar(
        select(func.count())
        .select_from(Vote)
        .join(TimeSlot, TimeSlot.id == Vote.time_slot_id)
        .join(Session, Session.id == TimeSlot.session_id)
        .where(Vote.user_id == member.id, Session.campaign_id == engine.MAIN_ID)
    )
    last = await db.scalar(
        select(Session).where(
            Session.campaign_id == engine.MAIN_ID, Session.number == world.LAST_PLAYED
        )
    )
    assert last.status == SessionStatus.completed and last.content_approved_at is None
    assert NOW - last.end_time <= timedelta(hours=36)  # the star-and-wish window
    for model in (SessionFeedback, TranscriptFeedback):
        assert not await db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.session_id == last.id, model.user_id == member.id)
        )

    # Talking (lane 7): every kind, state and audience, on the Amberwake
    # Accord only; the Tuesday Tide is left empty so both empty states show.
    assert len(world.THREADS) >= 14
    assert counts["discussion_threads"] == AMBERWAKES * len(world.THREADS)
    assert counts["discussion_posts"] >= 50
    assert {t.kind for t in world.THREADS} == {"question", "discussion", "rumour"}
    assert {t.audience for t in world.THREADS} == {
        "table",
        "party",
        "mine",
        "chosen",
        "gm",
    }
    assert {t.verdict for t in world.THREADS} >= {"confirmed", "denied", None}
    assert counts["discussion_audience_people"] >= 3
    assert counts["discussion_follows"] == AMBERWAKES * len(world.MEMBER_FOLLOWS)
    assert counts["discussion_reads"] >= 10
    assert counts["safety_entries"] == AMBERWAKES * (
        len(world.LINES) + len(world.VEILS) + 1
    )
    assert counts["safety_submissions"] == AMBERWAKES * 3
    for model in (DiscussionThread, SafetyEntry, SafetySubmission):
        assert not await db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.campaign_id == engine.TUESDAY_ID)
        )
    threads = (await db.execute(select(DiscussionThread))).scalars().all()
    assert any(t.answer_post_id for t in threads)
    assert any(t.locked_at for t in threads) and any(t.deleted_at for t in threads)
    posts = (await db.execute(select(DiscussionPost))).scalars().all()
    assert any(p.canon_lore_entry_id for p in posts)
    assert any(p.hidden_at for p in posts)
    assert any(p.audience_kind == "gm" for p in posts)

    # What the owner sees: eleven of the fifteen (not Priya's or Tomás's own,
    # the GMs', or the deleted one), two with something new, and Dana's
    # question to them in Needs you.
    board = await discussion_service.list_threads(
        db, engine.MAIN_ID, member.id, limit=50
    )
    assert len(board["threads"]) == len(world.THREADS) - 4
    talk = await discussion_service.talk_counts(db, engine.MAIN_ID, member.id)
    assert talk["discussions_unread"] == 2
    assert talk["safety_waiting"] is None
    needs = await attention_service.get_attention_items(db, member.id)
    assert any(
        item.kind == "question_for_you" and item.campaign_id == engine.MAIN_ID
        for item in needs
    )
    dana = await attention_service.get_attention_items(db, engine.did("user:dana"))
    assert {"rumours_to_decide", "questions_waiting"} <= {i.kind for i in dana}
    gm_talk = await discussion_service.talk_counts(
        db, engine.MAIN_ID, engine.did("user:dana")
    )
    assert gm_talk["safety_waiting"] == 3

    # The bell rows render as the product words them: none is "no longer
    # available", which is what a row pointing at the wrong thing would say.
    for who in (member, await db.get(User, engine.did("user:dana"))):
        rows = (
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == who.id,
                        Notification.kind.in_(
                            (
                                "thread_started",
                                "thread_reply",
                                "rumour_decided",
                                "safety_waiting",
                            )
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert rows
        for line in await notification_service.render_many(db, rows, who):
            assert not line.unavailable and line.href, line
    await _the_table_is_seeded(db, counts)
    await _prep_is_seeded(db, counts)
    await _admin_surfaces_are_seeded(db, counts)
    await _the_wiki_is_seeded(db, counts, member)
    await _bot_tests_are_seeded(db, counts)
    await _sheets_are_seeded(db, counts, member)
    await _the_gm_copy_mirrors_amberwake(db, member)
    _the_files_are_written(report, tmp_path)

    # Nothing points at anybody else.
    allowed = set(engine.demo_user_ids()) | {member.id}
    assert await _user_references(db) <= allowed

    # A second run without --reset writes nothing.
    assert await run_seed(db, member_user_id=member.id, now=NOW) is None

    # --reset twice, the second a month later: the same ids, every time.
    again = await run_seed(db, member_user_id=member.id, reset=True, now=NOW)
    later = await run_seed(
        db, member_user_id=member.id, reset=True, now=NOW + timedelta(days=31)
    )
    assert again.ids == report.ids
    assert later.ids == report.ids
    assert later.tripwire_attempts == []
    assert (await db.get(Campaign, engine.GM_COPY_ID)).owner_id == member.id

    refreshed = await db.scalar(select(User).where(User.id == member.id))
    assert _row(refreshed) == before


async def _the_table_is_seeded(db, counts: dict[str, int]) -> None:
    """Lane 5's rows (#731): what Table mode draws on dev."""
    from app.models.scene import Scene
    from app.models.session_note import SessionNote, SessionNoteVersion
    from app.models.shelf_card import ShelfCard
    from app.models.shelf_pin import ShelfPin

    # Scenes: used, one reused across two sessions, one empty, one deleted.
    assert counts["scenes"] == AMBERWAKES * len(world.SCENES) >= 6
    scenes = {
        s.name: s
        for s in (
            await db.execute(select(Scene).where(Scene.campaign_id == engine.MAIN_ID))
        ).scalars()
    }
    assert scenes["The bell-house"].deleted_at is not None
    assert (
        sum(1 for s in scenes.values() if s.deleted_at is None) == len(world.SCENES) - 1
    )
    cards = list(
        (
            await db.execute(
                select(ShelfCard)
                .join(Session, Session.id == ShelfCard.session_id)
                .where(Session.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    filed = {c.scene_id for c in cards if c.scene_id}
    assert scenes["The sluice-keeper's stair"].id not in filed  # empty (D126)
    assert scenes["The bell-house"].id in filed  # its card reads as Unfiled
    provost = {
        c.session_id for c in cards if c.scene_id == scenes["The Provost's Door"].id
    }
    assert len(provost) == 2  # a scene is the campaign's, not a night's
    pins = list(
        (
            await db.execute(
                select(ShelfPin).where(ShelfPin.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert sum(1 for p in pins if p.scene_id) == len(world.SHELF_PIN_SCENES)

    # The shelf's cards: rules (one with player text, one without), notes
    # written with a title and text (and one with text alone), one taken off.
    # (Lane 6's pinned rule rides Session 24's shelf too, with its pin.)
    rules = [c for c in cards if c.card_kind == "rule" and c.pin_id is None]
    assert len(rules) == len(world.SHELF_RULE_CARDS) >= 2
    assert all(c.reference_entry_id for c in rules)
    assert any(c.player_text for c in rules) and any(not c.player_text for c in rules)
    written = [
        c
        for c in cards
        if c.card_kind == "note"
        and c.id
        in {engine.did(f"card:24:{key}") for key, *_ in world.SHELF_WRITTEN_NOTES}
    ]
    assert len(written) == len(world.SHELF_WRITTEN_NOTES)
    assert any("title" in c.snapshot and c.snapshot.get("summary") for c in written)
    assert any("title" not in c.snapshot for c in written)
    removed = [c for c in cards if c.removed_at is not None]
    assert len(removed) == 1 and removed[0].pin_id is None
    # Placed past a laptop's width and past a wide screen's (D37).
    xs = [c.position.get("x", 0) for c in cards if c.position]
    assert max(xs) >= 2400 and sum(1 for x in xs if x >= 1600) >= 2

    # The quick note's stamped lines in the GMs' note, as one quick_note version.
    last = await db.scalar(
        select(Session).where(
            Session.campaign_id == engine.MAIN_ID, Session.number == world.LAST_PLAYED
        )
    )
    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == last.id, SessionNote.visibility == "gm"
        )
    )
    for line in world.QUICK_NOTE_LINES:
        assert line in note.content
    assert sum(1 for line in world.QUICK_NOTE_LINES if line.startswith("[")) >= 4
    assert await db.scalar(
        select(func.count())
        .select_from(SessionNoteVersion)
        .where(
            SessionNoteVersion.note_id == note.id,
            SessionNoteVersion.source == "quick_note",
        )
    )

    # When play began (D116): the last played evening, and one being played now.
    assert last.started_at is not None and last.started_at > last.confirmed_time
    live = list(
        (
            await db.execute(
                select(Session).where(Session.status == SessionStatus.in_progress)
            )
        ).scalars()
    )
    assert len(live) == 1 and live[0].campaign_id == engine.TUESDAY_ID
    assert live[0].started_at is not None and live[0].end_time is None

    # D123's window, not the default, on one campaign.
    windows = dict(
        (
            await db.execute(
                select(Campaign.id, Campaign.recording_start_window_minutes).where(
                    Campaign.id.in_(engine.CAMPAIGN_IDS)
                )
            )
        ).all()
    )
    assert windows[engine.MAIN_ID] == world.RECORDING_START_WINDOW_MINUTES != 30
    assert windows[engine.TUESDAY_ID] == 30


async def _prep_is_seeded(db, counts: dict[str, int]) -> None:
    """Lane 6's rows (#732): what the prep sheets, Planning and History draw
    on dev — read back through the product's own views where it has them."""
    from app.models.campaign_arc import CampaignArc
    from app.models.generation_result import GenerationResult
    from app.models.prep_item import PrepItem
    from app.models.prep_sheet import PrepSheet
    from app.models.scene import Scene
    from app.models.shelf_card import ShelfCard
    from app.models.shelf_pin import ShelfPin
    from app.services import history_service, planning_service, prep_service

    def session_id(number: int, campaign: str = world.CAMPAIGN_KEY) -> uuid.UUID:
        return engine.did(f"session:{campaign}:{number}")

    # ── The sheets: at least five, across their states ───────────────────
    assert len(world.PREP_SHEETS) >= 5
    amberwake_sheets = sum(1 for s in world.PREP_SHEETS if s[0] == world.CAMPAIGN_KEY)
    assert counts["prep_sheets"] == len(world.PREP_SHEETS) + amberwake_sheets
    sheets = {s.session_id: s for s in (await db.execute(select(PrepSheet))).scalars()}
    complete = sheets[session_id(24)]
    assert complete.want and complete.plan and complete.plan_drafted_at
    assert not prep_service.plan_stale(complete)
    live = {
        str(c.id)
        for c in (
            await db.execute(
                select(ShelfCard).where(
                    ShelfCard.session_id == session_id(24),
                    ShelfCard.removed_at.is_(None),
                )
            )
        ).scalars()
    }
    on_shelf = [
        p for p in complete.plan["secrets"] if p["shelf_card_id"] in live
    ]  # two of its secrets are on the shelf (IS-330)
    assert len(on_shelf) == 2
    assert prep_service.plan_stale(sheets[session_id(25)])  # IS-329
    want_only = sheets[session_id(26)]
    assert want_only.want and want_only.plan is None
    assert session_id(27) not in sheets  # "Start its sheet"
    blank = sheets[session_id(5, world.TUESDAY_KEY)]
    assert blank.campaign_id == engine.TUESDAY_ID
    assert blank.want is None and blank.plan is None
    past = sheets[session_id(world.LAST_PLAYED)]  # a played session's record
    assert past.want and past.plan
    # Beats are the session's, one a line.
    beats = await db.scalar(
        select(Session.beat_notes).where(Session.id == session_id(26))
    )
    assert planning_service.beat_count(beats) == 2

    # ── What they keep: generated, rules and wiki; For later; one removed ─
    items = list(
        (
            await db.execute(
                select(PrepItem).where(PrepItem.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert counts["prep_items"] == AMBERWAKES * len(items)
    assert len(items) >= 8
    kept = [i for i in items if i.removed_at is None]
    assert {i.section for i in kept} == {"generated", "rules", "wiki"}
    later = [i for i in kept if i.session_id is None]
    assert len(later) >= 2
    assert {i.snapshot["tool_id"] for i in later} >= {"names", "random_table"}
    assert sum(1 for i in items if i.removed_at is not None) == 1

    # ── Pins made on sheets: sheet-only, riding later shelves, ended ─────
    pins = {
        p.id: p
        for p in (await db.execute(select(ShelfPin))).scalars()
        if p.id in {i.pin_id for i in items if i.pin_id}
    }
    assert len(pins) == len(world.PREP_PINS)
    assert any(
        p.shelf_start_session_id is None and p.end_session_id is None
        for p in pins.values()
    )
    later_shelf = [
        p
        for p in pins.values()
        if p.shelf_start_session_id and p.shelf_start_session_id != p.start_session_id
    ]
    assert len(later_shelf) == 1
    assert await db.scalar(  # its card is on the shelf it reached
        select(func.count())
        .select_from(ShelfCard)
        .where(
            ShelfCard.pin_id == later_shelf[0].id,
            ShelfCard.session_id == later_shelf[0].shelf_start_session_id,
        )
    )
    assert any(p.end_session_id is not None for p in pins.values())

    # ── History: nothing pending, no keep-pin left, every state ──────────
    runs = list(
        (
            await db.execute(
                select(GenerationResult).where(
                    GenerationResult.campaign_id == engine.MAIN_ID
                )
            )
        ).scalars()
    )
    assert counts["generation_results"] == AMBERWAKES * len(runs)
    assert len(world.PREP_RUNS) >= 6
    assert len(runs) == len(world.GENERATIONS) + len(world.PREP_RUNS)
    assert not any(r.status == "pending" for r in runs)
    views = {
        v["id"]: v
        for v in await history_service.run_views(
            db, sorted(runs, key=lambda r: r.created_at)
        )
    }

    def view(key: str) -> dict:
        return views[engine.did(f"generation:{key}")]

    # The old keep-pins are kept by sheets now (P4(a)): in a sheet, or For later.
    for key, *_rest, kept_before, _session in world.GENERATIONS:
        if kept_before:
            assert view(key)["kept_by"] is not None, key
    assert view("read-23")["kept_by"]["session"]["number"] == world.LAST_PLAYED
    assert view("prep-24-first")["replaced"]
    assert view("prep")["kept_by"]["as"] == "plan"
    assert view("loot-failed")["status"] == "failed"
    soon = view("rumours-old")["clears_at"] - NOW
    assert timedelta(days=2) < soon <= timedelta(days=3)
    assert view("names-23")["kept_by"] is None and view("names-23")["label"]
    assert len(view("arcs")["output"]["arcs"]) == 2

    # ── Planning: arcs in the GM's order, one deleted; the scene made in prep
    arcs = list(
        (
            await db.execute(
                select(CampaignArc).where(CampaignArc.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert sum(1 for a in arcs if a.deleted_at is not None) == 1
    live_arcs = sorted(
        (a for a in arcs if a.deleted_at is None), key=lambda a: a.sort_order
    )
    assert [a.id for a in live_arcs] != [
        a.id for a in sorted(live_arcs, key=lambda a: a.created_at)
    ]
    made = await db.scalar(
        select(Scene).where(
            Scene.name == "The sluice-keeper's stair",
            Scene.campaign_id == engine.MAIN_ID,
        )
    )
    assert made.session_id == session_id(24)

    campaign = await db.get(Campaign, engine.MAIN_ID)
    page = await planning_service.planning_view(db, campaign)
    ahead = {s["number"]: s for s in page["sessions_ahead"]}
    assert ahead[24]["plan_drafted"] and ahead[24]["items"] >= 5
    assert ahead[26]["has_sheet"] and not ahead[26]["plan_drafted"]
    assert not ahead[27]["has_sheet"]
    assert len(page["arcs"]) == len(world.ARCS)
    assert len(page["later"]) >= 2
    assert any(s["made_for"] for s in page["scenes"])
    assert page["ended_pins"]


async def _admin_surfaces_are_seeded(db, counts: dict[str, int]) -> None:
    """#879, D145: two thin campaigns purely so Admin's own pages have more
    than one live example — an archived campaign, a binned one, a co-GM, a
    stale owner, a failed recording, an old-enough transcript for the
    retention cap to name, and the audit/notices rows that go with them."""
    from app.models.content_notice import ContentNotice
    from app.models.content_pack import ContentPack
    from app.models.session import AudioProcessingStatus
    from app.models.session_usage import SessionUsage

    rook = await db.scalar(select(User).where(User.id == engine.did("user:rook")))
    assert rook is not None and rook.oidc_issuer == "demo-seed"
    seven_months_ago = NOW - timedelta(days=210)
    assert abs((rook.last_login_at - seven_months_ago).total_seconds()) < 3600

    campaigns = {
        c.id: c
        for c in (
            await db.execute(
                select(Campaign).where(Campaign.id.in_(engine.CAMPAIGN_IDS))
            )
        ).scalars()
    }
    salt_crown = campaigns[engine.SALT_CROWN_ID]
    brinewatch = campaigns[engine.BRINEWATCH_ID]
    assert salt_crown.owner_id == brinewatch.owner_id == rook.id
    assert salt_crown.is_archived and salt_crown.archived_at is not None
    assert salt_crown.transcript_retention_mode == "retain_indefinitely"
    assert brinewatch.deleted_at is not None and brinewatch.is_one_shot

    salt_crown_sessions = (
        (
            await db.execute(
                select(Session)
                .where(Session.campaign_id == engine.SALT_CROWN_ID)
                .order_by(Session.number)
            )
        )
        .scalars()
        .all()
    )
    assert len(salt_crown_sessions) == len(world.SALT_CROWN_SESSIONS) >= 5
    latest = salt_crown_sessions[-1]
    assert latest.audio_processing_status == AudioProcessingStatus.failed
    assert "model not loaded" in latest.audio_processing_error
    older_than_a_year = [
        s
        for s in salt_crown_sessions
        if s.transcript is not None
        and s.audio_processed_at is not None
        and NOW - s.audio_processed_at > timedelta(days=365)
    ]
    assert len(older_than_a_year) >= 3  # "a handful" for the retention cap to name

    # A co-GM, so "2 GMs" has something to draw (D145).
    tuesday_gms = (
        await db.execute(
            select(func.count())
            .select_from(CampaignMember)
            .where(
                CampaignMember.campaign_id == engine.TUESDAY_ID,
                CampaignMember.role == MemberRole.gm,
            )
        )
    ).scalar()
    assert tuesday_gms == 2

    # A never-signed-in account that joined this week, without a new person:
    # every invented account already has last_login_at NULL.
    saoirse = await db.scalar(select(User).where(User.id == engine.did("user:saoirse")))
    assert saoirse.last_login_at is None
    assert NOW - saoirse.created_at < timedelta(days=10)

    # Content notices: four, all about the seed's own campaign packs.
    notices = (await db.execute(select(ContentNotice))).scalars().all()
    assert counts["content_notices"] == len(notices) == 4
    assert {n.status for n in notices} == {
        "received",
        "reviewing",
        "actioned",
        "rejected",
    }
    packs = {p.id: p for p in (await db.execute(select(ContentPack))).scalars()}
    named = {pid for n in notices for pid in n.targets.get("pack_ids", [])}
    assert named <= {str(pid) for pid in packs}
    instance_packs = {pid for pid, p in packs.items() if p.scope == "instance"}
    assert not (named & {str(pid) for pid in instance_packs})  # never an instance pack

    # Audit: at least 8 more events, none about Amberwake or the Tuesday Tide.
    admin_audit = (
        await db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.campaign_id.in_((engine.SALT_CROWN_ID, engine.BRINEWATCH_ID))
            )
        )
    ).scalar()
    assert admin_audit >= 5  # a couple of the nine are scoped to Amberwake's own pack
    events = {e for (e,) in (await db.execute(select(AuditLog.event))).all()}
    assert {
        "campaign.archived",
        "campaign.trashed",
        "content_pack.disable",
        "content_notice.create",
        "retention.enforced",
    } <= events

    # Usage: a failed run (after 2 tries) and a hosted-rate estimate, so both
    # of Instance health's cost/time shapes draw.
    admin_usage = (
        (
            await db.execute(
                select(SessionUsage).where(
                    SessionUsage.campaign_id.in_(
                        (engine.SALT_CROWN_ID, engine.BRINEWATCH_ID)
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    assert any(u.status == "failed" and u.retry_count == 1 for u in admin_usage)
    # The dollar figure sits on the Tuesday Tide, not the Salt Crown: AI usage
    # & speed shows the last 30 days only, and the Salt Crown ended months ago.
    costed = (
        (
            await db.execute(
                select(SessionUsage).where(
                    SessionUsage.asr_cost_usd.is_not(None),
                    SessionUsage.llm_cost_usd.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    assert [u.campaign_id for u in costed] == [engine.TUESDAY_ID]
    assert all(NOW - timedelta(days=30) <= u.started_at <= NOW for u in costed)
    assert not [u for u in admin_usage if u.asr_cost_usd is not None]

    # Never seeded: no instance-wide pack, no admin/owner flip, no fake
    # backup history, no real server configuration written.
    assert not await db.scalar(
        select(func.count())
        .select_from(ContentPack)
        .where(ContentPack.scope == "instance")
    )
    assert not rook.is_admin


async def _the_wiki_is_seeded(db, counts: dict[str, int], member: User) -> None:
    """Lane 8's rows (#734): at least five of every feature, across its
    types and states, read back through the product's own readers."""
    from app.models.lore_entry import LoreAttachment, LoreEntry, LoreReference
    from app.models.lore_entry_draft import LoreEntryDraft
    from app.models.map import Map, MapMarker
    from app.models.party import DowntimeEntry, LootCustody, PartyMember
    from app.models.quest import QuestDetails, QuestObjective
    from app.models.shelf_reveal import ShelfReveal
    from app.models.wiki_event import WikiEvent
    from app.services import handout_service, wiki_feed, wiki_text
    from app.services.audience_service import load_roster

    dana = engine.did("user:dana")
    marcus = engine.did("user:marcus")
    roster = await load_roster(db, engine.MAIN_ID)
    owner, gm, other = (roster.viewer(u) for u in (member.id, dana, marcus))

    # ── Blocks: mid-text GM blocks, :::for (one for the owner's Hollis) ──
    hollis = await db.get(LoreEntry, engine.did("lore:amberwake:hollis-fenwright"))
    secret = "copying room when they walked out"
    assert secret in wiki_text.render_for(hollis.body, owner, roster)
    assert secret not in wiki_text.render_for(hollis.body, other, roster)
    bodies = [
        e.body
        for e in (
            await db.execute(
                select(LoreEntry).where(LoreEntry.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    ]
    assert sum(1 for b in bodies if "\n:::gm\n" in b) >= 10  # mid-text, not the top
    assert sum(1 for b in bodies if ":::for " in b) >= 5
    assert sum(1 for b in bodies if ":::party\n" in b) >= 2

    # ── Page audiences, pictures ─────────────────────────────────────────
    pages = list(
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == engine.MAIN_ID,
                    LoreEntry.deleted_at.is_(None),
                )
            )
        ).scalars()
    )
    kinds = {p.audience_kind for p in pages}
    assert kinds == {"table", "party", "chosen", "gm"}
    assert sum(1 for p in pages if p.audience_kind == "gm") >= 5
    pictured = [p for p in pages if p.image_url]
    assert len(pictured) == len(world.PICTURES) >= 5
    assert all(p.image_url.startswith("/api/campaigns/") for p in pictured)
    assert {p.audience_kind for p in pictured} >= {"table", "party", "chosen", "gm"}
    ring = next(p for p in pages if p.player_title)
    assert ring.identified_at is None

    # ── Parties: two here, one at the Tuesday Tide and one at Hollow & Ash
    assert len(world.PARTIES) == 2
    assert counts["parties"] == AMBERWAKES * len(world.PARTIES) + 2
    members = list((await db.execute(select(PartyMember))).scalars())
    assert counts["party_members"] == len(members)  # nothing the seed missed
    assert {m.left_reason for m in members} >= {"left", "retired", "died", "swapped"}
    assert {m.role for m in members} >= {"member", "companion", "hireling"}
    assert len(world.REPUTATION) >= 5 and len(world.DOWNTIME) >= 5
    assert counts["reputation_changes"] == AMBERWAKES * len(world.REPUTATION)
    assert counts["downtime_entries"] == AMBERWAKES * len(world.DOWNTIME)
    hollis_downtime = await db.scalar(
        select(DowntimeEntry).where(
            DowntimeEntry.character_id == engine.did("character:hollis")
        )
    )
    assert hollis_downtime.status == "pending"
    custody = list((await db.execute(select(LootCustody))).scalars())
    assert len({c.loot_entry_id for c in custody}) >= 5
    assert {c.to_kind for c in custody} >= {"pool", "character", "npc", "place"}
    campaigns = dict(
        (
            await db.execute(
                select(Campaign.id, Campaign.wiki_edit_mode).where(
                    Campaign.id.in_(engine.CAMPAIGN_IDS)
                )
            )
        ).all()
    )
    assert campaigns[engine.TUESDAY_ID] == "suggest"
    assert campaigns[engine.MAIN_ID] != "suggest"

    # ── Quests as pages (#925) ───────────────────────────────────────────
    assert (
        counts["quest_details"]
        == AMBERWAKES * len(world.QUESTS) + 2
        == counts["plot_threads"]
    )
    details = list((await db.execute(select(QuestDetails))).scalars())
    assert sum(1 for d in details if d.main) >= 5
    assert sum(1 for d in details if d.giver_entry_id) >= 5
    assert sum(1 for d in details if d.reward) >= 5
    assert any(d.posted_by_user_id for d in details)  # made from a rumour (D196)
    objectives = list((await db.execute(select(QuestObjective))).scalars())
    assert len(objectives) >= 30
    assert sum(1 for o in objectives if o.audience_kind == "gm") >= 8
    assert sum(1 for o in objectives if o.done_session_id) >= 5
    rumours = list(
        (
            await db.execute(
                select(DiscussionThread).where(DiscussionThread.kind == "rumour")
            )
        ).scalars()
    )
    assert all(t.plot_thread_id is None for t in rumours)  # repointed, as migrated
    assert any(t.lore_entry_id is None and t.verdict is None for t in rumours)  # W10
    assert len(world.PERSONAL_NOTES) >= 3
    assert counts["lore_personal_notes"] == AMBERWAKES * len(world.PERSONAL_NOTES)

    # ── Handouts: six files, seven reveals, one taken back; the owner's ──
    assert len(world.HANDOUTS) == 6
    assert counts["lore_attachments"] == AMBERWAKES * len(world.HANDOUTS)
    files = list((await db.execute(select(LoreAttachment))).scalars())
    assert {f.kind for f in files} == {"image", "pdf", "text"}
    assert any(f.pages == 4 for f in files)
    assert any(f.created_by == engine.did("user:priya") for f in files)
    handout_reveals = list(
        (
            await db.execute(
                select(ShelfReveal)
                .join(LoreEntry, LoreEntry.id == ShelfReveal.lore_entry_id)
                .where(LoreEntry.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert len(handout_reveals) >= 6
    assert sum(1 for r in handout_reveals if r.revoked_at) == 1
    assert all(
        r.targets == [] and r.discord_message_id is None for r in handout_reveals
    )

    async def await_list(viewer):
        return await handout_service.list_revealed_to(db, engine.MAIN_ID, viewer)

    mine = {e.title for _r, e in await await_list(owner)}
    theirs = {e.title for _r, e in await await_list(other)}
    assert "A note left at the chandlery" in mine - theirs
    assert "The ferrymen's tally sheet" not in mine  # taken back
    assert "The torn letter" in theirs  # Marcus plays Wren: both pieces
    assert not counts.get("shelf_reveal_messages")  # nothing went to Discord

    # ── The map: three atlases, four drawn maps and one that failed ──────
    assert len(world.ATLASES) == 3
    assert counts["atlases"] == AMBERWAKES * len(world.ATLASES)
    maps = list(
        (
            await db.execute(select(Map).where(Map.campaign_id == engine.MAIN_ID))
        ).scalars()
    )
    assert sorted(m.tiles_status for m in maps) == ["failed", *["ready"] * 4]
    assert all(m.image_path and m.width for m in maps if m.tiles_status == "ready")
    markers = list((await db.execute(select(MapMarker))).scalars())
    for kind in ("place", "quest", "note", "holding", "portal", "danger"):
        assert sum(1 for m in markers if m.kind == kind) >= 5, kind
    assert any(
        m.audience_kind == "mine" and m.created_by == member.id for m in markers
    )  # "just me and Dana"
    assert any(m.revealed_at and m.audience_kind != "gm" for m in markers)
    assert any(m.audience_kind == "gm" for m in markers)
    assert len(world.TRAIL) >= 20
    assert counts["trail_stops"] == AMBERWAKES * len(world.TRAIL)
    assert counts["map_links"] == AMBERWAKES * len(world.MAP_LINKS)

    # ── Suggestions and drafts; links, references, the feed ──────────────
    drafts = list((await db.execute(select(LoreEntryDraft))).scalars())
    suggestions = [d for d in drafts if d.suggested_by]
    assert len(suggestions) == len(world.TUESDAY_SUGGESTIONS) >= 5
    assert sum(1 for d in suggestions if d.suggested_by == member.id) == 2
    assert len(drafts) - len(suggestions) >= 5
    assert counts["lore_links"] >= 400
    references = list((await db.execute(select(LoreReference))).scalars())
    assert {r.kind for r in references} == {"url", "post", "session", "rule"}
    events = list(
        (
            await db.execute(
                select(WikiEvent).where(WikiEvent.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert {e.kind for e in events} == {"created", "updated", "deleted", "revealed"}
    assert sum(1 for e in events if e.kind == "deleted") == 2
    odile = engine.did("lore:amberwake:odile-marsh")
    gm_only = engine.did("lore-version:odile-marsh:gm-only")

    async def odile_changes(viewer) -> set:
        rows, _ = await wiki_feed.list_recent(
            db, engine.MAIN_ID, viewer, roster, limit=50
        )
        return {r.id for r in rows if r.lore_entry_id == odile}

    event = engine.did(f"wiki-event:updated:{gm_only}")
    assert event in await odile_changes(gm)
    assert event not in await odile_changes(owner)  # "four of five"


async def _bot_tests_are_seeded(db, counts: dict[str, int]) -> None:
    """Lane 10's rows (#736): six finished tests, nothing for the sweep."""
    from app.models.recording_test import FINISHED_STATUSES, RecordingTest
    from app.models.session_usage import SessionUsage
    from app.services import recording_test_service

    tests = list(
        (
            await db.execute(
                select(RecordingTest).where(RecordingTest.campaign_id == engine.MAIN_ID)
            )
        ).scalars()
    )
    assert len(tests) == 6
    assert counts["recording_tests"] == AMBERWAKES * len(tests)
    assert {t.campaign_id for t in tests} == {engine.MAIN_ID}
    assert {t.started_by for t in tests} == {engine.did("user:dana")}
    assert all(t.status in FINISHED_STATUSES for t in tests)
    assert all(t.keep and t.audio_deleted_at and t.finished_at for t in tests)
    assert {t.status for t in tests} == {"done", "failed", "stopped"}
    assert {t.failed_stage for t in tests} >= {
        "recording",
        "transcribing",
        "summarising",
    }
    assert any((t.heard or {}).get("unlinked") for t in tests)
    swept = await recording_test_service.sweep(db, now=NOW + timedelta(days=40))
    assert swept["lost"] == swept["stalled"] == swept["forgotten"] == 0
    assert swept["audio"] == 0
    usage = list(
        (
            await db.execute(
                select(SessionUsage).where(
                    SessionUsage.purpose == "test",
                    SessionUsage.campaign_id == engine.MAIN_ID,
                )
            )
        ).scalars()
    )
    assert len(usage) >= 5
    assert all(u.session_id is None for u in usage)
    assert sum(1 for u in usage if u.recording_test_id is None) == 1  # D227
    assert {u.status for u in usage} == {"succeeded", "failed"}


async def _sheets_are_seeded(db, counts: dict[str, int], member: User) -> None:
    """Lane 11's rows (#737), wave A: the sheets and blocks the drawing
    shows, with their states — and Hollow & Ash, the 5e table (D248)."""
    from app.models.campaign_character import CampaignCharacter
    from app.models.content_pack import ContentPack
    from app.models.lore_entry import LoreEntry
    from app.models.shelf_card import ShelfCard
    from app.models.sheet import CharacterSheet, CharacterSheetVersion
    from app.services import sheet_projection, sheet_service
    from app.services.audience_service import load_roster
    from app.services.game_system_service import DND5E_SYSTEM_ID, PF2E_SYSTEM_ID
    from app.services.shelf_service import rule_hp_max
    from demo import sheets

    amberwake = (
        len(sheets.CHARACTERS) + 1 + len(sheets.CONVERTED) + len(sheets.BLOCKS)
    )  # + Hesper's projected block
    hollow = len(sheets.HOLLOW_CHARACTERS) + len(sheets.HOLLOW_BLOCKS)
    # Wave B: and a character begun and not finished, in each.
    begun = AMBERWAKES * len(sheets.STARTED) + len(sheets.HOLLOW_STARTED)
    assert counts["character_sheets"] == AMBERWAKES * amberwake + hollow + begun
    assert len(sheets.CHARACTERS) >= 6 and amberwake - len(sheets.CHARACTERS) >= 5
    assert len(sheets.HOLLOW_CHARACTERS) == 5

    async def sheet_of(campaign_id, title) -> tuple[CharacterSheet, LoreEntry]:
        return (
            await db.execute(
                select(CharacterSheet, LoreEntry)
                .join(LoreEntry, LoreEntry.id == CharacterSheet.lore_entry_id)
                .where(LoreEntry.campaign_id == campaign_id, LoreEntry.title == title)
            )
        ).one()

    async def read(campaign_id, sheet, who) -> dict:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet.id, await db.get(User, who)
        )
        return await sheet_service.sheet_out(db, ctx)

    main = engine.MAIN_ID
    dana = engine.did("user:dana")
    priya = engine.did("user:priya")

    # ── Ossian: the drawing's Statistics, exactly ────────────────────────
    drawn = sheets.fixture("pf2e", "ossian-vale-level-6")
    ossian, _page = await sheet_of(main, "Ossian Vale")
    out = await read(main, ossian, priya)
    assert out["access"]["role"] == "owner"
    for path in (
        "ac",
        "hp.max",
        "saves.fortitude.total",
        "saves.reflex.total",
        "saves.will.total",
        "perception.total",
        "class_dc.total",
        "bulk.total",
        "invested.count",
        "strikes",
        "skill_list",
    ):
        assert out["values"][path] == drawn["expect"]["values"][path], path
    assert out["values"]["bulk.total"] == 4.9  # decided in the build
    assert out["resources"]["hp"]["current"] == 51 and out["values"]["hp.max"] == 68
    assert out["resources"]["hero"]["current"] == 2

    # ── Wren: the Spells page, and a focus pool ──────────────────────────
    wren, _page = await sheet_of(main, "Wren Halloway")
    out = await read(main, wren, dana)
    assert "spells" not in out["absent"] and "focus" not in out["absent"]
    assert out["values"]["focus.max"] == 2 and out["resources"]["focus"]["current"] == 1
    assert {r["field"] for r in out["entries"]} >= {
        "spells",
        "cantrips",
        "focus_spells",
    }

    # ── Conditions and hurt HP, on two characters ────────────────────────
    hurt = []
    for title in ("Wren Halloway", "Bastian Crowe"):
        sheet, _page = await sheet_of(main, title)
        out = await read(main, sheet, dana)
        if (
            out["resources"].get("conditions")
            and out["resources"]["hp"]["current"] < out["values"]["hp.max"]
        ):
            hurt.append(title)
    assert len(hurt) == 2

    # ── Hollis, the owner's: a GM lock and "just you and the GM" ─────────
    hollis, _page = await sheet_of(main, "Hollis Fenwright")
    assert {"level", "xp.spent"} <= set(hollis.locked_paths)
    mine = hollis.field_visibility[sheets.CAMPAIGN_NOTES]
    assert mine["kind"] == "mine" and mine["user_id"] == str(member.id)
    owner = await read(main, hollis, member.id)
    assert owner["access"]["role"] == "owner" and "campaign.allies" in owner["data"]
    assert "campaign.allies" in (await read(main, hollis, dana))["data"]
    assert "campaign.allies" not in (await read(main, hollis, priya))["data"]
    ctx = await sheet_service.open_sheet(db, main, hollis.id, member)
    with pytest.raises(sheet_service.SheetError) as refused:
        await sheet_service.patch_sheet(
            db, ctx, {"expected_version": hollis.version, "data": {"level": 7}}
        )
    assert refused.value.status == 403 and "locked by the GM" in refused.value.detail
    # A gone row: the Salt Crown marginalia pack is disabled (IS-411).
    gone = [r for r in owner["entries"] if r["gone"]]
    assert len(gone) == 1
    assert gone[0]["gone"]["reason"] == "disabled"
    assert gone[0]["gone"]["pack_name"] == "Salt Crown marginalia"
    assert gone[0]["entry"]["name"] == "Signatory's seal"

    # ── Aldous: retired, still readable ──────────────────────────────────
    aldous, _page = await sheet_of(main, "Brother Aldous Penn")
    character = await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == main,
            CampaignCharacter.lore_entry_id == aldous.lore_entry_id,
        )
    )
    assert not character.is_active
    out = await read(main, aldous, character.user_id)
    assert out["access"]["role"] == "owner" and out["values"]["hp.max"] > 0

    # ── Blocks: Odile, partly shown, wholly the GMs', projected, converted
    roster = await load_roster(db, main)
    party_member = roster.viewer(priya)
    odile, page = await sheet_of(main, "Odile Marsh")
    block = sheets.fixture("pf2e", "odile-marsh-block")["data"]
    assert odile.data == block
    assert odile.resources["hp"]["current"] == 44
    assert odile.resources["conditions"]["frightened"]["value"] == 1
    assert sheet_projection.for_viewer(page.stats, party_member) is None
    sexton, page = await sheet_of(main, "Drowned sexton")
    shown = sheet_projection.for_viewer(page.stats, party_member)
    assert shown is not None and shown["block"]
    assert len(shown["block"]) < len(page.stats["block"])  # partly
    assert not any("gm_notes" in (line.get("fields") or []) for line in shown["block"])
    tidewright, page = await sheet_of(main, "The Tidewright")
    assert tidewright.field_visibility["*"] == {"kind": "gm"}
    assert sheet_projection.for_viewer(page.stats, party_member) is None
    projected, page = await sheet_of(main, sheets.HESPER_BLOCK_TITLE)
    hesper, _hesper_page = await sheet_of(main, "Hesper Doyle")
    assert projected.entity_kind == "creature" and page.audience_kind == "gm"
    assert projected.source_ref["projected_from"]["sheet_id"] == str(hesper.id)
    assert projected.data["name"] == "Hesper Doyle" and projected.data["level"] == 2
    converted, _page = await sheet_of(main, "Tide-wraith")
    assert converted.source_ref["legacy"]["schema_version"] == 1
    kinds = (
        (
            await db.execute(
                select(CharacterSheetVersion.kind).where(
                    CharacterSheetVersion.sheet_id == converted.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert kinds == ["conversion"]
    # Every old stat block in the Amberwake Accord is a sheet now (D205).
    legacy = (
        await db.execute(
            select(func.count())
            .select_from(LoreEntry)
            .where(
                LoreEntry.campaign_id == main,
                LoreEntry.stats.has_key("schema_version"),
            )
        )
    ).scalar()
    assert legacy == 0

    # ── Version histories of 3 to 8 rows, on at least five sheets ────────
    histories = dict(
        (
            await db.execute(
                select(CharacterSheetVersion.sheet_id, func.count())
                .join(
                    CharacterSheet, CharacterSheet.id == CharacterSheetVersion.sheet_id
                )
                .where(CharacterSheet.campaign_id == main)
                .group_by(CharacterSheetVersion.sheet_id)
            )
        ).all()
    )
    assert max(histories.values()) <= 8
    assert sum(1 for n in histories.values() if 3 <= n <= 8) >= 5
    # Each history reads in order, and not all at once.
    for sheet_id in histories:
        stamps = (
            (
                await db.execute(
                    select(CharacterSheetVersion.created_at)
                    .where(CharacterSheetVersion.sheet_id == sheet_id)
                    .order_by(CharacterSheetVersion.number)
                )
            )
            .scalars()
            .all()
        )
        assert stamps == sorted(stamps) and all(s <= NOW for s in stamps)

    # ── A rules creature on Session 24's shelf, with its own HP (D207) ───
    eel = await db.scalar(
        select(ShelfCard).where(ShelfCard.id == engine.did("card:24:sluice-eel"))
    )
    assert eel.card_kind == "rule" and rule_hp_max(eel.snapshot) == 45
    assert 0 < eel.resources["hp"]["current"] < 45

    # ── The packs sheets read from: the campaigns' own, never an instance's
    packs = (
        (
            await db.execute(
                select(ContentPack).where(ContentPack.key.like("qb-%-characters"))
            )
        )
        .scalars()
        .all()
    )
    assert {(p.campaign_id, p.system_id) for p in packs} == {
        (engine.MAIN_ID, PF2E_SYSTEM_ID),
        (engine.GM_COPY_ID, PF2E_SYSTEM_ID),
        (engine.HOLLOW_ID, DND5E_SYSTEM_ID),
    }
    assert all(p.scope == "campaign" and p.status == "active" for p in packs)

    # ── Hollow & Ash: 5e, five characters, the owner playing Tam ─────────
    hollow_id = engine.HOLLOW_ID
    hollow_campaign = await db.get(Campaign, hollow_id)
    assert hollow_campaign.name == "Hollow & Ash"
    assert hollow_campaign.game_system_id == DND5E_SYSTEM_ID
    characters = (
        (
            await db.execute(
                select(CampaignCharacter).where(
                    CampaignCharacter.campaign_id == hollow_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(characters) == 5 and all(c.lore_entry_id for c in characters)
    tam = next(c for c in characters if c.name == "Tam Ridley")
    assert tam.user_id == member.id
    tam_sheet, _page = await sheet_of(hollow_id, "Tam Ridley")
    out = await read(hollow_id, tam_sheet, member.id)
    assert out["access"]["role"] == "owner" and out["system"]["key"] == "dnd5e"
    drawn = sheets.fixture("dnd5e", "tam-ridley-level-3")["expect"]["values"]
    for path in ("ac", "hp.max", "proficiency_bonus", "skills.athletics.total"):
        assert out["values"][path] == drawn[path], path
    assert out["values"]["hp.max"] == 31  # Tam's rolls: 8 and 7
    assert out["resources"]["hp"]["current"] == 24
    assert out["resources"]["hit_dice"]["current"] == 2
    assert out["values"]["xp.current"] == 900 and out["values"]["xp.next"] == 2700
    hollow_sheets = (
        (
            await db.execute(
                select(CharacterSheet).where(
                    CharacterSheet.campaign_id == hollow_id,
                    CharacterSheet.status == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(hollow_sheets) == hollow
    assert {s.system_id for s in hollow_sheets} == {DND5E_SYSTEM_ID}
    wolf, page = await sheet_of(hollow_id, "Grey hill wolf")
    party_view = sheet_projection.for_viewer(
        page.stats, (await load_roster(db, hollow_id)).viewer(priya)
    )
    assert party_view is not None
    assert len(party_view["block"]) < len(page.stats["block"])

    await _wave_b_is_seeded(db, member, read, sheet_of)


async def _wave_b_is_seeded(db, member: User, read, sheet_of) -> None:
    """Lane 11's wave B (#737): XP from the ledger and one level waiting, a
    level reached on the sheet with its die and its milestone, and two
    characters begun and left — one with its dice."""
    from app.models.milestone import Milestone
    from app.models.sheet import CharacterSheet, CharacterSheetVersion
    from app.services import sheet_creation, sheet_service
    from demo import sheets

    main, hollow_id = engine.MAIN_ID, engine.HOLLOW_ID
    dana = engine.did("user:dana")
    priya = engine.did("user:priya")

    # ── XP is the ledger's (D204), and only Ossian's level is waiting ────
    stand = {}
    for title in (
        "Ossian Vale",
        "Wren Halloway",
        "Bastian Crowe",
        "Sister Quill",
        "Hollis Fenwright",
        "Brother Aldous Penn",
    ):
        sheet, _page = await sheet_of(main, title)
        out = await read(main, sheet, dana)
        stand[title] = (
            out["values"]["xp.current"],
            out["advancement"]["level_waiting"],
        )
        # Every one has its class's own figures: Hit Points are worked out.
        assert out["data"]["class.hp"] >= 6 and out["values"]["hp.max"] >= 40, title
    assert stand == {
        "Ossian Vale": (1000, True),
        "Wren Halloway": (900, False),
        "Bastian Crowe": (930, False),
        "Sister Quill": (930, False),
        "Hollis Fenwright": (980, False),
        # Retired at Session 15: out of the party, so only his own award.
        "Brother Aldous Penn": (30, False),
    }
    ossian, _page = await sheet_of(main, "Ossian Vale")
    assert ossian.data["xp.spent"] == sheets.PARTY_XP_SPENT
    theirs = await read(main, ossian, priya)
    assert theirs["advancement"]["next_level"] == 7
    assert theirs["access"]["can_level"] is True
    # Hollis's level is the GM's to raise (IS-407), waiting or not.
    hollis, _page = await sheet_of(main, "Hollis Fenwright")
    assert (await read(main, hollis, member.id))["access"]["can_level"] is False

    # ── Tam reached level 3 on the sheet: the die, the versions, the milestone
    tam, _page = await sheet_of(hollow_id, "Tam Ridley")
    (kept,) = tam.rolls_log
    assert (kept["generator"], kept["level"], kept["kind"]) == ("hp_levels", 3, "roll")
    assert kept["results"] == [
        {"dice": [{"sides": 10, "value": 7, "dropped": False}], "total": 7}
    ]
    assert tam.data["hp_levels"][-1] == {"level": 3, "method": "roll", "value": 7}
    assert tam.source_ref["levels"]["3"]["hp"]["roll_id"] == kept["id"]
    history = (
        (
            await db.execute(
                select(CharacterSheetVersion.kind)
                .where(CharacterSheetVersion.sheet_id == tam.id)
                .order_by(CharacterSheetVersion.number)
            )
        )
        .scalars()
        .all()
    )
    assert history == ["creation", "level_before", "level_up", "save"]
    reached = (
        (
            await db.execute(
                select(Milestone).where(
                    Milestone.campaign_id == hollow_id,
                    Milestone.title == "Tam Ridley reached level 3",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(reached) == 1 and reached[0].created_by == member.id
    assert reached[0].milestone_date < NOW  # Hollow & Ash has no session to put it on
    assert reached[0].session_id is None

    # ── And level 4 is his to take: Hollow & Ash levels by milestones now,
    # and its GM has said so (D255, #1007). Read back through the services.
    from app.services import sheet_levelup

    tomas = engine.did(f"user:{world.HOLLOW_GM}")
    assert (await db.get(Campaign, hollow_id)).advancement == "milestone"
    assert (tam.level_waiting_to, tam.level_waiting_by) == (4, tomas)
    assert tam.level_waiting_at < NOW
    mine = await read(hollow_id, tam, member.id)
    assert (
        mine["advancement"]["mode"],
        mine["advancement"]["level_waiting"],
        mine["advancement"]["next_level"],
        mine["advancement"]["level_why"],
    ) == ("milestone", True, 4, None)
    assert mine["access"]["can_level"] is True
    assert mine["access"]["can_offer_level"] is False
    ctx = await sheet_service.open_sheet(db, hollow_id, tam.id, member)
    steps = (await sheet_levelup.preview(db, ctx, {"choices": {}}))["steps"]
    # Tam's class is a row from the loaded content, so the level is the
    # Fighter's own: its features, and an improvement or a feat.
    assert [s["id"] for s in steps] == ["hp", "features", "asi_or_feat", "review"]
    theirs = await read(hollow_id, tam, tomas)
    assert theirs["advancement"]["level_waiting"] is True
    assert theirs["access"]["can_offer_level"] is True
    # Nobody else's level is waiting: their GM has not said so.
    wynn, _page = await sheet_of(hollow_id, "Wynn Cadell")
    hers = await read(hollow_id, wynn, priya)
    assert hers["advancement"]["level_waiting"] is False
    assert hers["access"]["can_level"] is False
    assert hers["advancement"]["level_why"] == sheet_levelup.BY_MILESTONE
    assert (await read(hollow_id, wynn, tomas))["access"]["can_offer_level"] is True
    # The bell says so, to Tam's player alone; and the mark made no version
    # (the history above is unchanged by it).
    told = (
        (
            await db.execute(
                select(Notification).where(Notification.kind == "level_waiting")
            )
        )
        .scalars()
        .all()
    )
    assert [(n.user_id, n.subject_id, n.read_at) for n in told] == [
        (member.id, tam.lore_entry_id, None)
    ]
    (line,) = await notification_service.render_many(db, told, member)
    assert line.what == "Level 4 is waiting for Tam Ridley"
    assert line.href == f"/campaigns/{hollow_id}/wiki/{tam.lore_entry_id}/sheet"

    # ── Begun and left: "Carry on with …" on Members (D249) ──────────────
    async def waiting(campaign_id, who) -> list[dict]:
        # As Members asks. The service clears what has waited 30 days by the
        # real clock, and the seed's clock here is NOW.
        clock, sheet_creation.utcnow = sheet_creation.utcnow, lambda: NOW
        try:
            return await sheet_creation.waiting(
                db, campaign_id, await db.get(User, who)
            )
        finally:
            sheet_creation.utcnow = clock

    (perrin,) = await waiting(main, member.id)
    assert perrin["name"] == "Perrin Loake" and perrin["for_user_id"] == member.id
    assert perrin["lore_entry_id"] is None  # no page until Finish (D202)
    assert [w["name"] for w in await waiting(main, dana)] == ["Perrin Loake"]
    assert await waiting(main, priya) == []  # somebody else's
    sheet = await db.get(CharacterSheet, perrin["sheet_id"])
    out = await read(main, sheet, member.id)
    assert sheet.status == "creating" and sheet.rolls_log == []
    blocking = {s["id"]: s.get("blocking") for s in out["creation"]["steps"]}
    assert blocking["attributes"] == "Place the last 2 free boosts first."
    assert [k for k, why in blocking.items() if why] == ["attributes"]
    # From the loaded content, with the class's own figures (not a typed name).
    assert out["data"]["class"] == "Rogue" and out["data"]["class.hp"] == 8
    assert out["data"]["ancestry.hp"] == 6 and out["values"]["hp.max"] == 14
    assert set(out["creation"]["picked"]) == {"ancestry", "background", "class"}
    # The GM copy has it too, for Dana in the owner's seat; the owner reads it as GM.
    (copied,) = await waiting(engine.GM_COPY_ID, member.id)
    assert copied["for_user_id"] == dana and copied["sheet_id"] != perrin["sheet_id"]

    # ── And the dice kept with a 5e sheet (D85): 4d6, the lowest dropped ─
    (corwin,) = await waiting(hollow_id, member.id)
    assert corwin["name"] == "Corwin Hale"
    sheet = await db.get(CharacterSheet, corwin["sheet_id"])
    (rolled,) = sheet.rolls_log
    assert (rolled["generator"], rolled["expr"]) == ("abilities.*.score", "4d6kh3")
    assert [r["total"] for r in rolled["results"]] == [15, 14, 15, 12, 12, 8]
    for result in rolled["results"]:
        assert len(result["dice"]) == 4
        assert sum(1 for d in result["dice"] if d["dropped"]) == 1
        low = min(d["value"] for d in result["dice"])
        assert next(d for d in result["dice"] if d["dropped"])["value"] == low
    out = await read(hollow_id, sheet, member.id)
    blocking = {s["id"]: s.get("blocking") for s in out["creation"]["steps"]}
    assert blocking["abilities"] == "Assign the last 3 rolls first."
    # The method allows no second roll.
    ctx = await sheet_service.open_sheet(
        db, hollow_id, sheet.id, member, for_update=True
    )
    with pytest.raises(sheet_service.SheetError) as refused:
        await sheet_creation.roll(
            db,
            ctx,
            {"generator": "abilities.*.score", "method": "roll", "step": "abilities"},
        )
    assert refused.value.status == 409


async def test_every_seeded_sheet_validates_and_reads_for_its_gm_and_its_player(
    db, game_systems, member
):
    """Every seeded sheet holds only values its definition takes, evaluates
    without an error, and builds the route's response for its GM, its player
    (a character's), and another member — through the same service calls
    the sheet routes make."""
    from app.models.campaign_character import CampaignCharacter
    from app.models.lore_entry import LoreEntry
    from app.models.sheet import CharacterSheet
    from app.services import sheet_service, sheet_values, wiki_audience
    from app.services.audience_service import load_roster
    from app.sheets import legacy

    await run_seed(db, member_user_id=member.id, now=NOW)
    seeded = (await db.execute(select(CharacterSheet))).scalars().all()
    assert len(seeded) >= 30
    for sheet in seeded:
        roster = await load_roster(db, sheet.campaign_id)
        gm = next(iter(roster.gm_ids))
        if sheet.status == "creating":
            # A character being started (wave B) has no page yet: it is its
            # player's and the GMs' alone, and nobody else knows of it.
            theirs = uuid.UUID(sheet.source_ref["creation"]["for_user_id"])
            assert sheet.lore_entry_id is None
            for who, role in ((gm, "gm"), (theirs, "owner")):
                ctx = await sheet_service.open_sheet(
                    db, sheet.campaign_id, sheet.id, await db.get(User, who)
                )
                out = await sheet_service.sheet_out(db, ctx)
                assert out["access"]["role"] == role and out["creation"]["steps"]
            other = min(u for u in roster.people if u not in (*roster.gm_ids, theirs))
            with pytest.raises(sheet_service.SheetError) as hidden:
                await sheet_service.open_sheet(
                    db, sheet.campaign_id, sheet.id, await db.get(User, other)
                )
            assert hidden.value.status == 404
            continue
        players = (
            (
                await db.execute(
                    select(CampaignCharacter.user_id).where(
                        CampaignCharacter.lore_entry_id == sheet.lore_entry_id
                    )
                )
            )
            .scalars()
            .all()
        )
        others = sorted(
            uid
            for uid in roster.people
            if uid not in roster.gm_ids and uid not in players
        )
        readers = [(gm, "gm"), *[(p, "owner") for p in players]]
        readers.append((others[0], "member"))
        page = await db.get(LoreEntry, sheet.lore_entry_id)
        for who, role in readers:
            user = await db.get(User, who)
            if not wiki_audience.can_see_page(roster.viewer(who), page):
                # A page the reader can't open has no sheet, as far as they know.
                with pytest.raises(sheet_service.SheetError) as hidden:
                    await sheet_service.open_sheet(
                        db, sheet.campaign_id, sheet.id, user
                    )
                assert hidden.value.status == 404 and role == "member"
                continue
            ctx = await sheet_service.open_sheet(db, sheet.campaign_id, sheet.id, user)
            out = await sheet_service.sheet_out(db, ctx)
            assert out["access"]["role"] == role, (sheet.id, role)
            if role == "gm":
                fields = sheet_service.fields_of(ctx.cd)
                for path, value in (sheet.data or {}).items():
                    spec = legacy.spec_for(fields, path)
                    assert spec is not None, (out["data"].get("name"), path)
                    _clean, problems = sheet_values.check(
                        spec, value, path, scales=ctx.cd.scales
                    )
                    assert not problems, (out["data"].get("name"), problems)
                resolved = await sheet_service.resolve_entries(
                    db, sheet.campaign_id, sheet.entries or []
                )
                evaluation = sheet_service.run(
                    ctx, sheet_service._state(sheet), resolved
                )
                assert evaluation["errors"] == [], (sheet.id, evaluation["errors"])
                stats = ctx.entry.stats
                assert stats["kind"] == "sheet" and stats["sheet_id"] == str(sheet.id)


async def _the_gm_copy_mirrors_amberwake(db, member: User) -> None:
    """#951: The Amberwake Accord again, under its own ids, with the owner's
    account in Dana's GM seat and Dana in the owner's player seat."""
    from app.models.campaign_character import CampaignCharacter
    from app.models.discussion import DiscussionFollow
    from app.models.lore_entry import LoreEntry
    from app.models.prep_sheet import PrepSheet
    from app.models.recording_test import RecordingTest
    from app.models.shelf_reveal import ShelfReveal
    from app.services import wiki_text
    from app.services.audience_service import load_roster

    main, copy_id = engine.MAIN_ID, engine.GM_COPY_ID
    copy_did = engine.GM_COPY.did
    dana = engine.did("user:dana")
    original = await db.get(Campaign, main)
    copy = await db.get(Campaign, copy_id)
    assert copy.name == "The Amberwake Accord (GM copy)"
    assert (original.owner_id, copy.owner_id) == (dana, member.id)
    assert (
        copy.recording_start_window_minutes == original.recording_start_window_minutes
    )

    # ── The seats: swapped, and nobody else's changed ────────────────────
    async def seats(campaign_id) -> dict:
        return dict(
            (
                await db.execute(
                    select(CampaignMember.user_id, CampaignMember.role).where(
                        CampaignMember.campaign_id == campaign_id
                    )
                )
            ).all()
        )

    before, after = await seats(main), await seats(copy_id)
    assert (before[dana], before[member.id]) == (MemberRole.gm, MemberRole.player)
    assert (after[member.id], after[dana]) == (MemberRole.gm, MemberRole.player)
    assert sum(1 for role in after.values() if role == MemberRole.gm) == 1
    rest = {dana, member.id}
    assert {u: r for u, r in before.items() if u not in rest} == {
        u: r for u, r in after.items() if u not in rest
    }

    # ── Row for row: every table, the original's count and the copy's ────
    # (except: the copy's GM has two more bell rows, the GM-only warnings
    # (D151); and two of Admin's audit events name the original's house rules
    # pack, which are about Admin's pages, not the campaign's history).
    # Every id is the copy's own — a shared one would have failed the insert.
    mirrored = 0
    for table in Base.metadata.sorted_tables:
        if "campaign_id" in table.c:
            column = table.c.campaign_id
            query = select(func.count()).select_from(table)
        elif "session_id" in table.c:
            column = Session.campaign_id
            query = (
                select(func.count())
                .select_from(table)
                .join(Session, Session.id == table.c.session_id)
            )
        else:
            continue
        found = [
            await db.scalar(query.where(column == campaign_id))
            for campaign_id in (main, copy_id)
        ]
        extra = {"notifications": 2, "audit_logs": -2}.get(table.name, 0)
        assert found[1] == found[0] + extra, (table.name, found)
        mirrored += bool(found[0])
    assert mirrored >= 55  # 59 tables when written

    # ── The owner's seat is Dana's: their character and what they did ───
    theirs = [c for c in world.CHARACTERS if c.player == world.MEMBER]
    assert theirs
    for character in theirs:
        pair = {
            c.campaign_id: c.user_id
            for c in (
                await db.execute(
                    select(CampaignCharacter).where(
                        CampaignCharacter.name == character.name,
                        CampaignCharacter.campaign_id.in_((main, copy_id)),
                    )
                )
            ).scalars()
        }
        assert pair == {main: member.id, copy_id: dana}
    follows = (
        await db.execute(
            select(DiscussionFollow.user_id)
            .join(DiscussionThread, DiscussionThread.id == DiscussionFollow.thread_id)
            .where(DiscussionThread.campaign_id == copy_id)
        )
    ).scalars()
    assert list(follows) == [dana] * len(world.MEMBER_FOLLOWS)

    # ── What the GM did is the owner's: a sample, each checked both ways ─
    approved = next(
        p.number for p in world.PLAYED if p.after != world.AFTER_AWAITING_REVIEW
    )
    reveal = world.SHELF_REVEALS[0][0]
    for did_, gm in ((engine.did, dana), (copy_did, member.id)):
        sheet = await db.get(PrepSheet, did_(f"prep-sheet:{world.CAMPAIGN_KEY}:24"))
        assert sheet.updated_by == gm
        session = await db.get(
            Session, did_(f"session:{world.CAMPAIGN_KEY}:{approved}")
        )
        assert session.content_approved_by_id == gm and session.created_by == gm
        assert (await db.get(ShelfReveal, did_(f"reveal:{reveal}"))).revealed_by == gm
    tests = (
        await db.execute(
            select(RecordingTest.started_by).where(RecordingTest.campaign_id == copy_id)
        )
    ).scalars()
    assert set(tests) == {member.id}

    # ── The :::for block for the owner's character reads for Dana now ────
    roster = await load_roster(db, copy_id)
    hollis = await db.get(LoreEntry, copy_did("lore:amberwake:hollis-fenwright"))
    secret = "copying room when they walked out"
    for who, sees in (
        (dana, True),
        (member.id, True),
        (engine.did("user:marcus"), False),
    ):
        text = wiki_text.render_for(hollis.body, roster.viewer(who), roster)
        assert (secret in text) is sees, who

    # ── The GM's queue is the owner's, and it renders ────────────────────
    bell = list(
        (
            await db.execute(
                select(Notification).where(
                    Notification.user_id == member.id,
                    Notification.campaign_id == copy_id,
                )
            )
        ).scalars()
    )
    kinds = {n.kind for n in bell}
    assert {
        "transcript_ready",
        "transcript_failed",
        "wiki_suggestions",
        "member_joined",
        "safety_waiting",
        "session_at_risk",
        "audio_deletion_pending",
        "thread_started",
    } <= kinds
    assert not kinds & {"rsvp_requested", "vote_opened", "summary_ready"}
    for line in await notification_service.render_many(db, bell, member):
        assert not line.unavailable and line.href, line
    talk = await discussion_service.talk_counts(db, copy_id, member.id)
    assert talk["safety_waiting"] == 3
    needs = await attention_service.get_attention_items(db, member.id)
    assert any(
        i.kind == "rumours_to_decide" and i.campaign_id == copy_id for i in needs
    )


def _the_files_are_written(report, root: Path) -> None:
    """Every file a row names is queued, lands under ``private/``, and is
    what it says it is; ``write_media`` refuses anything else."""
    import io

    from PIL import Image
    from pypdf import PdfReader

    written = engine.write_media(report.files, media_root=str(root))
    assert written == len(report.files) >= 6 + 6 + 4
    assert all(rel.startswith("private/campaigns/") for rel, _ in report.files)
    pdfs = [data for rel, data in report.files if rel.endswith(".pdf")]
    assert [len(PdfReader(io.BytesIO(d)).pages) for d in pdfs] == [4] * AMBERWAKES
    tiles = [rel for rel, _ in report.files if "/tiles/0/" in rel]
    # The coast, and three 1024x768 maps; for each Amberwake.
    assert len(tiles) == AMBERWAKES * (6 * 4 + 3 * (4 * 3))
    # The GM copy's files are its own, in its own folder (#951): as many as
    # the original's, the same pictures (a PDF carries its own timestamp), and
    # nothing outside the demo's own campaigns' folders.
    folders: dict[str, dict[str, bytes]] = {}
    for rel, data in report.files:
        _private, _campaigns, folder, rest = rel.split("/", 3)
        folders.setdefault(folder, {})[rest] = data
    assert set(folders) <= {str(cid) for cid in engine.CAMPAIGN_IDS}
    original, copy = folders[str(engine.MAIN_ID)], folders[str(engine.GM_COPY_ID)]
    assert len(copy) == len(original)

    def pictures(files: dict[str, bytes]) -> list[bytes]:
        return sorted(d for r, d in files.items() if r.endswith((".png", ".jpg")))

    assert pictures(copy) == pictures(original)
    for rel, _data in report.files:
        if rel.endswith((".png", ".jpg")):
            with Image.open(root / rel) as image:
                image.verify()
    with pytest.raises(engine.SeedError):
        engine.write_media([("private/campaigns/elsewhere/x.png", b"x")], str(root))
    # A rebuild replaces the lot: nothing from the last run is left behind.
    stale = root / "private" / "campaigns" / str(engine.MAIN_ID) / "files" / "old.txt"
    stale.write_bytes(b"old")
    engine.write_media(report.files, media_root=str(root))
    assert not stale.exists()


async def test_every_seeded_session_loads_for_the_gm_and_a_player(
    db, game_systems, member
):
    """Every seeded session builds the page's response, as its GM and as a
    player: a value the schema refuses (bare names in ``canonical_names``, once)
    is a session that "could not be loaded" on dev."""
    from app.services import session_service

    await run_seed(db, member_user_id=member.id, now=NOW)
    ids = (await db.execute(select(Session.id))).scalars().all()
    assert ids
    for session_id in ids:
        session = await session_service.get_session_with_slots(db, session_id)
        for is_gm in (True, False):
            await session_service.build_session_response(
                session, is_gm=is_gm, viewer_id=member.id
            )


async def test_the_tripwires_raise_and_are_removed_afterwards():
    import smtplib

    import httpx

    from app.services import bot_pubsub
    from app.tasks.celery_app import celery_app

    with tripwires.armed() as wires:
        with pytest.raises(tripwires.TripwireTripped):
            smtplib.SMTP("mail.example.test")
        with pytest.raises(tripwires.TripwireTripped):
            await httpx.AsyncClient().get("http://llm.example.test/v1/models")
        with pytest.raises(tripwires.TripwireTripped):
            bot_pubsub.publish_bot_event({"event_type": "session_reminder"})
        with pytest.raises(tripwires.TripwireTripped):
            celery_app.send_task(
                "app.tasks.notifications.deliver_notification", args=["x"]
            )
    assert len(wires.attempts) == 4
    assert httpx.AsyncClient.send.__name__ == "send"


def test_a_bad_content_file_is_refused_by_name(tmp_path):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "odile-marsh.md").write_text(
        "---\ntitle: Odile Marsh\nkind: npc\nsummary: A surveyor.\n---\n"
        "She works for [[The Tidewatch Conspiracy]].\n",
        encoding="utf-8",
    )
    with pytest.raises(content.ContentError, match=r"odile-marsh\.md:6: wiki link"):
        content.load(tmp_path)

    # Lane 8's blocks: a name the renderer could not resolve would quietly be
    # the GMs' only, so the validator names it; and a block must be closed.
    for block, message in (
        (":::for Odile Marsh\nA secret.\n:::\n", r":7: :::for 'Odile Marsh'"),
        (":::gm\nA secret, never closed.\n", r":7: the block opened here"),
        (":::party The Wednesday Lot\nX\n:::\n", r":7: :::party 'The Wednesday"),
    ):
        (wiki / "odile-marsh.md").write_text(
            "---\ntitle: Odile Marsh\nkind: npc\nsummary: A surveyor.\n---\n"
            f"She surveys.\n{block}",
            encoding="utf-8",
        )
        with pytest.raises(content.ContentError, match=rf"odile-marsh\.md{message}"):
            content.load(tmp_path)

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (wiki / "odile-marsh.md").unlink()
    (sessions / "session-01.md").write_text(
        "---\nnumber: 1\ntitle: Five Strangers, One Ledger\n---\n# Scene: The Brass Kettle\nGarrow: Evening.\n",
        encoding="utf-8",
    )
    with pytest.raises(
        content.ContentError, match=r"session-01\.md:6: unknown speaker 'Garrow'"
    ):
        content.load(tmp_path)


def test_the_committed_content_is_valid():
    loaded = content.load()
    assert set(loaded.articles) <= {a.slug for a in world.WIKI}


def test_the_bible_is_up_to_date_with_the_world():
    from demo import bible

    assert (
        bible.current_block() == bible.generate()
    ), "BIBLE.md's generated block is stale: run `python -m demo.bible --write`"
    for article in world.WIKI:
        assert f"`{article.slug}`" in bible.current_block(), article.slug


async def test_the_sample_packs_read_as_the_readme_says(db, game_systems):
    from app.reference.adapters.base import AdapterError
    from app.reference.import_service import normalise, read_pack

    pf2e = game_systems["pf2e"]
    _, meta, records = read_pack(
        PACKS / "amberwake-bestiary.json",
        filename="amberwake-bestiary.json",
        format_hint=None,
        system_hint="pf2e",
    )
    good = await normalise(db, meta, records, system=pf2e, default_visibility="members")
    assert meta.key == "amberwake-bestiary"
    assert len(good.rows) >= 8 and good.warning_count == 0

    _, meta, records = read_pack(
        PACKS / "amberwake-oddities.csv",
        filename="amberwake-oddities.csv",
        format_hint=None,
        system_hint="pf2e",
    )
    odd = await normalise(db, meta, records, system=pf2e, default_visibility="members")
    assert len(odd.rows) == 5 and odd.warning_count == 2

    _, _, records = read_pack(
        PACKS / "broken-pack.json",
        filename="broken-pack.json",
        format_hint=None,
        system_hint="pf2e",
    )
    with pytest.raises(AdapterError, match="has no name"):
        list(records)
