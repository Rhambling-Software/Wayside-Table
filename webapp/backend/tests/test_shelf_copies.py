"""Copies of a creature on the shelf (D318, #1321).

A rules entry used to be on a session's shelf once, so three goblins were one
card. ``another: true`` on the add makes a copy: a card of its own, numbered,
with its own HP. A pin carries one card forward (copy 1 on the later shelf);
copies stay with their session.
"""

import uuid
from importlib import util
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session
from app.models.shelf_card import ShelfCard
from tests.test_shelf_card_kinds import _add_rule, _rule, _shelf, _shelf_url
from tests.test_shelf_removal import _three_sessions

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "d1321c0e5a7b_shelf_card_copies.py"


def _another(entry) -> dict:
    return {**_add_rule(entry), "another": True}


async def _add(client, session, body) -> dict:
    resp = await client.post(_shelf_url(session), json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_another_makes_copy_two_and_three(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db, name="Goblin", slug="goblin", kind="creature")
    one = await _add(gm_client, confirmed_session, _add_rule(entry))
    two = await _add(gm_client, confirmed_session, _another(entry))
    three = await _add(gm_client, confirmed_session, _another(entry))

    assert [c["copy_number"] for c in (one, two, three)] == [1, 2, 3]
    assert len({one["id"], two["id"], three["id"]}) == 3
    # The stored title is the record's; "Goblin 2" is drawn from copy_number.
    assert two["snapshot"]["title"] == "Goblin"
    assert {c["copies"] for c in await _shelf(gm_client, confirmed_session)} == {3}


async def test_another_on_a_rule_not_yet_on_the_shelf_is_the_first_card(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    first = await _add(gm_client, confirmed_session, _another(entry))
    assert first["copy_number"] == 1
    assert first["copies"] == 1


async def test_without_another_the_card_already_there_comes_back(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    one = await _add(gm_client, confirmed_session, _add_rule(entry))
    await _add(gm_client, confirmed_session, _another(entry))
    again = await _add(gm_client, confirmed_session, _add_rule(entry))

    assert again["id"] == one["id"]
    assert again["copy_number"] == 1
    assert again["copies"] == 2
    assert len(await _shelf(gm_client, confirmed_session)) == 2


async def test_each_copy_keeps_its_own_hp(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db, name="Goblin", slug="goblin", kind="creature")
    one = await _add(gm_client, confirmed_session, _add_rule(entry))
    two = await _add(gm_client, confirmed_session, _another(entry))
    assert two["resources"] is None

    resp = await gm_client.post(
        f"{_shelf_url(confirmed_session)}/{one['id']}/resources",
        json={"ops": [{"path": "hp", "op": "set", "part": "temp", "value": 4}]},
    )
    assert resp.status_code == 200, resp.text

    by_id = {c["id"]: c for c in await _shelf(gm_client, confirmed_session)}
    assert by_id[one["id"]]["resources"]["hp"]["temp"] == 4
    assert by_id[two["id"]]["resources"] is None


async def test_other_cards_are_copy_one_with_no_count(
    gm_client: AsyncClient, confirmed_session: Session
):
    note = await _add(
        gm_client, confirmed_session, {"card_kind": "note", "title": "Tide"}
    )
    assert note["copy_number"] == 1
    assert note["copies"] is None


async def test_removing_a_copy_counts_down_and_the_next_goes_past_the_highest(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    one = await _add(gm_client, confirmed_session, _add_rule(entry))
    two = await _add(gm_client, confirmed_session, _another(entry))
    url = _shelf_url(confirmed_session)

    assert (await gm_client.delete(f"{url}/{two['id']}")).status_code in (200, 204)
    live = await _shelf(gm_client, confirmed_session)
    assert [(c["id"], c["copies"]) for c in live] == [(one["id"], 1)]

    # A taken-off copy keeps its number (the undo restores it as it was), so
    # the next one is 3, not a second 2.
    three = await _add(gm_client, confirmed_session, _another(entry))
    assert three["copy_number"] == 3
    assert three["copies"] == 2

    restored = await gm_client.post(f"{url}/{two['id']}/restore")
    assert restored.status_code == 200
    assert restored.json()["copy_number"] == 2
    assert restored.json()["copies"] == 3


async def test_with_copy_one_removed_adding_without_another_returns_a_live_copy(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    one = await _add(gm_client, confirmed_session, _add_rule(entry))
    two = await _add(gm_client, confirmed_session, _another(entry))
    await gm_client.delete(f"{_shelf_url(confirmed_session)}/{one['id']}")

    again = await _add(gm_client, confirmed_session, _add_rule(entry))
    assert again["id"] == two["id"]
    assert again["copy_number"] == 2


async def test_a_pin_carries_one_card_and_the_copies_stay(
    gm_client: AsyncClient, db: AsyncSession, campaign, gm_user
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _rule(db, name="Goblin", slug="goblin", kind="creature")
    one = await _add(gm_client, a, _add_rule(entry))
    await _add(gm_client, a, _another(entry))
    await _add(gm_client, a, _another(entry))
    pinned = await gm_client.post(f"{_shelf_url(a)}/{one['id']}/pin")
    assert pinned.status_code == 200

    (carried,) = await _shelf(gm_client, b)
    assert carried["copy_number"] == 1
    assert carried["copies"] == 1
    assert carried["pinned"] is True
    assert len(await _shelf(gm_client, a)) == 3
    # Adding it by hand where the pin reaches is the carried card.
    again = await _add(gm_client, b, _add_rule(entry))
    assert again["id"] == carried["id"]


async def test_a_pin_never_meets_an_arbitrary_copy(
    gm_client: AsyncClient, db: AsyncSession, campaign, gm_user
):
    """The shelf the pin reaches already has copies the GM added by hand: the
    pin adopts the lowest-numbered one."""
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _rule(db)
    on_a = await _add(gm_client, a, _add_rule(entry))
    await _add(gm_client, b, _add_rule(entry))
    two = await _add(gm_client, b, _another(entry))
    three = await _add(gm_client, b, _another(entry))
    await gm_client.post(f"{_shelf_url(a)}/{on_a['id']}/pin")

    shelf = {c["copy_number"]: c for c in await _shelf(gm_client, b)}
    assert {n: c["pinned"] for n, c in shelf.items()} == {1: True, 2: False, 3: False}
    assert shelf[2]["id"] == two["id"] and shelf[3]["id"] == three["id"]


async def test_a_pin_does_not_put_back_a_removed_copy_one(
    gm_client: AsyncClient, db: AsyncSession, campaign, gm_user
):
    """Copy 1 taken off still stands for the pin on that shelf, with copy 2
    left on it: nothing comes back and nothing is doubled."""
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _rule(db)
    on_a = await _add(gm_client, a, _add_rule(entry))
    await gm_client.post(f"{_shelf_url(a)}/{on_a['id']}/pin")
    (carried,) = await _shelf(gm_client, b)
    two = await _add(gm_client, b, _another(entry))
    await gm_client.delete(f"{_shelf_url(b)}/{carried['id']}")

    shelf = await _shelf(gm_client, b)
    assert [c["id"] for c in shelf] == [two["id"]]
    rows = (
        await db.scalars(select(ShelfCard).where(ShelfCard.session_id == b.id))
    ).all()
    assert len(rows) == 2


async def test_the_shelf_count_counts_each_copy(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session, campaign
):
    from app.services import shelf_service

    entry = await _rule(db)
    await _add(gm_client, confirmed_session, _add_rule(entry))
    await _add(gm_client, confirmed_session, _another(entry))
    counts = await shelf_service.shelf_counts(db, campaign.id, [confirmed_session.id])
    assert counts[confirmed_session.id] == 2


# ── The migration ─────────────────────────────────────────────────────────────

SESSION = uuid.UUID(int=11)
RULE = uuid.UUID(int=21)


def _module():
    spec = util.spec_from_file_location("d1321c0e5a7b", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _scratch(engine, steps, check) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migcopies_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE shelf_cards (id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL, reference_entry_id UUID)",
                "CREATE UNIQUE INDEX uq_shelf_cards_session_reference"
                " ON shelf_cards (session_id, reference_entry_id)"
                " WHERE reference_entry_id IS NOT NULL",
            ):
                await conn.execute(text(ddl))
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards (id, session_id, reference_entry_id)"
                    " VALUES (:id, :s, :r)"
                ),
                {"id": uuid.UUID(int=101), "s": SESSION, "r": RULE},
            )
            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)
            await check(conn)
        finally:
            await transaction.rollback()


def test_the_migration_follows_the_head_before_it():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_revision("d1321c0e5a7b").down_revision == "b1242c0d1e2f"
    assert "drops the copies" in (_module().downgrade.__doc__ or "").lower()


async def test_upgrade_backfills_one_and_allows_copies(engine):
    async def check(conn):
        rows = await conn.execute(text("SELECT copy_number FROM shelf_cards"))
        assert rows.scalars().all() == [1]
        for n in (2, 3):
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards"
                    " (id, session_id, reference_entry_id, copy_number)"
                    " VALUES (:id, :s, :r, :n)"
                ),
                {"id": uuid.UUID(int=100 + n), "s": SESSION, "r": RULE, "n": n},
            )
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    "INSERT INTO shelf_cards"
                    " (id, session_id, reference_entry_id, copy_number)"
                    " VALUES (:id, :s, :r, 2)"
                ),
                {"id": uuid.UUID(int=104), "s": SESSION, "r": RULE},
            )
        await savepoint.rollback()

    await _scratch(engine, [lambda m: m.upgrade()], check)


