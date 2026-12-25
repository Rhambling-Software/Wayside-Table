"""ORM models for a quest as a page (lane 8 PR 4, #734, §3.7).

A quest is a :class:`~app.models.lore_entry.LoreEntry` of kind ``quest``: the
page carries its title, body (a GM block for the truth, the rest for
whoever the page's audience lets in), summary and audience like any other
page. ``QuestDetails`` is the one row of quest-only fields that don't belong
on every page, and ``QuestObjective`` is one line of its objectives list,
each with its own audience (an objective only the GM has seen yet).

Replaces :mod:`app.models.plot_thread`, which stays in place — unread by the
wiki — until PR 9's clean-up migration drops it a release later, the same
shape lane 8 PR 2b used for the NPC tracker's old tables.
"""

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.lore_entry import PAGE_AUDIENCE_CHECK_SQL, PAGE_PERSON_WHO_CHECK_SQL
from app.models.plot_thread import QuestStatus


class QuestDetails(Base):
    """The quest-only fields of a quest page, one row per page."""

    __tablename__ = "quest_details"

    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[QuestStatus] = mapped_column(
        SAEnum(QuestStatus, name="queststatus", create_type=False),
        nullable=False,
        server_default="active",
    )
    arc_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_arcs.id", ondelete="SET NULL"),
        nullable=True,
    )
    main: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    giver_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lore_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    giver_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reward: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    ended_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    posted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Set when the quest was made from a confirmed rumour (D196): the
    rumour thread's starter, so "Posted by Priya" can still be said of a
    quest nobody at the table wrote by hand."""
    legacy_plot_thread_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    """The ``plot_threads`` row this page was moved from (migration
    ``8f6a7b8c9d0e``), or ``NULL`` for a page made since. No FK —
    ``plot_threads`` outlives this table until PR 9 — deliberately: this
    column exists for the migration's own idempotency and reversal, not for
    the app, which never reads it."""

    lore_entry: Mapped["LoreEntry"] = relationship(  # noqa: F821
        foreign_keys=[lore_entry_id]
    )
    objectives: Mapped[list["QuestObjective"]] = relationship(
        back_populates="quest",
        cascade="all, delete-orphan",
        order_by="QuestObjective.position",
    )


class QuestObjective(Base):
    """One line of a quest's objectives, each with its own audience — a
    hidden objective is a GM-only one (IS-100)."""

    __tablename__ = "quest_objectives"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lore_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "quest_details.lore_entry_id",
            ondelete="CASCADE",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    done_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    audience_kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="table", server_default="table"
    )
    audience_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    quest: Mapped["QuestDetails"] = relationship(back_populates="objectives")
    audience_people: Mapped[list["QuestObjectiveAudiencePerson"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(
            PAGE_AUDIENCE_CHECK_SQL, name="ck_quest_objectives_audience_kind"
        ),
        Index("ix_quest_objectives_lore_entry_id", "lore_entry_id"),
    )


class QuestObjectiveAudiencePerson(Base):
    """One named person or character of an objective's ``chosen`` audience."""

    __tablename__ = "quest_objective_audience_people"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    objective_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quest_objectives.id", ondelete="CASCADE"),
        nullable=False,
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
            PAGE_PERSON_WHO_CHECK_SQL, name="ck_quest_objective_audience_people_who"
        ),
        Index("ix_quest_objective_audience_people_objective_id", "objective_id"),
    )
