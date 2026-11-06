"""Celery tasks for the weekly email digest (#11).

``poll_weekly_digests`` runs hourly from Beat. It picks the opted-in people
whose local time is their chosen weekday, 08:00-08:59 and who have not been sent one in the
last six days (``app.services.digest_service``), builds each one's email, and
queues ``send_weekly_digest`` for it. The stamp that makes the poll idempotent
(``users.digest_sent_at``) is committed right after the send is queued.
"""

import asyncio
import logging
from datetime import datetime, timezone

from app.notifications.email import email_backend
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.digest_tasks.send_weekly_digest")
def send_weekly_digest(
    to_address: str, subject: str, html: str, text: str, stop_url: str | None = None
) -> None:
    """Send one already-built digest. No-ops silently without SMTP, like every
    other send_*; not retried, because a duplicate digest is worse than a
    missed one."""
    email_backend.send_digest(
        to_address=to_address,
        subject=subject,
        html_body=html,
        text_body=text,
        stop_url=stop_url,
    )


@celery_app.task(name="app.tasks.digest_tasks.poll_weekly_digests")
def poll_weekly_digests() -> int:
    """Queue this hour's digests. Returns how many were queued."""
    return asyncio.run(_poll_weekly_digests_async(datetime.now(timezone.utc)))


async def _poll_weekly_digests_async(now: datetime) -> int:
    from app.database import task_session
    from app.services import digest_service, notification_settings_service

    async with task_session() as db:
        # No mail on this instance: nothing to send, and nobody to stamp.
        if not await notification_settings_service.mail_is_possible(db):
            return 0

        # Named for what it does, not "enqueue": the off-loop check matches
        # publishing helpers by bare name, and ``app.enqueue.enqueue`` is the
        # async wrapper callers ``await`` everywhere (#841).
        def publish_digest(
            to: str, subject: str, html: str, text: str, stop_url: str
        ) -> None:
            send_weekly_digest.delay(to, subject, html, text, stop_url)

        return await digest_service.queue_due_digests(db, now, publish_digest)