async def test_downgrade_drops_the_copies_and_restores_the_old_index(engine):
    def add_copies(m):
        from alembic import op

        for n in (2, 3):
            op.execute(
                "INSERT INTO shelf_cards"
                " (id, session_id, reference_entry_id, copy_number) VALUES "
                f"('{uuid.UUID(int=100 + n)}', '{SESSION}', '{RULE}', {n})"
            )

    async def check(conn):
        rows = await conn.execute(text("SELECT id FROM shelf_cards"))
        assert rows.scalars().all() == [uuid.UUID(int=101)]
        cols = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = current_schema()"
                " AND table_name = 'shelf_cards'"
            )
        )
        assert "copy_number" not in cols.scalars().all()
        index = await conn.scalar(
            text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema()"
                " AND indexname = 'uq_shelf_cards_session_reference'"
            )
        )
        assert "copy_number" not in index

    await _scratch(
        engine,
        [lambda m: m.upgrade(), add_copies, lambda m: m.downgrade()],
        check,
    )


async def test_upgrade_again_after_a_downgrade(engine):
    async def check(conn):
        rows = await conn.execute(text("SELECT copy_number FROM shelf_cards"))
        assert rows.scalars().all() == [1]

    await _scratch(
        engine,
        [lambda m: m.upgrade(), lambda m: m.downgrade(), lambda m: m.upgrade()],
        check,
    )
