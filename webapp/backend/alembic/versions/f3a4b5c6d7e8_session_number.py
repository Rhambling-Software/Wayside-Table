"""A session has a number: given at creation, frozen, never reused (#760, D86)

Two columns and a constraint:

* ``campaigns.next_session_number`` — the number the campaign's next session
  gets. A counter, advanced by ``app.services.session_numbering`` under the
  campaign row's lock, rather than ``max(number) + 1``: deleting the newest
  session must not hand its number to the next one.
* ``sessions.number`` — NOT NULL once backfilled.
* ``uq_sessions_campaign_number`` — ``UNIQUE (campaign_id, number)``.

**The backfill is a reconstruction, not a record.** Nothing before this
revision wrote down the order sessions were made in, so it is rebuilt from
what the rows still hold. Per campaign, over **every** session — cancelled
ones included, because D86 says a cancelled session keeps its number and the
gap it leaves is the point:

1. ``created_at`` — the closest the data has to "the order they were made"
   (#760's rule);
2. then when the session was: ``confirmed_time``, or for one never confirmed
   the earliest of its proposed times. This only breaks ties, and the tie it
   exists for is an import, which stamps every session it restores with the
   same ``created_at``;
3. then ``id``, so two upgrades of the same data give the same numbers.

A session with no time at all sorts after the dated ones in its tie (NULLS
LAST). The counter is then set one past each campaign's highest number, so a
campaign with no sessions starts at 1.

Re-runnable, like the rest of the house style: the columns are added IF NOT
EXISTS, only a NULL ``number`` is filled (continuing after whatever the
campaign already has), and the counter only moves up.

**Downgrade** drops the constraint and both columns. The older code never
reads either.

Revision ID: f3a4b5c6d7e8
Revises: e1f2a3b4c5d6
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f3a4b5c6d7e8"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


#: Kept as one string so a test can read the ordering the upgrade applies.
BACKFILL_SQL = """
    WITH ordered AS (
        SELECT
            s.id,
            coalesce(
                (SELECT max(done.number) FROM sessions done
                 WHERE done.campaign_id = s.campaign_id),
                0
            )
            + row_number() OVER (
                PARTITION BY s.campaign_id
                ORDER BY
                    s.created_at,
                    coalesce(
                        s.confirmed_time,
                        (SELECT min(t.proposed_time) FROM time_slots t
                         WHERE t.session_id = s.id)
                    ) NULLS LAST,
                    s.id
            ) AS n
        FROM sessions s
        WHERE s.number IS NULL
    )
    UPDATE sessions
    SET number = ordered.n
    FROM ordered
    WHERE sessions.id = ordered.id
"""


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS "
        "next_session_number INTEGER NOT NULL DEFAULT 1"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS number INTEGER")
    op.execute(BACKFILL_SQL)
    op.execute("ALTER TABLE sessions ALTER COLUMN number SET NOT NULL")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'uq_sessions_campaign_number'
                  AND conrelid = 'sessions'::regclass
            ) THEN
                ALTER TABLE sessions
                ADD CONSTRAINT uq_sessions_campaign_number
                UNIQUE (campaign_id, number);
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        UPDATE campaigns c
        SET next_session_number = GREATEST(
            c.next_session_number,
            coalesce(
                (SELECT max(s.number) FROM sessions s WHERE s.campaign_id = c.id),
                0
            ) + 1
        )
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE sessions DROP CONSTRAINT IF EXISTS uq_sessions_campaign_number"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS number")
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS next_session_number")
