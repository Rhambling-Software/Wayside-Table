"""A pairing's own tag for its picture links (#1775).

A link Quest Board gave a Foundry world for a page's picture worked again once
any other world was paired with the campaign. A link now carries its pairing's
tag. A world already paired keeps none, so the links it holds go on working;
one paired from now on gets a tag, and what an unpaired world held stays dead.

**Downgrade** drops the column: links made with a tag stop working until the
pages are sent again.

Revision ID: f1775a1b2c3d
Revises: f1666a1b2c3d
Create Date: 2026-12-25

"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f1775a1b2c3d"
down_revision = "f1666a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("foundry_worlds", sa.Column("picture_tag", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("foundry_worlds", "picture_tag")
