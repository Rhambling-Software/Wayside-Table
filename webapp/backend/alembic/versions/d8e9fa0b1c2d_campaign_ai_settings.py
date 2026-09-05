"""let a campaign bring its own AI providers (#128)

Whisper and the LLM are one ``app_settings`` row each, shared by every campaign
on the instance. That is right for the single-group self-host this started as
and wrong for the case it has grown into: one box, several groups, each with
their own API key and their own bill. This table is where a group's own
providers live.

Additive in the strongest sense — a new table, no backfill, and no existing
column touched. Every campaign has no row, which resolves to exactly today's
behaviour, and the feature is inert until an admin turns on
``allow_campaign_ai_overrides`` besides. A downgrade drops the table and the
instance defaults take over again; nothing that was working stops working,
though a group's endpoint and key are gone and would need re-entering.

``campaign_id`` is the primary key as well as the foreign key: a campaign has
one override set or none, so a surrogate id would only make two rows for one
campaign representable. ``ON DELETE CASCADE`` because a purged campaign must
take its GM's credentials with it.

The two key columns hold ciphertext from ``app.crypto.encrypt_secret`` — the
same AES-256-GCM under the same ``SECRET_KEY``-derived key as the instance's
own secrets — so they are Text holding an opaque base64 blob, never a
credential. There is no unique or functional index on them for the same reason
there is none on the instance's: indexing a secret is a way to learn things
about it.

Plain ``op.create_table`` with no ``sa.Enum``: provider names come from the
adapter registry, which gains entries between releases, and this repository has
been bitten before by ``op.create_table`` with ``sa.Enum`` emitting a spurious
``CREATE TYPE`` (#feedback_alembic_enum).

Revision ID: d8e9fa0b1c2d
Revises: b6c7d8e9fa0b
Create Date: 2026-09-04

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "d8e9fa0b1c2d"
down_revision = "b6c7d8e9fa0b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaign_ai_settings",
        sa.Column(
            "campaign_id",
            UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        # ── LLM side. A blank endpoint means "use the instance's". ────────────
        sa.Column("llm_endpoint_url", sa.Text, nullable=True),
        sa.Column("llm_api_key", sa.Text, nullable=True),
        sa.Column("llm_model", sa.Text, nullable=True),
        sa.Column("llm_provider", sa.Text, nullable=True),
        sa.Column("llm_context_tokens", sa.Integer, nullable=True),
        # ── ASR side, resolved independently of the LLM side. ─────────────────
        sa.Column("asr_endpoint_url", sa.Text, nullable=True),
        sa.Column("asr_api_key", sa.Text, nullable=True),
        sa.Column("asr_provider", sa.Text, nullable=True),
        sa.Column("asr_model", sa.Text, nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # SET NULL, not CASCADE: a campaign's providers must not vanish because
        # the GM who entered them deleted their account. The group is still
        # paying that bill.
        sa.Column(
            "updated_by_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("campaign_ai_settings")
