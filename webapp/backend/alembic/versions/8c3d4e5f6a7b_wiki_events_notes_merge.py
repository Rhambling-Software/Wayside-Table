"""Wiki events, personal notes, the NPC tracker fold, and the "decided in"
footnote (lane 8 PR 2b, #734; IS-051, IS-060, IS-105, D1, D197, D219).

* **``wiki_events``** — one row per thing that happened to a page (made,
  saved, deleted, put back, widened, renamed, merged), read filtered per
  reader by ``app.services.wiki_feed`` for Recent changes and the front
  page's "Recently revealed or updated" (D60). Written going forward only;
  there is nothing to backfill an existing page's history *from* (History
  itself, ``lore_entry_versions``, already exists and is a different feed).
* **``lore_personal_notes``** — a player's own notes on a page (IS-105),
  read by the writer and every GM (D197).
* **The NPC tracker fold (D1).** Every ``npcs`` row with no People page of
  the same name gets one, carrying its description as the page's body and its
  ``npc_appearances`` as ``lore_session_appearances``. ``npcs`` and
  ``npc_appearances`` are left in place, unread by the wiki: the routes, the
  table and the export keys that still use them are dropped a release later
  (PR 9's migration), so a self-hoster mid-upgrade always has one working copy
  of this data.
* **The "decided in" footnote (IS-147, D219).** Every post already made canon
  (``discussion_posts.canon_lore_entry_id``) gets a ``[^decided-in-<post
  id>]: post:<id>`` footnote appended to the article it became, so the page
  can show "Decided in" without a reader having to have made it after this
  release. Idempotent: a post whose footnote is already there (a second run)
  is skipped.

**Downgrade** drops ``wiki_events`` and ``lore_personal_notes``. The NPC fold
and the decided-in footnotes are left as ordinary wiki content — a page made
by the fold reads exactly like one a GM wrote by hand, and the footnote is
prose the old page already knew how to keep. Removing this migration is not
expected to make either disappear.

Revision ID: 8c3d4e5f6a7b
Revises: 8d4e5f6a7b8c
Create Date: 2026-09-27

"""

from __future__ import annotations

import logging

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "8c3d4e5f6a7b"
down_revision = "8d4e5f6a7b8c"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

WIKI_EVENT_KINDS = (
    "created",
    "updated",
    "deleted",
    "restored",
    "revealed",
    "renamed",
    "merged",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# ── The data step ────────────────────────────────────────────────────────────


def fold_npcs(bind) -> dict[str, int]:
    """D1: a People page for every tracker NPC with no page of that name."""
    counts = {"pages": 0, "appearances": 0}
    npcs = bind.execute(
        text(
            "SELECT n.id, n.campaign_id, n.name, n.pronouns, n.description, "
            "n.created_by, n.created_at FROM npcs n WHERE NOT EXISTS ("
            "  SELECT 1 FROM lore_entries e WHERE e.campaign_id = n.campaign_id "
            "  AND e.entry_type = 'npc' "
            "  AND lower(trim(e.title)) = lower(trim(n.name)))"
        )
    ).all()
    made: dict = {}
    for n in npcs:
        row = bind.execute(
            text(
                "INSERT INTO lore_entries (id, campaign_id, entry_type, title, "
                "pronouns, body, audience_kind, created_by, created_at, "
                "updated_at, version_id) "
                "VALUES (gen_random_uuid(), :campaign_id, 'npc', :title, "
                ":pronouns, :body, 'table', :created_by, :created_at, "
                ":created_at, gen_random_uuid()) RETURNING id"
            ),
            {
                "campaign_id": n.campaign_id,
                "title": n.name,
                "pronouns": n.pronouns,
                "body": n.description or "",
                "created_by": n.created_by,
                "created_at": n.created_at,
            },
        ).first()
        made[n.id] = row.id
        counts["pages"] += 1

    if made:
        for npc_id, entry_id in made.items():
            counts["appearances"] += bind.execute(
                text(
                    "INSERT INTO lore_session_appearances "
                    "(lore_entry_id, session_id, created_at) "
                    "SELECT :entry_id, a.session_id, a.created_at "
                    "FROM npc_appearances a WHERE a.npc_id = :npc_id "
                    "AND NOT EXISTS (SELECT 1 FROM lore_session_appearances x "
                    "WHERE x.lore_entry_id = :entry_id "
                    "AND x.session_id = a.session_id)"
                ),
                {"entry_id": entry_id, "npc_id": npc_id},
            ).rowcount
    return counts


def backfill_decided_in(bind) -> int:
    """IS-147/D219: a ``post:`` footnote on every post already made canon."""
    posts = bind.execute(
        text(
            "SELECT id, canon_lore_entry_id FROM discussion_posts "
            "WHERE canon_lore_entry_id IS NOT NULL"
        )
    ).all()
    count = 0
    for p in posts:
        label = f"decided-in-{p.id}"
        marker = f"post:{p.id}"
        row = bind.execute(
            text("SELECT body FROM lore_entries WHERE id = :id"),
            {"id": p.canon_lore_entry_id},
        ).first()
        if row is None or marker in (row.body or ""):
            continue
        new_body = (row.body or "").rstrip("\n")
        new_body = (
            f"{new_body}\n\n[^{label}]: {marker}\n"
            if new_body
            else (f"[^{label}]: {marker}\n")
        )
        bind.execute(
            text("UPDATE lore_entries SET body = :b WHERE id = :id"),
            {"b": new_body, "id": p.canon_lore_entry_id},
        )
        count += 1
    return count


# ── Schema ───────────────────────────────────────────────────────────────────


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS wiki_events (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            kind          TEXT NOT NULL,
            lore_entry_id UUID NOT NULL REFERENCES lore_entries (id) ON DELETE CASCADE,
            version_id    UUID REFERENCES lore_entry_versions (id) ON DELETE SET NULL,
            actor_id      UUID REFERENCES users (id) ON DELETE SET NULL,
            session_id    UUID REFERENCES sessions (id) ON DELETE SET NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_wiki_events_kind CHECK ({_in("kind", WIKI_EVENT_KINDS)})
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wiki_events_campaign_id ON wiki_events (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wiki_events_lore_entry_id "
        "ON wiki_events (lore_entry_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wiki_events_campaign_created "
        "ON wiki_events (campaign_id, created_at)"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_personal_notes (
            id            UUID PRIMARY KEY,
            user_id       UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            lore_entry_id UUID NOT NULL REFERENCES lore_entries (id) ON DELETE CASCADE,
            body          TEXT NOT NULL DEFAULT '',
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_lore_personal_notes_user_entry UNIQUE (user_id, lore_entry_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_personal_notes_lore_entry_id "
        "ON lore_personal_notes (lore_entry_id)"
    )

    npc_counts = fold_npcs(op.get_bind())
    log.info("8c3d4e5f6a7b NPC tracker fold: %s", npc_counts)
    canon_count = backfill_decided_in(op.get_bind())
    log.info("8c3d4e5f6a7b decided-in backfill: %d post(s)", canon_count)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS lore_personal_notes")
    op.execute("DROP TABLE IF EXISTS wiki_events")
