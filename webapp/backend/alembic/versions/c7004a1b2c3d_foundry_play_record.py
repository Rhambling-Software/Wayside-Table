"""The Foundry play record: ``foundry_events`` and ``sessions.recording_t0`` (#1382).

``foundry_events`` is what happened in Foundry while a session was played:
rolls, combat, typed chat, bookmarks. Each row belongs to one session, is
unique per ``(session_id, source_id)`` so a re-sent event is a no-op, and
cascades with its campaign and session. A chat row also keeps the speaking
actor's Foundry id (``actor_document_id``), so erasing a member can find what
they typed. ``sessions.recording_t0`` is the
recording's t0 in UTC, as the bot sends it on the audio handoff; the timeline's
offsets count from it. Contract: ``docs/design/foundry-play-record.md``.

Raw SQL rather than ``op.create_table`` (house style). Plain text with CHECKs,
not PG enums.

**Downgrade** drops the table and the column, so the play record is lost; a
recording's offsets then fall back to ``started_at``.

Revision ID: c7004a1b2c3d
Revises: c6004a1b2c3d
Create Date: 2026-11-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c7004a1b2c3d"
down_revision = "c6004a1b2c3d"
branch_labels = None
depends_on = None

KINDS = (
    "roll",
    "attack",
    "damage",
    "save",
    "skill",
    "spell",
    "initiative",
    "combat_start",
    "combat_end",
    "round",
    "turn",
    "chat",
    "bookmark",
)


def upgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in KINDS)
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS foundry_events (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL
                REFERENCES campaigns(id) ON DELETE CASCADE,
            session_id UUID NOT NULL
                REFERENCES sessions(id) ON DELETE CASCADE,
            world_id UUID
                REFERENCES foundry_worlds(id) ON DELETE SET NULL,
            source_id TEXT NOT NULL,
            at TIMESTAMPTZ NOT NULL,
            kind TEXT NOT NULL,
            audience TEXT NOT NULL,
            actor_name TEXT,
            actor_document_id VARCHAR(64),
            user_name TEXT,
            summary TEXT NOT NULL,
            data JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            CONSTRAINT uq_foundry_events_session_source
                UNIQUE (session_id, source_id),
            CONSTRAINT ck_foundry_events_kind CHECK (kind IN ({kinds})),
            CONSTRAINT ck_foundry_events_audience
                CHECK (audience IN ('public', 'gm'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_events_campaign_id "
        "ON foundry_events (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_foundry_events_session_at "
        "ON foundry_events (session_id, at)"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS recording_t0 TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS recording_t0")
    op.execute("DROP TABLE IF EXISTS foundry_events")
