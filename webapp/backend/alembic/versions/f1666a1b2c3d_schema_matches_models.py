"""The database's indexes tidied, and five unread columns dropped (#1666).

* **22 indexes go.** On each table another index starts with the same
  columns, so every read they served is served by that one; each cost a
  little on every write.
* **Four come**, on foreign keys whose parent rows are deleted: without one,
  deleting a session, a campaign or a page reads the whole table.
* **``campaign_members.character_*`` go.** ``c4d5e6f7a8b0`` (#330) copied them
  to ``campaign_characters`` and left them, for a later migration to drop once
  nothing read them. Nothing has since 4.x, but the names, notes and links a
  player wrote were still there and in every backup, where erasing the
  player's data could not reach them.

**A table another role owns** keeps its indexes as they are. Some older
installs have ``npcs`` and ``npc_appearances`` from before the database roles
were split, owned by the administrative role, and only an owner may add an
index. It only makes a delete quicker, so the update goes on without it;
"Upgrading to 5.5.0" in ``docs/OPERATIONS.md`` says how to add it.

**Downgrade** puts the indexes and the empty columns back. What the columns
held is not kept: it is a player's own text from before #330, and the live
copy is in ``campaign_characters``.

Revision ID: f1666a1b2c3d
Revises: f1643a1b2c3d
Create Date: 2026-12-25

"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1666a1b2c3d"
down_revision = "f1643a1b2c3d"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

#: (index, table, column), each covered by another index of its table.
REDUNDANT = (
    ("ix_attendance_proposals_session_id", "attendance_proposals", "session_id"),
    ("ix_audit_logs_campaign_id", "audit_logs", "campaign_id"),
    ("ix_campaign_characters_campaign", "campaign_characters", "campaign_id"),
    ("ix_campaign_storylines_campaign_id", "campaign_storylines", "campaign_id"),
    ("ix_content_packs_system_id", "content_packs", "system_id"),
    ("ix_foundry_suggestions_character_id", "foundry_suggestions", "character_id"),
    ("ix_game_system_schemas_system_id", "game_system_schemas", "system_id"),
    ("ix_generation_results_campaign_id", "generation_results", "campaign_id"),
    ("ix_line_of_the_night_votes_session_id", "line_of_the_night_votes", "session_id"),
    ("ix_platform_links_user_id", "platform_links", "user_id"),
    ("ix_reference_entries_pack_id", "reference_entries", "pack_id"),
    (
        "ix_session_at_risk_notified_session_id",
        "session_at_risk_notified",
        "session_id",
    ),
    ("ix_session_attendance_session_id", "session_attendance", "session_id"),
    ("ix_session_feedback_session_id", "session_feedback", "session_id"),
    (
        "ix_session_pending_corrections_session",
        "session_pending_corrections",
        "session_id",
    ),
    ("ix_session_reminders_sent_session_id", "session_reminders_sent", "session_id"),
    ("ix_session_usage_campaign_id", "session_usage", "campaign_id"),
    ("ix_sessions_campaign_id", "sessions", "campaign_id"),
    ("ix_transcript_feedback_session_id", "transcript_feedback", "session_id"),
    ("ix_transcript_segments_session_id", "transcript_segments", "session_id"),
    ("ix_votes_time_slot_id", "votes", "time_slot_id"),
    ("ix_wiki_events_campaign_id", "wiki_events", "campaign_id"),
)

#: (index, table, column)
ADDED = (
    ("ix_notifications_campaign_id", "notifications", "campaign_id"),
    ("ix_character_sheets_lore_entry_id", "character_sheets", "lore_entry_id"),
    (
        "ix_lore_session_appearances_session_id",
        "lore_session_appearances",
        "session_id",
    ),
    ("ix_npc_appearances_session_id", "npc_appearances", "session_id"),
)

OLD_TEXT_COLUMNS = (
    "character_name",
    "character_pronouns",
    "character_sheet_url",
    "character_sheet_notes",
)
OLD_PAGE_FK = "fk_campaign_members_character_lore_entry_id_lore_entries"


def _owned(table: str) -> bool:
    """Whether the role running this may change the table's indexes."""
    return bool(
        op.get_bind().scalar(
            sa.text(
                "select pg_has_role(current_user, relowner, 'USAGE') from pg_class "
                "where relname = :table and relnamespace = 'public'::regnamespace"
            ),
            {"table": table},
        )
    )


def upgrade() -> None:
    for name, table, column in ADDED:
        if _owned(table):
            op.create_index(name, table, [column])
        else:
            log.warning(
                "Left out the index %s: another database role owns %s. See "
                '"Upgrading to 5.5.0" in docs/OPERATIONS.md.',
                name,
                table,
            )
    for name, table, _column in REDUNDANT:
        op.drop_index(name, table_name=table)
    for column in (*OLD_TEXT_COLUMNS, "character_lore_entry_id"):
        op.drop_column("campaign_members", column)


def downgrade() -> None:
    for column in OLD_TEXT_COLUMNS:
        op.add_column("campaign_members", sa.Column(column, sa.Text(), nullable=True))
    op.add_column(
        "campaign_members",
        sa.Column(
            "character_lore_entry_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        OLD_PAGE_FK,
        "campaign_members",
        "lore_entries",
        ["character_lore_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )
    for name, table, column in REDUNDANT:
        op.create_index(name, table, [column])
    for name, table, _column in ADDED:
        if _owned(table):
            op.drop_index(name, table_name=table, if_exists=True)
