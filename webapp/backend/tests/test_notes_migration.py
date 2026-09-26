"""``e9a0b1c2d3f4``: one notes model — mine, table and gm (D30, D97, D98, D106).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema against seeded rows of every kind the old model had: the old
``sessions.session_notes`` column, two GMs' public notes (one of them the
journal task's), two GMs' private notes, a player's private note, a former
member's, and blank ones. What they pin down is where each goes, that the
combined text says who wrote what, that the versions end on the text showing,
and that a downgrade loses no text.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.session_note import NOTE_AUDIENCES, NOTE_VERSION_SOURCES

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "e9a0b1c2d3f4_one_notes_model.py"


def _module():
    spec = util.spec_from_file_location("e9a0b1c2d3f4", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_summary_on_approval`` when this landed on top of
    ``d6e7f8a9b1c2`` (D96), and on to ``test_audio_deleted_at_migration`` when
    ``a9b0c1d2e3f5`` (SESS-3, #730) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("a9b0c1d2e3f5").down_revision == "e9a0b1c2d3f4"
    assert scripts.get_revision("e9a0b1c2d3f4").down_revision == "d6e7f8a9b1c2"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_checks_spell_the_same_lists_as_the_models():
    """``quick_note`` came later, with ``d4e6f8a0b2c3`` (#731), whose own test
    compares the list it installs."""
    module = _module()
    assert module.AUDIENCES_SQL == ", ".join(f"'{a}'" for a in NOTE_AUDIENCES)
    assert module.SOURCES_SQL == ", ".join(
        f"'{s}'" for s in NOTE_VERSION_SOURCES if s != "quick_note"
    )


def test_the_import_labels_the_old_column_as_the_upgrade_did():
    from app.services.import_service import SESSION_NOTES_LABEL

    assert _module().SESSION_NOTES_LABEL == SESSION_NOTES_LABEL


# ── The seed ─────────────────────────────────────────────────────────────────

T0 = datetime(2026, 5, 2, 21, 30, tzinfo=timezone.utc)
CAMPAIGN = uuid.uuid4()
DANA = uuid.uuid4()  # GM
TOMAS = uuid.uuid4()  # co-GM
PRIYA = uuid.uuid4()  # plays Ossian Vale
WREN = uuid.uuid4()  # left the campaign
SESSIONS = {name: uuid.uuid4() for name in "ABCDE"}

COLUMN_A = "The Amberwake Accord was signed at the toll house."
DANA_PUBLIC = "Ossian Vale talked the ferryman down."
TOMAS_PUBLIC = "They crossed the river at dusk."
DANA_PRIVATE = "The ferryman is a spy for the Syndics."
TOMAS_PRIVATE = "Next week: the flooded archive."
PRIYA_PRIVATE = "Ossian owes the ferryman a favour."
WREN_PRIVATE = "Ask about the lantern."
COLUMN_B = "Only the old session notes."
JOURNAL_C = "The party reached the Amberwake at last."
PRIYA_D = "Nothing happened, but Ossian noticed the tide."

EVERY_TEXT = [
    COLUMN_A,
    DANA_PUBLIC,
    TOMAS_PUBLIC,
    DANA_PRIVATE,
    TOMAS_PRIVATE,
    PRIYA_PRIVATE,
    WREN_PRIVATE,
    COLUMN_B,
    JOURNAL_C,
    PRIYA_D,
]


async def _seed(conn) -> None:
    for user_id, name, override in (
        (DANA, "dana", "Dana Whitlock"),
        (TOMAS, "Tomas Reyes", None),
        (PRIYA, "Priya Raghunathan", None),
        (WREN, "Wren Halloway", None),
    ):
        await conn.execute(
            text("INSERT INTO users VALUES (:id, :name, :override)"),
            {"id": user_id, "name": name, "override": override},
        )
    for user_id, role in ((DANA, "gm"), (TOMAS, "gm"), (PRIYA, "player")):
        await conn.execute(
            text("INSERT INTO campaign_members VALUES (:c, :u, :r)"),
            {"c": CAMPAIGN, "u": user_id, "r": role},
        )
    for name, column in (
        ("A", COLUMN_A),
        ("B", COLUMN_B),
        ("C", None),
        ("D", "   "),
        ("E", None),
    ):
        await conn.execute(
            text("INSERT INTO sessions VALUES (:id, :c, :by, :notes, :at, :at)"),
            {
                "id": SESSIONS[name],
                "c": CAMPAIGN,
                "by": DANA,
                "notes": column,
                "at": T0,
            },
        )

    async def note(session, user, visibility, content, minutes):
        at = T0 + timedelta(minutes=minutes)
        await conn.execute(
            text(
                "INSERT INTO session_notes "
                "(id, session_id, user_id, content, visibility, created_at, updated_at) "
                "VALUES (:id, :s, :u, :c, CAST(:v AS notevisibility), :at, :at)"
            ),
            {
                "id": uuid.uuid4(),
                "s": SESSIONS[session],
                "u": user,
                "c": content,
                "v": visibility,
                "at": at,
            },
        )

    # A: everything at once.
    await note("A", DANA, "public", DANA_PUBLIC, 10)
    await note("A", TOMAS, "public", TOMAS_PUBLIC, 20)
    await note("A", DANA, "private", DANA_PRIVATE, 30)
    await note("A", TOMAS, "private", TOMAS_PRIVATE, 40)
    await note("A", PRIYA, "private", PRIYA_PRIVATE, 50)
    await note("A", WREN, "private", WREN_PRIVATE, 60)
    # C: only the journal task's entry, a public note under the creator.
    await note("C", DANA, "public", JOURNAL_C, 5)
    # D: a player's note, and a blank column and a blank GM public note.
    await note("D", PRIYA, "private", PRIYA_D, 5)
    await note("D", TOMAS, "public", "  \n ", 6)
    # E: a GM's blank private note, and nothing else.
    await note("E", DANA, "private", "", 5)


async def _in_scratch_schema(engine, *steps, after) -> dict:
    """Seed a pre-D97 schema, apply *steps*, return what *after* reads.

    One transaction, always rolled back, in a schema of its own. The tables
    carry only the columns the migration reads or writes.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig_l4e_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users ("
                " id UUID PRIMARY KEY,"
                " display_name TEXT NOT NULL,"
                " display_name_override TEXT)",
                "CREATE TABLE campaign_members ("
                " campaign_id UUID NOT NULL, user_id UUID NOT NULL, role TEXT)",
                "CREATE TABLE sessions ("
                " id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL,"
                " created_by UUID NOT NULL REFERENCES users (id),"
                " session_notes TEXT,"
                " created_at TIMESTAMPTZ NOT NULL,"
                " updated_at TIMESTAMPTZ NOT NULL)",
                "CREATE TYPE notevisibility AS ENUM ('private', 'public')",
                "CREATE TABLE session_notes ("
                " id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,"
                " user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,"
                " content TEXT NOT NULL,"
                " visibility notevisibility NOT NULL DEFAULT 'private',"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                " updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                " CONSTRAINT uq_session_notes_session_user_visibility"
                "   UNIQUE (session_id, user_id, visibility))",
            ):
                await conn.execute(text(ddl))
            await _seed(conn)

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            return await after(conn)
        finally:
            await transaction.rollback()


def _upgrade(module):
    module.upgrade()


def _downgrade(module):
    module.downgrade()


async def _notes(conn) -> dict:
    rows = await conn.execute(
        text(
            "SELECT id, session_id, user_id, content, visibility, "
            "updated_at, updated_by_id FROM session_notes"
        )
    )
    out: dict = {}
    for row in rows.mappings().all():
        out[(row["session_id"], row["visibility"], row["user_id"])] = dict(row)
    return out


def _shared(notes: dict, session: str, audience: str) -> dict | None:
    found = [
        n
        for (sid, vis, _), n in notes.items()
        if sid == SESSIONS[session] and vis == audience
    ]
    assert len(found) <= 1
    return found[0] if found else None


async def _versions(conn, note_id) -> list[dict]:
    rows = await conn.execute(
        text(
            "SELECT text, source, created_at, created_by FROM session_note_versions "
            "WHERE note_id = :id ORDER BY created_at"
        ),
        {"id": note_id},
    )
    return [dict(r) for r in rows.mappings().all()]


# ── Upgrade ──────────────────────────────────────────────────────────────────


async def test_every_old_note_lands_where_d97_and_d106_say(engine):
    async def after(conn):
        notes = await _notes(conn)
        table_a = _shared(notes, "A", "table")
        gm_a = _shared(notes, "A", "gm")
        return {
            "notes": notes,
            "table_a": table_a,
            "gm_a": gm_a,
            "table_a_versions": await _versions(conn, table_a["id"]),
            "gm_a_versions": await _versions(conn, gm_a["id"]),
            "table_b": _shared(notes, "B", "table"),
            "table_c": _shared(notes, "C", "table"),
            "table_b_versions": await _versions(
                conn, _shared(notes, "B", "table")["id"]
            ),
            "table_c_versions": await _versions(
                conn, _shared(notes, "C", "table")["id"]
            ),
        }

    got = await _in_scratch_schema(engine, _upgrade, after=after)
    notes = got["notes"]

    # 1. A player's private note is their "just me and the GM" note; so is a
    # former member's — anyone who is not a GM today.
    assert notes[(SESSIONS["A"], "mine", PRIYA)]["content"] == PRIYA_PRIVATE
    assert notes[(SESSIONS["A"], "mine", PRIYA)]["updated_by_id"] == PRIYA
    assert notes[(SESSIONS["A"], "mine", WREN)]["content"] == WREN_PRIVATE
    assert notes[(SESSIONS["D"], "mine", PRIYA)]["content"] == PRIYA_D

    # 2 + 3. The old column and both GMs' public notes make the table note,
    # each under a line saying whose it is, in the order they were written.
    assert got["table_a"]["content"] == (
        f"— Session notes\n{COLUMN_A}\n\n"
        f"— Dana Whitlock\n{DANA_PUBLIC}\n\n"
        f"— Tomas Reyes\n{TOMAS_PUBLIC}"
    )
    # Created by the first person in it; nobody "last changed" an assembled note.
    assert got["table_a"]["user_id"] == DANA
    assert got["table_a"]["updated_by_id"] is None
    # Its history: the old column as it was, then the combined text, showing.
    versions = got["table_a_versions"]
    assert [v["source"] for v in versions] == ["legacy", "migrated"]
    assert versions[0]["text"] == COLUMN_A
    assert versions[-1]["text"] == got["table_a"]["content"]
    assert versions[-1]["created_at"] == got["table_a"]["updated_at"]
    assert all(v["created_by"] is None for v in versions)

    # 4. Both GMs' private notes make the GMs' note (D106).
    assert got["gm_a"]["content"] == (
        f"— Dana Whitlock\n{DANA_PRIVATE}\n\n— Tomas Reyes\n{TOMAS_PRIVATE}"
    )
    assert [v["source"] for v in got["gm_a_versions"]] == ["migrated"]

    # One source reads as itself, with no heading.
    assert got["table_b"]["content"] == COLUMN_B
    assert got["table_b"]["user_id"] == DANA  # the session's creator
    assert [v["source"] for v in got["table_b_versions"]] == ["legacy"]
    assert got["table_c"]["content"] == JOURNAL_C  # D98: an ordinary table note
    assert [v["source"] for v in got["table_c_versions"]] == ["migrated"]

    # 5. Nothing old is left, and blanks made nothing.
    assert {vis for (_, vis, _) in notes} == {"mine", "table", "gm"}
    assert _shared(notes, "D", "table") is None
    assert not [n for (sid, _, _), n in notes.items() if sid == SESSIONS["E"]]

    # Nothing written was lost.
    everything = "\n".join(n["content"] for n in notes.values())
    for written in EVERY_TEXT:
        assert written in everything


async def test_the_upgrade_drops_the_column_and_the_enum_and_keeps_the_rules(engine):
    async def after(conn):
        column = await conn.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'sessions' AND column_name = 'session_notes'"
            )
        )
        enum = await conn.scalar(
            text(
                "SELECT count(*) FROM pg_type t "
                "JOIN pg_namespace n ON n.oid = t.typnamespace "
                "WHERE t.typname = 'notevisibility' "
                "AND n.nspname = current_schema()"
            )
        )
        refused = []
        for sql in (
            # Not an audience.
            "INSERT INTO session_notes (id, session_id, user_id, content, visibility)"
            f" VALUES (gen_random_uuid(), '{SESSIONS['B']}', '{DANA}', 'x', 'public')",
            # A second table note on a session, by anyone.
            "INSERT INTO session_notes (id, session_id, user_id, content, visibility)"
            f" VALUES (gen_random_uuid(), '{SESSIONS['B']}', '{TOMAS}', 'x', 'table')",
            # A second "mine" for one person on one session.
            "INSERT INTO session_notes (id, session_id, user_id, content, visibility)"
            f" VALUES (gen_random_uuid(), '{SESSIONS['A']}', '{PRIYA}', 'x', 'mine')",
            # A version source that is not one.
            "INSERT INTO session_note_versions (note_id, text, source)"
            " SELECT id, 'x', 'gm_edit' FROM session_notes LIMIT 1",
        ):
            nested = await conn.begin_nested()
            try:
                await conn.execute(text(sql))
                refused.append(False)
            except DBAPIError:
                refused.append(True)
            finally:
                if nested.is_active:
                    await nested.rollback()
        return {"column": column, "enum": enum, "refused": refused}

    got = await _in_scratch_schema(engine, _upgrade, after=after)

    assert got["column"] == 0
    assert got["enum"] == 0
    assert got["refused"] == [True, True, True, True]


