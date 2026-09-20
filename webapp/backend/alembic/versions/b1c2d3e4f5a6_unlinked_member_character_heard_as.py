"""Keep a character's "heard as" aliases on an import stub (#580)

One additive JSONB column on ``unlinked_members``.

``heard_as`` (#579) is the list of ways the transcriber actually hears a
character's name — "Vic" for Viquilonto — and it is what stops a session's
transcript spelling a player's character wrong all evening. It lives on
``campaign_characters``, which an import does not create: a campaign restored
from an export becomes a set of ``unlinked_members`` stubs, each holding one
character in flat columns, and there was nowhere on a stub to put a list. So a
GM who exported a campaign and imported it elsewhere lost every alias, and the
transcript quietly regressed to the mis-heard spelling with nothing to say why.

Defaulted to ``'[]'`` and NOT NULL, unlike the nullable "not measured" JSONB
columns on ``summarisation_runs``. The distinction is real: there, NULL means a
run never measured the thing. Here, a stub created before this column existed
genuinely has no aliases — the export it came from could not carry any — so the
empty list is the true value rather than an absence, and every reader can treat
the column as a list without a None branch.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: b1c2d3e4f5a6
Revises: a0f1a2b3c4d5
Create Date: 2026-09-12

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b1c2d3e4f5a6"
down_revision = "a0f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE unlinked_members "
        "ADD COLUMN character_heard_as JSONB NOT NULL DEFAULT '[]'::jsonb"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE unlinked_members DROP COLUMN IF EXISTS character_heard_as")
