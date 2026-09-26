"""The server has an owner (D68, IS-397, lane 9 A)

Until now nothing on an instance was accountable for it: any administrator
could demote or delete the last other administrator, or delete their own
account, leaving Admin unreachable. #835/#837 already refuse the "zero
administrators left" cases. This adds a narrower, permanent role on top:
**the server owner**, exactly one person (or nobody), who cannot be demoted,
deleted, or delete themselves without first handing the server on.

* ``users.is_server_owner`` — boolean, NOT NULL DEFAULT false, with a partial
  unique index on ``(from_user_id)``-shaped reasoning applied to ``users``
  itself: ``uq_users_one_server_owner`` on ``(is_server_owner)`` WHERE
  ``is_server_owner``, so at most one row can ever hold it.
* ``server_ownership_offers`` — modelled on ``campaign_ownership_offers``
  (#644), minus a ``campaign_id``: this server has exactly one owner, not one
  per campaign, so there is nothing to partition the "one open offer" index
  by. ``uq_server_ownership_offers_one_open`` is therefore on
  ``from_user_id`` — in practice the same as "at most one, full stop", since
  ``from_user_id`` can only ever be the current owner.
* ``ck_notifications_kind`` gains ``server_ownership_offer`` (the offer
  itself) and ``campaign_handed_on`` (API-015's "both are told" when an admin
  reassigns a campaign, ``ownership_service.reassign_owner``). The offer's
  own resolution reuses the existing ``ownership_answered`` kind, told apart
  from a campaign offer's by ``subject_type``.
* ``ck_notifications_subject_type`` gains ``server_ownership_offer``.

**Backfill (A3, D140):** the actor of the earliest ``admin.setup.finished``
audit event, if that account is still an administrator; otherwise the
earliest-created administrator; otherwise nobody — a server with no
administrators has no owner, and the next CLI grant (``set_owner``) makes one.
A server that already has an owner from a previous run of this migration
(there is not one, but the backfill is written to be safe to re-run) is left
alone.

All raw SQL for the house reasons (CLAUDE.md): ``op.create_table`` with
``sa.Enum`` emits a spurious ``CREATE TYPE`` under SQLAlchemy 2.x.

Revision ID: f1a3c5e7b9d2
Revises: c4e6a8b0d2f1
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1a3c5e7b9d2"
down_revision = "c4e6a8b0d2f1"
branch_labels = None
depends_on = None


#: Kept as one string so ``app.models.campaign_ownership_offer.OFFER_OUTCOMES``
#: (reused by the server offer model) can be compared against it by a test.
OUTCOMES_SQL = "'accepted', 'declined', 'cancelled', 'expired'"

#: The widened notification kinds, compared by a test against
#: ``app.models.notification.NOTIFICATION_KINDS`` — the CHECK is what
#: constrains the column, so the two lists must be one list.
KINDS_SQL = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on'"
)

#: What ``7e5afe7a1b2c`` wrote, and what ``downgrade`` narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting'"
)

#: Likewise for ``ck_notifications_subject_type``, against
#: ``app.models.notification.SUBJECT_TYPES``.
SUBJECT_TYPES_SQL = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', "
    "'membership', 'server_ownership_offer'"
)
SUBJECT_TYPES_SQL_BEFORE = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', " "'membership'"
)


def _kind_check(kinds_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        f"""
        ALTER TABLE notifications
        ADD CONSTRAINT ck_notifications_kind
        CHECK (kind IN ({kinds_sql}))
        """
    )


def _subject_type_check(subject_types_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications "
        "DROP CONSTRAINT IF EXISTS ck_notifications_subject_type"
    )
    op.execute(
        f"""
        ALTER TABLE notifications
        ADD CONSTRAINT ck_notifications_subject_type
        CHECK (subject_type IN ({subject_types_sql}))
        """
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users ADD COLUMN is_server_owner BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_users_one_server_owner "
        "ON users (is_server_owner) WHERE is_server_owner"
    )

    op.execute(
        f"""
        CREATE TABLE server_ownership_offers (
            id            UUID PRIMARY KEY,
            from_user_id  UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            to_user_id    UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at    TIMESTAMPTZ NOT NULL,
            resolved_at   TIMESTAMPTZ,
            outcome       TEXT,
            CONSTRAINT ck_server_ownership_offers_outcome
                CHECK (outcome IN ({OUTCOMES_SQL})),
            CONSTRAINT ck_server_ownership_offers_resolved
                CHECK ((resolved_at IS NULL) = (outcome IS NULL)),
            CONSTRAINT ck_server_ownership_offers_not_self
                CHECK (from_user_id <> to_user_id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_server_ownership_offers_one_open "
        "ON server_ownership_offers (from_user_id) WHERE resolved_at IS NULL"
    )

    _kind_check(KINDS_SQL)
    _subject_type_check(SUBJECT_TYPES_SQL)

    # ── Backfill (A3, D140) ──────────────────────────────────────────────────
    op.execute(
        """
        DO $$
        DECLARE
            chosen_owner UUID;
        BEGIN
            -- Nothing to do if a previous run already picked one.
            IF EXISTS (SELECT 1 FROM users WHERE is_server_owner) THEN
                RETURN;
            END IF;

            -- The actor of the earliest admin.setup.finished event, if they
            -- are still an administrator.
            SELECT al.actor_id INTO chosen_owner
            FROM audit_logs al
            JOIN users u ON u.id = al.actor_id
            WHERE al.event = 'admin.setup.finished' AND u.is_admin
            ORDER BY al.created_at ASC, al.id ASC
            LIMIT 1;

            -- Otherwise the earliest-created administrator.
            IF chosen_owner IS NULL THEN
                SELECT id INTO chosen_owner
                FROM users
                WHERE is_admin
                ORDER BY created_at ASC, id ASC
                LIMIT 1;
            END IF;

            -- Otherwise nobody: a server with no administrators has no owner.
            IF chosen_owner IS NOT NULL THEN
                UPDATE users SET is_server_owner = true WHERE id = chosen_owner;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS server_ownership_offers")
    op.execute("DROP INDEX IF EXISTS uq_users_one_server_owner")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS is_server_owner")

    # The two new kinds cannot survive the narrower CHECK, and the older
    # schema has no page for either to point at. Delivery rows go by cascade.
    op.execute(
        "DELETE FROM notifications "
        "WHERE kind IN ('server_ownership_offer', 'campaign_handed_on')"
    )
    _kind_check(KINDS_SQL_BEFORE)
    op.execute(
        "DELETE FROM notifications WHERE subject_type = 'server_ownership_offer'"
    )
    _subject_type_check(SUBJECT_TYPES_SQL_BEFORE)
