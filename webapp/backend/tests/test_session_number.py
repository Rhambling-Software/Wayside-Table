"""A session has a number (#760, D86): given at creation, frozen, never reused.

Three parts, in the order the issue lists them:

* **the migration** (``f3a4b5c6d7e8``), run for real against seeded rows in a
  scratch schema — the harness builds its schema with ``create_all``, so
  nothing else in the suite runs it;
* **allocation**, through every path that creates a session, including two
  creates racing on separate connections;
* **exposure**: every endpoint that names a session to a person carries the
  number.
"""

from __future__ import annotations

import asyncio
import io
import json
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
from importlib import util
from pathlib import Path
from unittest.mock import patch

from alembic.config import Config
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import Notification, NotificationKind
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence
from app.models.user import User
from app.schemas.series import SeriesCreate
from app.services import series_service
from app.services.session_numbering import allocate_session_number
from tests.import_answer import import_answer

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "f3a4b5c6d7e8_session_number.py"


def _module():
    spec = util.spec_from_file_location("f3a4b5c6d7e8", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── The migration ─────────────────────────────────────────────────────────────


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it lived here until ``c5d6e7f8a9b1`` (lane 4, D31/D51) landed on top, and
    moved to ``test_review_tables_migration``.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("f3a4b5c6d7e8").down_revision == "e1f2a3b4c5d6"
    assert scripts.get_revision("c5d6e7f8a9b1").down_revision == "f3a4b5c6d7e8"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source
    # It says what the backfill is, because nobody reading the numbers later
    # can tell a reconstruction from a record.
    assert "reconstruction, not a record" in source


T0 = datetime(2025, 1, 6, 18, 0, tzinfo=timezone.utc)
#: The instant an import stamped on every session it restored.
IMPORTED = T0 + timedelta(days=200)


async def _run(engine, campaigns, sessions, slots, *steps) -> tuple[dict, dict]:
    """Seed pre-#760 tables, apply *steps*, return (sessions, campaigns) by id.

    In a scratch schema inside one transaction that is always rolled back, so
    the shared test schema (built by ``create_all``, already post-#760) is never
    touched. The tables carry only the columns the migration reads.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig760_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " campaign_id UUID NOT NULL REFERENCES campaigns (id),"
                    " status TEXT NOT NULL,"
                    " created_at TIMESTAMPTZ NOT NULL,"
                    " confirmed_time TIMESTAMPTZ)"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE time_slots ("
                    " id UUID PRIMARY KEY,"
                    " session_id UUID NOT NULL REFERENCES sessions (id),"
                    " proposed_time TIMESTAMPTZ NOT NULL)"
                )
            )
            for campaign_id in campaigns:
                await conn.execute(
                    text("INSERT INTO campaigns VALUES (:id)"), {"id": campaign_id}
                )
            for row_id, campaign_id, status, made, confirmed in sessions:
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:id, :c, :s, :m, :t)"),
                    {
                        "id": row_id,
                        "c": campaign_id,
                        "s": status,
                        "m": made,
                        "t": confirmed,
                    },
                )
            for session_id, proposed in slots:
                await conn.execute(
                    text("INSERT INTO time_slots VALUES (:id, :s, :p)"),
                    {"id": uuid.uuid4(), "s": session_id, "p": proposed},
                )

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            session_rows = await conn.execute(text("SELECT * FROM sessions"))
            campaign_rows = await conn.execute(text("SELECT * FROM campaigns"))
            return (
                {r._mapping["id"]: dict(r._mapping) for r in session_rows.all()},
                {r._mapping["id"]: dict(r._mapping) for r in campaign_rows.all()},
            )
        finally:
            await transaction.rollback()


def _upgrade(module):
    module.upgrade()


def _downgrade(module):
    module.downgrade()


def _seed():
    """Two campaigns with history and one with none.

    The Amberwake Accord's rows are made in this order:

    * ``played``, then ``called_off`` — a cancelled evening, which keeps its
      number (D86): the gap it leaves is the point;
    * four sessions an import restored at one instant, so ``created_at`` ties
      and the tie is broken by when each one was: ``pencilled`` by its
      earliest proposed time (it was never confirmed), ``middle`` and ``late``
      by their confirmed times, and ``undated`` — no time at all — last.
    """
    amberwake, hollow, empty = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ids = {
        name: uuid.uuid4()
        for name in (
            "played",
            "called_off",
            "late",
            "pencilled",
            "undated",
            "middle",
            "other",
        )
    }
    sessions = [
        # Listed out of order on purpose: insertion order must not matter.
        (ids["late"], amberwake, "confirmed", IMPORTED, IMPORTED + timedelta(days=30)),
        (ids["played"], amberwake, "completed", T0, T0 + timedelta(days=10)),
        (ids["undated"], amberwake, "proposed", IMPORTED, None),
        (ids["called_off"], amberwake, "cancelled", T0 + timedelta(days=1), None),
        (ids["pencilled"], amberwake, "proposed", IMPORTED, None),
        (
            ids["middle"],
            amberwake,
            "completed",
            IMPORTED,
            IMPORTED + timedelta(days=20),
        ),
        (ids["other"], hollow, "completed", T0 + timedelta(days=500), None),
    ]
    slots = [
        (ids["pencilled"], IMPORTED + timedelta(days=9)),
        (ids["pencilled"], IMPORTED + timedelta(days=5)),
    ]
    return (amberwake, hollow, empty), ids, sessions, slots


async def test_the_backfill_numbers_by_creation_then_by_date(engine):
    (amberwake, hollow, empty), ids, sessions, slots = _seed()

    rows, campaigns = await _run(
        engine, [amberwake, hollow, empty], sessions, slots, _upgrade
    )

    number = {name: rows[row_id]["number"] for name, row_id in ids.items()}
    assert number == {
        "played": 1,
        # Cancelled, and numbered all the same.
        "called_off": 2,
        # The import's tie, broken by when each session was.
        "pencilled": 3,
        "middle": 4,
        "late": 5,
        "undated": 6,
        # Every campaign counts from 1.
        "other": 1,
    }
    # One past the highest number, so nothing is reused; 1 where there is none.
    assert campaigns[amberwake]["next_session_number"] == 7
    assert campaigns[hollow]["next_session_number"] == 2
    assert campaigns[empty]["next_session_number"] == 1


async def test_the_upgrade_leaves_the_number_required_and_unique(engine):
    (amberwake, hollow, empty), _ids, sessions, slots = _seed()

    seen: dict[str, object] = {}

    def _constraints(module):
        # Read inside the scratch run, where the scratch schema is on the path.
        # ``conrelid`` matters: the shared test schema has a constraint of the
        # same name, and the migration's own guard asks the same question.
        from alembic import op

        bind = op.get_bind()
        seen["nullable"] = bind.execute(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'sessions' AND column_name = 'number'"
            )
        ).scalar_one()
        seen["unique"] = bind.execute(
            text(
                "SELECT count(*) FROM pg_constraint "
                "WHERE conname = 'uq_sessions_campaign_number' "
                "AND conrelid = 'sessions'::regclass AND contype = 'u'"
            )
        ).scalar_one()

    rows, _ = await _run(
        engine, [amberwake, hollow, empty], sessions, slots, _upgrade, _constraints
    )

    assert seen == {"nullable": "NO", "unique": 1}
    assert all(row["number"] is not None for row in rows.values())


async def test_upgrade_then_downgrade_gives_back_exactly_what_was_there(engine):
    (amberwake, hollow, empty), ids, sessions, slots = _seed()

    rows, campaigns = await _run(
        engine, [amberwake, hollow, empty], sessions, slots, _upgrade, _downgrade
    )

    assert all("number" not in row for row in rows.values())
    assert all("next_session_number" not in row for row in campaigns.values())
    assert {row_id: row["status"] for row_id, row in rows.items()} == {
        row_id: status for row_id, _c, status, _m, _t in sessions
    }


async def test_the_upgrade_is_safe_to_run_twice_and_again_after_a_downgrade(engine):
    (amberwake, hollow, empty), ids, sessions, slots = _seed()
    once, once_campaigns = await _run(
        engine, [amberwake, hollow, empty], sessions, slots, _upgrade
    )

    twice, twice_campaigns = await _run(
        engine, [amberwake, hollow, empty], sessions, slots, _upgrade, _upgrade
    )
    again, again_campaigns = await _run(
        engine,
        [amberwake, hollow, empty],
        sessions,
        slots,
        _upgrade,
        _downgrade,
        _upgrade,
    )

    numbers = {row_id: row["number"] for row_id, row in once.items()}
    assert {row_id: row["number"] for row_id, row in twice.items()} == numbers
    assert {row_id: row["number"] for row_id, row in again.items()} == numbers
    counters = {cid: c["next_session_number"] for cid, c in once_campaigns.items()}
    assert {
        cid: c["next_session_number"] for cid, c in twice_campaigns.items()
    } == counters
    assert {
        cid: c["next_session_number"] for cid, c in again_campaigns.items()
    } == counters


# ── Allocation ────────────────────────────────────────────────────────────────


def _soon(days: int = 7) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


async def _create(client: AsyncClient, campaign: Campaign, title: str) -> dict:
    resp = await client.post(
        f"/api/campaigns/{campaign.id}/sessions",
        json={
            "title": title,
            "scheduling_mode": "tentative",
            "proposed_times": [_soon()],
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _counter(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    # A column select, not the entity: the identity map's Campaign never sees
    # the counter move, because the UPDATE that moves it is not the ORM's.
    return await db.scalar(
        select(Campaign.next_session_number).where(Campaign.id == campaign_id)
    )


async def test_sessions_are_numbered_1_2_3_in_the_order_they_are_made(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    made = [
        await _create(gm_client, campaign, title)
        for title in (
            "The Salt Marshal",
            "The Tidewright's Bargain",
            "The Amberwake Council",
        )
    ]

    assert [s["number"] for s in made] == [1, 2, 3]
    assert await _counter(db, campaign.id) == 4


async def test_a_cancelled_session_keeps_its_number_and_leaves_a_gap(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    first = await _create(gm_client, campaign, "The Salt Marshal")
    second = await _create(gm_client, campaign, "A Civil Matter")
    resp = await gm_client.delete(f"/api/sessions/{second['id']}")
    assert resp.status_code == 204, resp.text
    third = await _create(gm_client, campaign, "The Tidewright's Bargain")

    detail = (await gm_client.get(f"/api/sessions/{second['id']}")).json()
    assert detail["status"] == "cancelled"
    assert detail["number"] == 2
    # 1, 2 (cancelled), 3: the sequence reads with a gap, never a shift.
    assert (first["number"], third["number"]) == (1, 3)


async def test_deleting_the_newest_session_does_not_give_its_number_away(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """The reason for a counter: ``max + 1`` would hand out 2 again here."""
    await _create(gm_client, campaign, "The Salt Marshal")
    newest = await _create(gm_client, campaign, "A Civil Matter")
    await db.execute(delete(Session).where(Session.id == uuid.UUID(newest["id"])))
    await db.flush()

    after = await _create(gm_client, campaign, "The Tidewright's Bargain")

    assert newest["number"] == 2
    assert after["number"] == 3


async def test_a_number_cannot_be_changed_by_an_edit(
    gm_client: AsyncClient, campaign: Campaign
):
    made = await _create(gm_client, campaign, "The Salt Marshal")

    resp = await gm_client.patch(
        f"/api/sessions/{made['id']}",
        json={"title": "The Salt Marshal, retold", "number": 99},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["number"] == made["number"] == 1


async def test_each_campaign_counts_from_one(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Hollow & Ash", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()

    here = await _create(gm_client, campaign, "The Salt Marshal")
    there = await _create(gm_client, other, "The Lamplighters")
    here_again = await _create(gm_client, campaign, "A Civil Matter")

    assert (here["number"], there["number"], here_again["number"]) == (1, 1, 2)


async def test_a_one_shot_opens_with_session_1(
    gm_client: AsyncClient, db: AsyncSession
):
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "A Night at the Brass Kettle", "one_shot": {"when_text": "Soon"}},
    )
    assert resp.status_code == 201, resp.text
    campaign_id = uuid.UUID(resp.json()["id"])

    numbers = (
        await db.scalars(
            select(Session.number).where(Session.campaign_id == campaign_id)
        )
    ).all()
    assert numbers == [1]
    assert await _counter(db, campaign_id) == 2


async def test_a_session_added_without_a_number_is_given_the_next_one(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The before-flush hook: a path that forgets still draws from the counter."""
    first = Session(
        campaign_id=campaign.id,
        title="The Salt Marshal",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_user.id,
    )
    second = Session(
        campaign_id=campaign.id,
        title="The Tidewright's Bargain",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_user.id,
    )
    db.add_all([first, second])
    await db.flush()

    assert (first.number, second.number) == (1, 2)
    assert await allocate_session_number(db, campaign.id) == 3


async def test_a_new_campaign_and_its_sessions_in_one_flush_are_numbered_too(
    db: AsyncSession, gm_user: User
):
    """Its row does not exist yet, so the counter moves on the object instead."""
    campaign = Campaign(
        id=uuid.uuid4(), name="The Amberwake Accord", owner_id=gm_user.id
    )
    sessions = [
        Session(
            campaign_id=campaign.id,
            title=title,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm_user.id,
        )
        for title in ("The Salt Marshal", "The Tidewright's Bargain")
    ]
    db.add(campaign)
    db.add_all(sessions)
    await db.flush()

    assert [s.number for s in sessions] == [1, 2]
    assert await _counter(db, campaign.id) == 3


async def test_two_concurrent_creates_get_different_numbers(engine):
    """The row lock. Two separate connections, really committing.

    The first claims a number and holds the campaign row's lock uncommitted
    while the second asks for one, so the second has to wait and then read the
    counter the first left. A read-then-write would give both of them 1. The
    per-test ``db`` fixture never commits, so this builds and removes its own
    rows.
    """
    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        dana = User(
            oidc_sub=f"race-dana-{suffix}",
            oidc_issuer="race",
            display_name="Dana Whitlock",
        )
        setup.add(dana)
        await setup.flush()
        campaign = Campaign(name=f"The Amberwake Accord {suffix}", owner_id=dana.id)
        setup.add(campaign)
        await setup.commit()
        campaign_id, dana_id = campaign.id, dana.id

    async def create(db: AsyncSession, title: str) -> int:
        number = await allocate_session_number(db, campaign_id)
        db.add(
            Session(
                campaign_id=campaign_id,
                number=number,
                title=title,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                created_by=dana_id,
            )
        )
        await db.flush()
        return number

    try:
        first = AsyncSession(engine, expire_on_commit=False)
        second = AsyncSession(engine, expire_on_commit=False)
        try:
            mine = await create(first, "The Salt Marshal")

            async def contender() -> int:
                number = await create(second, "The Tidewright's Bargain")
                await second.commit()
                return number

            async with asyncio.timeout(15):
                task = asyncio.create_task(contender())
                # Long enough for the contender to reach the lock; the lock, not
                # this sleep, is what the assertion depends on.
                await asyncio.sleep(0.5)
                assert not task.done(), "the second create did not wait for the first"
                await first.commit()
                theirs = await task
        finally:
            await first.close()
            await second.close()

        async with AsyncSession(engine) as check:
            numbers = sorted(
                (
                    await check.scalars(
                        select(Session.number).where(Session.campaign_id == campaign_id)
                    )
                ).all()
            )
            counter = await check.scalar(
                select(Campaign.next_session_number).where(Campaign.id == campaign_id)
            )
        assert (mine, theirs) == (1, 2)
        assert numbers == [1, 2]
        assert counter == 3
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign_id))
            await cleanup.execute(delete(User).where(User.id == dana_id))
            await cleanup.commit()


