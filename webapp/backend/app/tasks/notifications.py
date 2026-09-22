"""Sending a notification somewhere other than the app (#655).

``notification_service.notify`` has already written the in-app row — that part
is not optional and never fails here. This task is only about the channels that
leave the instance, and it asks four questions in this order:

1. **Is the row there yet?** The writer queues this task inside its own
   transaction, so a fast worker can arrive before the commit. That is a race
   worth retrying rather than designing around: enqueueing after the commit
   would mean a crash between the two loses the delivery silently, and the
   in-app row would then claim something was sent that never was. A few
   seconds of retry is the cheaper end of that trade.
2. **Is the campaign muted?** A mute stops everything external. The row still
   exists and the campaign's page still shows it; muting is not unsubscribing.
3. **Is the channel possible and wanted?** Possible is the instance's answer
   (SMTP configured); wanted is the user's grid.
4. **Has it already gone?** A ``notification_deliveries`` row is written
   *before* the send, so a retry after a partial failure does not send twice.
   At-most-once on purpose: a duplicate email is worse than a missed one for a
   message whose whole content is "there is something waiting for you", which
   the bell is also showing.

The email carries a short line and a link and nothing else — see
``EmailNotificationBackend.send_notification`` for why.

``discord_dm`` is **not delivered here**, and since D36 was applied to it
properly it is not offered either: ``notification_settings_service``'s
``CHANNELS_NOT_DELIVERED_YET`` is one switch that makes the channel
unavailable *and* makes this task skip it, so nobody is shown a control that
does nothing and no delivery row is claimed for a message that never goes out
— that row is permanent, so claiming one would mark every notification written
in the meantime as delivered. Taking the channel out of that set when lane 10
(#736) builds the bot's DM path turns both back on together.
"""

from __future__ import annotations

import logging
import uuid

from app.config import settings
from app.models.notification import NotificationChannel, NotificationKind
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

#: Kinds that must never produce an email, because something else already
#: emails about the same event. ``summary_ready``'s email adapter *is* the
#: post-session recap (``reminder_tasks.send_recap_email``), which has its own
#: per-campaign gate and its own body; sending here as well would put two
#: messages about one summary in the same inbox.
KINDS_WITHOUT_EMAIL: frozenset[str] = frozenset({NotificationKind.summary_ready.value})

#: How long to keep looking for a row whose writer has not committed yet.
_MISSING_ROW_RETRY_SECONDS = 5


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=_MISSING_ROW_RETRY_SECONDS,
    name="app.tasks.notifications.deliver_notification",
)
def deliver_notification(self, notification_id: str) -> None:
    """Deliver one notification on every external channel that wants it."""
    import asyncio

    try:
        found = asyncio.run(_deliver(notification_id))
    except Exception as exc:  # pragma: no cover — transport/DB failure
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )

    if not found and self.request.retries < self.max_retries:
        # The writer's transaction has not landed yet (or never will, because
        # it rolled back). Either way, waiting is the only way to tell.
        raise self.retry(countdown=_MISSING_ROW_RETRY_SECONDS)


async def _deliver(notification_id: str) -> bool:
    """Do the work. Returns whether the notification row existed at all."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.database import task_session
    from app.models.notification import Notification, NotificationDelivery
    from app.models.user import User
    from app.notifications.email import email_backend
    from app.services import notification_service, notification_settings_service

    try:
        row_id = uuid.UUID(notification_id)
    except (ValueError, AttributeError, TypeError):
        logger.error(
            "deliver_notification: invalid notification id %r", notification_id
        )
        return True

    sends: list[dict] = []
    async with task_session() as db:
        notification = await db.get(Notification, row_id)
        if notification is None:
            return False

        reader = await db.get(User, notification.user_id)
        if reader is None:
            return True

        if await notification_settings_service.is_muted(
            db, reader.id, notification.campaign_id
        ):
            return True

        rendered = await notification_service.render(db, notification, reader)
        if rendered.unavailable:
            # Whatever it was about, this reader may no longer see it. An email
            # saying "No longer available" helps nobody.
            return True

        category = notification_settings_service.category_of(notification.kind)
        available = await notification_settings_service.available_channel_ids(
            db, reader
        )

        for channel in sorted(available):
            # Belt and braces, and deliberately so: `channel_availability`
            # already refuses a channel in this set, so nothing enabled can
            # reach here today. The guard is what makes a *widening* of
            # availability safe — without it, claiming the permanent
            # `notification_deliveries` row for a message nothing sends would
            # mark every notification written in the meantime as delivered.
            if channel in notification_settings_service.CHANNELS_NOT_DELIVERED_YET:
                continue
            if channel == NotificationChannel.email.value:
                if notification.kind in KINDS_WITHOUT_EMAIL:
                    continue
                if not reader.email:
                    continue
            if not await notification_settings_service.channel_enabled(
                db, reader.id, category, channel
            ):
                continue

            claim = await db.execute(
                pg_insert(NotificationDelivery)
                .values(notification_id=notification.id, channel=channel)
                .on_conflict_do_nothing(index_elements=["notification_id", "channel"])
            )
            if claim.rowcount == 0:
                continue  # somebody already sent this one

            if channel == NotificationChannel.email.value:
                sends.append(
                    {
                        "channel": channel,
                        "to_address": reader.email or "",
                        "subject": f"[Quest Board] {rendered.what}",
                        "line": rendered.what,
                        "url": f"{settings.app_url.rstrip('/')}{rendered.href or ''}",
                    }
                )

        await db.commit()

    # Outside the session: smtplib is synchronous and blocking, and holding a
    # database connection across it would pin one per in-flight email.
    for send in sends:
        if send["channel"] != NotificationChannel.email.value:
            continue
        email_backend.send_notification(
            to_address=send["to_address"],
            subject=send["subject"],
            line=send["line"],
            url=send["url"],
        )
    return True
