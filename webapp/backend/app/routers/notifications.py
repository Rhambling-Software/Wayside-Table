"""The bell and its settings — ``/api/me/notifications…`` (#655).

Mounted on the ``users`` router's prefix (``/api``) because every path here is
about the signed-in person, exactly like ``/api/me/attention``. The two are not
the same thing and are not merged: *attention* is what is still waiting on you
and disappears when you deal with it; a *notification* is a record that
something happened and stays whether or not you act.

Every sentence is built here, at read time, for the person asking — see
``notification_service.render``.
"""

import dataclasses
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_campaign_member
from app.database import get_db
from app.models.campaign import Campaign, CampaignMember
from app.models.notification import CampaignMute, Notification
from app.models.user import User
from app.schemas.notification import (
    MarkedResponse,
    NotificationItem,
    NotificationPage,
    NotificationSettings,
    NotificationSettingsUpdate,
    UnreadCount,
)
from app.services import notification_service, notification_settings_service

router = APIRouter()

MAX_PAGE = 50


def _unread_query(user: User):
    """The badge's count: unread rows the reader can still act on.

    Two exclusions, both there so the number can always be got back to zero:

    * muted campaigns — muting means "still record it, do not badge me";
    * campaigns the reader has left or that have been trashed — a badge for
      something unreachable would be a number nobody can clear by reading.

    Deliberately *not* a full render: whether each row's subject still exists
    is one query per row, and this is polled every sixty seconds. A row whose
    session was deleted still counts until it is read. That is the cheap end of
    the trade, and it is the right end for a badge.
    """
    muted = (
        select(CampaignMute.user_id)
        .where(
            CampaignMute.user_id == user.id,
            CampaignMute.campaign_id == Notification.campaign_id,
        )
        .correlate(Notification)
        .exists()
    )
    still_in = (
        select(CampaignMember.user_id)
        .join(Campaign, Campaign.id == CampaignMember.campaign_id)
        .where(
            CampaignMember.user_id == user.id,
            CampaignMember.campaign_id == Notification.campaign_id,
            Campaign.deleted_at.is_(None),
        )
        .correlate(Notification)
        .exists()
    )
    return (
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.in_bell.is_(True),
            Notification.read_at.is_(None),
            ~muted,
            or_(Notification.campaign_id.is_(None), still_in),
        )
    )


