"""Forget what was worked out from a page with a quoted block (#1714).

A block written inside a quotation (``> :::gm``) used to be read as plain text,
so a page's stored summary, and the block kept with each of its links and
footnotes, may have been worked out as if everyone could read it. For every
page with such a line:

* ``summary`` is cleared. Readers get the page's own text until the next
  summary is written.
* its links and footnotes are kept as the GMs' only. The next save of the page
  works them out again.

The pattern is the marker rule as it was when this was written, and may match a
few pages that needed no change. That only hides something until a save.

**Downgrade** does nothing: there is nothing to put back that is safe to show.

Revision ID: f1714a1b2c3d
Revises: f1582a1b2c3d
Create Date: 2026-12-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1714a1b2c3d"
down_revision = "f1582a1b2c3d"
branch_labels = None
depends_on = None


#: ``(?n)``: ``^`` is the start of any line. A lone carriage return ends one too.
QUOTED = r"replace(body, chr(13), chr(10)) ~ '(?n)^[ \t]*>[ \t>]*:::'"


def upgrade() -> None:
    for table, page in (
        ("lore_links", "from_entry_id"),
        ("lore_references", "lore_entry_id"),
    ):
        op.execute(
            f"UPDATE {table} SET block = ':::gm' "
            f"WHERE {page} IN (SELECT id FROM lore_entries WHERE {QUOTED})"
        )
    op.execute(
        "UPDATE lore_entries SET summary = NULL "
        f"WHERE summary IS NOT NULL AND {QUOTED}"
    )


def downgrade() -> None:
    pass
