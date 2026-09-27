"""quests as pages (lane 8 PR 4, #734, §3.7)

Three additive tables:

* **``quest_details``** — one row per quest page (a
  :class:`~app.models.lore_entry.LoreEntry` of kind ``quest``): status, which
  arc it belongs to, whether it is a main or side quest, who gave it, the
  reward, the sessions it started and ended in, and (D196) who posted it when
  it was made from a confirmed rumour that had no quest yet.
* **``quest_objectives``** — one row per line of a quest's objectives, each
  with its own audience (a hidden objective is a GM-only one, IS-100).
* **``quest_objective_audience_people``** — the named people of a ``chosen``
  objective audience, the same ``PeopleTable`` shape every other audience uses.

**The move**, one-to-one (#593), run in-process against every existing
``plot_threads`` row:

* ``title`` → the page's title
* ``notes`` → a ``:::gm`` block at the top of the body (as lane 8 PR 1 moved
  ``gm_notes``): the GM's private truth stays private
* ``player_summary`` → the page's ``summary`` *and* the rest of the body
* ``status`` → ``quest_details.status`` (the same ``queststatus`` enum)
* ``player_visible`` → the page's audience: ``table`` when true, ``gm`` when
  false — D166's "who sees the page", not a new idea
* ``introduced_session_id`` / ``resolved_session_id`` → ``started_session_id``
  / ``ended_session_id``
* ``linked_lore_entry_id`` → a ``lore_relationships`` row labelled "concerns"
* ``discussion_threads.plot_thread_id = <old id>`` →
  ``discussion_threads.lore_entry_id = <new page>, plot_thread_id = NULL``,
  **in one UPDATE** — ``ck_discussion_threads_about`` allows at most one of
  ``session_id``, ``lore_entry_id`` and ``plot_thread_id`` non-null, so setting
  one and clearing the other must happen in the same statement.

``plot_threads`` is left in place, unread by the wiki from this release on —
the same shape lane 8 PR 2b used for the NPC tracker's old tables — and is
dropped a release later by PR 9's clean-up migration.

**Downgrade** drops the three new tables. It does not delete the migrated
quest pages, revert their audience, or point rumour threads back at
``plot_threads``: like PR 2b's NPC fold and "decided in" backfill, the fold is
one-way, and the pages it made read like ordinary wiki content a GM wrote by
hand. Removing this migration is not expected to make them disappear, and the
original ``plot_threads`` rows this migration only *read* are untouched
either way.

Revision ID: 8f6a7b8c9d0e
Revises: 8e5f6a7b8c9d
Create Date: 2026-09-27

"""

from __future__ import annotations

import logging
import re

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "8f6a7b8c9d0e"
down_revision = "8e5f6a7b8c9d"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

#: A marker line: ``:::`` after optional spaces or tabs — mirrors
#: ``app.services.wiki_text.MARKER_LIKE`` closely enough to escape one, without
#: importing app code into a migration (house rule).
_MARKER_LIKE = re.compile(r"^([ \t]*)(\\*:::.*)$", re.MULTILINE)


def _escape_markers(value: str) -> str:
    """*value* with every marker-shaped line prefixed by one more backslash,
    so quest notes can never open or close a block by accident."""
    return _MARKER_LIKE.sub(r"\1\\\2", value)


def _quest_body(notes: str | None, player_summary: str | None) -> str:
    """A ``:::gm`` block from *notes* (if any) followed by *player_summary*,
    the same shape ``wiki_text.compose_legacy`` gives an old page's boxes."""
    parts: list[str] = []
    notes = (notes or "").strip("\n")
    if notes.strip():
        parts.append(f":::gm\n{_escape_markers(notes)}\n:::")
    summary = (player_summary or "").strip("\n")
    if summary.strip():
        parts.append(summary)
    return "\n\n".join(parts)


