"""Notifications, their settings, campaign mutes, and users.pronouns (#655, #653)

Quest Board could already *tell* people things — a Discord post, a reminder
email, a calendar invite — but only through a guild. Every bot emit returns
early without a ``guild_id``, so a self-hoster running without Discord had no
way at all to learn that a vote had opened or a transcript was waiting. The
"Needs you" aggregate (#368) closed part of that by showing what is *still*
pending, but nothing recorded that something had *happened*. These four tables
are that record.

* ``notifications`` — one row per (recipient, event). It stores a **reference**
  to the subject (``subject_type`` + ``subject_id``), never rendered text: the
  sentence is built at read time against the reader's current permissions, so
  a notification about a session in a campaign they have since left reads "No
  longer available" rather than leaking the title it had when it fired. Text in
  the row would freeze the permission check along with the wording, and the
  permission check is precisely the part that must not freeze.
  ``subject_id`` is deliberately **not** a foreign key: one column referring to
  five tables cannot be, and a dangling reference is a wanted outcome — it is
  how the renderer learns the subject is gone.
* ``notification_settings`` — the grid, one row per decision a user has made.
  Absent means the default, and the default is **off** for every external
  channel. In-app is not a channel and has no row: writing the notification is
  not optional.
* ``campaign_mutes`` — "this campaign, quietly". Rows are still written (the
  history is the truth), but nothing leaves the instance for a muted campaign
  and its unread rows do not raise the bell's badge.
* ``notification_deliveries`` — the idempotency guard. A Celery retry that has
  already sent the email finds its row and stops.

**The backfill.** Everyone whose ``users.recap_email_opt_in`` is true gets an
explicit ``(sessions, email, true)`` row, so nobody's mail changes on upgrade:
the one email Quest Board sends today off a per-user opt-in keeps being sent to
exactly the same people, now through the grid. The column itself is **kept**,
not dropped — the old Profile page still reads and writes it, and
``notification_settings_service`` treats it as the *default* for that one cell
when no explicit row exists. That fallback is what makes a ``create_all``
schema (the test suite's, which never runs this migration) behave like a
migrated one, the same self-healing idea as the built-in game systems.

``users.pronouns`` rides along (#653): free text, because a fixed list gets
somebody wrong, bounded at 40 characters by a CHECK, because it is rendered
inline beside a name.

Raw SQL and TEXT + CHECK rather than ``sa.Enum``, per the house rule — see
``d3e4f5a6b7c8_campaign_invites``. The allowed values are hoisted into module
constants so a test can compare them against the model's tuples.

Revision ID: f5a6b7c8d9eb
Revises: e4f5a6b7c8da
Create Date: 2026-09-21

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f5a6b7c8d9eb"
down_revision = "e4f5a6b7c8da"
branch_labels = None
depends_on = None


#: Kept as one string per CHECK so ``app.models.notification``'s tuples can be
#: compared against them by a test — the CHECK is what actually constrains the
#: column, so the model's tuple has to be the same list or one of them is wrong.
KINDS_SQL = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite'"
)
SUBJECT_TYPES_SQL = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', 'membership'"
)
CATEGORIES_SQL = "'sessions', 'discussions', 'wiki', 'gm_tasks'"
CHANNELS_SQL = "'email', 'discord_dm'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE notifications (
            id            UUID PRIMARY KEY,
            user_id       UUID NOT NULL
                          REFERENCES users (id) ON DELETE CASCADE,
            campaign_id   UUID REFERENCES campaigns (id) ON DELETE CASCADE,
            kind          TEXT NOT NULL,
            subject_type  TEXT NOT NULL,
            subject_id    UUID NOT NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            read_at       TIMESTAMPTZ,
            CONSTRAINT ck_notifications_kind CHECK (kind IN ({KINDS_SQL})),
            CONSTRAINT ck_notifications_subject_type
                CHECK (subject_type IN ({SUBJECT_TYPES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_notifications_user_created "
        "ON notifications (user_id, created_at)"
    )

    op.execute(
        f"""
        CREATE TABLE notification_settings (
            user_id   UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            category  TEXT NOT NULL,
            channel   TEXT NOT NULL,
            enabled   BOOLEAN NOT NULL,
            PRIMARY KEY (user_id, category, channel),
            CONSTRAINT ck_notification_settings_category
                CHECK (category IN ({CATEGORIES_SQL})),
            CONSTRAINT ck_notification_settings_channel
                CHECK (channel IN ({CHANNELS_SQL}))
        )
        """
    )

    op.execute(
        """
        CREATE TABLE campaign_mutes (
            user_id      UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            muted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, campaign_id)
        )
        """
    )

    op.execute(
        f"""
        CREATE TABLE notification_deliveries (
            notification_id  UUID NOT NULL
                             REFERENCES notifications (id) ON DELETE CASCADE,
            channel          TEXT NOT NULL,
            sent_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (notification_id, channel),
            CONSTRAINT ck_notification_deliveries_channel
                CHECK (channel IN ({CHANNELS_SQL}))
        )
        """
    )

    # The carry-over. Explicit rows rather than relying on the service's
    # fallback alone, so the grid a person opens shows the truth they already
    # chose instead of a default that happens to agree with it.
    op.execute(
        """
        INSERT INTO notification_settings (user_id, category, channel, enabled)
        SELECT id, 'sessions', 'email', TRUE
        FROM users
        WHERE recap_email_opt_in = TRUE
        ON CONFLICT DO NOTHING
        """
    )

    op.execute("ALTER TABLE users ADD COLUMN pronouns TEXT")
    op.execute(
        """
        ALTER TABLE users ADD CONSTRAINT ck_users_pronouns_length
        CHECK (pronouns IS NULL OR char_length(pronouns) <= 40)
        """
    )


def downgrade() -> None:
    # Nothing is written back into ``recap_email_opt_in``: the column was never
    # dropped, so it still holds what it held, and a grid row that disagrees
    # with it was a later, deliberate choice the user made in the new UI. On a
    # rollback the old Profile page is the only thing reading it again, and
    # honouring the older value is the conservative answer — the new one was
    # made against a UI that no longer exists.
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_pronouns_length")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS pronouns")
    op.execute("DROP TABLE IF EXISTS notification_deliveries")
    op.execute("DROP TABLE IF EXISTS campaign_mutes")
    op.execute("DROP TABLE IF EXISTS notification_settings")
    op.execute("DROP TABLE IF EXISTS notifications")
