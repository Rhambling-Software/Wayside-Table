"""``a1269b0c1d2e``: the trail is ordered by session (#1269).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. This takes it down and up inside the test's transaction over real
stops, and checks what the backfill gives each.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from importlib import util
from pathlib import Path

from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "a1269b0c1d2e_trail_stop_after_session_number.py"
)


def _module():
    spec = util.spec_from_file_location("ma1269b0c1d2e", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _run(db, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    conn = await db.connection()

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "CREATE TYPE" not in source


async def test_the_backfill_places_each_stop_after_its_session(db, world):
    from app.models.map import Atlas, Map, TrailStop
    from app.models.party import Party
    from app.models.session import SchedulingMode, Session, SessionStatus

    now = datetime.now(timezone.utc)
    world.played.confirmed_time = now - timedelta(days=14)
    later = Session(
        campaign_id=world.campaign.id,
        title="The salt road",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=now - timedelta(days=7),
        created_by=world.users["dana"].id,
    )
    party = Party(campaign_id=world.campaign.id, name="The Lowmoor Irregulars")
    atlas = Atlas(campaign_id=world.campaign.id, name="Lowmoor", audience_kind="table")
    db.add_all([later, party, atlas])
    await db.flush()
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Lowmoor",
        audience_kind="table",
    )
    db.add(m)
    await db.flush()

    def stop(session, created_at):
        s = TrailStop(
            party_id=party.id,
            session_id=session.id if session is not None else None,
            map_id=m.id,
            x=1.0,
            y=1.0,
            created_at=created_at,
        )
        db.add(s)
        return s

    # Entered before its session was played, and still its session's.
    for_later = stop(later, now - timedelta(days=30))
    # Between sessions: after the first was played, before the salt road.
    between = stop(None, now - timedelta(days=10))
    before_any = stop(None, now - timedelta(days=20))
    for_first = stop(world.played, now)
    await db.flush()

    await _run(db, lambda module, conn: module.downgrade())
    await _run(db, lambda module, conn: module.upgrade())

    rows = dict(
        (
            await db.execute(
                text(
                    "SELECT id, after_session_number FROM trail_stops "
                    "WHERE party_id = :p"
                ),
                {"p": party.id},
            )
        ).all()
    )
    assert rows[for_later.id] == later.number
    assert rows[for_first.id] == world.played.number
    assert rows[between.id] == world.played.number
    assert rows[before_any.id] is None
