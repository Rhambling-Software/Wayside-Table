"""Email notification backend.

Sends session confirmation and reminder emails via SMTP.
Uses synchronous smtplib so it works inside Celery tasks without an event loop.

SMTP credentials are read from the database at send time via settings_service.
If no SMTP config is stored, all methods no-op silently.
"""

import logging
import html
import smtplib
import ssl
from datetime import datetime, timezone
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.notifications.protocol import NotificationBackend

logger = logging.getLogger(__name__)


def _fmt(dt: datetime) -> str:
    """Format a datetime for display in emails."""
    return dt.astimezone(timezone.utc).strftime("%A, %B %-d %Y at %H:%M UTC")


def _hours_label(hours_until: int) -> str:
    if hours_until >= 7 * 24:
        return "1 week"
    if hours_until >= 24:
        return "24 hours"
    return "1 hour"


class EmailNotificationBackend:
    """Sends HTML notification emails via SMTP.

    Credentials are loaded from the database each time a notification is sent
    so admin changes take effect immediately without restarting workers.
    """

    def send_confirmation(
        self,
        *,
        campaign_name: str,
        session_title: str,
        confirmed_time: datetime,
        webhook_url: str,  # unused for email; accepted to satisfy protocol
    ) -> None:
        cfg = self._load_config()
        if cfg is None:
            return
        # Escape GM-controlled free text before embedding it in the HTML body.
        campaign_safe = html.escape(campaign_name)
        title_safe = html.escape(session_title)
        subject = f"[Quest Board] Session Confirmed — {session_title}"
        body = (
            f"<h2>✅ Session Confirmed</h2>"
            f"<p><strong>Campaign:</strong> {campaign_safe}</p>"
            f"<p><strong>Session:</strong> {title_safe}</p>"
            f"<p><strong>When:</strong> {_fmt(confirmed_time)}</p>"
            f"<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board</p>"
        )
        self._send(cfg, subject, body)

    def send_reminder(
        self,
        *,
        campaign_name: str,
        session_title: str,
        confirmed_time: datetime,
        hours_until: int,
        webhook_url: str,  # unused for email; accepted to satisfy protocol
    ) -> None:
        cfg = self._load_config()
        if cfg is None:
            return
        label = _hours_label(hours_until)
        campaign_safe = html.escape(campaign_name)
        title_safe = html.escape(session_title)
        subject = f"[Quest Board] Reminder — {label} until {session_title}!"
        body = (
            f"<h2>⏰ Session Reminder</h2>"
            f"<p><strong>{label}</strong> until your next session!</p>"
            f"<p><strong>Campaign:</strong> {campaign_safe}</p>"
            f"<p><strong>Session:</strong> {title_safe}</p>"
            f"<p><strong>When:</strong> {_fmt(confirmed_time)}</p>"
            f"<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board</p>"
        )
        self._send(cfg, subject, body)

    def send_calendar_invite(
        self,
        *,
        to_address: str,
        organizer_email: str,  # unused here; From: is always the SMTP from-address
        subject: str,
        html_body: str,
        ics_text: str,
        method: str,
    ) -> None:
        """Send a per-recipient iTIP calendar invite (issue #189).

        ``method`` is ``"REQUEST"`` (confirm/reschedule) or ``"CANCEL"``. The
        message is multipart/mixed containing:
          - a multipart/alternative with the HTML body and a text/calendar
            part (``method=<METHOD>``) so Gmail/Apple Mail/Outlook render an
            Accept/Decline UI inline (iMIP), and
          - the same .ics content again as an application/ics attachment for
            clients that only honour attachments.
        No-ops silently if SMTP is unconfigured, like the other send_* methods.
        """
        cfg = self._load_config()
        if cfg is None:
            return

        msg = MIMEMultipart("mixed")
        msg["Subject"] = subject
        msg["From"] = cfg.from_address
        msg["To"] = to_address

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(html_body, "html"))
        calendar_part = MIMEText(ics_text, "calendar", "utf-8")
        calendar_part.set_param("method", method)
        alt.attach(calendar_part)
        msg.attach(alt)

        attachment = MIMEBase("application", "ics")
        attachment.set_payload(ics_text.encode("utf-8"))
        encoders.encode_base64(attachment)
        attachment.add_header(
            "Content-Disposition", "attachment", filename="invite.ics"
        )
        msg.attach(attachment)

        self._deliver(cfg, to_address, msg, context="Calendar invite")

    def send_notification(
        self,
        *,
        to_address: str,
        subject: str,
        line: str,
        url: str,
    ) -> None:
        """Email one notification: a short line and a link, never the content.

        Deliberately the thinnest message this codebase sends (#655). A
        notification email exists to get somebody back to the app; putting the
        summary, the transcript excerpt or the wiki suggestion in it would put
        campaign content into a mailbox nobody chose as a place to keep it, and
        into whatever backups and search indexes that mailbox has. The line is
        the same sentence the bell shows, which is already written to be
        readable without its subject.

        No-ops silently when SMTP is unconfigured, like every other send_*.
        """
        cfg = self._load_config()
        if cfg is None:
            return
        line_safe = html.escape(line)
        url_safe = html.escape(url, quote=True)
        body = (
            f"<p>{line_safe}</p>"
            f"<p><a href='{url_safe}'>Open it in Quest Board</a></p>"
            f"<hr><p style='color:#888;font-size:12px;'>"
            f"Sent by Quest Board. Change what you are emailed about in "
            f"Settings → Notifications.</p>"
        )
        # Header-injection guard: a CR/LF in a campaign or session title would
        # split the headers.
        safe_subject = subject.replace("\r", " ").replace("\n", " ")
        self._send(cfg, safe_subject, body, to_override=to_address)

    def send_test(self, *, to_address: str) -> None:
        """Send a test email to verify SMTP config (called from admin panel)."""
        cfg = self._load_config()
        if cfg is None:
            raise ValueError("SMTP not configured")
        subject = "[Quest Board] Test Email"
        body = (
            "<h2>✅ Quest Board Email Test</h2>"
            "<p>SMTP is configured correctly.  Notifications will be delivered to this address.</p>"
            "<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board</p>"
        )
        self._send(cfg, subject, body, to_override=to_address)

    # ── Internals ──────────────────────────────────────────────────────────────

    def _load_config(self) -> "SmtpConfig | None":  # noqa: F821
        """Load SMTP config synchronously from the database.

        Every caller is a Celery task, which has no running event loop, so this
        runs the read on a loop of its own and closes it afterwards.

        **Through ``task_session()``, never the pooled engine** (#129). It used
        ``AsyncSessionLocal``, whose pool outlives the loop: the first call in
        a worker process left a connection bound to a loop it then closed, and
        every later call in that process failed with "attached to a different
        loop" — logged as a warning and returned as "no SMTP", so the send was
        silently skipped. A campaign without Discord therefore got its
        confirmation email only if the worker process had never loaded the
        config before. Found by J2's no-Discord journey (#730).
        """
        try:
            import asyncio
            from app.database import task_session
            from app.services.settings_service import get_smtp_config

            # Celery tasks have no running event loop; spin up a temporary one.
            loop = asyncio.new_event_loop()
            try:

                async def _fetch():
                    async with task_session() as db:
                        return await get_smtp_config(db)

                return loop.run_until_complete(_fetch())
            finally:
                loop.close()
        except Exception as exc:
            logger.warning("Failed to load SMTP config: %s", exc)
            return None

    def _send(
        self,
        cfg: "SmtpConfig",  # noqa: F821
        subject: str,
        html_body: str,
        to_override: str | None = None,
    ) -> None:
        to_addr = to_override or cfg.from_address
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = cfg.from_address
        msg["To"] = to_addr
        msg.attach(MIMEText(html_body, "html"))
        self._deliver(cfg, to_addr, msg)

    @staticmethod
    def _deliver(
        cfg: "SmtpConfig",  # noqa: F821
        to_addr: str,
        msg: MIMEMultipart,
        *,
        context: str = "Email",
    ) -> None:
        """Send a fully-built message via smtplib. Shared transport for every
        send_* method above so the TLS/login/sendmail logic lives in one place."""
        try:
            if cfg.use_tls:
                tls_context = ssl.create_default_context()
                with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as server:
                    server.ehlo()
                    server.starttls(context=tls_context)
                    if cfg.username:
                        server.login(cfg.username, cfg.password)
                    server.sendmail(cfg.from_address, to_addr, msg.as_string())
            else:
                with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as server:
                    if cfg.username:
                        server.login(cfg.username, cfg.password)
                    server.sendmail(cfg.from_address, to_addr, msg.as_string())
        except Exception as exc:
            logger.warning("%s send failed: %s", context, exc)


# Module-level singleton
email_backend: NotificationBackend = EmailNotificationBackend()
