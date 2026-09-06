"""record whether Discord notifications are actually landing (#369)

Adds a nullable JSONB ``discord_delivery_status`` to ``campaigns``: the last
thing the bot could say about delivering to that campaign's
``notification_channel_id``.

``notification_channel_id`` is a free-text field a GM types a snowflake into.
Get it wrong — a typo, a deleted channel, a channel the bot cannot see — and
every notification for that campaign vanished for ever, with no error anywhere:
the bot logged a warning nobody reads and the stream consumer acked the entry as
if it had been delivered. This column is where that failure now lands, so the
campaign page can say so.

Written by the bot through ``POST /api/bot/campaigns/{id}/delivery-status``.
Shape::

    {"state": "failing" | "ok",
     "reason": "invalid_id" | "not_found" | "forbidden" | "not_text"
               | "cannot_send" | "unknown",
     "channel_id": "...", "event_type": "...", "at": "<iso8601>",
     "message": "a sentence a GM can act on"}

Nullable with no backfill and no server default, and NULL is *not* "ok": a
campaign nobody has sent to yet has not demonstrated anything, and writing "ok"
onto every existing row would claim it had. The first delivery attempt after
this migration decides.

JSONB rather than a pair of columns because the payload is a diagnostic record
read as a whole and rendered as one banner, never queried field-by-field — the
same reasoning as ``reminder_offsets_minutes`` and ``erasure_notes``.

Revision ID: f0ab1c2d3e4f
Revises: e9fa0b1c2d3e
Create Date: 2026-09-05

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "f0ab1c2d3e4f"
down_revision = "e9fa0b1c2d3e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "discord_delivery_status",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "discord_delivery_status")