# ── Series materialisation ────────────────────────────────────────────────────


def _task_session(db: AsyncSession):
    @asynccontextmanager
    async def _same():
        yield db

    return _same


async def _materialise(db: AsyncSession) -> None:
    from app.tasks.reminder_tasks import _materialize_session_series_async

    with patch("app.database.task_session", _task_session(db)):
        await _materialize_session_series_async()


async def test_a_series_numbers_its_occurrences_and_a_rerun_burns_none(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _create(gm_client, campaign, "The Salt Marshal")
    today = datetime.now(timezone.utc).date()
    series = await series_service.create_series(
        db,
        campaign.id,
        gm_user,
        SeriesCreate(
            cadence=SeriesCadence.weekly,
            weekday=today.weekday(),
            time_of_day=time(19, 0),
            start_date=today,
            default_duration_minutes=180,
            title_template="Every other Monday",
        ),
    )

    await _materialise(db)
    rows = (
        await db.execute(
            select(Session.series_occurrence_date, Session.number)
            .where(Session.series_id == series.id)
            .order_by(Session.series_occurrence_date)
        )
    ).all()
    # Five occurrences in the 28-day window, after the ad-hoc session, in the
    # order they are made — which is date order within one run.
    assert [number for _d, number in rows] == [2, 3, 4, 5, 6]
    assert await _counter(db, campaign.id) == 7

    # The hourly re-run finds every occurrence already there and claims nothing.
    await _materialise(db)
    await _materialise(db)
    assert await _counter(db, campaign.id) == 7

    items = (await gm_client.get(f"/api/series/{series.id}/sessions")).json()
    assert sorted(item["number"] for item in items) == [2, 3, 4, 5, 6]


# ── Import and export ─────────────────────────────────────────────────────────


def _bundle(sessions: list[dict], name: str = "The Amberwake Accord") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "10",
                    "campaign": {"name": name},
                    "members": [],
                    "sessions": sessions,
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    return buf.getvalue()


async def _import(client: AsyncClient, bundle: bytes) -> uuid.UUID:
    resp = import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", bundle, "application/zip")},
        )
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


