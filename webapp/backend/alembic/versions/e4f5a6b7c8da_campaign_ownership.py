"""Campaign ownership, and offers to transfer it (#644)

"GM" meant two things: *runs the game* and *is responsible for the campaign*.
Any GM could trash or archive the campaign, nobody could make anyone a GM, the
last GM could never step down, and hosted billing (#642) needs one accountable
account per campaign that is not tied to who runs the game. So ownership
becomes a property of the campaign:

* ``campaigns.owner_id`` — NOT NULL, FK ``users`` ON DELETE RESTRICT. The owner
  is always a member (player or GM) and owning grants no content access.
* ``campaign_ownership_offers`` — ownership moves only when the recipient
  accepts. ``outcome`` is TEXT + CHECK, like ``invite_redemptions.outcome``, and
  a partial unique index allows at most one open offer per campaign.

All raw SQL for the house reasons (CLAUDE.md): ``op.create_table`` with
``sa.Enum`` emits a spurious ``CREATE TYPE`` under SQLAlchemy 2.x.

**Backfill.** Each campaign is owned by its **earliest-joined GM**
(``campaign_members.joined_at``, then ``user_id`` as a deterministic tiebreak).
Nearly every campaign has exactly one GM; the rule only decides the co-GM
campaigns imports produce (the #411 shape).

**Fail loudly.** A campaign with no GM has nobody to inherit it, and there is no
right answer to guess — not an admin, not the longest-standing player. The
upgrade raises, naming how many and which, before ``owner_id`` becomes NOT NULL,
rather than leaving NULLs or inventing an owner. Before #644 a GM-less campaign
could not arise through the app (the last GM could neither leave nor be
removed), so this fires only on a database edited by hand; the fix is to add a
GM to each named campaign and upgrade again.

The downgrade drops the table and the column; the old schema had nowhere to
hold either. One thing it cannot undo: a campaign whose last GM stepped down
under #644 stays GM-less, and the pre-#644 app has no way to appoint one from
the UI. Add a GM by hand before downgrading such a campaign.

Revision ID: e4f5a6b7c8da
Revises: d3e4f5a6b7c8
Create Date: 2026-09-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e4f5a6b7c8da"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None


#: Kept as one string so the model's ``OFFER_OUTCOMES`` can be compared against
#: it by a test — the CHECK is what actually constrains the column.
OUTCOMES_SQL = "'accepted', 'declined', 'cancelled', 'expired'"


def upgrade() -> None:
    op.execute("ALTER TABLE campaigns ADD COLUMN owner_id UUID")

    # Earliest-joined GM wins; user_id breaks a joined_at tie so two upgrades of
    # the same data always pick the same owner.
    op.execute(
        """
        UPDATE campaigns c
        SET owner_id = first_gm.user_id
        FROM (
            SELECT DISTINCT ON (campaign_id) campaign_id, user_id
            FROM campaign_members
            WHERE role = 'gm'
            ORDER BY campaign_id, joined_at, user_id
        ) AS first_gm
        WHERE first_gm.campaign_id = c.id
        """
    )

    op.execute(
        """
        DO $$
        DECLARE
            orphan_count integer;
            orphan_ids text;
        BEGIN
            SELECT count(*), string_agg(id::text, ', ' ORDER BY id)
            INTO orphan_count, orphan_ids
            FROM campaigns
            WHERE owner_id IS NULL;

            IF orphan_count > 0 THEN
                RAISE EXCEPTION 'Campaign ownership (#644): % campaign(s) have no GM to become the owner: %. Add a GM to each (campaign_members.role = ''gm'') and run the upgrade again.',
                    orphan_count, orphan_ids;
            END IF;
        END
        $$;
        """
    )

    op.execute("ALTER TABLE campaigns ALTER COLUMN owner_id SET NOT NULL")
    op.execute(
        "ALTER TABLE campaigns "
        "ADD CONSTRAINT campaigns_owner_id_fkey "
        "FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE RESTRICT"
    )

    op.execute(
        f"""
        CREATE TABLE campaign_ownership_offers (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL
                          REFERENCES campaigns (id) ON DELETE CASCADE,
            from_user_id  UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            to_user_id    UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at    TIMESTAMPTZ NOT NULL,
            resolved_at   TIMESTAMPTZ,
            outcome       TEXT,
            CONSTRAINT ck_campaign_ownership_offers_outcome
                CHECK (outcome IN ({OUTCOMES_SQL})),
            CONSTRAINT ck_campaign_ownership_offers_resolved
                CHECK ((resolved_at IS NULL) = (outcome IS NULL)),
            CONSTRAINT ck_campaign_ownership_offers_not_self
                CHECK (from_user_id <> to_user_id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_campaign_ownership_offers_one_open "
        "ON campaign_ownership_offers (campaign_id) WHERE resolved_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS campaign_ownership_offers")
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS campaigns_owner_id_fkey"
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS owner_id")
