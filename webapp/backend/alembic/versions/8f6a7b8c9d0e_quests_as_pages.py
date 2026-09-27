"""quests as pages (lane 8 PR 4, #734, §3.7)

Three additive tables:

* **``quest_details``** — one row per quest page (a
  :class:`~app.models.lore_entry.LoreEntry` of kind ``quest``): status, which
  arc it belongs to, whether it is a main or side quest, who gave it, the
  reward, the sessions it started and ended in, and (D196) who posted it when
  it was made from a confirmed rumour that had no quest yet.
  ``legacy_plot_thread_id`` names the ``plot_threads`` row a migrated page
  came from (``NULL`` for one made afterwards, by hand or by "Make it a
  quest"). No FK — ``plot_threads`` outlives this migration, but nothing here
  needs the database to enforce that the row it names is still there; it
  exists so this migration's own :func:`migrate_quests` can tell "already
  moved" from "not yet", and so its :func:`downgrade` can put a migrated
  thread's audience back where it found it.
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

**Idempotent.** :func:`migrate_quests` skips any ``plot_threads`` row that
already has a ``quest_details.legacy_plot_thread_id`` pointing at it, so
``upgrade`` after a ``downgrade`` after an ``upgrade`` moves every thread
exactly once rather than doubling every quest page.

**Downgrade is a true reverse, not a one-way fold** (unlike PR 2b's NPC fold
and "decided in" backfill, which really can't be undone). Before dropping the
three tables it:

1. repoints ``discussion_threads`` back to ``plot_thread_id`` — reading
   ``legacy_plot_thread_id`` off ``quest_details`` — for every thread whose
   ``lore_entry_id`` names a *migrated* page, in one UPDATE (again
   ``ck_discussion_threads_about``);
2. deletes the ``concerns`` relationships this migration made;
3. deletes every quest page (``lore_entries.entry_type = 'quest'``) — not only
   the migrated ones. **A quest page made after the upgrade — by hand, or by
   "Make it a quest" on a rumour with no ``legacy_plot_thread_id`` to go
   back to — has nowhere to go back to either, and is deleted along with the
   migrated ones.** That data loss is the accepted cost of downgrading past
   this migration once quests have been used as pages; a thread that named
   such a page loses that "about" too (its ``lore_entry_id`` foreign key is
   ``ON DELETE SET NULL``, so it becomes a thread about nothing, not a
   dangling reference).

The original ``plot_threads`` rows this migration only *reads* are untouched
either way, up or down.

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
    migration log.

    Idempotent: a thread already named by some ``quest_details
    .legacy_plot_thread_id`` has already been moved, and is skipped — so
    running this twice (an ``upgrade`` after a ``downgrade`` after an
    ``upgrade``) makes one page per thread, not two.
    """
    counts = {"pages": 0, "relationships": 0, "rumours_repointed": 0}
    threads = bind.execute(
        text(
            "SELECT t.id, t.campaign_id, t.title, t.notes, t.status, "
            "t.player_visible, t.player_summary, t.introduced_session_id, "
            "t.resolved_session_id, t.linked_lore_entry_id, t.created_at, "
            "t.updated_at FROM plot_threads t WHERE NOT EXISTS "
            "(SELECT 1 FROM quest_details qd "
            "WHERE qd.legacy_plot_thread_id = t.id)"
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
                "started_session_id, ended_session_id, legacy_plot_thread_id) "
                "VALUES (:id, :status, :started, :ended, :legacy_id)"
            ),
            {
                "id": new_id,
                "status": t.status,
                "started": t.introduced_session_id,
                "ended": t.resolved_session_id,
                "legacy_id": t.id,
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
            posted_by_user_id  UUID REFERENCES users (id) ON DELETE SET NULL,
            legacy_plot_thread_id UUID
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_quest_details_legacy_plot_thread_id "
        "ON quest_details (legacy_plot_thread_id)"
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


def unmigrate_quests(bind) -> dict[str, int]:
    """The reverse of :func:`migrate_quests`, read the module docstring's
    "Downgrade is a true reverse" section for what it does and does not put
    back. Returns counts for the migration log."""
    counts = {}

    # 1. Repoint discussion_threads back to plot_thread_id — only for threads
    # whose lore_entry_id names a *migrated* page — in one UPDATE
    # (ck_discussion_threads_about again).
    counts["rumours_repointed"] = bind.execute(
        text(
            "UPDATE discussion_threads dt "
            "SET plot_thread_id = qd.legacy_plot_thread_id, lore_entry_id = NULL "
            "FROM quest_details qd "
            "WHERE dt.lore_entry_id = qd.lore_entry_id "
            "AND qd.legacy_plot_thread_id IS NOT NULL"
        )
    ).rowcount

    # 2. The "concerns" relationships this migration made. Nothing else
    # writes a "concerns" relationship from a quest page.
    counts["relationships"] = bind.execute(
        text(
            "DELETE FROM lore_relationships "
            "WHERE relation_label = 'concerns' AND from_entry_id IN "
            "(SELECT id FROM lore_entries WHERE entry_type = 'quest')"
        )
    ).rowcount

    # 3. Every quest page — migrated or made since, since a page made since
    # (by hand, or "Make it a quest" on a rumour with no legacy thread to
    # return to) has nothing to go back to either. ON DELETE SET NULL on
    # discussion_threads.lore_entry_id clears any thread still naming one of
    # these (the ones step 1 didn't already clear).
    counts["pages"] = bind.execute(
        text("DELETE FROM lore_entries WHERE entry_type = 'quest'")
    ).rowcount

    return counts


def downgrade() -> None:
    counts = unmigrate_quests(op.get_bind())
    log.info("8f6a7b8c9d0e quests as pages, reversed: %s", counts)

    op.execute("DROP TABLE IF EXISTS quest_objective_audience_people")
    op.execute("DROP TABLE IF EXISTS quest_objectives")
    op.execute("DROP TABLE IF EXISTS quest_details")
