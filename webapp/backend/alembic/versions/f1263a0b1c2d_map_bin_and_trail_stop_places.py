"""maps and atlases soft delete; trail stops keep their place (#1263)

Revision ID: f1263a0b1c2d
Revises: a125c0b1e5e1
Create Date: 2026-10-28

Two additive changes for v4.6.2.

1. `atlases` and `maps` gain nullable `deleted_at` / `deleted_by_id` and two
   partial indexes each, the wiki bin's pattern (#408). Deleting a map used to
   have no route at all; the FKs cascade, so a hard delete would take every
   marker with it. NULL means live, true of every existing row: not backfilled.

2. A trail stop made from a marker carried only `marker_id`. That FK is ON
   DELETE SET NULL and `ck_trail_stops_where` needs a marker or a full
   (map_id, x, y), so removing such a marker raised and answered 500. The
   route now stores the marker's place on the stop as well; this backfills the
   stops that already exist from their markers.
"""

import sqlalchemy as sa
from alembic import op

revision = "f1263a0b1c2d"
down_revision = "a125c0b1e5e1"
branch_labels = None
depends_on = None

_UUID = sa.dialects.postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    for table, prefix in (("atlases", "atlases"), ("maps", "maps")):
        op.add_column(
            table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
        )
        op.add_column(
            table,
            sa.Column(
                "deleted_by_id",
                _UUID,
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index(
            f"ix_{prefix}_campaign_live",
            table,
            ["campaign_id"],
            postgresql_where=sa.text("deleted_at IS NULL"),
        )
        op.create_index(
            f"ix_{prefix}_deleted_at",
            table,
            ["deleted_at"],
            postgresql_where=sa.text("deleted_at IS NOT NULL"),
        )

    op.execute(
        """
        UPDATE trail_stops AS t
        SET map_id = m.map_id, x = m.x, y = m.y
        FROM map_markers AS m
        WHERE t.marker_id = m.id AND t.map_id IS NULL
        """
    )


def downgrade() -> None:
    # Undo the backfill for the stops it could have touched: a stop that still
    # names its marker and carries exactly that marker's place. The marker
    # alone satisfies ck_trail_stops_where.
    op.execute(
        """
        UPDATE trail_stops AS t
        SET map_id = NULL, x = NULL, y = NULL
        FROM map_markers AS m
        WHERE t.marker_id = m.id
          AND t.map_id = m.map_id AND t.x = m.x AND t.y = m.y
        """
    )
    for table, prefix in (("maps", "maps"), ("atlases", "atlases")):
        op.drop_index(f"ix_{prefix}_deleted_at", table_name=table)
        op.drop_index(f"ix_{prefix}_campaign_live", table_name=table)
        op.drop_column(table, "deleted_by_id")
        op.drop_column(table, "deleted_at")
