"""Telling people about a session: the bot, email and calendar invitations.

The registered names still start with ``app.tasks.reminder_tasks``, where these
jobs used to live (#1669). A job already in the queue refers to them by name.
"""

from datetime import datetime, timezone
import html
import logging

from app.metrics import bot_event_delivery_failed_total
from app.models.campaign import Campaign
from app.notifications.discord import discord_backend
from app.notifications.email import email_backend
from app.services import attendance_service, campaign_service, post_session_tasks as pst
from app.services.bot_pubsub import publish_bot_event, session_url_extra, stamp_event_id
from app.services.session_label import display_title
from app.services.url_policy_service import is_discord_webhook_url, url_host
from app.tasks.celery_app import celery_app


def _named_by_number(post_extra: dict | None) -> str:
    """What a task queued with no title calls its session: "Session 14" from
    the number the post carries (D300). Callers send a title already; this is
    for one queued before they did."""
    number = (post_extra or {}).get("number")
    return f"Session {number}" if isinstance(number, int) else "Untitled session"


# The channel-wide backends: a campaign's own Discord webhook. Email is not one
# of them any more (#736, D153) — it had no recipient, so it mailed the
# server's own from-address. Session news reaches each member as a
# notification (``notification_service``), by email or DM per their settings.
_BACKENDS = [discord_backend]

logger = logging.getLogger(__name__)


def _archived_so_stays_quiet(campaign: Campaign, task_name: str, subject) -> bool:
    """True when *campaign* is archived, having logged why nothing was sent.

    The six callers are the whole of Quest Board's unprompted outbound traffic
    (#479) — the reminder poller, the at-risk warning, the three-day vote nudge,
    the vote that closes itself (#1592), the recap email and the attendance post. Everything else resolved through
    `get_live_campaign` keeps running on an archived campaign on purpose; see
    `campaign_service.campaign_accepts_outbound` for why that distinction is
    load-bearing rather than fussy.

    Logged at info, once per suppressed notification, because the failure this
    replaces is silence: an operator asked "why did the group stop getting
    reminders" needs the answer to be in the log, not inferrable from the
    absence of a line.
    """
    if campaign_service.campaign_accepts_outbound(campaign):
        return False
    logger.info(
        "%s: campaign %s is archived, suppressing outbound notification for %s",
        task_name,
        campaign.id,
        subject,
    )
    return True


def _send_calendar_invites(
    session_id: str,
    method: str,
    reason: str = "",
    withdrawn_from: tuple[datetime, datetime | None] | None = None,
) -> None:
    """Email opted-in campaign members a per-member iCalendar (iTIP) invite.

    ``method`` is ``"REQUEST"`` (session confirmed or rescheduled — called
    from send_session_confirmed) or ``"CANCEL"`` (called from
    send_session_cancelled). Issue #189. ``withdrawn_from`` is the start and
    end a ``CANCEL`` takes back when the session itself goes on without a time
    (withdraw_calendar_invites).

    Additive and best-effort: any failure (bad session_id, DB hiccup, SMTP
    down) is logged and swallowed rather than raised, so this step can never
    turn an otherwise-successful Discord/bot notification into a Celery
    retry, and can never break callers (e.g. tests) that invoke these tasks
    directly with a synthetic session_id.
    """
    try:
        _send_calendar_invites_impl(
            session_id, method, reason=reason, withdrawn_from=withdrawn_from
        )
    except Exception as exc:
        logger.warning(
            "Calendar invite dispatch failed (session=%s method=%s): %s",
            session_id,
            method,
            exc,
        )