async def _numbers_by_title(db: AsyncSession, campaign_id: uuid.UUID) -> dict:
    rows = await db.execute(
        select(Session.title, Session.number).where(Session.campaign_id == campaign_id)
    )
    return {title: number for title, number in rows.all()}


def _made(days: int) -> str:
    return (T0 + timedelta(days=days)).isoformat()


async def test_an_import_keeps_the_numbers_it_can_and_numbers_the_rest(
    gm_client: AsyncClient, db: AsyncSession
):
    bundle = _bundle(
        [
            {"key": "0", "title": "Kept", "number": 12, "created_at": _made(40)},
            {"key": "1", "title": "Also kept", "number": 5, "created_at": _made(10)},
            # Claims 12 as well: the first claimant in the bundle keeps it.
            {"key": "2", "title": "Clash", "number": 12, "created_at": _made(30)},
            {"key": "3", "title": "Missing", "created_at": _made(20)},
            {"key": "4", "title": "A string", "number": "7", "created_at": _made(25)},
            {"key": "5", "title": "A bool", "number": True, "created_at": _made(35)},
            {"key": "6", "title": "Zero", "number": 0, "created_at": _made(50)},
        ]
    )

    campaign_id = await _import(gm_client, bundle)

    assert await _numbers_by_title(db, campaign_id) == {
        "Kept": 12,
        "Also kept": 5,
        # The rest after the highest kept number, in the order they were made.
        "Missing": 13,
        "A string": 14,
        "Clash": 15,
        "A bool": 16,
        "Zero": 17,
    }
    assert await _counter(db, campaign_id) == 18


