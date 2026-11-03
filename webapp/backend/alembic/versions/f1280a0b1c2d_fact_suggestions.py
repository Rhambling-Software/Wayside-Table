"""Facts the session may have changed: ``fact_suggestions`` (#1280, D323-D326)

After a session is summarised, the campaign's own LLM is asked, page by page,
whether any fact a page is allowed to carry changed (D323). Each answer that
quotes the transcript is kept here until a GM presses *Use it*, *Change it* or
*Not this one*; nothing here reaches a player.

One row per suggested change: the page, the session, the fact's label, the
value the page held when it was suggested (``old_value``) and the suggested
one, the quote with the speaker and second **of the matched transcript line**
(never the model's), and where it stands (``pending``, ``used``, ``changed``,
``rejected``: TEXT with a CHECK, not a PG enum). ``quote`` and ``speaker`` are
copies of the transcript, so they follow its life: NULL once the transcript is
destroyed or the speaker erased (the rows of a decision stay, for the counts);
``segment_seqs`` are the ``seq`` of the transcript line(s) the quote came
from (a JSON list of ints), which is what an erasure matches on. ``previous_row`` keeps the
page's sidebar row as it was before *Use it*, for Undo. One pending suggestion
per session, page and label.

Also ``summarisation_runs.fact_suggestions`` JSONB NULL: the counts of the
run that asked (``pages_asked``, ``suggested``, ``dropped_no_quote``,
``dropped_same``, ``failed_calls``); NULL on a session nobody has asked about
yet, which is what the backfill looks for.

**Downgrade** drops the table and the column (the suggestions waiting, and
the record of what was decided, are lost; the facts a GM already used stay on
their pages).

Revision ID: f1280a0b1c2d
Revises: e1279a0b1c2d
Create Date: 2026-11-03

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1280a0b1c2d"
down_revision = "e1279a0b1c2d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE fact_suggestions (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            lore_entry_id UUID NOT NULL REFERENCES lore_entries(id) ON DELETE CASCADE,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            label TEXT NOT NULL,
            old_value TEXT,
            value TEXT NOT NULL,
            quote TEXT,
            speaker TEXT,
            at_seconds DOUBLE PRECISION,
            segment_seqs JSONB,
            status TEXT NOT NULL DEFAULT 'pending',
            used_value TEXT,
            previous_row JSONB,
            decided_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            decided_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_fact_suggestions_status CHECK (
                status IN ('pending', 'used', 'changed', 'rejected')
            )
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_fact_suggestions_pending "
        "ON fact_suggestions (session_id, lore_entry_id, lower(label)) "
        "WHERE status = 'pending'"
    )
    op.execute(
        "CREATE INDEX ix_fact_suggestions_campaign_status "
        "ON fact_suggestions (campaign_id, status)"
    )
    op.execute(
        "ALTER TABLE summarisation_runs ADD COLUMN IF NOT EXISTS fact_suggestions JSONB"
    )


def downgrade() -> None:
    """Drops the suggestions and the run counts."""
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS fact_suggestions")
    op.execute("DROP INDEX IF EXISTS ix_fact_suggestions_campaign_status")
    op.execute("DROP INDEX IF EXISTS uq_fact_suggestions_pending")
    op.execute("DROP TABLE IF EXISTS fact_suggestions")