def _send_calendar_invites_impl(
    session_id: str,
    method: str,
    reason: str = "",
    withdrawn_from: tuple[datetime, datetime | None] | None = None,
) -> None:
    import asyncio
    import uuid as _uuid

    from sqlalchemy import select as _select

    from app.database import task_session
    from app.models.campaign import CampaignMember
    from app.models.session import Session as _Session
    from app.models.user import User
    from app.services import calendar_service, reader_time, settings_service

    async def _build() -> list[dict]:
        session_uuid = _uuid.UUID(session_id)
        async with task_session() as db:
            session = await db.get(_Session, session_uuid)
            if session is None:
                return []
            if withdrawn_from is not None:
                if session.confirmed_time is not None:
                    # Confirmed again before this ran: that invite replaces the
                    # old one, and a withdrawal now would take it away.
                    return []
                # The old time, on a copy nothing will save.
                db.expunge(session)
                session.confirmed_time, session.end_time = withdrawn_from
            if session.confirmed_time is None:
                return []
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            if campaign is None:
                return []

            rows = await db.execute(
                _select(CampaignMember, User)
                .join(User, User.id == CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == campaign.id,
                    User.email.isnot(None),
                    User.calendar_invite_opt_in == True,  # noqa: E712
                )
            )
            # One invite per address, each with its reader's own time (#736).
            recipients: dict[str, User] = {}
            for _member, user in rows.all():
                if user.email:
                    recipients.setdefault(user.email, user)
            recipient_emails = sorted(recipients)
            if not recipient_emails:
                return []

            # Checked here via task_session()'s disposable per-call engine
            # (see #129 — task modules must never touch the pooled engine
            # email_backend._load_config() uses) so a campaign with opted-in
            # members but no SMTP config is a cheap no-op. The actual send
            # below still re-checks via email_backend.send_calendar_invite.
            cfg = await settings_service.get_smtp_config(db)
            if cfg is None or not cfg.from_address:
                return []
            organizer_email = cfg.from_address

            title = display_title(session)
            verb = "canceled" if method == "CANCEL" else "Confirmed"
            # The number in the subject (D86, O8): a mailbox with several
            # campaigns' worth of "Session Confirmed" lines needs it at a
            # glance as much as the calendar grid does.
            subject = f"[Quest Board] Session {session.number} {verb}: {title}"
            if withdrawn_from is not None:
                subject = (
                    f"[Quest Board] Session {session.number} is back to a vote: {title}"
                )
                heading = "🗳️ Back to a vote"
                action = (
                    "The GM is asking for a new time. This email removes the old "
                    "one from your calendar. Vote in Quest Board."
                )
            elif method == "CANCEL":
                heading = "❌ Session canceled"
                action = "The GM canceled this session. This email removes it from your calendar."
            else:
                heading = "📅 Calendar invite"
                # No reply-asking here (O8): the invite's own RSVP=FALSE says
                # the same thing to the calendar client. A "Yes" pressed in
                # Gmail or Outlook would go to Quest Board's own from-address,
                # which nothing reads.
                action = (
                    "Add this session to your calendar with the attached invite. "
                    "RSVP in Quest Board."
                )
            # HTML-escape the GM-controlled campaign name and session title
            # before interpolating them into the email body (they are free text).
            campaign_name_safe = html.escape(campaign.name)
            title_safe = html.escape(title)
            # The GM's reason, on a cancellation that has one (D101). Free text
            # too, so escaped like the rest.
            why = (
                f"<p><strong>Why:</strong> {html.escape(reason)}</p>"
                if method == "CANCEL" and reason
                else ""
            )
            session_url = f"{settings.app_url.rstrip('/')}/sessions/{session.id}"

            def html_body(reader: User, stop_url: str) -> str:
                # The reader's zone, else the campaign's, else UTC, with the
                # abbreviation (#736): it used to be UTC for everybody.
                when = html.escape(
                    reader_time.format_for_reader(
                        session.confirmed_time, reader, campaign
                    )
                )
                return (
                    f"<h2>{heading}</h2>"
                    f"<p><strong>Campaign:</strong> {campaign_name_safe}</p>"
                    f"<p><strong>Session:</strong> {title_safe}</p>"
                    f"<p><strong>When:</strong> {when}</p>"
                    f"{why}"
                    f"<p>{action}</p>"
                    f"<p><a href='{html.escape(session_url, quote=True)}'>"
                    f"Open it in Quest Board</a></p>"
                    f"<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board · "
                    f"<a href='{html.escape(stop_url, quote=True)}'>"
                    f"Change what you get</a>.</p>"
                )

            built = []
            for email in recipient_emails:
                stop_url = stop_url_for(recipients[email])
                built.append(
                    {
                        "to_address": email,
                        "organizer_email": organizer_email,
                        "subject": subject,
                        "html_body": html_body(recipients[email], stop_url),
                        "ics_text": calendar_service.build_itip_invite(
                            session,
                            campaign.name,
                            organizer_email=organizer_email,
                            attendee_email=email,
                            method=method,
                            reason=reason,
                        ),
                        "stop_url": stop_url,
                    }
                )
            return built

    from app.config import settings
    from app.services import email_tokens

    def stop_url_for(reader: User) -> str:
        token = email_tokens.make_stop_token(
            reader.id, email_tokens.CALENDAR_INVITES_WHAT
        )
        return f"{settings.app_url.rstrip('/')}/email/stop?t={token}"

    loop = asyncio.new_event_loop()
    try:
        invites = loop.run_until_complete(_build())
    finally:
        loop.close()

    for invite in invites:
        email_backend.send_calendar_invite(
            to_address=invite["to_address"],
            organizer_email=invite["organizer_email"],
            subject=invite["subject"],
            html_body=invite["html_body"],
            ics_text=invite["ics_text"],
            method=method,
            stop_url=invite["stop_url"],
        )


