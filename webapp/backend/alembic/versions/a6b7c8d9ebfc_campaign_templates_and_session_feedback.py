"""Campaign templates, the one-shot preset, and the star-and-wish prompt (#727)

Lane 1's Home page asks for three things the schema could not answer.

**"How do you want to start?"** (IS-356) offers a template or the one-shot
preset, and both need somewhere to put what they chose. Two columns on
``campaigns``:

* ``is_one_shot`` — a flag on an ordinary campaign rather than a second kind of
  row. Everything a one-shot is (one session, trimmed reminders, no running
  journal), a campaign already does; the flag exists so the UI can *say* what
  this is, and so that nothing downstream has to learn a new shape. Defaults
  false, which every existing campaign correctly is.
* ``default_scheduling_mode`` — what a *new* session in this campaign should
  default to. Sessions have always carried their own ``scheduling_mode`` and
  still do; this is the campaign's preference, which the templates set and the
  New session form will read. NULL means "no preference", which is what every
  campaign that predates this column has and is exactly today's behaviour:
  **nothing in the backend reads this column yet.** It is written by the
  templates, returned in the campaign response, and that is all. TEXT + CHECK
  rather than reusing the ``schedulingmode`` PostgreSQL enum, per the house
  rule — see ``d3e4f5a6b7c8_campaign_invites`` — and the allowed values are
  hoisted into a module constant so a test can compare them against
  ``app.models.campaign.DEFAULT_SCHEDULING_MODES``.

**"One star, one wish"** (IS-213) needs a table, and the interesting column in
it is ``dismissed``. The prompt is asked **once**, the day after a session, and
never again (IS-216) — so "Not this time" has to be *stored*, because a missing
row and a declined prompt would otherwise be the same nothing and the card
would come back on the next page load. A row with both texts NULL and
``dismissed = TRUE`` is that refusal.

``signed`` is the other promise: the GM's read returns a name only where it is
true — "without names, unless you put yours in". ``user_id`` is kept either
way, because the once-per-person rule needs it and because an unsigned line is
unattributed, not anonymous: it stays subject to account deletion and to
per-member erasure like anything else a person wrote.

Both texts are capped at 500 characters by a CHECK as well as by the request
schema. "A line each" is the instruction; the cap is what stops a paste of a
whole session's notes being stored rather than refused.

No backfill and no data touched: three additions, all with defaults or NULLs
that mean "as before".

Revision ID: a6b7c8d9ebfc
Revises: f5a6b7c8d9eb
Create Date: 2026-09-22

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a6b7c8d9ebfc"
down_revision = "f5a6b7c8d9eb"
branch_labels = None
depends_on = None


#: Kept as one string per CHECK so ``app.models.campaign``'s tuple can be
#: compared against it by a test — the CHECK is what actually constrains the
#: column, so a model tuple that disagrees means one of the two is wrong.
SCHEDULING_MODES_SQL = "'vote', 'direct', 'tentative'"

#: Matches ``app.models.session_feedback.MAX_FEEDBACK_LENGTH``.
MAX_FEEDBACK_LENGTH = 500


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN is_one_shot BOOLEAN NOT NULL DEFAULT FALSE"
    )
    op.execute("ALTER TABLE campaigns ADD COLUMN default_scheduling_mode TEXT")
    op.execute(
        f"""
        ALTER TABLE campaigns
        ADD CONSTRAINT ck_campaigns_default_scheduling_mode
        CHECK (default_scheduling_mode IS NULL
               OR default_scheduling_mode IN ({SCHEDULING_MODES_SQL}))
        """
    )

    op.execute(
        f"""
        CREATE TABLE session_feedback (
            id          UUID PRIMARY KEY,
            session_id  UUID NOT NULL
                        REFERENCES sessions (id) ON DELETE CASCADE,
            user_id     UUID NOT NULL
                        REFERENCES users (id) ON DELETE CASCADE,
            star        TEXT,
            wish        TEXT,
            signed      BOOLEAN NOT NULL DEFAULT FALSE,
            dismissed   BOOLEAN NOT NULL DEFAULT FALSE,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_session_feedback_session_user
                UNIQUE (session_id, user_id),
            CONSTRAINT ck_session_feedback_star_length
                CHECK (star IS NULL OR char_length(star) <= {MAX_FEEDBACK_LENGTH}),
            CONSTRAINT ck_session_feedback_wish_length
                CHECK (wish IS NULL OR char_length(wish) <= {MAX_FEEDBACK_LENGTH})
        )
        """
    )
    # The GM's read is "every row for this session", and the prompt's own
    # lookup is "has this person answered this session". The unique constraint
    # above indexes (session_id, user_id) and would serve both, but the model
    # declares `index=True` on the column, so the index is created here too
    # rather than letting `create_all` and the migration disagree about the
    # schema they produce.
    op.execute(
        "CREATE INDEX ix_session_feedback_session_id ON session_feedback (session_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS session_feedback")
    op.execute(
        "ALTER TABLE campaigns "
        "DROP CONSTRAINT IF EXISTS ck_campaigns_default_scheduling_mode"
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS default_scheduling_mode")
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS is_one_shot")