# ── Downgrade ────────────────────────────────────────────────────────────────


async def test_the_downgrade_loses_no_text_and_hides_the_gms_note_from_players(
    engine,
):
    async def after(conn):
        column = {
            row[0]: row[1]
            for row in (
                await conn.execute(text("SELECT id, session_notes FROM sessions"))
            ).all()
        }
        rows = [
            dict(r)
            for r in (
                await conn.execute(
                    text(
                        "SELECT session_id, user_id, content, visibility::text AS vis "
                        "FROM session_notes"
                    )
                )
            )
            .mappings()
            .all()
        ]
        return {"column": column, "rows": rows}

    got = await _in_scratch_schema(engine, _upgrade, _downgrade, after=after)

    # The table note is the old "everyone reads it" column again.
    assert got["column"][SESSIONS["A"]].startswith(f"— Session notes\n{COLUMN_A}")
    assert got["column"][SESSIONS["B"]] == COLUMN_B
    assert got["column"][SESSIONS["C"]] == JOURNAL_C
    # No public row: a public note reached every member's journal, and the GMs'
    # note must not reach the players on the way back.
    assert {r["vis"] for r in got["rows"]} == {"private"}
    by_owner = {(r["session_id"], r["user_id"]): r["content"] for r in got["rows"]}
    assert by_owner[(SESSIONS["A"], DANA)].endswith(TOMAS_PRIVATE)
    assert by_owner[(SESSIONS["A"], PRIYA)] == PRIYA_PRIVATE

    everything = "\n".join(
        [c or "" for c in got["column"].values()] + [r["content"] for r in got["rows"]]
    )
    for written in EVERY_TEXT:
        assert written in everything


