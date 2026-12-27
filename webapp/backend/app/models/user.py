"""ORM model for authenticated users.

Users are identified by their OIDC subject claim (sub) together with the
issuer URL.  This allows the same application to accept tokens from
multiple providers while guaranteeing globally unique user records.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# ── Deleted-user tombstone (issue #117) ────────────────────────────────────────
# A single reserved row that anonymized foreign keys from deleted accounts
# repoint to, so historical voting grids, attendance and authorship stay intact
# while resolving to "Deleted user". Seeded by the account-deletion migration
# with this fixed id so dev / prod / test all agree, and lazily ensured by
# account_deletion_service (the test harness builds tables via create_all, not
# migrations, so the row must be self-healing).
TOMBSTONE_USER_ID = uuid.UUID("de1e7ed0-0000-0000-0000-000000000000")
TOMBSTONE_OIDC_SUB = "__deleted__"
TOMBSTONE_OIDC_ISSUER = "__system__"
TOMBSTONE_DISPLAY_NAME = "Deleted user"


class User(Base):
    """A person with an account. They sign in through an identity provider,
    which is (oidc_issuer, oidc_sub), with a code to ``sign_in_email``, or
    either (#1148)."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Keyed on (oidc_issuer, oidc_sub) together — multiple providers can share
    # the same sub value, so uniqueness is per-issuer. Both NULL for someone
    # who signs in only with emailed codes.
    oidc_sub: Mapped[str | None] = mapped_column(Text, nullable=True)
    oidc_issuer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The address codes go to, lowercase, confirmed by a code. Not ``email``
    # below: a provider fills that in and nobody has confirmed it, so it never
    # signs anyone in.
    sign_in_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    sign_in_email_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Sessions carry the number they began with, and only the current one
    # counts: raising it signs out every device.
    session_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # "Restore this address" links that don't work any more: ``[after, until]``
    # pairs of epoch seconds, by when the link was made
    # (``services/sign_in_address.py``).
    restore_links_ended: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    # When a passkey was offered after signing in with a code: once each.
    passkey_offered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The last sign-in through the identity provider. ``last_login_at`` is the
    # last of any kind.
    provider_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    display_name_override: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How this person is referred to, shown wherever they are named (#653).
    # Free text on purpose — a fixed list gets somebody wrong — but bounded at
    # 40 characters by a CHECK, because it is rendered inline beside a name and
    # an unbounded string there is a layout bug waiting to happen. NULL means
    # "not said", which is not the same as "" and is rendered as nothing.
    pronouns: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The one account accountable for this server (D68, IS-397) — narrower
    # than "an administrator": cannot be demoted, deleted, or delete
    # themselves without first handing the server on (see
    # ``app.services.account_deletion_service`` and
    # ``PATCH /admin/users/{id}/admin``). At most one row may hold this, via
    # the partial unique index ``uq_users_one_server_owner``; nobody holds it
    # on a server with no administrators.
    is_server_owner: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # True only for the reserved "Deleted user" tombstone row (issue #117).
    # Excluded from admin user listings and the first-user-admin bootstrap count.
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    recap_email_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Per-member iCalendar (iTIP) invite emails on session confirm / reschedule /
    # cancel — issue #189. Independent of recap_email_opt_in.
    calendar_invite_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The weekly digest (#11): one email a week across every live
    # campaign. Off until someone asks for it. ``digest_sent_at`` is the
    # idempotency stamp: the hourly poll skips anyone sent one inside the last
    # six days (``app.services.digest_service.DIGEST_MIN_GAP``).
    digest_email_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The weekday the digest arrives on, 0 Monday to 6 Sunday as
    # ``datetime.weekday()`` counts it; the hour stays 08:00 local.
    digest_weekday: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    digest_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Subscribable per-user iCal feed token (issue #107 Phase A). None = feed
    # not yet generated. Rotating (POST /api/me/calendar-feed) revokes the old
    # URL immediately since lookups are by exact token match.
    calendar_feed_token: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("calendar_feed_token", name="uq_users_calendar_feed_token"),
        UniqueConstraint("oidc_sub", "oidc_issuer", name="uq_users_oidc_sub_issuer"),
        UniqueConstraint("sign_in_email", name="uq_users_sign_in_email"),
        CheckConstraint(
            "sign_in_email = lower(sign_in_email)", name="ck_users_sign_in_email_lower"
        ),
        CheckConstraint(
            "(oidc_sub IS NULL) = (oidc_issuer IS NULL)", name="ck_users_oidc_pair"
        ),
        CheckConstraint(
            "oidc_sub IS NOT NULL OR (sign_in_email IS NOT NULL "
            "AND sign_in_email_confirmed_at IS NOT NULL)",
            name="ck_users_can_sign_in",
        ),
        CheckConstraint(
            "pronouns IS NULL OR char_length(pronouns) <= 40",
            name="ck_users_pronouns_length",
        ),
        CheckConstraint(
            "digest_weekday BETWEEN 0 AND 6", name="ck_users_digest_weekday"
        ),
        # At most one row may hold this (D68). Named as the migration names
        # it, so a create_all schema (the test suite's) and a migrated one
        # agree.
        Index(
            "uq_users_one_server_owner",
            "is_server_owner",
            unique=True,
            postgresql_where=text("is_server_owner"),
        ),
    )

    @property
    def effective_display_name(self) -> str:
        """User-set override name if set, otherwise the OIDC display_name."""
        return self.display_name_override or self.display_name

    # ── Relationships ──────────────────────────────────────────────────────────
    campaign_memberships: Mapped[list["CampaignMember"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    created_sessions: Mapped[list["Session"]] = relationship(  # noqa: F821
        back_populates="creator", foreign_keys="Session.created_by"
    )
    votes: Mapped[list["Vote"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    session_notes: Mapped[list["SessionNote"]] = relationship(  # noqa: F821
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="SessionNote.user_id",
    )
    attendance_records: Mapped[list["SessionAttendance"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    platform_links: Mapped[list["PlatformLink"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    transcript_feedback: Mapped[list["TranscriptFeedback"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    trashed_sessions: Mapped[list["Session"]] = relationship(  # noqa: F821
        back_populates="audio_trasher", foreign_keys="Session.audio_trashed_by_id"
    )