def _post_bot_notification(bot_url: str, bot_key: str, payload: dict) -> bool:
    """POST a notification directly to the bot when a bot URL is configured."""
    if not bot_url:
        return False

    import httpx

    response = httpx.post(
        f"{bot_url.rstrip('/')}/notify",
        json=payload,
        headers={"X-Bot-Key": bot_key},
        timeout=10,
    )
    response.raise_for_status()
    return True


def _campaign_is_in_trash(campaign_id: str) -> bool:
    """For the tasks that carry a campaign's details instead of loading it.

    A campaign that no longer exists, or an id that is not one, is not "in the
    trash": the caller goes on with what it was given.
    """
    import asyncio
    import uuid as _uuid

    from app.database import task_session

    try:
        campaign_uuid = _uuid.UUID(campaign_id)
    except ValueError:
        return False

    async def _run() -> bool:
        async with task_session() as db:
            campaign = await db.get(Campaign, campaign_uuid)
            return campaign is not None and campaign.deleted_at is not None

    return asyncio.run(_run())


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_confirmed",
)
def send_session_confirmed(
    self,
    session_id: str,
    campaign_name: str,
    session_title: str,
    confirmed_time_iso: str,
    webhook_url: str,
    *,
    guild_id: str = "",
    notification_channel_id: str = "",
    campaign_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Notify members immediately when a session is confirmed.

    If the campaign has a guild_id, the notification is published to the bot
    over Redis instead of routed to the webhook.

    ``post_extra`` is what the post needs beyond this task's own arguments —
    the session's number and the campaign's voice channel (lane 10,
    ``bot_post_facts``). A keyword with a default, so a task queued before
    lane 10 still runs, and its post simply has no number or Where.
    """
    try:
        confirmed_time = datetime.fromisoformat(confirmed_time_iso).replace(
            tzinfo=timezone.utc
        )
        title = session_title or _named_by_number(post_extra)

        # Deleted between the confirmation and this task (#1592). An archived
        # campaign still announces: a person confirmed this session by hand.
        if (guild_id or webhook_url) and _campaign_is_in_trash(campaign_id):
            logger.info(
                "send_session_confirmed: campaign is in the trash session=%s",
                session_id,
            )
            return

        # Published to the bot over Redis when the campaign has a guild_id;
        # otherwise (or on bot delivery failure) falls back to the webhook.
        # Unlike before, a successful bot publish no longer short-circuits the
        # whole task — the calendar-invite step below must still run, since
        # it's independent of Discord/bot configuration (issue #189).
        bot_notified = False
        if guild_id:
            try:
                publish_bot_event(
                    {
                        "event_type": "session_confirmed",
                        "session_id": session_id,
                        "campaign_id": campaign_id,
                        "guild_id": guild_id,
                        "channel_id": notification_channel_id,
                        "extra": {
                            **(post_extra or {}),
                            "confirmed_time": confirmed_time_iso,
                            "campaign_name": campaign_name,
                            **session_url_extra(session_id),
                        },
                    },
                )
                bot_notified = True
            except Exception as exc:
                import logging

                bot_event_delivery_failed_total.inc()
                logging.getLogger(__name__).warning(
                    "Bot notify (session_confirmed) failed, falling back to webhook: %s",
                    exc,
                )

        # The campaign's own webhook, if it has one. The email leg that used to
        # run here too is gone (#736): each member's confirmation is the
        # ``session_confirmed`` notification written beside this task.
        if not bot_notified and webhook_url:
            for backend in _BACKENDS:
                backend.send_confirmation(
                    campaign_name=campaign_name,
                    session_title=title,
                    confirmed_time=confirmed_time,
                    webhook_url=webhook_url,
                )

        # Per-member iCalendar (iTIP) invites to opted-in members — additive,
        # independent of the Discord/bot/webhook path above (issue #189).
        _send_calendar_invites(session_id, method="REQUEST")
    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_recap_email",
)
def send_recap_email(self, session_id: str) -> None:
    """Send a post-session recap email to opted-in attendees.

    Fired after the bot uploads a transcript via POST /api/bot/sessions/{id}/transcript.
    Only sends if:
      - The campaign has recap_email_enabled = True
      - The recipient user has recap_email_opt_in = True and has an email address
      - SMTP is configured
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.session import Session
        from app.models.session_attendance import SessionAttendance
        from app.models.user import User
        from app.services.settings_service import get_smtp_config
        from sqlalchemy import select

        loop = asyncio.new_event_loop()
        try:

            async def _fetch():
                async with task_session() as db:
                    session = await db.get(Session, session_id)
                    if session is None:
                        return None
                    # From here on the session exists, so every outcome is
                    # recordable against it (#380).
                    await pst.mark(db, session.id, pst.RECAP_EMAIL, pst.RUNNING)

                    async def _skip(reason: str):
                        await pst.mark(
                            db, session.id, pst.RECAP_EMAIL, pst.SKIPPED, reason
                        )
                        return None

                    campaign = await campaign_service.get_live_campaign(
                        db, session.campaign_id
                    )
                    if campaign is None or not campaign.recap_email_enabled:
                        return await _skip(
                            "Recap emails are turned off for this campaign."
                        )
                    if _archived_so_stays_quiet(
                        campaign, "send_recap_email", session_id
                    ):
                        return await _skip(
                            "The campaign is archived, so it sends nothing."
                        )
                    smtp_cfg = await get_smtp_config(db)
                    if smtp_cfg is None:
                        return await _skip(
                            "No mail server is configured for this instance."
                        )
                    # Attendees who opted in and have an email address.
                    #
                    # The opt-in is read through
                    # ``notification_settings_service`` rather than off
                    # ``users.recap_email_opt_in`` directly (#655): the
                    # (recaps, email) cell of the notification grid is now
                    # the one truth about who wants the write-up afterwards,
                    # and the column is its default. Everyone who had opted in
                    # before is still here — ``f5a6b7c8d9eb`` wrote them an
                    # explicit row, ``b8c9d0e1f2a3`` moved it into the
                    # ``recaps`` category D48 gives it, and the service falls
                    # back to the column anyway — so nobody's mail changes.
                    # What is new is that muting a campaign silences its recap
                    # too, which is what muting means.
                    att_result = await db.execute(
                        select(SessionAttendance, User)
                        .join(User, User.id == SessionAttendance.user_id)
                        .where(
                            attendance_service.was_there(session.id),
                            User.email.isnot(None),
                        )
                    )
                    attendees = {row.User.id: row.User for row in att_result}
                    from app.services import notification_settings_service

                    wants = await notification_settings_service.enabled_user_ids(
                        db, attendees.keys(), "recaps", "email"
                    )
                    wants = await notification_settings_service.filter_unmuted(
                        db, wants, session.campaign_id
                    )
                    recipients = [
                        (user.id, user.email)
                        for uid, user in attendees.items()
                        if uid in wants
                    ]
                    return {
                        "session_title": display_title(session),
                        "campaign_name": campaign.name,
                        "summary": session.summary or "",
                        "smtp_cfg": smtp_cfg,
                        "recipients": recipients,
                    }

            data = loop.run_until_complete(_fetch())
        finally:
            loop.close()

        if data and not data["recipients"]:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.SKIPPED,
                "Nobody on the attendance list has opted in to recap emails.",
            )
        if not data or not data["recipients"]:
            return

        from app.config import settings
        from app.services import email_tokens

        sent = 0
        refused: list[str] = []
        for user_id, to_email in data["recipients"]:
            stop_url = (
                f"{settings.app_url.rstrip('/')}/email/stop?t="
                f"{email_tokens.make_stop_token(user_id, email_tokens.stop_what('recaps'))}"
            )
            try:
                email_backend.send_recap(
                    to_address=to_email,
                    session_title=data["session_title"],
                    campaign_name=data["campaign_name"],
                    summary=data["summary"],
                    stop_url=stop_url,
                )
                sent += 1
            except Exception as exc:
                logger.warning("Recap email to %s failed: %s", to_email, exc)
                refused.append(type(exc).__name__)

        # #380 — "the mail server refused every address" used to be a log line
        # nobody reads and a party that never got its recap. Some-but-not-all
        # still counts as sent, with the shortfall recorded.
        if sent == 0:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.FAILED,
                f"The mail server refused every recipient ({refused[0]})."
                if refused
                else "The mail server refused every recipient.",
            )
        else:
            pst.mark_sync(
                session_id,
                pst.RECAP_EMAIL,
                pst.SUCCEEDED,
                f"Sent to {sent} of {sent + len(refused)} recipients."
                if refused
                else None,
                # "To four people" on the GM's checklist (SESS-4).
                sent=sent,
            )

    except Exception as exc:
        pst.mark_sync(
            session_id,
            pst.RECAP_EMAIL,
            pst.FAILED,
            f"{type(exc).__name__}: {exc}",
        )
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_vote_notification",
)
def send_vote_notification(
    self,
    campaign_name: str,
    session_title: str,
    webhook_url: str,
    mode: str,
    voter_name: str | None = None,
    *,
    session_id: str = "",
    campaign_id: str = "",
    guild_id: str = "",
    notification_channel_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Post a vote notification to the campaign's webhook or bot.

    mode="each_vote" — sent after every individual vote cast.
    mode="all_voted"  — sent once when all campaign members have voted.
    If guild_id is set, publishes to the bot for a rich embed.
    ``post_extra``: the session's number (lane 10, ``bot_post_facts``).
    """
    import httpx

    title = session_title or _named_by_number(post_extra)

    if guild_id:
        try:
            publish_bot_event(
                {
                    "event_type": "vote_update",
                    "session_id": session_id,
                    "campaign_id": campaign_id,
                    "guild_id": guild_id,
                    "channel_id": notification_channel_id,
                    "extra": {
                        **(post_extra or {}),
                        "mode": mode,
                        "voter_name": voter_name,
                        "campaign_name": campaign_name,
                        **session_url_extra(session_id),
                    },
                },
            )
            return  # bot event published; skip webhook
        except Exception as exc:
            import logging

            bot_event_delivery_failed_total.inc()
            logging.getLogger(__name__).warning(
                "Bot notify (vote_update) failed, falling back to webhook: %s", exc
            )

    if mode == "all_voted":
        message = f"🗳️ All players have voted on **{title}** in **{campaign_name}**."
    else:
        voter = voter_name or "Someone"
        message = f"🗳️ **{voter}** voted on **{title}** in **{campaign_name}**."

    # Re-validate at send time: rows written before write-time validation
    # existed would otherwise make this an SSRF primitive.
    if not is_discord_webhook_url(webhook_url):
        logger.warning(
            "Skipping vote notification: non-Discord webhook host "
            "(campaign=%s campaign_id=%s host=%s)",
            campaign_name,
            campaign_id or "<unknown>",
            url_host(webhook_url),
        )
        return

    try:
        resp = httpx.post(webhook_url, json={"content": message}, timeout=10)
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_completed",
)
def send_session_completed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
    attended: list[str] | None = None,
    absent: list[str] | None = None,
    post_extra: dict | None = None,
) -> None:
    """Notify the bot when a session auto-completes (transitions confirmed → completed).

    ``post_extra``: the session's number and, when it was recorded, its
    length as ``duration_s`` — "Played: Session 14 · 3 hours 40 minutes"
    (lane 10, EX-029).

    The bot uses this to prompt the GM to start a recording or post a
    "session complete" embed, and to check whether a transcript is still needed.
    attended and absent are display-name lists derived from session_attendance rows.
    """
    if not guild_id:
        return
    try:
        publish_bot_event(
            {
                "event_type": "session_completed",
                "session_id": session_id,
                "campaign_id": campaign_id,
                "guild_id": guild_id,
                "channel_id": notification_channel_id,
                "extra": {
                    **(post_extra or {}),
                    "campaign_name": campaign_name,
                    "attended": attended or [],
                    "absent": absent or [],
                    **session_url_extra(session_id),
                },
            },
        )
    except Exception as exc:
        bot_event_delivery_failed_total.inc()
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_proposed",
)
def send_session_proposed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    slot_ids: list[str],
    bot_url: str = "",
    bot_key: str = "",
    post_extra: dict | None = None,
) -> None:
    """Notify the bot when a vote-mode session is proposed.

    ``post_extra``: the session's number, and ``closes_at`` when the campaign
    closes votes itself (lane 10, EX-019: "Voting closes Thursday").
    """
    if not guild_id:
        return
    payload = {
        "event_type": "session_proposed",
        "session_id": session_id,
        "campaign_id": campaign_id,
        "guild_id": guild_id,
        "channel_id": notification_channel_id,
        "extra": {
            **(post_extra or {}),
            "slot_ids": slot_ids,
            "campaign_name": campaign_name,
            **session_url_extra(session_id),
        },
    }
    # Stamp the id up front so the HTTP fast path and the stream fallback carry
    # the SAME event_id — the bot dedupes if both happen to arrive (e.g. the
    # POST posts the embed but its response is slow, triggering the fallback).
    stamp_event_id(payload)
    try:
        try:
            if _post_bot_notification(bot_url, bot_key, payload):
                return
        except Exception as exc:
            logger.warning(
                "Bot HTTP notify (session_proposed) failed, falling back to Redis stream: %s",
                exc,
            )

        publish_bot_event(payload)
    except Exception as exc:
        bot_event_delivery_failed_total.inc()
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_cancelled",
)
def send_session_cancelled(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
    reason: str = "",
    post_extra: dict | None = None,
    webhook_url: str = "",
) -> None:
    """Notify the bot when a session is cancelled, and email calendar
    cancellations to opted-in members (issue #189).

    ``post_extra``: the session's number, who cancelled it and when it was
    to be — "Dana cancelled Session 14, planned for …" (lane 10, EX-028).

    The bot notification only fires when the campaign has a guild_id; one
    without the bot gets the post on its own webhook instead, if it has one
    (#1635), as a confirmation does. The calendar step below fires
    unconditionally, since it's independent of Discord/bot configuration.

    ``reason`` is the GM's "why, for the people you are telling" (D101), empty
    when none was given. It is an additive ``extra.reason`` on the bot event —
    an older bot ignores it, and how Discord shows it is lane 10's — and a
    line in the email. A keyword with a default, so a task queued before this
    change still runs.
    """
    if guild_id:
        try:
            publish_bot_event(
                {
                    "event_type": "session_cancelled",
                    "session_id": session_id,
                    "campaign_id": campaign_id,
                    "guild_id": guild_id,
                    "channel_id": notification_channel_id,
                    "extra": {
                        **(post_extra or {}),
                        "campaign_name": campaign_name,
                        "reason": reason or None,
                        **session_url_extra(session_id),
                    },
                },
            )
        except Exception as exc:
            bot_event_delivery_failed_total.inc()
            raise self.retry(
                exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
            )

    elif webhook_url:
        was = (post_extra or {}).get("confirmed_time")
        for backend in _BACKENDS:
            backend.send_cancellation(
                campaign_name=campaign_name,
                session_title=session_title or _named_by_number(post_extra),
                confirmed_time=datetime.fromisoformat(was) if was else None,
                reason=reason,
                webhook_url=webhook_url,
            )

    _send_calendar_invites(session_id, method="CANCEL", reason=reason)


@celery_app.task(name="app.tasks.reminder_tasks.withdraw_calendar_invites")
def withdraw_calendar_invites(
    session_id: str, confirmed_time_iso: str, end_time_iso: str = ""
) -> None:
    """Take a session's old time out of members' calendars (#1635).

    For a confirmed session that went back to a vote. The session has no time
    any more, so the one the invites carried comes with the task.
    """
    _send_calendar_invites(
        session_id,
        method="CANCEL",
        withdrawn_from=(
            datetime.fromisoformat(confirmed_time_iso),
            datetime.fromisoformat(end_time_iso) if end_time_iso else None,
        ),
    )