async def test_a_gms_own_note_and_the_gms_note_are_joined_on_the_way_down(engine):
    """A GM made from a player can have a "mine" from before, and the old model
    allowed one private note per person — so the GMs' note joins it."""

    def add_danas_own_note(module):
        from alembic import op

        op.execute(
            "INSERT INTO session_notes (id, session_id, user_id, content, visibility)"
            f" VALUES (gen_random_uuid(), '{SESSIONS['A']}', '{DANA}',"
            " 'Written as a player.', 'mine')"
        )

    async def after(conn):
        return {
            "content": await conn.scalar(
                text(
                    "SELECT content FROM session_notes "
                    "WHERE session_id = :s AND user_id = :u"
                ),
                {"s": SESSIONS["A"], "u": DANA},
            )
        }

    got = await _in_scratch_schema(
        engine, _upgrade, add_danas_own_note, _downgrade, after=after
    )

    assert got["content"].startswith("Written as a player.\n\n— GMs only\n")
    assert DANA_PRIVATE in got["content"]
    assert TOMAS_PRIVATE in got["content"]


async def test_up_down_up_keeps_every_text(engine):
    async def after(conn):
        notes = await _notes(conn)
        return {"contents": [n["content"] for n in notes.values()]}

    got = await _in_scratch_schema(engine, _upgrade, _downgrade, _upgrade, after=after)

    everything = "\n".join(got["contents"])
    for written in EVERY_TEXT:
        assert written in everything
