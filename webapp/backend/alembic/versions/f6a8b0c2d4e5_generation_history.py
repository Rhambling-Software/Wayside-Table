"""History's soft delete, and the pinned runs moved into sheets (lane 6, #732)

* **``generation_results.deleted_at``** (IS-344): Delete in History is soft,
  with an undo; the daily sweep purges a deleted run a day later.
* **P4(a): the pinned runs move.** D39 retires History's keep-pin: a run is
  kept by being in a sheet, and anything else clears 30 days after it was
  made. So each pinned, finished run becomes an item in the prep sheet of the
  session it was made for, under Generated, oldest first after anything
  already there: kept for good, not carried forward, no pin. A pinned run made
  for no session (or whose session is gone) goes to For later. A run already
  in a sheet gets no second item. Each moved run's ``pinned`` is cleared,
  because the sheet keeps it now: Remove it from the sheet and it clears like
  any other. A pinned run that never finished has nothing to keep and keeps
  its pin, which the sweep still honours until the old History panel (the
  only thing that sets it) is deleted. Nothing is deleted.

The item's snapshot is ``shelf_service._generation_snapshot_fields`` in SQL:
``{kind, tool_id, title, output}``, the title being the output's ``title`` or
``name``, else the tool's name.

**Downgrade.** The old model keeps a run only by its pin, so every run a live
item keeps is pinned again and the old sweep can't take it. A soft-deleted run
is deleted, which is what the old Delete did. The items stay (they are
``b8c0d2e4f6a7``'s).

Revision ID: f6a8b0c2d4e5
Revises: b8c0d2e4f6a7
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f6a8b0c2d4e5"
down_revision = "b8c0d2e4f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE generation_results ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ"
    )

    # ── P4(a): each pinned, finished run into its session's sheet ────────────
    # Only runs no item holds yet, and the flag is cleared as they move, so a
    # second run finds nothing to do.
    op.execute(
        """
        WITH moving AS (
            SELECT r.id, r.campaign_id, r.session_id, r.tool_id, r.output,
                   r.created_by, r.created_at,
                   row_number() OVER (
                       PARTITION BY r.campaign_id, r.session_id
                       ORDER BY r.created_at, r.id
                   ) AS n
            FROM generation_results r
            WHERE r.pinned
              AND r.status = 'ready'
              AND NOT EXISTS (
                  SELECT 1 FROM prep_items i WHERE i.generation_result_id = r.id
              )
        ),
        bottom AS (
            SELECT campaign_id, session_id, max(sort) AS sort
            FROM prep_items
            WHERE section = 'generated'
            GROUP BY campaign_id, session_id
        )
        INSERT INTO prep_items (
            id, campaign_id, session_id, section, kind, generation_result_id,
            snapshot, sort, created_by, created_at, updated_at
        )
        SELECT gen_random_uuid(), m.campaign_id, m.session_id, 'generated',
               'generation', m.id,
               jsonb_build_object(
                   'kind', 'generation',
                   'tool_id', m.tool_id,
                   'title', coalesce(
                       nullif(m.output ->> 'title', ''),
                       nullif(m.output ->> 'name', ''),
                       initcap(replace(m.tool_id, '_', ' '))
                   ),
                   'output', CASE WHEN jsonb_typeof(m.output) = 'object'
                                  THEN m.output ELSE '{}'::jsonb END
               ),
               coalesce(b.sort, -1) + m.n,
               m.created_by, m.created_at, now()
        FROM moving m
        LEFT JOIN bottom b
          ON b.campaign_id = m.campaign_id
         AND b.session_id IS NOT DISTINCT FROM m.session_id
        """
    )
    op.execute(
        """
        UPDATE generation_results r SET pinned = false
        WHERE r.pinned
          AND EXISTS (
              SELECT 1 FROM prep_items i
              WHERE i.generation_result_id = r.id AND i.removed_at IS NULL
          )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE generation_results r SET pinned = true
        WHERE EXISTS (
            SELECT 1 FROM prep_items i
            WHERE i.generation_result_id = r.id AND i.removed_at IS NULL
        )
        """
    )
    op.execute("DELETE FROM generation_results WHERE deleted_at IS NOT NULL")
    op.execute("ALTER TABLE generation_results DROP COLUMN IF EXISTS deleted_at")
