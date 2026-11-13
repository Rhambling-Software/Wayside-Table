"""Foundry journals for wiki pages (#13, D362).

Widens two CHECK constraints and nothing else: ``foundry_commands.kind`` gains
``create_journal`` and ``update_journal``, and ``foundry_links.document_type``
gains ``'JournalEntry'``. No table or column changes, no data moves.

Raw SQL, as the house style has it. Each constraint is dropped and added again
(a CHECK cannot be altered in place).

**Downgrade** puts the narrow lists back. It first deletes the journal links
and the journal commands, which the narrower CHECKs could not hold; those rows
are records of what was sent, and the journals already made in a Foundry world
are untouched (the next send of that page would make a new one).

Revision ID: c6004a1b2c3d
Revises: b6003a1b2c3d
Create Date: 2026-11-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c6004a1b2c3d"
down_revision = "b6003a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE foundry_commands DROP CONSTRAINT IF EXISTS ck_foundry_commands_kind"
    )
    op.execute(
        "ALTER TABLE foundry_commands ADD CONSTRAINT ck_foundry_commands_kind "
        "CHECK (kind IN ('create_actor', 'update_actor', "
        "'create_journal', 'update_journal'))"
    )
    op.execute(
        "ALTER TABLE foundry_links DROP CONSTRAINT IF EXISTS ck_foundry_links_doctype"
    )
    op.execute(
        "ALTER TABLE foundry_links ADD CONSTRAINT ck_foundry_links_doctype "
        "CHECK (document_type IN ('Actor', 'JournalEntry'))"
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM foundry_commands "
        "WHERE kind IN ('create_journal', 'update_journal')"
    )
    op.execute("DELETE FROM foundry_links WHERE document_type = 'JournalEntry'")
    op.execute(
        "ALTER TABLE foundry_commands DROP CONSTRAINT IF EXISTS ck_foundry_commands_kind"
    )
    op.execute(
        "ALTER TABLE foundry_commands ADD CONSTRAINT ck_foundry_commands_kind "
        "CHECK (kind IN ('create_actor', 'update_actor'))"
    )
    op.execute(
        "ALTER TABLE foundry_links DROP CONSTRAINT IF EXISTS ck_foundry_links_doctype"
    )
    op.execute(
        "ALTER TABLE foundry_links ADD CONSTRAINT ck_foundry_links_doctype "
        "CHECK (document_type IN ('Actor'))"
    )
