"""Honey Heist as a game system (#1513).

Adds one ``game_systems`` row, ``honeyheist``, at a fixed id (mirrored in
``app.services.game_system_service.BUILTIN_SYSTEMS``, which is what the test
harness seeds, since tests use ``create_all`` and never run migrations). No
table or column changes. The insert is idempotent.

Revision ID: e1513a1b2c3d
Revises: d1377a1b2c3d
Create Date: 2026-12-10

**Downgrade** deletes the row only when no campaign is linked to it, and
refuses with a clear error otherwise: deleting it would silently unlink those
campaigns (``campaigns.game_system_id`` is ON DELETE SET NULL).
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e1513a1b2c3d"
down_revision = "d1377a1b2c3d"
branch_labels = None
depends_on = None

_ID = "b3a2b3a2-1513-4b3a-8b3a-b3a2b3a21513"
_PROMPT_HINT = (
    "Honey Heist is a short comedy game in which the players are bears "
    "pulling off a heist. Each character is a kind of bear with a "
    "descriptor, a role in the heist and a hat, and has two stats, Bear "
    "and Criminal, that always add up to 6."
)


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            INSERT INTO game_systems
                (id, key, name, short_name, publisher, aliases, prompt_hint,
                 foundry_system_id, is_builtin, is_active)
            VALUES
                (CAST(:id AS uuid), :key, :name, :short_name, :publisher,
                 CAST(:aliases AS jsonb), :prompt_hint, NULL, true, true)
            ON CONFLICT DO NOTHING
            """
        ).bindparams(
            id=_ID,
            key="honeyheist",
            name="Honey Heist",
            short_name="Honey Heist",
            publisher="Grant Howitt",
            aliases='["honey heist", "honeyheist"]',
            prompt_hint=_PROMPT_HINT,
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    used = bind.execute(
        sa.text(
            "SELECT count(*) FROM campaigns WHERE game_system_id = CAST(:id AS uuid)"
        ),
        {"id": _ID},
    ).scalar()
    if used:
        raise RuntimeError(
            f"Cannot remove the Honey Heist game system: {used} campaign(s) use it. "
            "Move them to another system first."
        )
    bind.execute(
        sa.text("DELETE FROM game_systems WHERE id = CAST(:id AS uuid)"), {"id": _ID}
    )
