"""quote board and session highlights (#116)

Adds the approval-gated ``session_highlights`` table (quotes + key moments
extracted from the diarized transcript by the summarisation LLM), the
``highlightkind`` enum, and two campaign config columns:

  * ``campaigns.highlights_max_quotes`` — max quotes kept per session (default 5)
  * ``campaigns.highlights_in_discord`` — echo the approved top quote to Discord
    (default true)

Revision ID: b4c5d6e7f8a9
Revises: f2a3b4c5d6e7
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "b4c5d6e7f8a9"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None

# create_type=False so the column reference below doesn't implicitly CREATE TYPE
# a second time — the enum lifecycle is managed explicitly in up/downgrade.
_highlightkind = postgresql.ENUM(
    "quote",
    "moment",
    name="highlightkind",
    create_type=False,
)


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "highlights_max_quotes",
            sa.Integer(),
            nullable=False,
            server_default="5",
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "highlights_in_discord",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
    )

    _highlightkind.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "session_highlights",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", _highlightkind, nullable=False),
        sa.Column("speaker", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("timestamp_ref", sa.Text(), nullable=True),
        sa.Column(
            "approved",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "edited_by_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_session_highlights_session_id", "session_highlights", ["session_id"]
    )
    op.create_index(
        "ix_session_highlights_campaign_id", "session_highlights", ["campaign_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_session_highlights_campaign_id", table_name="session_highlights")
    op.drop_index("ix_session_highlights_session_id", table_name="session_highlights")
    op.drop_table("session_highlights")

    # Postgres enum types are not dropped with their table — drop explicitly.
    sa.Enum(name="highlightkind").drop(op.get_bind())

    op.drop_column("campaigns", "highlights_in_discord")
    op.drop_column("campaigns", "highlights_max_quotes")