async def test_a_bundle_from_before_numbering_imports_in_the_order_it_was_made(
    gm_client: AsyncClient, db: AsyncSession
):
    """The same order the migration's backfill uses: made, then held, then place."""
    bundle = _bundle(
        [
            {"key": "0", "title": "Third", "created_at": _made(9)},
            {
                "key": "1",
                "title": "Second (a tie, earlier by date)",
                "created_at": _made(5),
                "confirmed_time": _made(6),
            },
            {
                "key": "2",
                "title": "Tied, later by date",
                "created_at": _made(5),
                "confirmed_time": _made(8),
            },
            {"key": "3", "title": "First", "created_at": _made(1)},
            {"key": "4", "title": "Nothing to go on"},
        ]
    )

    campaign_id = await _import(gm_client, bundle)

    assert await _numbers_by_title(db, campaign_id) == {
        "First": 1,
        "Second (a tie, earlier by date)": 2,
        "Tied, later by date": 3,
        "Third": 4,
        "Nothing to go on": 5,
    }
    assert await _counter(db, campaign_id) == 6


async def test_an_export_carries_the_numbers_and_a_round_trip_keeps_them(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    await _create(gm_client, campaign, "The Salt Marshal")
    cancelled = await _create(gm_client, campaign, "A Civil Matter")
    await gm_client.delete(f"/api/sessions/{cancelled['id']}")
    await _create(gm_client, campaign, "The Tidewright's Bargain")

    exported = (await gm_client.get(f"/api/campaigns/{campaign.id}/export")).content
    data = json.loads(zipfile.ZipFile(io.BytesIO(exported)).read("data.json"))
    assert sorted(s["number"] for s in data["sessions"]) == [1, 2, 3]

    restored = await _import(gm_client, exported)

    assert await _numbers_by_title(db, restored) == {
        "The Salt Marshal": 1,
        "A Civil Matter": 2,
        "The Tidewright's Bargain": 3,
    }
    assert await _counter(db, restored) == 4
    # And the restored campaign goes on from there.
    after = await gm_client.post(
        f"/api/campaigns/{restored}/sessions",
        json={
            "title": "The Amberwake Council",
            "scheduling_mode": "tentative",
            "proposed_times": [_soon()],
        },
    )
    assert after.status_code == 201, after.text
    assert after.json()["number"] == 4


# ── Exposure ──────────────────────────────────────────────────────────────────


async def _played(
    db: AsyncSession, campaign: Campaign, gm_user: User, *, number: int, days_ago: int
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        number=number,
        title=f"Played {number}",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=days_ago),
        summary="The party crossed the salt flats. Then the ledger turned up.",
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _upcoming(
    db: AsyncSession, campaign: Campaign, gm_user: User, *, number: int
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        number=number,
        title="The Amberwake Council",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_the_session_endpoints_carry_the_number(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    campaign = campaign_with_player
    played = await _played(db, campaign, gm_user, number=13, days_ago=7)
    upcoming = await _upcoming(db, campaign, gm_user, number=14)

    detail = (await player_client.get(f"/api/sessions/{upcoming.id}")).json()
    assert detail["number"] == 14

    listed = (await player_client.get(f"/api/campaigns/{campaign.id}/sessions")).json()
    assert {item["title"]: item["number"] for item in listed} == {
        played.title: 13,
        upcoming.title: 14,
    }

    nxt = (await player_client.get(f"/api/campaigns/{campaign.id}/next-session")).json()
    assert nxt["number"] == 14

    cold = (
        await player_client.get(f"/api/sessions/{upcoming.id}/shelf/cold-open")
    ).json()
    assert cold["previously_on"]["number"] == 13


async def test_home_and_this_week_carry_the_number(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    campaign = campaign_with_player
    await _played(db, campaign, gm_user, number=13, days_ago=7)
    await _upcoming(db, campaign, gm_user, number=14)

    home = (await player_client.get("/api/me/home")).json()
    card = next(c for c in home["campaigns"] if c["id"] == str(campaign.id))
    assert card["this_week"]["number"] == 14
    assert card["last_time"]["number"] == 13

    week = (await player_client.get(f"/api/campaigns/{campaign.id}/this-week")).json()
    assert week["session"]["number"] == 14
    assert week["last_time"]["number"] == 13


async def test_needs_you_carries_the_number(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """The RSVP row: a confirmed session soon that the player has not answered."""
    upcoming = await _upcoming(db, campaign_with_player, gm_user, number=14)

    items = (await player_client.get("/api/me/attention")).json()["items"]
    rsvp = next(i for i in items if i["kind"] == "rsvp")
    assert rsvp["session_id"] == str(upcoming.id)
    assert rsvp["session_number"] == 14


async def test_search_carries_the_number(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _played(db, campaign, gm_user, number=13, days_ago=7)

    found = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/search-all", params={"q": "salt flats"}
        )
    ).json()
    hit = next(i for i in found["items"] if i["kind"] == "session")
    assert hit["session_number"] == 13

    legacy = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/search", params={"q": "ledger"}
        )
    ).json()
    assert legacy[0]["session_number"] == 13


async def test_the_bell_carries_the_number(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    upcoming = await _upcoming(db, campaign_with_player, gm_user, number=14)
    db.add(
        Notification(
            user_id=player_user.id,
            campaign_id=campaign_with_player.id,
            kind=NotificationKind.session_confirmed.value,
            subject_type="session",
            subject_id=upcoming.id,
        )
    )
    await db.flush()

    page = (await player_client.get("/api/me/notifications")).json()

    row = page["items"][0]
    assert row["session_number"] == 14
    assert row["what"].startswith("Session 14 is confirmed: ")


async def test_the_bot_is_told_the_number_too(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Additive on ``/api/bot/*``: no contract bump. Discord's use of it is lane 10's."""
    campaign.guild_id = "900000000000000001"
    await db.flush()
    await _upcoming(db, campaign, gm_user, number=14)

    resp = await bot_client.get("/api/bot/guilds/900000000000000001/next-session")

    assert resp.status_code == 200, resp.text
    assert resp.json()["number"] == 14
