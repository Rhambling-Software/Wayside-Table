"""``8d4e5f6a7b8c``: the party, items, reputation and downtime (lane 8 PR 3,
#734; D168, D198).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These hold its lists to the models', run its data step on real
rows (lane 7's *Amberwake Accord*, with sessions played, a pin, and a
ledger), and take it down and up again inside the test's transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models import party as party_models
from app.models.campaign_character import SessionCharacterOverride
from app.models.discussion import DiscussionThread
from app.models.lore_entry import LoreEntry, LoreType
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "8d4e5f6a7b8c_parties_items.py"
#: A later migration with a foreign key to ``maps`` (#1279), which this one's
#: downgrade drops. The real chain downgrades it first, so the round trip does.
LATER = BACKEND_ROOT / "alembic" / "versions" / "e1279a0b1c2d_page_infobox.py"


def _module(path=MIGRATION, name="m8d4e5f6a7b8c"):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see
    test_notifications). It lived here while ``8d4e5f6a7b8c`` was the tip,
    and moved to ``tests/wiki/test_wiki_events_migration`` when lane 8 PR 2b's
    ``8c3d4e5f6a7b`` landed on top of it."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8d4e5f6a7b8c").down_revision == "8b2c3d4e5f6a"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_migration_and_the_models_agree_on_their_lists():
    module = _module()
    assert module.MEMBER_ROLES == party_models.MEMBER_ROLES
    assert module.JOIN_REASONS == party_models.JOIN_REASONS
    assert module.LEAVE_REASONS == party_models.LEAVE_REASONS
    assert module.HOLDER_KINDS == party_models.HOLDER_KINDS
    assert module.CUSTODY_EVENTS == party_models.CUSTODY_EVENTS
    assert module.DOWNTIME_STATUSES == party_models.DOWNTIME_STATUSES
    assert module.REPUTATION_AUDIENCES == party_models.REPUTATION_AUDIENCES
    from app.services.party_service import MAIN_PARTY_NAME

    assert module.MAIN_PARTY_NAME == MAIN_PARTY_NAME


# ── The data step, on real rows ─────────────────────────────────────────────


async def _run(db, step: str | None = None, fn=None):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    # The rows these tests add are checked now: a migration has a transaction
    # of its own, with no checks waiting from before it (#1672).
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    conn = await db.connection()

    later = _module(LATER, "me1279") if step in ("upgrade", "downgrade") else None

    def apply(sync_conn):
        if fn is not None:
            return fn(module, sync_conn)
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            if step == "downgrade":
                later.downgrade()
            result = getattr(module, step)()
            # This migration's upgrade does not make maps again, so the
            # later foreign key comes back only where maps is there.
            maps = sync_conn.exec_driver_sql("SELECT to_regclass('maps')").scalar()
            if step == "upgrade" and maps is not None:
                later.upgrade()
            return result

    return await conn.run_sync(apply)


async def _seed(db, world):
    """Two played sessions. At the first, Tomás played Old Bastian (a pin);
    at the second, Bastian Crowe (his active character). Priya, Marcus and
    Ines were at the first. A ledger naming players, and audiences of
    "the party"."""
    w = world
    cid = w.campaign.id
    later = Session(
        campaign_id=cid,
        title="Down the Sallow stair",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=w.id("dana"),
    )
    db.add(later)
    await db.flush()
    base = datetime(2026, 8, 1, tzinfo=timezone.utc)
    await db.execute(
        text("UPDATE sessions SET started_at = :t WHERE id = :s"),
        {"t": base, "s": w.played.id},
    )
    await db.execute(
        text("UPDATE sessions SET started_at = :t WHERE id = :s"),
        {"t": base + timedelta(days=7), "s": later.id},
    )
    for who in ("priya", "marcus", "tomas", "ines"):
        db.add(
            SessionAttendance(session_id=w.played.id, user_id=w.id(who), attended=True)
        )
    db.add(SessionAttendance(session_id=later.id, user_id=w.id("tomas"), attended=True))
    db.add(
        SessionCharacterOverride(
            session_id=w.played.id,
            user_id=w.id("tomas"),
            character_id=w.characters["Old Bastian"].id,
        )
    )
    thread = DiscussionThread(
        campaign_id=cid,
        kind="discussion",
        title="For the party",
        audience_kind="party",
        started_by=w.id("dana"),
    )
    page = LoreEntry(
        campaign_id=cid,
        entry_type=LoreType.settlement,
        title="The bell rumour",
        body="Heard at the Sallow Reach bell.",
        audience_kind="party",
    )
    db.add_all([thread, page])
    ledger = {
        "priya": LootEntry(
            campaign_id=cid,
            session_id=w.played.id,
            name="Survey lantern",
            holder_user_id=w.id("priya"),
        ),
        "tomas": LootEntry(
            campaign_id=cid,
            session_id=w.played.id,
            name="Split-key",
            holder_user_id=w.id("tomas"),
        ),
        "ade": LootEntry(campaign_id=cid, name="Rope", holder_user_id=w.id("ade")),
        "pool": LootEntry(campaign_id=cid, name="Trail rations"),
    }
    db.add_all(ledger.values())
    xp_priya = XpAward(
        campaign_id=cid,
        session_id=w.played.id,
        amount=120,
        scope=XpAwardScope.member,
        member_user_id=w.id("priya"),
    )
    xp_ade = XpAward(
        campaign_id=cid,
        amount=40,
        scope=XpAwardScope.member,
        member_user_id=w.id("ade"),
    )
    xp_party = XpAward(campaign_id=cid, amount=300, scope=XpAwardScope.party)
    gold_tomas = GoldLedgerEntry(
        campaign_id=cid, amount=Decimal("15"), member_user_id=w.id("tomas")
    )
    db.add_all([xp_priya, xp_ade, xp_party, gold_tomas])
    await db.flush()
    return {
        "later": later,
        "thread": thread,
        "page": page,
        "ledger": ledger,
        "xp_priya": xp_priya,
        "xp_ade": xp_ade,
        "xp_party": xp_party,
        "gold_tomas": gold_tomas,
    }


async def _members(db, campaign_id) -> dict:
    rows = (
        await db.execute(
            text(
                "SELECT c.name, m.joined_session_id, m.left_session_id, "
                "m.left_at, m.left_reason, p.is_main FROM party_members m "
                "JOIN parties p ON p.id = m.party_id "
                "JOIN campaign_characters c ON c.id = m.character_id "
                "WHERE p.campaign_id = :c"
            ),
            {"c": campaign_id},
        )
    ).all()
    return {r.name: r for r in rows}


async def test_every_campaign_gets_its_party_and_its_record(db, world):
    seeded = await _seed(db, world)
    w = world
    counts = await _run(db, fn=lambda module, conn: module.backfill(conn))

    parties = (
        await db.execute(
            text("SELECT campaign_id, name FROM parties WHERE is_main"),
        )
    ).all()
    assert {(r.campaign_id, r.name) for r in parties} >= {
        (w.campaign.id, "The party"),
        (w.other_campaign.id, "The party"),
    }
    members = await _members(db, w.campaign.id)
    played, later = w.played.id, seeded["later"].id
    assert members["Ossian Vale"].joined_session_id == played
    assert members["Ossian Vale"].left_at is None
    assert members["Wren Halloway"].joined_session_id == played
    # Tomás's pin says Old Bastian was at the first; Bastian Crowe at the next.
    assert members["Bastian Crowe"].joined_session_id == later
    assert members["Bastian Crowe"].left_at is None
    old = members["Old Bastian"]
    assert (old.joined_session_id, old.left_session_id) == (played, played)
    assert old.left_reason == "swapped"  # Tomás plays someone now
    nix = members["Nix Tallow"]
    assert nix.left_at is not None and nix.left_reason == "left"
    assert nix.joined_session_id is None  # never played: no pin, not active
    assert counts["members"] == 5 and counts["left"] == 2

    # "The party" is the main party, by id.
    main = (
        await db.execute(
            text("SELECT id FROM parties WHERE campaign_id = :c AND is_main"),
            {"c": w.campaign.id},
        )
    ).scalar_one()
    for table, row_id in (
        ("discussion_threads", seeded["thread"].id),
        ("lore_entries", seeded["page"].id),
    ):
        assert (
            await db.execute(
                text(f"SELECT audience_party_id FROM {table} WHERE id = :i"),
                {"i": row_id},
            )
        ).scalar_one() == main

    # The ledger, by character (D198).
    loot = {
        r.name: r
        for r in (
            await db.execute(
                text(
                    "SELECT name, holder_kind, holder_character_id, holder_user_id "
                    "FROM loot_entries WHERE campaign_id = :c"
                ),
                {"c": w.campaign.id},
            )
        ).all()
    }
    c = w.characters
    assert loot["Survey lantern"].holder_kind == "character"
    assert loot["Survey lantern"].holder_character_id == c["Ossian Vale"].id
    assert loot["Split-key"].holder_character_id == c["Old Bastian"].id  # the pin
    # Ade has no character: the line is the pool's, and still says who.
    assert loot["Rope"].holder_kind == "pool"
    assert loot["Rope"].holder_user_id == w.id("ade")
    assert loot["Trail rations"].holder_kind == "pool"
    awards = dict(
        (
            await db.execute(
                text("SELECT id, character_id FROM xp_awards WHERE campaign_id = :c"),
                {"c": w.campaign.id},
            )
        ).all()
    )
    assert awards[seeded["xp_priya"].id] == c["Ossian Vale"].id
    assert awards[seeded["xp_ade"].id] is None
    assert awards[seeded["xp_party"].id] is None
    gold = (
        await db.execute(
            text("SELECT character_id FROM gold_ledger_entries WHERE id = :i"),
            {"i": seeded["gold_tomas"].id},
        )
    ).scalar_one()
    assert gold == c["Bastian Crowe"].id  # no session: his active character
    assert counts["loot"] == 2 and counts["loot_in_pool"] == 1
    assert counts["xp"] == 1 and counts["gold"] == 1 and counts["unplaced"] == 1

    # Every line was found, by whoever holds it.
    found = (
        await db.execute(
            text(
                "SELECT l.name, k.to_kind, k.to_character_id FROM loot_custody k "
                "JOIN loot_entries l ON l.id = k.loot_entry_id WHERE k.event = 'found' "
                "AND l.campaign_id = :c"
            ),
            {"c": w.campaign.id},
        )
    ).all()
    assert {r.name: r.to_character_id for r in found} == {
        "Survey lantern": c["Ossian Vale"].id,
        "Split-key": c["Old Bastian"].id,
        "Rope": None,
        "Trail rations": None,
    }

    # Idempotent: a second run writes nothing (and reports the same rows it
    # left as they were).
    again = await _run(db, fn=lambda module, conn: module.backfill(conn))
    reports = {"loot_in_pool", "unplaced"}
    assert {k: v for k, v in again.items() if k not in reports} == {
        k: 0 for k in again if k not in reports
    }
    assert {k: again[k] for k in reports} == {k: counts[k] for k in reports}


async def test_after_the_backfill_the_party_reads_as_it_did(db, world):
    """With one party, nothing changes (D168): the same readers are in "the
    party" before the migration (lane 7's rule) and after it."""
    from app.services import audience_service as aud

    await _seed(db, world)
    before = (await aud.load_roster(db, world.campaign.id)).members_of(
        aud.Audience("party")
    )
    await _run(db, fn=lambda module, conn: module.backfill(conn))
    roster = await aud.load_roster(db, world.campaign.id)
    assert roster.members_of(aud.Audience("party")) == before
    assert (
        roster.members_of(aud.Audience("party", party_id=roster.main_party_id))
        == before
    )


