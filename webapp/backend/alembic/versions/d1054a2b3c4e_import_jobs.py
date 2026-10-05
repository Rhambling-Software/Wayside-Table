"""Campaign imports read by the worker: ``import_jobs`` (#1054, D281).

An import's ``data.json`` was parsed inside the backend, which has 512 MB and
runs at 340 to 425 MB once warm. The owner's decision (D281): the worker,
which has 1 GB, does the reading; the import answers at once and finishes in
the background. This table is the record that joins the request that took the
upload to the task that reads it, and what the page polls.

One row per import: who started it, where it has got to (``receiving``,
``waiting``, ``working``, ``done``, ``failed``: TEXT with a CHECK, not a PG
enum, as ``generation_results`` is), the campaign it made, the answer the
import gives (``result``, the old route's body), or the sentence and HTTP
status it would have been refused with. ``planned_campaign_id`` is the id the
new campaign is to have, written before any file is stored under it, so the
files of an import whose worker died can be found; it has no foreign key
because until the import commits there is no such campaign.

The limits on imports (two at once on a server, one per person) are counted
from this table, so the two indexes are the ones those counts and "my latest
import" read.

Additive. **Downgrade** drops the table: an import under way is then lost
(its upload is removed by the hourly sweep of the release that has the
table, or by hand from ``media/private/.imports``), and nothing else refers
to it.

Revision ID: d1054a2b3c4e
Revises: c1007a1b2c3d
Create Date: 2026-10-05

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d1054a2b3c4e"
down_revision = "c1007a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Raw SQL, as the newer migrations on this chain are: what runs is what is
    # written, and no SQLAlchemy type event can add to it.
    op.execute(
        """
        CREATE TABLE import_jobs (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            limit_bytes BIGINT,
            planned_campaign_id UUID,
            campaign_id UUID REFERENCES campaigns(id) ON DELETE SET NULL,
            result JSONB,
            status_code INTEGER,
            detail TEXT,
            CONSTRAINT ck_import_jobs_status CHECK (
                status IN ('receiving', 'waiting', 'working', 'done', 'failed')
            )
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_import_jobs_user_created "
        "ON import_jobs (user_id, created_at)"
    )
    op.execute("CREATE INDEX ix_import_jobs_status ON import_jobs (status)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_import_jobs_status")
    op.execute("DROP INDEX IF EXISTS ix_import_jobs_user_created")
    op.execute("DROP TABLE IF EXISTS import_jobs")
