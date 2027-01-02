"""How a campaign's summaries are written (#1869)

``campaigns.summary_length`` and ``campaigns.summary_instructions``, and the
same two on ``summarisation_runs`` for what each summary was written with (NULL
on every run from before this: the standard length, no instructions).

``campaigns.narrative_style``, the Voice field, goes. Nothing has read it since
April 2026. What a GM typed there becomes the campaign's instructions.

**Downgrade** brings the Voice column back with the text this moved, where the
instructions are still that text. Other instructions, and the lengths, are lost.

Revision ID: a1869b2c3d4e
Revises: a1858b2c3d4e
Create Date: 2027-01-02

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1869b2c3d4e"
down_revision = "a1858b2c3d4e"
branch_labels = None
depends_on = None

_PREFIX = "Write in this style: "


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE campaigns
            ADD COLUMN summary_length TEXT NOT NULL DEFAULT 'standard',
            ADD COLUMN summary_instructions TEXT,
            ADD CONSTRAINT ck_campaigns_summary_length
                CHECK (summary_length IN ('short', 'standard', 'long'))
        """
    )
    op.execute(
        f"""
        UPDATE campaigns
        SET summary_instructions = left('{_PREFIX}' || btrim(narrative_style), 500)
        WHERE btrim(coalesce(narrative_style, '')) <> ''
        """
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN narrative_style")
    op.execute(
        """
        ALTER TABLE summarisation_runs
            ADD COLUMN summary_length TEXT,
            ADD COLUMN summary_instructions TEXT
        """
    )


def downgrade() -> None:
    """Loses the lengths, and instructions that did not come from a Voice."""
    op.execute(
        """
        ALTER TABLE summarisation_runs
            DROP COLUMN summary_instructions,
            DROP COLUMN summary_length
        """
    )
    op.execute("ALTER TABLE campaigns ADD COLUMN narrative_style TEXT")
    op.execute(
        f"""
        UPDATE campaigns
        SET narrative_style = substr(summary_instructions, {len(_PREFIX) + 1})
        WHERE starts_with(summary_instructions, '{_PREFIX}')
          AND length(summary_instructions) <= {len(_PREFIX) + 200}
        """
    )
    op.execute(
        """
        ALTER TABLE campaigns
            DROP CONSTRAINT ck_campaigns_summary_length,
            DROP COLUMN summary_instructions,
            DROP COLUMN summary_length
        """
    )
