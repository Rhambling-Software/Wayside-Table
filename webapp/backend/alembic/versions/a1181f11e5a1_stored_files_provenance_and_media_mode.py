"""Where a stored picture came from, and who may add pictures and files (#1181).

All additive.

* ``lore_attachments.source_url`` and ``fetched_at``: the web address a
  picture was brought in from, and when. NULL for an ordinary upload.
* ``lore_entries.image_source_url``, ``image_fetched_at``, ``image_added_by_id``
  and ``image_added_at``: the same for a page's own picture, plus who set it
  and when (the Files pages list it). NULL for pictures set before this.
* ``campaigns.media_add_mode``: "Who can add pictures and files", ``editors``
  (everyone who can edit the page, the default) or ``gm_only``.

**Downgrade** drops the columns and the constraint; nothing else reads them.

Revision ID: a1181f11e5a1
Revises: f1187a1b2c3d
Create Date: 2026-10-17

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1181f11e5a1"
down_revision = "f1187a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE lore_attachments ADD COLUMN source_url TEXT")
    op.execute("ALTER TABLE lore_attachments ADD COLUMN fetched_at TIMESTAMPTZ")
    op.execute("ALTER TABLE lore_entries ADD COLUMN image_source_url TEXT")
    op.execute("ALTER TABLE lore_entries ADD COLUMN image_fetched_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN image_added_by_id UUID "
        "REFERENCES users (id) ON DELETE SET NULL"
    )
    op.execute("ALTER TABLE lore_entries ADD COLUMN image_added_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN media_add_mode TEXT "
        "NOT NULL DEFAULT 'editors'"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_media_add_mode "
        "CHECK (media_add_mode IN ('editors', 'gm_only'))"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS ck_campaigns_media_add_mode"
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN media_add_mode")
    op.execute("ALTER TABLE lore_entries DROP COLUMN image_added_at")
    op.execute("ALTER TABLE lore_entries DROP COLUMN image_added_by_id")
    op.execute("ALTER TABLE lore_entries DROP COLUMN image_fetched_at")
    op.execute("ALTER TABLE lore_entries DROP COLUMN image_source_url")
    op.execute("ALTER TABLE lore_attachments DROP COLUMN fetched_at")
    op.execute("ALTER TABLE lore_attachments DROP COLUMN source_url")