@router.get("/me/notifications", response_model=NotificationPage)
async def list_my_notifications(
    limit: int = Query(default=20, ge=1, le=MAX_PAGE),
    before: datetime | None = Query(
        default=None,
        description="Return rows older than this, for the next page.",
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotificationPage:
    """A page of the reader's notifications, newest first.

    Keyset pagination on ``created_at`` rather than an offset: the list grows
    at the head while somebody scrolls it, and an offset would show them the
    same row twice.

    Rows written only to be delivered (``in_bell`` false, #736) are not the
    bell's: the earlier reminders before a session, and the star-and-wish ask.
    """
    query = select(Notification).where(
        Notification.user_id == current_user.id, Notification.in_bell.is_(True)
    )
    if before is not None:
        query = query.where(Notification.created_at < before)
    rows = await db.execute(
        query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(
            limit + 1
        )
    )
    notifications = list(rows.scalars().all())
    has_more = len(notifications) > limit
    notifications = notifications[:limit]

    rendered = await notification_service.render_many(db, notifications, current_user)
    unread = await db.scalar(_unread_query(current_user)) or 0
    return NotificationPage(
        items=[NotificationItem(**dataclasses.asdict(r)) for r in rendered],
        unread=unread,
        next_before=notifications[-1].created_at if has_more else None,
    )


@router.get("/me/notifications/unread", response_model=UnreadCount)
async def my_unread_count(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> UnreadCount:
    """Just the badge number. Polled, so it stays one indexed count."""
    return UnreadCount(unread=await db.scalar(_unread_query(current_user)) or 0)


@router.post("/me/notifications/read-all", response_model=MarkedResponse)
async def mark_all_read(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MarkedResponse:
    """Mark every unread row read, including ones the badge does not count.

    Broader than the badge on purpose: "mark all read" that leaves rows unread
    is the more surprising of the two behaviours.
    """
    result = await db.execute(
        update(Notification)
        .where(
            Notification.user_id == current_user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=func.now())
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return MarkedResponse(marked=result.rowcount or 0)


@router.post("/me/notifications/{notification_id}/read", status_code=204)
async def mark_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Mark one row read. Idempotent; 404 for somebody else's row."""
    notification = await db.get(Notification, notification_id)
    if notification is None or notification.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that notification. Check the link and try again.",
        )
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Settings ──────────────────────────────────────────────────────────────────


async def _settings_payload(db: AsyncSession, user: User) -> NotificationSettings:
    return NotificationSettings(
        categories=list(notification_settings_service.CATEGORIES),
        channels=await notification_settings_service.channel_availability(db, user),
        grid=await notification_settings_service.get_grid(db, user.id),
        # Null where the instance sends no mail: there is no such choice then,
        # and an empty row in the grid would be a control that does nothing.
        calendar_invites=await notification_settings_service.calendar_invites(db, user),
        digest=await notification_settings_service.digest(db, user),
        digest_weekday=user.digest_weekday,
        mutes=await notification_settings_service.listed_mutes(db, user.id),
    )


@router.get("/me/notification-settings", response_model=NotificationSettings)
async def get_my_notification_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotificationSettings:
    """The whole page: the categories, what this instance can send, the grid
    with every default resolved, and the campaigns this person has muted."""
    return await _settings_payload(db, current_user)


@router.put("/me/notification-settings", response_model=NotificationSettings)
async def update_my_notification_settings(
    data: NotificationSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotificationSettings:
    """Change part of the grid. Only the cells present in the body are touched.

    Turning on a channel this instance cannot use is refused with 400 and the
    reason. Turning one *off* is always allowed, so a client that echoes the
    whole grid back does not have to know which channels are live.

    ``calendar_invites`` rides along in the same body (SH-133): it is the
    mail-only row of the same grid, stored as ``users.calendar_invite_opt_in``
    because it switches on a file attached to an email rather than a
    notification. Asking for it on an instance with no mail is the same 400 as
    any other unavailable channel.
    """
    channels = await notification_settings_service.channel_availability(
        db, current_user
    )
    available = {c["id"] for c in channels if c["available"]}
    reasons = {channel["id"]: channel["why"] for channel in channels}
    # What the grid says now, defaults included. A cell sent back unchanged is
    # not a request to turn anything on: GM tasks × Discord DM is on by
    # default (D151) whether or not DMs are available yet, and the page echoes
    # the whole grid on every save (#736).
    current = await notification_settings_service.get_grid(db, current_user.id)

    for category, channels in data.grid.items():
        if category not in notification_settings_service.CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"“{category}” isn't a notification category.",
            )
        for channel, enabled in channels.items():
            if channel not in notification_settings_service.CHANNELS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"“{channel}” isn't a notification channel.",
                )
            unchanged = current.get(category, {}).get(channel) == bool(enabled)
            if enabled and channel not in available and not unchanged:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=reasons.get(channel) or "That channel is unavailable",
                )

    if data.calendar_invites is not None:
        for channel, enabled in data.calendar_invites.items():
            if channel != "email":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Wayside Table sends calendar invites by email only.",
                )
            if enabled and "email" not in available:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=reasons.get("email") or "That channel is unavailable",
                )
            current_user.calendar_invite_opt_in = bool(enabled)

    if data.digest is not None:
        for channel, enabled in data.digest.items():
            if channel != "email":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Wayside Table sends the weekly digest by email only.",
                )
            if enabled and "email" not in available:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=reasons.get("email") or "That channel is unavailable",
                )
            current_user.digest_email_opt_in = bool(enabled)

    if data.digest_weekday is not None:
        current_user.digest_weekday = data.digest_weekday

    await notification_settings_service.apply_grid(db, current_user, data.grid)
    await db.commit()
    return await _settings_payload(db, current_user)


@router.put("/me/notification-settings/mutes/{campaign_id}", status_code=204)
async def mute_campaign(
    campaign_id: uuid.UUID,
    _member: User = Depends(require_campaign_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Go quiet on one campaign. Members only, and idempotent."""
    await notification_settings_service.mute_campaign(db, current_user.id, campaign_id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/me/notification-settings/mutes/{campaign_id}", status_code=204)
async def unmute_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Un-mute. Deliberately **not** membership-gated: somebody who has left a
    campaign should still be able to tidy up a setting they left behind."""
    await notification_settings_service.unmute_campaign(
        db, current_user.id, campaign_id
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
