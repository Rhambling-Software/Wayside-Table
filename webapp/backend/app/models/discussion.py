"""ORM models for a campaign's discussions (lane 7, #733, #654, #593).

Five tables. The word "thread" is taken: a *plot thread* is today's quest
(:mod:`app.models.plot_thread`), so these are ``discussion_threads`` and
``discussion_posts``.

``DiscussionThread``
    A question, a discussion or a rumour. It is about at most one thing — a
    session, a wiki article or (a rumour, T6) a quest — and has an audience
    (:mod:`app.services.audience_service`). A question is answered when
    ``answer_post_id`` is set; a rumour is decided when ``verdict`` is.
    ``deleted_at`` is a soft delete, so a GM's "Delete the thread" has an Undo
    (D12).

``DiscussionPost``
    One post. The opening post is the thread's first by ``created_at``, which
    the writer stamps from the wall clock (never ``now()``, the transaction's
    start). ``audience_kind`` is NULL for a post that reaches the whole thread;
    a GM's "note for fewer people" (IS-144) sets it, and a reader sees the post
    only when they are in **both** audiences — thread ∩ post, worked out when
    it is read, so the guarantee holds when membership changes after writing.

``DiscussionAudiencePerson``
    The named people and characters of a ``chosen`` audience, for a thread or
    for a post (exactly one of each pair).

``DiscussionFollow``
    Only an explicit Follow or Unfollow. Who follows by default — the starter,
    anyone who has posted and the GMs — is worked out when it is needed.

``DiscussionRead``
    How far a reader has read a thread: the board's "2 new" and the Contents
    count.

**Never AI context (#654).** Nothing that builds a prompt reads these tables:
an answer reaches the AI only once a GM has made it canon, as an article.
``tests/test_discussions_no_ai.py`` holds the list of modules allowed to import
this one.

The ``canon_*`` columns are "Make it canon" (IS-146, T7(a)), and the wiki
lane's "decided in" (IS-147) can read them.

TEXT + CHECK rather than PG enums, per the house rule; the migration
``7d15c0a1b2e3`` spells the same lists and a test compares them.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list
from app.models.audience import AUDIENCE_KINDS

KIND_QUESTION = "question"
KIND_DISCUSSION = "discussion"
KIND_RUMOUR = "rumour"
#: The CHECK's list, in the form's order.
THREAD_KINDS = (KIND_QUESTION, KIND_DISCUSSION, KIND_RUMOUR)

VERDICT_CONFIRMED = "confirmed"
VERDICT_DENIED = "denied"
VERDICTS = (VERDICT_CONFIRMED, VERDICT_DENIED)

#: At most one thing a thread is about.
ABOUT_CHECK_SQL = "num_nonnulls(session_id, lore_entry_id, plot_thread_id) <= 1"
#: A person row belongs to exactly one thread or post, and names exactly one
#: user or character.
PERSON_OWNER_CHECK_SQL = "num_nonnulls(thread_id, post_id) = 1"
PERSON_WHO_CHECK_SQL = "num_nonnulls(user_id, character_id) = 1"


def utcnow() -> datetime:
    """The wall clock, for every timestamp these tables order by."""
    return datetime.now(timezone.utc)


class DiscussionThread(Base):
    """A question, a discussion or a rumour, and who can see it."""

    __tablename__ = "discussion_threads"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Who started it. Account deletion repoints it to the tombstone; SET NULL
    is the backstop, and reads as "Deleted user" too."""
    imported_starter: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The starter's name as an imported archive gave it, for a thread whose
    starter has no account here (``started_by`` is then NULL)."""

    # ── What it is about: at most one (ABOUT_CHECK_SQL) ──────────────────────
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    plot_thread_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("plot_threads.id", ondelete="SET NULL"),
        nullable=True,
    )
    """A rumour's quest (T6(a): today's ``plot_threads`` row)."""

    # ── Who can see it (audience_service) ────────────────────────────────────
    audience_kind: Mapped[str] = mapped_column(Text, nullable=False)
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The one player of a ``mine`` audience."""
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    """``party``: which party (D168, lane 8 PR 3). NULL is the main party."""

    # ── A question's answer, a rumour's verdict ──────────────────────────────
    answer_post_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "discussion_posts.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_discussion_threads_answer_post_id",
        ),
        nullable=True,
    )
    """Deleting the answer reopens the question."""
    verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    verdict_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    verdict_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Moderation ───────────────────────────────────────────────────────────
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_post_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    """The board's order: newest activity first."""

    __table_args__ = (
        CheckConstraint(
            _in_list("kind", THREAD_KINDS), name="ck_discussion_threads_kind"
        ),
        CheckConstraint(
            _in_list("audience_kind", AUDIENCE_KINDS),
            name="ck_discussion_threads_audience_kind",
        ),
        CheckConstraint(
            "verdict IS NULL OR " + _in_list("verdict", VERDICTS),
            name="ck_discussion_threads_verdict",
        ),
        CheckConstraint(ABOUT_CHECK_SQL, name="ck_discussion_threads_about"),
        Index(
            "ix_discussion_threads_campaign_last_post",
            "campaign_id",
            "last_post_at",
        ),
        Index("ix_discussion_threads_session_id", "session_id"),
        Index("ix_discussion_threads_lore_entry_id", "lore_entry_id"),
        Index("ix_discussion_threads_plot_thread_id", "plot_thread_id"),
    )