async def test_up_down_and_up_again(db, world):
    seeded = await _seed(db, world)
    w = world
    await _run(db, fn=lambda module, conn: module.backfill(conn))
    # What the old schema has no place for: a second party's thread, an
    # unidentified item, a removed award.
    watch = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO parties (id, campaign_id, name, is_main) "
            "VALUES (:i, :c, 'The Tuesday Watch', false)"
        ),
        {"i": watch, "c": w.campaign.id},
    )
    watch_thread = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO discussion_threads (id, campaign_id, kind, title, "
            "audience_kind, audience_party_id, started_by, created_at, "
            "last_post_at) VALUES (:i, :c, 'discussion', 'The Watch only', "
            "'party', :p, :u, now(), now())"
        ),
        {"i": watch_thread, "c": w.campaign.id, "p": watch, "u": w.id("dana")},
    )
    ring = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.artifact,
        title="Ring of the Drowned Tide",
        body="A plain silver band.",
        player_title="A tarnished silver ring",
    )
    db.add(ring)
    await db.flush()
    await db.execute(
        text("UPDATE xp_awards SET deleted_at = now() WHERE id = :i"),
        {"i": seeded["xp_party"].id},
    )

    await _run(db, "downgrade")

    tables = {
        row[0]
        for row in await db.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )
        )
    }
    assert (
        not {
            "parties",
            "party_members",
            "loot_custody",
            "reputation_changes",
            "downtime_entries",
        }
        & tables
    )
    kinds = dict(
        (
            await db.execute(
                text(
                    "SELECT id, audience_kind FROM discussion_threads WHERE id IN (:a, :b)"
                ),
                {"a": watch_thread, "b": seeded["thread"].id},
            )
        ).all()
    )
    # Another party's thread is the GMs'; the main party's stays "party".
    assert kinds == {watch_thread: "gm", seeded["thread"].id: "party"}
    assert (
        await db.execute(
            text("SELECT audience_kind FROM lore_entries WHERE id = :i"), {"i": ring.id}
        )
    ).scalar_one() == "gm"
    assert (
        await db.execute(
            text("SELECT count(*) FROM xp_awards WHERE id = :i"),
            {"i": seeded["xp_party"].id},
        )
    ).scalar_one() == 0
    # The per-player columns were written all along: the old page reads on.
    assert (
        await db.execute(
            text("SELECT holder_user_id FROM loot_entries WHERE id = :i"),
            {"i": seeded["ledger"]["priya"].id},
        )
    ).scalar_one() == w.id("priya")

    await _run(db, "upgrade")
    members = await _members(db, w.campaign.id)
    assert set(members) == {
        "Ossian Vale",
        "Wren Halloway",
        "Bastian Crowe",
        "Old Bastian",
        "Nix Tallow",
    }
    assert all(m.is_main for m in members.values())
