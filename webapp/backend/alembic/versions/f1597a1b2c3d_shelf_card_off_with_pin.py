"""A shelf card that is off its shelf because its pin ended (#1597).

``shelf_cards.off_with_pin``: unpinning used to delete the cards the pin had put
on later shelves, with their notes. They are kept now, off the shelf, and this
says the GM didn't take them off, so pinning again puts them back.

**Downgrade** deletes those cards, as unpinning did before, and drops the
column. Kept, they would read as cards the GM took off, and pinning again would
never bring them back.

Revision ID: f1597a1b2c3d
Revises: f1609a1b2c3d
Create Date: 2026-12-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1597a1b2c3d"
down_revision = "f1609a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE shelf_cards ADD COLUMN off_with_pin BOOLEAN NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("DELETE FROM shelf_cards WHERE off_with_pin")
    op.execute("ALTER TABLE shelf_cards DROP COLUMN off_with_pin")