def migrate_quests(bind) -> dict[str, int]:
    """Every ``plot_threads`` row becomes a quest page. Returns counts for the
    migration log."""
    counts = {"pages": 0, "relationships": 0, "rumours_repointed": 0}
    threads = bind.execute(
        text(
            "SELECT id, campaign_id, title, notes, status, player_visible, "
            "player_summary, introduced_session_id, resolved_session_id, "
            "linked_lore_entry_id, created_at, updated_at "
            "FROM plot_threads"
        )
    ).all()

    for t in threads:
        body = _quest_body(t.notes, t.player_summary)
        audience_kind = "table" if t.player_visible else "gm"
        row = bind.execute(
            text(
                "INSERT INTO lore_entries (id, campaign_id, entry_type, title, "
                "body, summary, audience_kind, created_at, updated_at, version_id) "
                "VALUES (gen_random_uuid(), :campaign_id, 'quest', :title, :body, "
                ":summary, :audience_kind, :created_at, :updated_at, "
                "gen_random_uuid()) RETURNING id"
            ),
            {
                "campaign_id": t.campaign_id,
                "title": t.title,
                "body": body,
                "summary": t.player_summary,
                "audience_kind": audience_kind,
                "created_at": t.created_at,
                "updated_at": t.updated_at,
            },
        ).first()
        new_id = row.id
        counts["pages"] += 1

        bind.execute(
            text(
                "INSERT INTO quest_details (lore_entry_id, status, "
                "started_session_id, ended_session_id) "
                "VALUES (:id, :status, :started, :ended)"
            ),
            {
                "id": new_id,
                "status": t.status,
                "started": t.introduced_session_id,
                "ended": t.resolved_session_id,
            },
        )

        if t.linked_lore_entry_id is not None:
            counts["relationships"] += bind.execute(
                text(
                    "INSERT INTO lore_relationships (id, campaign_id, "
                    "from_entry_id, to_entry_id, relation_label, audience_kind, "
                    "created_at) "
                    "VALUES (gen_random_uuid(), :campaign_id, :from_id, :to_id, "
                    "'concerns', :audience_kind, now()) "
                    "ON CONFLICT DO NOTHING"
                ),
                {
                    "campaign_id": t.campaign_id,
                    "from_id": new_id,
                    "to_id": t.linked_lore_entry_id,
                    "audience_kind": audience_kind,
                },
            ).rowcount

        # One UPDATE: ck_discussion_threads_about allows at most one of
        # session_id / lore_entry_id / plot_thread_id, so the old and new
        # "about" columns must change together.
        counts["rumours_repointed"] += bind.execute(
            text(
                "UPDATE discussion_threads SET lore_entry_id = :new_id, "
                "plot_thread_id = NULL WHERE plot_thread_id = :old_id"
            ),
            {"new_id": new_id, "old_id": t.id},
        ).rowcount

    return counts


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS quest_details (
            lore_entry_id      UUID PRIMARY KEY
                                REFERENCES lore_entries (id) ON DELETE CASCADE,
            status             queststatus NOT NULL DEFAULT 'active',
            arc_id             UUID REFERENCES campaign_arcs (id) ON DELETE SET NULL,
            main               BOOLEAN NOT NULL DEFAULT false,
            giver_entry_id     UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            giver_note         TEXT,
            reward             TEXT,
            started_session_id UUID REFERENCES sessions (id) ON DELETE SET NULL,
            ended_session_id   UUID REFERENCES sessions (id) ON DELETE SET NULL,
            posted_by_user_id  UUID REFERENCES users (id) ON DELETE SET NULL
        )
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS quest_objectives (
            id              UUID PRIMARY KEY,
            lore_entry_id   UUID NOT NULL
                            REFERENCES quest_details (lore_entry_id) ON DELETE CASCADE,
            position        INTEGER NOT NULL DEFAULT 0,
            text            TEXT NOT NULL,
            done_session_id UUID REFERENCES sessions (id) ON DELETE SET NULL,
            note            TEXT,
            audience_kind   TEXT NOT NULL DEFAULT 'table',
            audience_user_id UUID REFERENCES users (id) ON DELETE SET NULL,
            CONSTRAINT ck_quest_objectives_audience_kind
                CHECK (audience_kind IN ('table', 'party', 'mine', 'chosen', 'gm'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_quest_objectives_lore_entry_id "
        "ON quest_objectives (lore_entry_id)"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS quest_objective_audience_people (
            id            UUID PRIMARY KEY,
            objective_id  UUID NOT NULL
                          REFERENCES quest_objectives (id) ON DELETE CASCADE,
            user_id       UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id  UUID REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_quest_objective_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_quest_objective_audience_people_objective_id "
        "ON quest_objective_audience_people (objective_id)"
    )

    counts = migrate_quests(op.get_bind())
    log.info("8f6a7b8c9d0e quests as pages: %s", counts)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS quest_objective_audience_people")
    op.execute("DROP TABLE IF EXISTS quest_objectives")
    op.execute("DROP TABLE IF EXISTS quest_details")
