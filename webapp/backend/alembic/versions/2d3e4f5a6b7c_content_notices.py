"""rightsholder notices (#555)

One table: the operator's file of claims made about imported content, and what
was done about each. It stands beside ``content_packs`` rather than inside it
because acting on a notice can delete every row the notice names, and the
record of *why* content went must survive the content going.

Raw SQL rather than ``op.create_table``, for the house reasons (CLAUDE.md, and
the ``1c2d3e4f5a6b`` docstring): ``CHECK ... IN (...)`` on TEXT is the
alternative to a PG enum here, and ``sa.Enum`` inside ``op.create_table`` emits
a spurious ``CREATE TYPE`` under SQLAlchemy 2.x.

No foreign keys to ``content_packs``, ``reference_entries`` or ``users``.
``targets`` and ``actions_taken`` hold ids as JSON on purpose — a takedown
removes its targets, and ``ON DELETE CASCADE`` would then delete the notice, or
``RESTRICT`` would forbid the takedown. ``reviewer_id`` is FK-free for the same
reason ``audit_logs.actor_id`` is: the reviewer may close their account.

Revision ID: 2d3e4f5a6b7c
Revises: 1c2d3e4f5a6b
Create Date: 2026-09-08

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "2d3e4f5a6b7c"
down_revision = "1c2d3e4f5a6b"
branch_labels = None
depends_on = None


#: Kept as one string so the model's ``NOTICE_STATUSES`` can be compared
#: against it by a test — the CHECK is the only thing that actually constrains
#: the column, and a model that believes in a status the database refuses is a
#: 500 waiting to happen.
STATUSES_SQL = "'received', 'reviewing', 'actioned', 'rejected', 'counter-noticed'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE content_notices (
            id                    UUID PRIMARY KEY,
            reporter_name         TEXT NOT NULL,
            reporter_organisation TEXT,
            reporter_contact      TEXT NOT NULL,
            claim                 TEXT NOT NULL,
            targets               JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            received_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
            status                TEXT NOT NULL DEFAULT 'received',
            reviewer_id           UUID,
            actioned_at           TIMESTAMPTZ,
            actions_taken         JSONB NOT NULL DEFAULT '[]'::jsonb,
            notes                 TEXT,
            counter_notice        JSONB,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_content_notices_status
                CHECK (status IN ({STATUSES_SQL}))
        )
        """
    )
    op.execute("CREATE INDEX ix_content_notices_status ON content_notices (status)")
    op.execute(
        "CREATE INDEX ix_content_notices_received_at ON content_notices (received_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS content_notices")
