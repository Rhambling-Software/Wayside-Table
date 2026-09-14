"""Campaign invites with expiry, usage limits and join approval (#643)

Each campaign had one ``campaigns.invite_code`` that anyone could use any number
of times, for ever. A link pasted into a group chat once stayed a way into that
campaign's transcripts and summaries until a GM thought to regenerate it. This
replaces the column with invites a GM issues, each able to expire, run out and
be revoked.

Four changes, all raw SQL for the house reasons (CLAUDE.md): ``op.create_table``
with ``sa.Enum`` emits a spurious ``CREATE TYPE`` under SQLAlchemy 2.x, and the
one enum-shaped column here (``invite_redemptions.outcome``) is TEXT with a
CHECK, like ``generation_results.status``.

* ``campaign_invites`` — one row per link. **The code stays plaintext**, on
  purpose: a GM needs to copy an active link again, and a database leak already
  exposes everything an invite would open. With expiry, hashing costs usability
  and buys little (#642 floated it; #643 reverses that).
* ``invite_redemptions`` — the audit trail: which link each person arrived
  through, and whether it let them in or queued a request.
* ``campaign_join_requests`` — people waiting for a GM's approval. A separate
  table rather than a status on ``campaign_members``: membership is checked in
  dozens of places, and a pending row there would grant access anywhere a status
  filter was forgotten. Nothing reads this table to authorise anything, so it
  fails closed.
* ``campaigns.join_requires_approval`` — the per-campaign GM setting. Default
  false, which is today's behaviour.

**Backfill.** Every existing code becomes an invite that expires **seven days
after the upgrade**, with no use limit, labelled "Original invite link". That
is the decision recorded on #642: links already out in the world keep working
long enough for a GM to notice and issue new ones, and then stop. Only then is
``campaigns.invite_code`` dropped (its unique constraint goes with it).

The downgrade puts the column back and restores each campaign's newest live
invite code into it, so a rollback leaves a GM with a working link rather than
none. Invites past their expiry, used up or revoked are not restored — reviving
them would reopen exactly what their GM closed.

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-09-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d3e4f5a6b7c8"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


#: Kept as one string so the model's ``REDEMPTION_OUTCOMES`` can be compared
#: against it by a test — the CHECK is what actually constrains the column.
OUTCOMES_SQL = "'joined', 'requested'"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE campaign_invites (
            id           UUID PRIMARY KEY,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            code         TEXT NOT NULL,
            label        TEXT,
            created_by   UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at   TIMESTAMPTZ,
            max_uses     INTEGER,
            use_count    INTEGER NOT NULL DEFAULT 0,
            revoked_at   TIMESTAMPTZ,
            CONSTRAINT uq_campaign_invites_code UNIQUE (code),
            CONSTRAINT ck_campaign_invites_max_uses
                CHECK (max_uses IS NULL OR max_uses > 0),
            CONSTRAINT ck_campaign_invites_use_count CHECK (use_count >= 0)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_campaign_invites_campaign_id ON campaign_invites (campaign_id)"
    )

    op.execute(
        f"""
        CREATE TABLE invite_redemptions (
            id           UUID PRIMARY KEY,
            invite_id    UUID NOT NULL
                         REFERENCES campaign_invites (id) ON DELETE CASCADE,
            user_id      UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            redeemed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            outcome      TEXT NOT NULL,
            CONSTRAINT ck_invite_redemptions_outcome
                CHECK (outcome IN ({OUTCOMES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_invite_redemptions_invite_id ON invite_redemptions (invite_id)"
    )
    op.execute(
        "CREATE INDEX ix_invite_redemptions_campaign_id "
        "ON invite_redemptions (campaign_id)"
    )

    op.execute(
        """
        CREATE TABLE campaign_join_requests (
            id           UUID PRIMARY KEY,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            user_id      UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            invite_id    UUID REFERENCES campaign_invites (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_campaign_join_requests_campaign_user
                UNIQUE (campaign_id, user_id)
        )
        """
    )

    op.execute(
        "ALTER TABLE campaigns "
        "ADD COLUMN join_requires_approval BOOLEAN NOT NULL DEFAULT false"
    )

    # The backfill: every live code keeps working for seven days, then stops.
    op.execute(
        """
        INSERT INTO campaign_invites
            (id, campaign_id, code, label, created_at, expires_at,
             max_uses, use_count)
        SELECT gen_random_uuid(), id, invite_code, 'Original invite link',
               now(), now() + interval '7 days', NULL, 0
        FROM campaigns
        WHERE invite_code IS NOT NULL
        """
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN invite_code")


def downgrade() -> None:
    op.execute("ALTER TABLE campaigns ADD COLUMN invite_code TEXT")
    op.execute(
        "ALTER TABLE campaigns "
        "ADD CONSTRAINT uq_campaigns_invite_code UNIQUE (invite_code)"
    )
    op.execute(
        """
        UPDATE campaigns c
        SET invite_code = (
            SELECT i.code
            FROM campaign_invites i
            WHERE i.campaign_id = c.id
              AND i.revoked_at IS NULL
              AND (i.expires_at IS NULL OR i.expires_at > now())
              AND (i.max_uses IS NULL OR i.use_count < i.max_uses)
            ORDER BY i.created_at DESC
            LIMIT 1
        )
        """
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS join_requires_approval")
    op.execute("DROP TABLE IF EXISTS campaign_join_requests")
    op.execute("DROP TABLE IF EXISTS invite_redemptions")
    op.execute("DROP TABLE IF EXISTS campaign_invites")
