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

**A Discord DM** (lane 10, #736) is the same line, the link and, for session
news, the time (D152) — never a summary or any other campaign content. It goes
to the bot as a ``notification_dm`` event on the durable stream, like every
channel post: at least once, deduplicated by ``event_id`` on the bot, and
claimed here *before* the publish, so a retry of this task never sends it
twice. It is only ever offered to a bot that says it can DM (``bot_features``):
an older bot drops the event type, and the claim would then say it went.

The event carries the campaign's notification channel when it has one, never an
empty one when it does (lane 10 headline 5): an older bot checks
``channel_id`` before it looks the event type up, and would report a false
"no channel set" on the campaign page for an empty one.

``CHANNELS_NOT_DELIVERED_YET`` is still checked first. It is empty now; it is
the one switch that makes a channel unavailable *and* makes this task skip it,
so no delivery row is ever claimed for a message nothing sends — that row is
permanent.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from app.config import settings
from app.models.notification import NotificationChannel, NotificationKind
from app.models.session import SchedulingMode
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

#: Kinds that must never produce an email, because something else already
#: emails about the same event. ``summary_ready``'s email adapter *is* the
#: post-session recap (``announcement_tasks.send_recap_email``), which has its own
#: per-campaign gate and its own body; sending here as well would put two
#: messages about one summary in the same inbox.
KINDS_WITHOUT_EMAIL: frozenset[str] = frozenset({NotificationKind.summary_ready.value})

#: Kinds that never leave the instance on any channel: the bell is the whole
#: of it. "Level n is waiting" (D255, #1007) is the sheet's own cue, which an
#: XP campaign's player gets with no message at all; a milestone campaign's is
#: told in the bell because nothing else on screen changes when the GM says
#: so, and it goes no further than that — not by email, not to Discord.
KINDS_IN_APP_ONLY: frozenset[str] = frozenset({NotificationKind.level_waiting.value})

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
    from app.models.campaign import Campaign
    from app.models.notification import Notification, NotificationDelivery
    from app.models.session import Session
    from app.models.user import User
    from app.notifications.email import email_backend
    from app.services import (
        email_tokens,
        notification_service,
        notification_settings_service,
        reader_time,
        settings_service,
    )
    from app.services.bot_pubsub import publish_bot_event_async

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
        if notification.kind in KINDS_IN_APP_ONLY:
            return True

        reader = await db.get(User, notification.user_id)
        if reader is None:
            return True

        if await notification_settings_service.is_muted(
            db, reader.id, notification.campaign_id
        ):
            return True

        campaign = (
            await db.get(Campaign, notification.campaign_id)
            if notification.campaign_id
            else None
        )
        # The reader's zone, else the campaign's, else UTC (#736): the bell
        # has only the first, but a message that leaves the instance should
        # not say a time in UTC to somebody who never set a zone.
        zone = reader_time.reader_zone(reader, campaign)
        rendered = await notification_service.render(
            db, notification, reader, zone=zone
        )
        if rendered.unavailable:
            # Whatever it was about, this reader may no longer see it. An email
            # saying "No longer available" helps nobody.
            return True

        session = (
            await db.get(Session, notification.subject_id)
            if notification.subject_type == "session"
            else None
        )
        when = (
            session.confirmed_time
            if session is not None
            and notification.kind in notification_service.SESSION_NEWS_KINDS
            else None
        )
        url = f"{settings.app_url.rstrip('/')}{rendered.href or ''}"
        available = await notification_settings_service.available_channel_ids(
            db, reader
        )

        for channel in sorted(available):
            # Belt and braces, and deliberately so: `channel_availability`
            # already refuses a channel in this set. The guard is what makes a
            # *widening* of availability safe — without it, claiming the
            # permanent `notification_deliveries` row for a message nothing
            # sends would mark every notification written in the meantime as
            # delivered.
            if channel in notification_settings_service.CHANNELS_NOT_DELIVERED_YET:
                continue
            link = None
            if channel == NotificationChannel.email.value:
                if notification.kind in KINDS_WITHOUT_EMAIL:
                    continue
                if not reader.email:
                    continue
            elif channel == NotificationChannel.discord_dm.value:
                link = await notification_settings_service.verified_discord_link(
                    db, reader.id
                )
                if link is None:
                    continue
            if not await notification_settings_service.wants(
                db, reader.id, notification.kind, channel, campaign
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
                stop_url = (
                    f"{settings.app_url.rstrip('/')}/email/stop?t="
                    f"{email_tokens.make_stop_token(reader.id, email_tokens.stop_what(notification_settings_service.category_of(notification.kind)))}"
                )
                answer = _answer_buttons(notification, session, reader)
                sends.append(
                    {
                        "channel": channel,
                        "to_address": reader.email or "",
                        "subject": f"[Wayside Table] {rendered.what}",
                        "line": rendered.what,
                        "url": url,
                        "when": (
                            reader_time.format_in_zone(when, zone) if when else None
                        ),
                        "stop_url": stop_url,
                        "answer": answer,
                    }
                )
            elif channel == NotificationChannel.discord_dm.value and link:
                sends.append(
                    {
                        "channel": channel,
                        "payload": _dm_event(
                            notification,
                            campaign,
                            session,
                            discord_user_id=link.platform_user_id,
                            line=rendered.what,
                            url=url,
                            when=when,
                        ),
                    }
                )

        # Read here, in this task's own session, and handed to the backend
        # (#865). Left to itself the backend reads it on an event loop of its
        # own, which cannot start inside this one: the read raised, was logged
        # as "Failed to load SMTP config", and every email here was dropped.
        smtp = (
            await settings_service.get_smtp_config(db)
            if any(s["channel"] == NotificationChannel.email.value for s in sends)
            else None
        )

        await db.commit()

    # Outside the session: smtplib is synchronous and blocking, and holding a
    # database connection across it would pin one per in-flight email. On a
    # thread, so it does not block this loop either.
    for send in sends:
        if send["channel"] == NotificationChannel.email.value:
            if smtp is None:
                # Switched off between the availability check and now. The
                # claim stands: at most once, like any failed send.
                continue
            await asyncio.to_thread(
                email_backend.send_notification,
                to_address=send["to_address"],
                subject=send["subject"],
                line=send["line"],
                url=send["url"],
                when=send["when"],
                stop_url=send["stop_url"],
                answer=send["answer"],
                smtp=smtp,
            )
        elif send["channel"] == NotificationChannel.discord_dm.value:
            try:
                await publish_bot_event_async(send["payload"])
            except Exception as exc:  # noqa: BLE001 — at most once, like email
                logger.warning(
                    "deliver_notification: could not queue the DM for "
                    "notification %s: %s",
                    notification_id,
                    exc,
                )
    return True


#: Kinds an "I'm in / Maybe / I can't" answer-from-email row is offered for
#: (D155, O8): a confirmed session's own news. Not ``rsvp_requested`` — that
#: kind is a time *vote*, several answers, and O8 says its email opens the
#: session instead — and not ``session_cancelled``, which has nothing to
#: answer.
_ANSWERABLE_KINDS = frozenset(
    {NotificationKind.session_confirmed.value, NotificationKind.session_reminder.value}
)


def _answer_buttons(notification, session, reader) -> list | None:
    """The three answer-from-email buttons for one send, or ``None``.

    ``None`` for anything that is not one of ``_ANSWERABLE_KINDS``, for a
    session with no id to answer against, and for a vote-mode session (O8:
    "a slot vote is several answers" — its email's link opens the session
    page instead, with no answer buttons beside it — the plain ``url`` every
    notification email already carries).
    """
    from app.notifications.templates import EmailButton
    from app.services import email_tokens

    if notification.kind not in _ANSWERABLE_KINDS:
        return None
    if session is None or session.scheduling_mode == SchedulingMode.vote:
        return None
    token = email_tokens.make_answer_token(reader.id, session.id)
    base = f"{settings.app_url.rstrip('/')}/email/answer?t={token}&a="
    return [
        EmailButton("I'm in", f"{base}yes"),
        EmailButton("Maybe", f"{base}maybe"),
        EmailButton("I can't", f"{base}no"),
    ]


def _dm_event(
    notification,
    campaign,
    session,
    *,
    discord_user_id: str,
    line: str,
    url: str,
    when,
) -> dict:
    """The ``notification_dm`` event for one reader (D152, #736).

    The bell's line, the link, and for session news the time — as an ISO
    instant, because Discord shows a timestamp in each reader's own zone. The
    campaign's name says where it is from. Nothing else: no summary, no
    transcript, no wiki suggestion.
    """
    extra: dict = {
        "discord_user_id": discord_user_id,
        "kind": notification.kind,
        "line": line,
        "url": url,
        "campaign_name": campaign.name if campaign is not None else "",
    }
    if when is not None:
        extra["when"] = when.isoformat()
    zone = str(getattr(campaign, "timezone", None) or "").strip()
    if zone:
        extra["timezone"] = zone
    if session is not None and session.number is not None:
        extra["number"] = session.number
    return {
        "event_type": "notification_dm",
        # Stable per (notification, channel): a second publish of the same
        # DM — which the claim above already prevents — would still be one
        # message on the bot's side.
        "event_id": f"notification_dm:{notification.id}",
        "session_id": str(session.id) if session is not None else "",
        "campaign_id": str(campaign.id) if campaign is not None else "",
        "guild_id": (campaign.guild_id or "") if campaign is not None else "",
        # Never empty when the campaign has a channel (see the module note).
        "channel_id": (
            (campaign.notification_channel_id or "") if campaign is not None else ""
        ),
        "extra": extra,
    }
