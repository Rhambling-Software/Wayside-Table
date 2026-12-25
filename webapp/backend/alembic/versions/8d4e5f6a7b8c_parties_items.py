"""The party, items, reputation and downtime (lane 8 PR 3, #734; IS-107 to
IS-122, IS-088, IS-116, IS-206, IS-218 to IS-221; D168, D198, D12)

* **``parties``** — a campaign's parties; one is its **main** party ("The
  party"), made here for every campaign (D168: "the party" always names one).
* **``party_members``** — membership over time: a character (or a page: a
  companion, a hireling) joined at a session and, once ``left_at`` is set,
  left at one, with why.
* **The ``party`` audience names a party**: ``audience_party_id`` on
  discussion threads and posts, pages and relationships. NULL is the main
  party; every existing ``party`` row is given the main party's id, so a
  later second party never changes what it meant.
* **Items** (IS-119 to IS-121): a ledger line's holder is the pool, a
  character, or an NPC's or a place's page; it may link its own page; and
  ``loot_custody`` records who has had it.
* **Unidentified** (IS-122): ``lore_entries.player_title`` and
  ``identified_at``.
* **XP and gold by character** (D198): ``character_id`` and ``party_id`` on
  both, and ``deleted_at`` (D12: removing one is undone, not confirmed).
* **``reputation_changes``** (IS-088) and **``downtime_entries``** (IS-218).

**Data.** Per campaign:

1. The main party is made (unless one exists).
2. Every character is placed in it, joined at the first session it was
   played in — a session its player attended, where the session's pin names
   it or, with no pin, it is the player's active character. An inactive
   character has left, at the last session it was played in: ``swapped`` if
   its player has an active character now, else ``left``. A character with a
   membership already is left alone.
3. Every ``party`` audience is given the main party's id.
4. Every loot line, XP award and gold movement that names a player is given
   the character that player was playing at the row's session (its pin, else
   their active character, else their first). A line whose player has no
   character stays in the pool, with the player kept in ``holder_user_id``;
   an award or a movement keeps the player and no character.
5. Every loot line gets a "found" custody row, at its session and time, to
   whoever holds it.

Everything is idempotent: a re-run adds nothing twice. :func:`backfill`
returns what it did, which the run logs.

**Downgrade** drops the new tables and columns. What the older schema has no
place for goes the safe way: a thread, post, page or relationship shown to a
party other than the main one becomes the GMs' (the old ``party`` meant
anyone with an active character); an unidentified item's page becomes the
GMs' (the old schema has no name to show players instead of its title); a
removed XP award or gold movement is deleted (the old schema has no removal
to undo, and would count it). Parties, membership, custody, reputation and
downtime are lost; the ledger keeps its per-player columns, which were
written alongside all along.

Revision ID: 8d4e5f6a7b8c
Revises: 8b2c3d4e5f6a
Create Date: 2026-09-27

"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "8d4e5f6a7b8c"
down_revision = "8b2c3d4e5f6a"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

#: ``app.models.party``'s lists (a test holds them equal).
MEMBER_ROLES = ("member", "companion", "hireling", "mount", "vehicle")
JOIN_REASONS = ("joined", "swapped")
LEAVE_REASONS = ("left", "retired", "died", "captured", "swapped")
HOLDER_KINDS = ("pool", "character", "npc", "place")
CUSTODY_EVENTS = ("found", "given", "taken", "sold", "lost")
DOWNTIME_STATUSES = ("pending", "approved")
REPUTATION_AUDIENCES = ("table", "party", "gm")
MAIN_PARTY_NAME = "The party"

#: The tables whose audience can be ``party``.
AUDIENCE_TABLES = (
    "discussion_threads",
    "discussion_posts",
    "lore_entries",
    "lore_relationships",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# ── The data step ────────────────────────────────────────────────────────────


def backfill(bind) -> dict[str, int]:
    """Steps 1 to 5 of the module docstring, for every campaign."""
    counts = {
        "parties": 0,
        "members": 0,
        "left": 0,
        "audiences": 0,
        "loot": 0,
        "loot_in_pool": 0,
        "xp": 0,
        "gold": 0,
        "unplaced": 0,
        "custody": 0,
    }
    now = datetime.now(timezone.utc)

    # 1. The main parties.
    counts["parties"] = bind.execute(
        text(
            "INSERT INTO parties (id, campaign_id, name, is_main, created_at) "
            "SELECT gen_random_uuid(), c.id, :name, true, c.created_at "
            "FROM campaigns c WHERE NOT EXISTS ("
            "  SELECT 1 FROM parties p WHERE p.campaign_id = c.id AND p.is_main)"
        ),
        {"name": MAIN_PARTY_NAME},
    ).rowcount
    main = dict(
        bind.execute(text("SELECT campaign_id, id FROM parties WHERE is_main")).all()
    )

    # What each player played, and when.
    sessions = bind.execute(
        text(
            "SELECT id, campaign_id, COALESCE(started_at, confirmed_time, "
            "created_at) AS at, number FROM sessions "
            "WHERE status <> 'cancelled' ORDER BY 3, number"
        )
    ).all()
    at = {s.id: s.at for s in sessions}
    attended = {
        (r.session_id, r.user_id)
        for r in bind.execute(
            text("SELECT session_id, user_id FROM session_attendance WHERE attended")
        )
    }
    pins = {
        (r.session_id, r.user_id): r.character_id
        for r in bind.execute(
            text(
                "SELECT session_id, user_id, character_id "
                "FROM session_character_overrides"
            )
        )
    }
    characters = bind.execute(
        text(
            "SELECT id, campaign_id, user_id, is_active, position, created_at "
            "FROM campaign_characters ORDER BY campaign_id, user_id, position, "
            "created_at"
        )
    ).all()
    by_player: dict[tuple, list] = {}
    for c in characters:
        by_player.setdefault((c.campaign_id, c.user_id), []).append(c)
    placed = {
        r.character_id
        for r in bind.execute(
            text(
                "SELECT DISTINCT character_id FROM party_members "
                "WHERE character_id IS NOT NULL"
            )
        )
    }

    def played(character) -> list:
        out = []
        for s in sessions:
            if s.campaign_id != character.campaign_id:
                continue
            key = (s.id, character.user_id)
            if key not in attended:
                continue
            pinned = pins.get(key)
            if pinned == character.id or (pinned is None and character.is_active):
                out.append(s.id)
        return out

    # 2. Membership.
    rows = []
    for c in characters:
        party = main.get(c.campaign_id)
        if party is None or c.id in placed:
            continue
        spans = played(c)
        joined = spans[0] if spans else None
        row = {
            "id": uuid.uuid4(),
            "p": party,
            "c": c.id,
            "js": joined,
            "ja": at.get(joined) or c.created_at,
            "ls": None,
            "la": None,
            "lr": None,
        }
        if not c.is_active:
            last = spans[-1] if spans else None
            has_active = any(o.is_active for o in by_player[(c.campaign_id, c.user_id)])
            row.update(
                ls=last,
                la=at.get(last) or now,
                lr="swapped" if has_active else "left",
            )
            counts["left"] += 1
        rows.append(row)
    if rows:
        bind.execute(
            text(
                "INSERT INTO party_members (id, party_id, character_id, role, "
                "joined_session_id, joined_at, joined_reason, left_session_id, "
                "left_at, left_reason, created_at) VALUES (:id, :p, :c, "
                "'member', :js, :ja, 'joined', :ls, :la, :lr, now())"
            ),
            rows,
        )
    counts["members"] = len(rows)

    # 3. "The party" is the main party, by id.
    for table in ("discussion_threads", "lore_entries", "lore_relationships"):
        counts["audiences"] += bind.execute(
            text(
                f"UPDATE {table} t SET audience_party_id = p.id FROM parties p "
                "WHERE p.campaign_id = t.campaign_id AND p.is_main "
                "AND t.audience_kind = 'party' AND t.audience_party_id IS NULL"
            )
        ).rowcount
    counts["audiences"] += bind.execute(
        text(
            "UPDATE discussion_posts d SET audience_party_id = p.id "
            "FROM discussion_threads t, parties p "
            "WHERE t.id = d.thread_id AND p.campaign_id = t.campaign_id "
            "AND p.is_main AND d.audience_kind = 'party' "
            "AND d.audience_party_id IS NULL"
        )
    ).rowcount

    # 4. Loot, XP and gold, by character.
    def character_for(campaign_id, user_id, session_id):
        own = by_player.get((campaign_id, user_id)) or []
        if not own:
            return None
        pinned = pins.get((session_id, user_id)) if session_id else None
        if pinned is not None and any(o.id == pinned for o in own):
            return pinned
        active = next((o for o in own if o.is_active), None)
        return (active or own[0]).id

    loot_updates, pool = [], 0
    for r in bind.execute(
        text(
            "SELECT id, campaign_id, session_id, holder_user_id FROM loot_entries "
            "WHERE holder_user_id IS NOT NULL AND holder_character_id IS NULL "
            "AND holder_kind = 'pool'"
        )
    ):
        character = character_for(r.campaign_id, r.holder_user_id, r.session_id)
        if character is None:
            pool += 1
            continue
        loot_updates.append({"i": r.id, "c": character})
    if loot_updates:
        bind.execute(
            text(
                "UPDATE loot_entries SET holder_kind = 'character', "
                "holder_character_id = :c WHERE id = :i"
            ),
            loot_updates,
        )
    counts["loot"], counts["loot_in_pool"] = len(loot_updates), pool

    for table, key in (("xp_awards", "xp"), ("gold_ledger_entries", "gold")):
        updates = []
        for r in bind.execute(
            text(
                f"SELECT id, campaign_id, session_id, member_user_id FROM {table} "
                "WHERE member_user_id IS NOT NULL AND character_id IS NULL"
            )
        ):
            character = character_for(r.campaign_id, r.member_user_id, r.session_id)
            if character is None:
                counts["unplaced"] += 1
                continue
            updates.append({"i": r.id, "c": character})
        if updates:
            bind.execute(
                text(f"UPDATE {table} SET character_id = :c WHERE id = :i"), updates
            )
        counts[key] = len(updates)

    # 5. Who has had it: every line was found, by whoever holds it.
    counts["custody"] = bind.execute(
        text(
            "INSERT INTO loot_custody (id, campaign_id, loot_entry_id, event, "
            "to_kind, to_character_id, to_entry_id, session_id, created_by_id, "
            "created_at) SELECT gen_random_uuid(), l.campaign_id, l.id, 'found', "
            "l.holder_kind, l.holder_character_id, l.holder_entry_id, "
            "l.session_id, l.created_by_id, l.created_at FROM loot_entries l "
            "WHERE NOT EXISTS (SELECT 1 FROM loot_custody k "
            "WHERE k.loot_entry_id = l.id)"
        )
    ).rowcount
    return counts


# ── Schema ───────────────────────────────────────────────────────────────────


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS parties (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            name          TEXT NOT NULL,
            lore_entry_id UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            home_entry_id UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            is_main       BOOLEAN NOT NULL DEFAULT false,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_parties_campaign_id ON parties (campaign_id)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_parties_one_main "
        "ON parties (campaign_id) WHERE is_main"
    )
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS party_members (
            id                UUID PRIMARY KEY,
            party_id          UUID NOT NULL REFERENCES parties (id) ON DELETE CASCADE,
            character_id      UUID
                              REFERENCES campaign_characters (id) ON DELETE CASCADE,
            lore_entry_id     UUID REFERENCES lore_entries (id) ON DELETE CASCADE,
            role              TEXT NOT NULL DEFAULT 'member',
            joined_session_id UUID REFERENCES sessions (id) ON DELETE SET NULL,
            joined_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            joined_reason     TEXT NOT NULL DEFAULT 'joined',
            left_session_id   UUID REFERENCES sessions (id) ON DELETE SET NULL,
            left_at           TIMESTAMPTZ,
            left_reason       TEXT,
            place_entry_id    UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            of_character_id   UUID
                              REFERENCES campaign_characters (id) ON DELETE SET NULL,
            note              TEXT,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_party_members_who
                CHECK (num_nonnulls(character_id, lore_entry_id) = 1),
            CONSTRAINT ck_party_members_role CHECK ({_in("role", MEMBER_ROLES)}),
            CONSTRAINT ck_party_members_joined_reason
                CHECK ({_in("joined_reason", JOIN_REASONS)}),
            CONSTRAINT ck_party_members_left_reason
                CHECK (left_reason IS NULL OR {_in("left_reason", LEAVE_REASONS)})
        )
        """
    )
    for column in ("party_id", "character_id", "lore_entry_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_party_members_{column} "
            f"ON party_members ({column})"
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_party_members_current_character "
        "ON party_members (character_id) "
        "WHERE left_at IS NULL AND character_id IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_party_members_current_entry "
        "ON party_members (lore_entry_id) "
        "WHERE left_at IS NULL AND lore_entry_id IS NOT NULL"
    )

    # "The party" names one.
    for table in AUDIENCE_TABLES:
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS audience_party_id UUID"
        )
    for table in ("discussion_threads", "discussion_posts", "lore_relationships"):
        op.execute(
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "
            f"{table}_audience_party_id_fkey"
        )
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_audience_party_id_fkey "
            "FOREIGN KEY (audience_party_id) REFERENCES parties (id)"
        )
    op.execute(
        "ALTER TABLE lore_entries DROP CONSTRAINT IF EXISTS "
        "fk_lore_entries_audience_party_id"
    )
    op.execute(
        "ALTER TABLE lore_entries ADD CONSTRAINT fk_lore_entries_audience_party_id "
        "FOREIGN KEY (audience_party_id) REFERENCES parties (id)"
    )

    # Unidentified.
    op.execute(
        "ALTER TABLE lore_entries "
        "ADD COLUMN IF NOT EXISTS player_title TEXT, "
        "ADD COLUMN IF NOT EXISTS identified_at TIMESTAMPTZ"
    )

    # Items: holders, a page, a party.
    op.execute(
        "ALTER TABLE loot_entries "
        "ADD COLUMN IF NOT EXISTS holder_kind TEXT NOT NULL DEFAULT 'pool', "
        "ADD COLUMN IF NOT EXISTS holder_character_id UUID "
        "REFERENCES campaign_characters (id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS holder_entry_id UUID "
        "REFERENCES lore_entries (id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS party_id UUID "
        "REFERENCES parties (id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS lore_entry_id UUID "
        "REFERENCES lore_entries (id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE loot_entries DROP CONSTRAINT IF EXISTS ck_loot_entries_holder_kind"
    )
    op.execute(
        "ALTER TABLE loot_entries ADD CONSTRAINT ck_loot_entries_holder_kind "
        f"CHECK ({_in('holder_kind', HOLDER_KINDS)})"
    )

    # XP and gold, by character, removed with an undo.
    for table in ("xp_awards", "gold_ledger_entries"):
        op.execute(
            f"ALTER TABLE {table} "
            "ADD COLUMN IF NOT EXISTS character_id UUID "
            "REFERENCES campaign_characters (id) ON DELETE SET NULL, "
            "ADD COLUMN IF NOT EXISTS party_id UUID "
            "REFERENCES parties (id) ON DELETE SET NULL, "
            "ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ"
        )

    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS loot_custody (
            id                UUID PRIMARY KEY,
            campaign_id       UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            loot_entry_id     UUID REFERENCES loot_entries (id) ON DELETE CASCADE,
            lore_entry_id     UUID REFERENCES lore_entries (id) ON DELETE CASCADE,
            event             TEXT NOT NULL,
            from_kind         TEXT,
            from_character_id UUID
                              REFERENCES campaign_characters (id) ON DELETE SET NULL,
            from_entry_id     UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            to_kind           TEXT,
            to_character_id   UUID
                              REFERENCES campaign_characters (id) ON DELETE SET NULL,
            to_entry_id       UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            session_id        UUID REFERENCES sessions (id) ON DELETE SET NULL,
            note              TEXT,
            created_by_id     UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_loot_custody_what
                CHECK (num_nonnulls(loot_entry_id, lore_entry_id) = 1),
            CONSTRAINT ck_loot_custody_event CHECK ({_in("event", CUSTODY_EVENTS)}),
            CONSTRAINT ck_loot_custody_from_kind
                CHECK (from_kind IS NULL OR {_in("from_kind", HOLDER_KINDS)}),
            CONSTRAINT ck_loot_custody_to_kind
                CHECK (to_kind IS NULL OR {_in("to_kind", HOLDER_KINDS)})
        )
        """
    )
    for column in ("loot_entry_id", "lore_entry_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_loot_custody_{column} "
            f"ON loot_custody ({column})"
        )

    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS reputation_changes (
            id                UUID PRIMARY KEY,
            campaign_id       UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            party_id          UUID NOT NULL REFERENCES parties (id) ON DELETE CASCADE,
            org_entry_id      UUID NOT NULL
                              REFERENCES lore_entries (id) ON DELETE CASCADE,
            level_position    INTEGER NOT NULL,
            session_id        UUID REFERENCES sessions (id) ON DELETE SET NULL,
            note              TEXT,
            audience_kind     TEXT NOT NULL DEFAULT 'table',
            audience_party_id UUID REFERENCES parties (id),
            created_by_id     UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at        TIMESTAMPTZ,
            CONSTRAINT ck_reputation_changes_level CHECK (level_position >= 1),
            CONSTRAINT ck_reputation_changes_audience_kind
                CHECK ({_in("audience_kind", REPUTATION_AUDIENCES)})
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_reputation_changes_campaign_id "
        "ON reputation_changes (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_reputation_changes_party_org "
        "ON reputation_changes (party_id, org_entry_id)"
    )

    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS downtime_entries (
            id           UUID PRIMARY KEY,
            campaign_id  UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            character_id UUID NOT NULL
                         REFERENCES campaign_characters (id) ON DELETE CASCADE,
            session_id   UUID REFERENCES sessions (id) ON DELETE SET NULL,
            activity     TEXT NOT NULL,
            days         INTEGER NOT NULL,
            note         TEXT,
            status       TEXT NOT NULL DEFAULT 'pending',
            approved_by  UUID REFERENCES users (id) ON DELETE SET NULL,
            approved_at  TIMESTAMPTZ,
            created_by   UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at   TIMESTAMPTZ,
            CONSTRAINT ck_downtime_entries_days CHECK (days >= 0),
            CONSTRAINT ck_downtime_entries_status
                CHECK ({_in("status", DOWNTIME_STATUSES)})
        )
        """
    )
    for column in ("campaign_id", "character_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_downtime_entries_{column} "
            f"ON downtime_entries ({column})"
        )

    counts = backfill(op.get_bind())
    log.info("8d4e5f6a7b8c backfill: %s", counts)


