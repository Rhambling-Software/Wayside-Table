"""Discussions: threads, posts, their audiences, follows and reads (lane 7, #733)

Five new tables, and nothing existing changes (see
:mod:`app.models.discussion` for what each is):

* ``discussion_threads`` — a question, discussion or rumour; what it is about
  (a session, a wiki article, or a rumour's quest: at most one); its audience;
  a question's answer and a rumour's verdict; lock and soft delete.
* ``discussion_posts`` — the posts, each perhaps with a narrower audience of
  its own (a GM's note), hidden/edited marks and the canon columns.
* ``discussion_audience_people`` — the named people and characters of a
  ``chosen`` audience, for a thread or a post.
* ``discussion_follows`` and ``discussion_reads``.

``discussion_threads.answer_post_id`` and ``discussion_posts.thread_id`` point
at each other, so the answer's foreign key is added once both tables exist.

The notification kinds for discussions are not here: telling people is lane 7's
second server PR, which widens ``ck_notifications_kind`` itself.

**Downgrade** drops the five tables. Every thread and post goes with them;
nothing older held them.

Revision ID: 7d15c0a1b2e3
Revises: c3d5e7f9a1b2
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7d15c0a1b2e3"
down_revision = "c3d5e7f9a1b2"
branch_labels = None
depends_on = None

#: ``app.models.discussion`` and ``app.models.audience`` spell the same lists
#: (a test holds them equal).
THREAD_KINDS = ("question", "discussion", "rumour")
AUDIENCE_KINDS = ("table", "party", "mine", "chosen", "gm")
VERDICTS = ("confirmed", "denied")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS discussion_threads (
            id               UUID PRIMARY KEY,
            campaign_id      UUID NOT NULL
                             REFERENCES campaigns (id) ON DELETE CASCADE,
            kind             TEXT NOT NULL,
            title            TEXT NOT NULL,
            started_by       UUID REFERENCES users (id) ON DELETE SET NULL,
            session_id       UUID REFERENCES sessions (id) ON DELETE SET NULL,
            lore_entry_id    UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            plot_thread_id   UUID REFERENCES plot_threads (id) ON DELETE SET NULL,
            audience_kind    TEXT NOT NULL,
            audience_user_id UUID REFERENCES users (id) ON DELETE SET NULL,
            answer_post_id   UUID,
            verdict          TEXT,
            verdict_by       UUID REFERENCES users (id) ON DELETE SET NULL,
            verdict_at       TIMESTAMPTZ,
            locked_at        TIMESTAMPTZ,
            locked_by        UUID REFERENCES users (id) ON DELETE SET NULL,
            deleted_at       TIMESTAMPTZ,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_post_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_discussion_threads_kind CHECK ({_in("kind", THREAD_KINDS)}),
            CONSTRAINT ck_discussion_threads_audience_kind
                CHECK ({_in("audience_kind", AUDIENCE_KINDS)}),
            CONSTRAINT ck_discussion_threads_verdict
                CHECK (verdict IS NULL OR {_in("verdict", VERDICTS)}),
            CONSTRAINT ck_discussion_threads_about
                CHECK (num_nonnulls(session_id, lore_entry_id, plot_thread_id) <= 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_discussion_threads_campaign_last_post "
        "ON discussion_threads (campaign_id, last_post_at)"
    )
    for column in ("session_id", "lore_entry_id", "plot_thread_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_discussion_threads_{column} "
            f"ON discussion_threads ({column})"
        )

    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS discussion_posts (
            id                  UUID PRIMARY KEY,
            thread_id           UUID NOT NULL
                                REFERENCES discussion_threads (id) ON DELETE CASCADE,
            author_id           UUID REFERENCES users (id) ON DELETE SET NULL,
            body                TEXT NOT NULL,
            audience_kind       TEXT,
            audience_user_id    UUID REFERENCES users (id) ON DELETE SET NULL,
            hidden_at           TIMESTAMPTZ,
            hidden_by           UUID REFERENCES users (id) ON DELETE SET NULL,
            edited_at           TIMESTAMPTZ,
            edited_by           UUID REFERENCES users (id) ON DELETE SET NULL,
            canon_lore_entry_id UUID
                                REFERENCES lore_entries (id) ON DELETE SET NULL,
            canon_at            TIMESTAMPTZ,
            canon_by            UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_discussion_posts_audience_kind
                CHECK (audience_kind IS NULL OR {_in("audience_kind", AUDIENCE_KINDS)})
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_discussion_posts_thread_created "
        "ON discussion_posts (thread_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_discussion_posts_author_id "
        "ON discussion_posts (author_id)"
    )
    op.execute(
        "ALTER TABLE discussion_threads "
        "DROP CONSTRAINT IF EXISTS fk_discussion_threads_answer_post_id"
    )
    op.execute(
        "ALTER TABLE discussion_threads ADD CONSTRAINT "
        "fk_discussion_threads_answer_post_id FOREIGN KEY (answer_post_id) "
        "REFERENCES discussion_posts (id) ON DELETE SET NULL"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS discussion_audience_people (
            id           UUID PRIMARY KEY,
            thread_id    UUID REFERENCES discussion_threads (id) ON DELETE CASCADE,
            post_id      UUID REFERENCES discussion_posts (id) ON DELETE CASCADE,
            user_id      UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id UUID
                         REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_discussion_audience_people_owner
                CHECK (num_nonnulls(thread_id, post_id) = 1),
            CONSTRAINT ck_discussion_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    for column in ("thread_id", "post_id", "user_id", "character_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_discussion_audience_people_{column} "
            f"ON discussion_audience_people ({column})"
        )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS discussion_follows (
            user_id    UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            thread_id  UUID NOT NULL
                       REFERENCES discussion_threads (id) ON DELETE CASCADE,
            following  BOOLEAN NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, thread_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_discussion_follows_thread_id "
        "ON discussion_follows (thread_id)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS discussion_reads (
            user_id   UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            thread_id UUID NOT NULL
                      REFERENCES discussion_threads (id) ON DELETE CASCADE,
            read_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, thread_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_discussion_reads_thread_id "
        "ON discussion_reads (thread_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS discussion_reads")
    op.execute("DROP TABLE IF EXISTS discussion_follows")
    op.execute("DROP TABLE IF EXISTS discussion_audience_people")
    op.execute(
        "ALTER TABLE IF EXISTS discussion_threads "
        "DROP CONSTRAINT IF EXISTS fk_discussion_threads_answer_post_id"
    )
    op.execute("DROP TABLE IF EXISTS discussion_posts")
    op.execute("DROP TABLE IF EXISTS discussion_threads")
