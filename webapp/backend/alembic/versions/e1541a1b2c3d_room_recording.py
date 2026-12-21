"""Recording the room from one microphone, and naming its voices (#1541).

* ``sessions.recording_source`` TEXT NULL + CHECK ``discord``/``room`` (NULL is a
  Discord-era row) and ``sessions.voices_named_at`` TIMESTAMPTZ NULL.
* ``room_recording_parts``: the pieces a browser sent, in order.
* ``session_voices``: the voices the ASR server separated, and what the GM named
  each one.
* ``transcript_segments.voice_number`` INTEGER NULL: which voice a line came
  from, so naming the voices again starts from the same lines.
* ``ck_notifications_kind`` gains ``voices_to_name`` (the contract said the kinds
  are plain TEXT; they are CHECK-constrained, so this widens the CHECK).
  ``KINDS_SQL_BEFORE`` is ``a125c0b1e5e1``'s union, the last widen on the chain.

All CHECKs are TEXT + CHECK, not PG enums.

Revision ID: e1541a1b2c3d
Revises: d1382a1b2c3d
Create Date: 2026-12-21

**Downgrade** deletes the ``voices_to_name`` bell rows, narrows the CHECK and
drops the tables and the columns. A transcript already written keeps its text.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e1541a1b2c3d"
down_revision = "d1382a1b2c3d"
branch_labels = None
depends_on = None

KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on', "
    "'thread_started', 'thread_reply', 'rumour_decided', 'thread_widened', "
    "'session_reminder', 'session_at_risk', 'audio_deletion_pending', "
    "'feedback_requested', 'reveal_taken_back', 'handout_shown', "
    "'level_waiting', 'campaign_invitation'"
)
KINDS_SQL = KINDS_SQL_BEFORE + ", 'voices_to_name'"


def _kind_check(values_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({values_sql}))"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS recording_source TEXT")
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT ck_sessions_recording_source "
        "CHECK (recording_source IS NULL OR recording_source IN ('discord', 'room'))"
    )
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS voices_named_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE transcript_segments ADD COLUMN IF NOT EXISTS voice_number INTEGER"
    )
    op.execute(
        """
        CREATE TABLE room_recording_parts (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL,
            kind TEXT NOT NULL,
            filename TEXT,
            content_type TEXT NOT NULL,
            bytes_received BIGINT NOT NULL DEFAULT 0,
            seconds_received DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            closed_at TIMESTAMPTZ,
            created_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            CONSTRAINT uq_room_recording_parts_seq UNIQUE (session_id, seq),
            CONSTRAINT ck_room_recording_parts_kind CHECK (kind IN ('mic', 'file'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE session_voices (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            number INTEGER NOT NULL,
            label TEXT NOT NULL,
            seconds DOUBLE PRECISION NOT NULL,
            turns INTEGER NOT NULL,
            spread DOUBLE PRECISION,
            may_be_several BOOLEAN NOT NULL DEFAULT false,
            clips JSONB NOT NULL,
            assignment TEXT,
            removed_lines JSONB,
            user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            CONSTRAINT uq_session_voices_number UNIQUE (session_id, number),
            CONSTRAINT ck_session_voices_assignment CHECK (
                assignment IS NULL
                OR assignment IN ('member', 'guest', 'several', 'noise')
            )
        )
        """
    )
    _kind_check(KINDS_SQL)


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'voices_to_name'")
    _kind_check(KINDS_SQL_BEFORE)
    op.execute("DROP TABLE IF EXISTS session_voices")
    op.execute("DROP TABLE IF EXISTS room_recording_parts")
    op.execute("ALTER TABLE transcript_segments DROP COLUMN IF EXISTS voice_number")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS voices_named_at")
    op.execute(
        "ALTER TABLE sessions DROP CONSTRAINT IF EXISTS ck_sessions_recording_source"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS recording_source")
