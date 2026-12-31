"""ORM models for in-app notifications and their delivery settings (#655).

Four tables, one idea: **the row is the record, the sentence is not.**

A ``Notification`` stores who it is for, what kind of thing happened, and a
*reference* to the subject — never rendered text. The sentence a person reads
is built at read time by ``notification_service.render`` with that reader's
current permissions, so a notification about a session the reader has since
lost access to says "No longer available" instead of leaking the title it had
when the event fired. Storing the sentence would freeze both the wording and
the permission check at write time, and the permission check is the part that
must not be frozen.

``NotificationSetting`` is the per-user grid: one row per
(category, channel) the user has decided about. **An absent row is not
"unset" but "the default"**, and the default is off — except for
``(recaps, email)``, whose default is the user's older
``users.recap_email_opt_in`` column. That fallback is what carries today's
recap-email subscribers into the new grid without a second source of truth:
migration ``f5a6b7c8d9eb`` writes an explicit row for everyone who had opted in
and ``b8c9d0e1f2a3`` moves it into the ``recaps`` category the grid draws, and
``notification_settings_service`` falls back to the column anyway, so a
database built by ``create_all`` (the test harness) behaves the same as a
migrated one.

``CampaignMute`` is "this campaign, quietly": rows are still written (the
history is the truth and a muted campaign's page still shows what happened),
but nothing leaves the instance for it and its unread rows do not raise the
bell's badge. Muting is not unsubscribing.

``NotificationDelivery`` is the idempotency guard for the external channels: a
Celery retry that has already sent an email finds its row and stops. One row
per (notification, channel).

TEXT + CHECK rather than PG enums for ``kind``, ``category`` and ``channel``,
per the house rule — see :mod:`app.models.content_pack`. Adding a kind is a
migration that widens the CHECK (#654's discussion kinds will be exactly that),
never a free-text column.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list, utcnow


class NotificationKind(str, enum.Enum):
    """What happened. One kind per sentence ``render()`` knows how to build."""

    session_scheduled = "session_scheduled"
    session_confirmed = "session_confirmed"
    session_cancelled = "session_cancelled"
    vote_opened = "vote_opened"
    rsvp_requested = "rsvp_requested"
    transcript_ready = "transcript_ready"
    summary_ready = "summary_ready"
    wiki_suggestions = "wiki_suggestions"
    member_joined = "member_joined"
    ownership_offer = "ownership_offer"
    ownership_answered = "ownership_answered"
    calendar_invite = "calendar_invite"
    # A recording that could not be transcribed or summarised (D96). Used to be
    # a notice in the campaign's Discord channel; it is the GM's to act on, so
    # it is theirs to hear about. Widened into the CHECK by ``d6e7f8a9b1c2``.
    transcript_failed = "transcript_failed"
    # Something anonymous is waiting in Table rules & safety (#121, lane 7).
    # GM-only, and never written with an actor: see ``app.routers.safety``.
    # Widened into the CHECK by ``7e5afe7a1b2c``.
    safety_waiting = "safety_waiting"
    # The server's owner has offered it to another administrator (D68,
    # IS-397). Its resolution (accepted/declined/cancelled/expired) reuses
    # ``ownership_answered`` above, told apart by ``subject_type``. Widened
    # into the CHECK by ``f1a3c5e7b9d2``.
    server_ownership_offer = "server_ownership_offer"
    # An admin reassigned a campaign without an offer (API-015); both the
    # previous and new owner are told. Widened into the CHECK by
    # ``f1a3c5e7b9d2``.
    campaign_handed_on = "campaign_handed_on"
    # Discussions (#654, lane 7), widened into the CHECK by ``7f2d0c1a3b4e``.
    # Every one is rendered through the audience service, so a row about a
    # thread or post the reader can no longer see reads "No longer available".
    # A new thread, to everyone who can see it (T5(a)).
    thread_started = "thread_started"
    # A reply, to the thread's followers who can see that post.
    thread_reply = "thread_reply"
    # A rumour confirmed or denied, to its followers.
    rumour_decided = "rumour_decided"
    # A GM let more people see a thread, to the one who started it.
    thread_widened = "thread_widened"
    # Lane 10's outbound notifications (#736), widened into the CHECK by
    # ``10a1b2c3d4e5``.
    # A reminder before a confirmed session (D153). Every reminder offset
    # writes one row per member so that it can go by email or DM like the
    # rest; only the last one before the session is ``in_bell``.
    session_reminder = "session_reminder"
    # Likely attendance has fallen below the campaign's quorum (D151). GM-only;
    # it used to be a post to the whole table's channel.
    session_at_risk = "session_at_risk"
    # A trashed recording is about to be deleted for good (D151, #402).
    # GM-only, for the same reason.
    audio_deletion_pending = "audio_deletion_pending"
    # One star, one wish (D161, IS-213). Written when Home's prompt first
    # shows, and never ``in_bell`` — Home already asks — so it exists only to
    # go by email or DM for the people whose settings say so.
    feedback_requested = "feedback_requested"
    # The GM took a reveal back down and Discord's own post went with it
    # (O10, lane 10 PR 4b). GM-only, and never to the GM who did it — see
    # ``notify_reveal_taken_back``. Widened into the CHECK by
    # ``10b2c3d4e5f6``.
    reveal_taken_back = "reveal_taken_back"
    # A handout shown to them (D61, lane 8 PR 5, §3.8). Widened into the CHECK
    # by ``8a7b8c9d0e1f``, which sits after ``10b2c3d4e5f6`` on the chain, so
    # it comes after ``reveal_taken_back`` here too. Its ``subject_id`` is the
    # handout's own page (``subject_type = "lore_entry"``, also widened there).
    handout_shown = "handout_shown"
    # A milestone campaign's GM said a character's next level is its player's
    # to take (D255, #1007). To that player only, in the bell only — it never
    # leaves the instance (``app.tasks.notifications.KINDS_IN_APP_ONLY``). Its
    # ``subject_id`` is the character's page (``lore_entry``). Widened into the
    # CHECK by ``c1007a1b2c3d``.
    level_waiting = "level_waiting"
    # "Start a new campaign from this one" with "Invite the same people" (#125,
    # Q190): the old campaign's other members are each sent an invitation they
    # accept like any other. Addressed to one person who is not in the new
    # campaign yet, so the row carries no ``campaign_id`` (it would read as "no
    # longer available" to a non-member). Its ``subject_id`` is that person's
    # invite (``campaign_invite``). Widened into the CHECK by ``a125c0b1e5e1``.
    campaign_invitation = "campaign_invitation"
    # A room recording is transcribed and its voices wait to be named (#1541,
    # D394). GM-only. Widened into the CHECK by ``e1541a1b2c3d``.
    voices_to_name = "voices_to_name"
    # A scheduled backup failed (#1602). For the instance's administrators, and
    # about no campaign. Widened into the CHECK by ``f1602a1b2c3d``.
    backup_failed = "backup_failed"
    # An erasure of a member's recordings ended, and whether anything that is or
    # may be theirs is left (#1582). To whoever asked for it. Widened into the
    # CHECK by ``f1582a1b2c3d``.
    erasure_finished = "erasure_finished"
    erasure_incomplete = "erasure_incomplete"
    # A time vote came to its closing time with nobody free, so it stays open
    # (#1636, D405). GM-only. Widened into the CHECK by ``f1636a1b2c3d``.
    vote_undecided = "vote_undecided"
    # What an administrator did to a session's recording from Admin (#1396).
    # GM-only. Widened into the CHECK by ``a1396b2c3d4e``.
    admin_processing_again = "admin_processing_again"
    admin_new_summary = "admin_new_summary"
    admin_stopped_processing = "admin_stopped_processing"
    admin_wiki_suggestions = "admin_wiki_suggestions"
    # Someone turned the campaign's AI features on or off (#1857). To every other
    # member: it decides whether they can be recorded. Its ``subject_id`` is who
    # did it (``membership``). Widened into the CHECK by ``a1857b2c3d4e``.
    ai_turned_on = "ai_turned_on"
    ai_turned_off = "ai_turned_off"
    # The disk, the memory or another part of the server passed a share the
    # administrators asked to be told about (#1152). Its ``subject_id`` says
    # which (``services/server_load.py``). Widened into the CHECK by
    # ``a1152b2c3d4e``.
    server_filling_up = "server_filling_up"
    # A GM or the owner added this person without an invitation (#1151), so they
    # never saw the page that says sessions can be recorded. To them only. Its
    # ``subject_id`` is who did it (``membership``). Widened into the CHECK by
    # ``a1151b2c3d4e``.
    added_to_campaign = "added_to_campaign"


class NotificationCategory(str, enum.Enum):
    """The row of the settings grid a kind belongs to.

    In the grid's own order (HOME-6). ``recaps`` is the post-session summary on
    its own row (D48, migration ``b8c9d0e1f2a3``): it was inside ``sessions``
    only because the older ``recap_email_opt_in`` column had to land somewhere,
    and the drawing gives it a row because people think of "the write-up
    afterwards" and "when we are playing" as different news.
    """

    sessions = "sessions"
    # One star, one wish, split out of ``sessions`` (D232, O29, #736 lane 10
    # PR 3): a sub-row under Sessions in the grid rather than a peer of it,
    # because the ask is a different kind of news from "there is a session
    # coming up", even though it is about the same thing. Migration
    # ``10d4e5f6a7b8`` widens the CHECK and carries every explicit
    # ``(sessions, channel)`` row over as this row's starting value.
    session_feedback = "session_feedback"
    recaps = "recaps"
    discussions = "discussions"  # new threads, replies, verdicts (#654, T5)
    wiki = "wiki"
    gm_tasks = "gm_tasks"


class NotificationChannel(str, enum.Enum):
    """Where a notification can go *besides* the app itself.

    In-app is deliberately not a channel: every notification writes its row,
    and there is no setting that can turn that off. Only what leaves the
    instance is configurable.
    """

    email = "email"
    discord_dm = "discord_dm"


#: Must match the CHECKs in migration ``f5a6b7c8d9eb`` — a test compares them.
#: ``NOTIFICATION_CATEGORIES`` matches ``10d4e5f6a7b8``'s widened CHECK instead,
#: and ``SUBJECT_TYPES`` and ``NOTIFICATION_KINDS`` ``a1152b2c3d4e``'s, the ones
#: in force.
NOTIFICATION_KINDS: tuple[str, ...] = tuple(k.value for k in NotificationKind)
NOTIFICATION_CATEGORIES: tuple[str, ...] = tuple(c.value for c in NotificationCategory)
NOTIFICATION_CHANNELS: tuple[str, ...] = tuple(c.value for c in NotificationChannel)

#: What ``subject_id`` points at. Not a foreign key: one column referencing five
#: tables cannot be one, and a dangling reference is a *wanted* outcome here —
#: it is how ``render()`` learns the subject is gone and says so.
SUBJECT_TYPES: tuple[str, ...] = (
    "session",
    "campaign",
    "wiki_proposal_batch",
    "ownership_offer",
    "membership",
    # An offer to hand the server on (D68). Widened into the CHECK by
    # ``f1a3c5e7b9d2``, alongside its two kinds.
    "server_ownership_offer",
    # Lane 7's discussions (``7f2d0c1a3b4e``).
    "discussion_thread",
    "discussion_post",
    # A handout's own page (lane 8 PR 5, ``8a7b8c9d0e1f``).
    "lore_entry",
    # A single-use invite (#125, ``a125c0b1e5e1``).
    "campaign_invite",
    # A backup that failed (``f1602a1b2c3d``).
    "backup_log",
    # A part of the server and a level (``a1152b2c3d4e``): no row of its own.
    "server_load",
)


class Notification(Base):
    """One thing that happened, addressed to one person."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            _in_list("kind", NOTIFICATION_KINDS), name="ck_notifications_kind"
        ),
        CheckConstraint(
            _in_list("subject_type", SUBJECT_TYPES),
            name="ck_notifications_subject_type",
        ),
        # The bell's only query: this user's rows, newest first. Both columns in
        # one index is what keeps "unread count" and "the first page" off a sort
        # of the whole table. Ascending rather than ``created_at DESC`` because
        # a btree scans backwards just as cheaply, and keeping the DDL plain is
        # what lets ``create_all`` (the test harness) and the migration agree.
        Index("ix_notifications_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # NULL for an account-level event that belongs to no campaign. Every kind
    # defined today has one; the column is nullable so the first account-level
    # kind does not need a migration.
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Whether the bell shows this row (``10a1b2c3d4e5``, #736). Almost always
    # true. False for a row that exists only to be *delivered*: the earlier
    # reminders before a session (D153: only the last one goes in the bell)
    # and the star-and-wish ask, which Home already makes (D161). Such a row
    # still goes out by email or DM per the reader's grid; it never badges.
    in_bell: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )


class NotificationSetting(Base):
    """One decision: this user, this category, this channel, on or off."""

    __tablename__ = "notification_settings"
    __table_args__ = (
        CheckConstraint(
            _in_list("category", NOTIFICATION_CATEGORIES),
            name="ck_notification_settings_category",
        ),
        CheckConstraint(
            _in_list("channel", NOTIFICATION_CHANNELS),
            name="ck_notification_settings_channel",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    category: Mapped[str] = mapped_column(Text, primary_key=True)
    channel: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)


class CampaignMute(Base):
    """This user hears nothing from this campaign, and it does not badge."""

    __tablename__ = "campaign_mutes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        primary_key=True,
    )
    muted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )


class NotificationDelivery(Base):
    """Proof that one notification already went out on one channel."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        CheckConstraint(
            _in_list("channel", NOTIFICATION_CHANNELS),
            name="ck_notification_deliveries_channel",
        ),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("notifications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    channel: Mapped[str] = mapped_column(Text, primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