def downgrade() -> None:
    # A party other than the main one means nothing to the old schema, where
    # "party" is anyone with an active character: the GMs', never wider.
    for table in ("discussion_threads", "lore_entries", "lore_relationships"):
        op.execute(
            f"UPDATE {table} t SET audience_kind = 'gm' FROM parties p "
            "WHERE p.id = t.audience_party_id AND NOT p.is_main "
            "AND t.audience_kind = 'party'"
        )
    op.execute(
        "UPDATE discussion_posts d SET audience_kind = 'gm' FROM parties p "
        "WHERE p.id = d.audience_party_id AND NOT p.is_main "
        "AND d.audience_kind = 'party'"
    )
    # An unidentified item's true name has nowhere to hide: the GMs'.
    op.execute(
        "UPDATE lore_entries SET audience_kind = 'gm' "
        "WHERE player_title IS NOT NULL AND identified_at IS NULL"
    )
    # A removed award or movement has no undo in the old schema, which would
    # count it.
    op.execute("DELETE FROM xp_awards WHERE deleted_at IS NOT NULL")
    op.execute("DELETE FROM gold_ledger_entries WHERE deleted_at IS NOT NULL")

    op.execute("DROP TABLE IF EXISTS downtime_entries")
    op.execute("DROP TABLE IF EXISTS reputation_changes")
    op.execute("DROP TABLE IF EXISTS loot_custody")
    for table in ("xp_awards", "gold_ledger_entries"):
        op.execute(
            f"ALTER TABLE {table} "
            "DROP COLUMN IF EXISTS deleted_at, "
            "DROP COLUMN IF EXISTS party_id, "
            "DROP COLUMN IF EXISTS character_id"
        )
    op.execute(
        "ALTER TABLE loot_entries "
        "DROP CONSTRAINT IF EXISTS ck_loot_entries_holder_kind, "
        "DROP COLUMN IF EXISTS lore_entry_id, "
        "DROP COLUMN IF EXISTS party_id, "
        "DROP COLUMN IF EXISTS holder_entry_id, "
        "DROP COLUMN IF EXISTS holder_character_id, "
        "DROP COLUMN IF EXISTS holder_kind"
    )
    op.execute(
        "ALTER TABLE lore_entries "
        "DROP COLUMN IF EXISTS identified_at, "
        "DROP COLUMN IF EXISTS player_title"
    )
    for table in AUDIENCE_TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS audience_party_id")
    # shelf_reveals.audience_party_id is lane 8 PR 5's (8a7b8c9d0e1f, after
    # this one): not in AUDIENCE_TABLES because a real deploy downgrades PR 5
    # first, dropping it before ever reaching this migration. The test suite
    # builds its schema with create_all, though — the *final* shape, PR 5's
    # column included — and calls this downgrade in isolation, so it must
    # tolerate a column no upgrade of *this* migration ever created.
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS audience_party_id")
    # atlases/maps/map_markers/trail_stops are lane 8 PR 6's (8b8c9d0e1f2a,
    # after this one): a real deploy downgrades PR 6 before ever reaching this
    # migration, at which point none of these tables exist. The test suite's
    # create_all schema has them, though (the same reasoning as the
    # shelf_reveals column above), so every one of PR 6's foreign keys onto
    # ``parties`` has to be gone before ``parties`` itself can go.
    op.execute("DROP TABLE IF EXISTS trail_stops")
    op.execute("DROP TABLE IF EXISTS map_links")
    op.execute(
        "ALTER TABLE IF EXISTS maps DROP CONSTRAINT IF EXISTS fk_maps_parent_marker_id"
    )
    op.execute("DROP TABLE IF EXISTS map_marker_audience_people")
    op.execute("DROP TABLE IF EXISTS map_markers")
    op.execute("DROP TABLE IF EXISTS map_audience_people")
    op.execute(
        "ALTER TABLE IF EXISTS atlases DROP CONSTRAINT IF EXISTS fk_atlases_root_map_id"
    )
    op.execute("DROP TABLE IF EXISTS maps")
    op.execute("DROP TABLE IF EXISTS atlas_audience_people")
    op.execute("DROP TABLE IF EXISTS atlases")
    op.execute("DROP TABLE IF EXISTS party_members")
    op.execute("DROP TABLE IF EXISTS parties")
