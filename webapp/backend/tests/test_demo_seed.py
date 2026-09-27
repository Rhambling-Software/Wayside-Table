"""The dev demo seed (#821) still builds against the current schema.

This is the guard that a migration or model change which breaks the seed fails
CI, rather than the next person who runs it on dev. It runs the whole seed
against the test database (built with ``create_all``) and checks:

* it completes with every tripwire armed, and nothing tried to leave;
* the counts, for whatever content is written so far;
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
from app.models.user import User
from app.models.vote import Vote
from app.services import attention_service, discussion_service, notification_service
from demo import content, engine, tripwires, world
from demo.seed import run_seed

NOW = datetime(2026, 9, 25, 15, 0, tzinfo=timezone.utc)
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
    db, game_systems, member
):
    before = _row(member)

    report = await run_seed(db, member_user_id=member.id, now=NOW)
    assert report is not None
    assert report.tripwire_attempts == []
    assert len(report.tripwires_armed) >= 10

    counts = report.counts
    played = len(world.PLAYED)
    assert played >= 20
    assert counts["campaigns"] == 4  # + The Salt Crown, Brinewatch (#879, D145)
    assert (
        counts["sessions"]
        == played
        + len(world.CANCELLED_PAST)
        + len(world.UPCOMING)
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
    assert counts["campaign_arcs"] == len(world.ARCS) + 1 == 6  # one soft-deleted
    assert counts["notifications"] >= 10
    assert counts["campaign_invites"] == 5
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
    # with things waiting on it.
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
    assert not await db.scalar(
        select(func.count()).select_from(Vote).where(Vote.user_id == member.id)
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
    assert counts["discussion_threads"] == len(world.THREADS) >= 14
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
    assert counts["discussion_follows"] == len(world.MEMBER_FOLLOWS)
    assert counts["discussion_reads"] >= 10
    assert counts["safety_entries"] == len(world.LINES) + len(world.VEILS) + 1
    assert counts["safety_submissions"] == 3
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

    refreshed = await db.scalar(select(User).where(User.id == member.id))
    assert _row(refreshed) == before


async def _the_table_is_seeded(db, counts: dict[str, int]) -> None:
    """Lane 5's rows (#731): what Table mode draws on dev."""
    from app.models.scene import Scene
    from app.models.session_note import SessionNote, SessionNoteVersion
    from app.models.shelf_card import ShelfCard
    from app.models.shelf_pin import ShelfPin

    # Scenes: used, one reused across two sessions, one empty, one deleted.
    assert counts["scenes"] == len(world.SCENES) >= 6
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
                select(ShelfCard).join(Session, Session.id == ShelfCard.session_id)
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
    pins = list((await db.execute(select(ShelfPin))).scalars())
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
    assert counts["prep_sheets"] == len(world.PREP_SHEETS) >= 5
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
    items = list((await db.execute(select(PrepItem))).scalars())
    assert counts["prep_items"] == len(items) >= 8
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
    assert counts["generation_results"] == len(runs)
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
        select(Scene).where(Scene.name == "The sluice-keeper's stair")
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
    assert any(
        u.asr_cost_usd is not None and u.llm_cost_usd is not None for u in admin_usage
    )

    # Never seeded: no instance-wide pack, no admin/owner flip, no fake
    # backup history, no real server configuration written.
    assert not await db.scalar(
        select(func.count())
        .select_from(ContentPack)
        .where(ContentPack.scope == "instance")
    )
    assert not rook.is_admin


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
