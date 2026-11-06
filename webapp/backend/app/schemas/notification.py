"""Pydantic schemas for the bell and the notification settings page (#655)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class NotificationItem(BaseModel):
    """One notification, already rendered for the reader who asked.

    ``what`` and ``meta`` are finished sentences rather than parts, because the
    sentence depends on what the reader may see and only the server knows that
    — the opposite of ``/api/me/attention``, which hands the client a subject
    and lets the vocabulary module name the kind. A client that wants to
    re-render the relative time in ``meta`` has ``created_at`` to do it from.

    ``unavailable`` means the subject is gone or out of reach: ``what`` is then
    "No longer available" and ``href`` is null.
    """

    id: uuid.UUID
    kind: str
    what: str
    meta: str | None = None
    href: str | None = None
    unread: bool
    unavailable: bool = False
    created_at: datetime
    campaign_id: uuid.UUID | None = None
    # "Session 14" (#760, D86) for a row about a session the reader can still
    # see; ``what`` already names it that way. Null for any other row.
    session_number: int | None = None


class NotificationPage(BaseModel):
    """A page of the bell, newest first."""

    items: list[NotificationItem] = Field(default_factory=list)
    # The badge number, which is not ``len([i for i in items if i.unread])``:
    # it counts every unread row this user has, and leaves out the ones in
    # campaigns they have muted.
    unread: int = 0
    # Pass back as ``before`` for the next page. Null means this was the last.
    next_before: datetime | None = None


class UnreadCount(BaseModel):
    """The cheap poll the shell makes while the tab is visible."""

    unread: int = 0


class MarkedResponse(BaseModel):
    marked: int = 0


class ChannelInfo(BaseModel):
    """A channel, and whether this instance can actually use it."""

    id: str
    available: bool
    # Why not, when it is not. A disabled toggle with no reason is a bug report.
    why: str | None = None
    # Usable, but something went wrong last time (#736): Discord refused the
    # last DM. The column stays; this sentence goes beside it.
    warning: str | None = None
    # Which refusal it was ("closed", "no_shared_server", or "unknown" for a
    # legacy row with no recorded reason), and when Discord said so (ISO 8601).
    warning_kind: str | None = None
    warning_at: str | None = None


class MutedCampaign(BaseModel):
    campaign_id: uuid.UUID
    campaign_name: str
    # Since when, because the page says so: "Muted since Friday: only the bell".
    muted_at: datetime | None = None


class NotificationSettings(BaseModel):
    """The whole settings page in one response."""

    categories: list[str] = Field(default_factory=list)
    channels: list[ChannelInfo] = Field(default_factory=list)
    # category -> channel -> on/off, every cell filled in, defaults resolved.
    grid: dict[str, dict[str, bool]] = Field(default_factory=dict)
    # The mail-only row beside the grid (SH-133), stored as a user column
    # rather than a grid cell because it attaches a file to an email rather
    # than raising a notification. Null on an instance that sends no mail —
    # there is no choice to offer then.
    calendar_invites: dict[str, bool] | None = None
    # The weekly digest (#11), the same shape and the same reason: an email
    # option beside the grid, stored as ``users.digest_email_opt_in``, null on
    # an instance that sends no mail.
    digest: dict[str, bool] | None = None
    # The day the digest arrives on, 0 Monday to 6 Sunday (at 08:00 local).
    digest_weekday: int = 0
    mutes: list[MutedCampaign] = Field(default_factory=list)


class NotificationSettingsUpdate(BaseModel):
    """A partial grid: only the cells present are changed."""

    grid: dict[str, dict[str, bool]] = Field(default_factory=dict)
    # Absent means "leave it alone", exactly as an absent grid cell does.
    calendar_invites: dict[str, bool] | None = None
    digest: dict[str, bool] | None = None
    # 0 Monday to 6 Sunday; anything else is a 422. Absent leaves it alone.
    digest_weekday: int | None = Field(default=None, ge=0, le=6)