class DiscussionPost(Base):
    """One post in a thread, perhaps for fewer people than the thread."""

    __tablename__ = "discussion_posts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discussion_threads.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    imported_author: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The writer's name as an imported archive gave it, for a post whose
    writer has no account here (``author_id`` is then NULL)."""

    audience_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    """NULL: the thread's audience. Set only for a GM's note (IS-144)."""
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    audience_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )

    hidden_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hidden_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    edited_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The last editor (T9): "Edited" when it is the writer, "Edited by Dana"
    when it is not. No history is kept."""

    canon_lore_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    canon_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    canon_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "audience_kind IS NULL OR " + _in_list("audience_kind", AUDIENCE_KINDS),
            name="ck_discussion_posts_audience_kind",
        ),
        Index("ix_discussion_posts_thread_created", "thread_id", "created_at"),
        Index("ix_discussion_posts_author_id", "author_id"),
    )


class DiscussionAudiencePerson(Base):
    """One named person or character of a ``chosen`` audience."""

    __tablename__ = "discussion_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    thread_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discussion_threads.id", ondelete="CASCADE"),
        nullable=True,
    )
    post_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discussion_posts.id", ondelete="CASCADE"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_characters.id", ondelete="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            PERSON_OWNER_CHECK_SQL, name="ck_discussion_audience_people_owner"
        ),
        CheckConstraint(PERSON_WHO_CHECK_SQL, name="ck_discussion_audience_people_who"),
        Index("ix_discussion_audience_people_thread_id", "thread_id"),
        Index("ix_discussion_audience_people_post_id", "post_id"),
        Index("ix_discussion_audience_people_user_id", "user_id"),
        Index("ix_discussion_audience_people_character_id", "character_id"),
    )


class DiscussionFollow(Base):
    """An explicit Follow (``following``) or Unfollow (``not following``)."""

    __tablename__ = "discussion_follows"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discussion_threads.id", ondelete="CASCADE"),
        primary_key=True,
    )
    following: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_discussion_follows_thread_id", "thread_id"),)


class DiscussionRead(Base):
    """How far one reader has read one thread."""

    __tablename__ = "discussion_reads"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discussion_threads.id", ondelete="CASCADE"),
        primary_key=True,
    )
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    __table_args__ = (Index("ix_discussion_reads_thread_id", "thread_id"),)
