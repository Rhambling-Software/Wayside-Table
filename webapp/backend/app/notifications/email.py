"""Email notification backend.

Sends notification, recap and calendar-invite emails via SMTP, each to a named
person, all through the one template (``app.notifications.templates``, lane 10
PR 3, #736, D154). Uses synchronous smtplib so it works inside Celery tasks
without an event loop.

SMTP credentials are read from the database at send time via settings_service.
If no SMTP config is stored, all methods no-op silently.

``send_confirmation`` and ``send_reminder`` are gone (#736, D153). They took no
recipient, so ``_send`` mailed the server's own from-address: a campaign
without Discord was "emailed" about its sessions at an address none of its
members read. Session news now goes per person, as notifications, through
``send_notification``.
"""

import logging
import html
import smtplib
import ssl
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.services import wiki_links
from app.notifications.templates import EmailButton, footer, render, unsubscribe_headers

logger = logging.getLogger(__name__)

#: The fixed half of every footer: why you got this at all. The unsubscribe
#: half (a stop link, or nothing) is appended by each send_* method, which is
#: the one that knows the token.
_WHY_NOTIFICATION = "Sent by Wayside Table because something you asked about changed."
_WHY_RECAP = "Sent by Wayside Table because you're on a session's attendance list."


def _stop_html(stop_url: str | None, plain: str) -> str:
    if stop_url:
        return f"<a href='{html.escape(stop_url, quote=True)}'>Change what you get</a>."
    return plain


def build_notification_email(
    *,
    line: str,
    url: str,
    when: str | None = None,
    stop_url: str | None = None,
    answer: list[EmailButton] | None = None,
) -> tuple[str, str]:
    """The HTML and text for one notification email (EX-039..043) — a pure
    builder with no I/O, so both ``send_notification`` and the dev preview
    (O17) build exactly the same thing."""
    line_safe = html.escape(line)
    url_safe = html.escape(url, quote=True)
    body_html = f"<p>{line_safe}</p>"
    if when:
        body_html += f"<p>When: {html.escape(when)}</p>"
    return render(
        heading=None,
        body_html=body_html,
        button=None if answer else EmailButton("Open it in Wayside Table", url_safe),
        buttons=answer,
        footer_html=footer(
            why=_WHY_NOTIFICATION,
            unsubscribe_html=_stop_html(
                stop_url,
                "Change what you're emailed about in Settings → Notifications.",
            ),
        ),
    )


def build_recap_email(
    *,
    session_title: str,
    campaign_name: str,
    summary: str,
    stop_url: str | None = None,
) -> tuple[str, str]:
    """The HTML and text for the post-session recap (EX-039) — a pure
    builder; see ``build_notification_email``."""
    safe_title = html.escape(session_title)
    safe_campaign = html.escape(campaign_name)
    safe_summary = html.escape(wiki_links.plain_text(summary)).replace(chr(10), "<br>")
    body_html = (
        f"<p><strong>Campaign:</strong> {safe_campaign}</p>"
        f"<h3 style='margin-bottom:4px;'>Summary</h3>"
        f"<p>{safe_summary}</p>"
    )
    return render(
        heading=f"Session recap: {safe_title}",
        body_html=body_html,
        footer_html=footer(
            why=_WHY_RECAP,
            unsubscribe_html=_stop_html(
                stop_url, "Uncheck Session recaps in Settings → Notifications."
            ),
        ),
    )


#: What the code is for, by its purpose (``app.auth.codes``).
_CODE_FOR = {
    "sign_in": "Enter this code to sign in:",
    "confirm": "Enter this code to confirm it’s you:",
    "address": "Enter this code to sign in with this address from now on:",
}


def build_sign_in_code_email(
    code: str, purpose: str = "sign_in"
) -> tuple[str, str, str]:
    """The subject, HTML and text of a sign-in code (#1148). The subject has
    the code too, so a phone's notification shows it."""
    shown = f"{code[:4]} {code[4:]}"
    html_body, text_body = render(
        heading=None,
        body_html=(
            f"<p>{_CODE_FOR[purpose]}</p>"
            "<p style='font-size:28px;font-weight:700;letter-spacing:3px;"
            f"font-family:monospace;margin:16px 0;'>{shown}</p>"
            "<p>It works for 10 minutes in the browser where you asked for it.</p>"
        ),
        footer_html=(
            "If you didn’t ask for it, ignore this email. Do not share the code."
        ),
    )
    return f"{shown} is your Wayside Table code", html_body, text_body


def build_address_changed_email(
    *, address: str, since: str, restore_url: str | None, until: str | None
) -> tuple[str, str, str]:
    """To the address an account stopped using (#1148). *restore_url* is left
    out when an administrator made the change, or this email's own reader did
    by restoring theirs: then the administrator is who can put it right."""
    if restore_url:
        what_to_do = (
            "If you didn’t ask for this, restore this address by "
            f"{html.escape(until or '')}. That also signs out every device."
        )
    else:
        what_to_do = "If you didn’t ask for this, tell your server’s administrator."
    html_body, text_body = render(
        heading=None,
        body_html=(
            f"<p>Since {html.escape(since)}, you sign in with "
            f"{html.escape(address)}.</p><p>{what_to_do}</p>"
        ),
        button=(
            EmailButton("Restore this address", html.escape(restore_url))
            if restore_url
            else None
        ),
        footer_html="Wayside Table sends this whenever an account’s address changes.",
    )
    return "Your Wayside Table account has a new address", html_body, text_body


def build_address_added_email(*, address: str, since: str) -> tuple[str, str, str]:
    """To the address the identity provider gave, when someone can sign in with
    a code as well from now on (#1148)."""
    html_body, text_body = render(
        heading=None,
        body_html=(
            f"<p>Since {html.escape(since)}, a code emailed to "
            f"{html.escape(address)} signs in to your account.</p>"
            "<p>If you didn’t ask for this, tell your server’s administrator.</p>"
        ),
        footer_html="Wayside Table sends this whenever an account’s address changes.",
    )
    return "Your Wayside Table account has a new address", html_body, text_body


def build_passkey_added_email(name: str) -> tuple[str, str, str]:
    """To the account's own address, whoever added it (#1148)."""
    html_body, text_body = render(
        heading=None,
        body_html=(
            f"<p>The passkey “{html.escape(name)}” can now sign in to your "
            "account.</p>"
            "<p>If you didn’t add it, remove it in Profile → Signing in, then "
            "sign out everywhere.</p>"
        ),
        footer_html="Wayside Table sends this whenever a passkey is added.",
    )
    return "Your Wayside Table account has a new passkey", html_body, text_body


class EmailNotificationBackend:
    """Sends HTML notification emails via SMTP.

    Credentials are loaded from the database each time a notification is sent
    so admin changes take effect immediately without restarting workers.
    """

    def send_calendar_invite(
        self,
        *,
        to_address: str,
        organizer_email: str,  # unused here; From: is always the SMTP from-address
        subject: str,
        html_body: str,
        ics_text: str,
        method: str,
        stop_url: str | None = None,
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

        ``stop_url`` (lane 10, D154): the one-click stop link for calendar
        invites, when the caller has one to offer.
        """
        cfg = self._load_config()
        if cfg is None:
            return

        msg = MIMEMultipart("mixed")
        msg["Subject"] = subject
        msg["From"] = cfg.from_address
        msg["To"] = to_address
        if stop_url:
            for key, value in unsubscribe_headers(stop_url, cfg.from_address).items():
                msg[key] = value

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
        when: str | None = None,
        stop_url: str | None = None,
        answer: list[EmailButton] | None = None,
        smtp: "SmtpConfig | None" = None,  # noqa: F821
    ) -> None:
        """Email one notification: a short line and a link, never the content.

        ``when`` is the session's time in the reader's zone with its
        abbreviation (``reader_time``, #736), for session news: the line
        already has the time, but without the zone a reader cannot tell which.

        ``stop_url`` (D154) is this reader's one-click stop link for this
        notification's category, carried both as the RFC 8058 headers and as
        a footer sentence — mail apps show their own Unsubscribe button from
        the headers, but a client that does not still leaves the reader a link
        to click.

        ``answer`` (D155, O8) is "I'm in / Maybe / I can't" — three short
        buttons that record an RSVP without signing in, offered only for a
        confirmed session's news and never for a time vote (O8: "a slot vote
        is several answers").

        ``smtp`` is the config, already read by a caller that has a database
        session of its own. **``deliver_notification`` must pass it**: it runs
        inside ``asyncio.run``, and ``_load_config`` spins up a second event
        loop, which raises in a thread whose loop is running — caught, logged
        as "Failed to load SMTP config" and taken as "no SMTP", so every
        per-person notification email was silently dropped (#865). The same
        trap the SMTP test in ``routers/users.py`` was taken out of (A10).

        Deliberately the thinnest message this codebase sends otherwise (#655).
        A notification email exists to get somebody back to the app; putting
        the summary, the transcript excerpt or the wiki suggestion in it would
        put campaign content into a mailbox nobody chose as a place to keep
        it, and into whatever backups and search indexes that mailbox has.
        The line is the same sentence the bell shows, which is already
        written to be readable without its subject.

        No-ops silently when SMTP is unconfigured, like every other send_*.
        """
        cfg = smtp if smtp is not None else self._load_config()
        if cfg is None:
            return
        html_body, _text_body = build_notification_email(
            line=line, url=url, when=when, stop_url=stop_url, answer=answer
        )
        # Header-injection guard: a CR/LF in a campaign or session title would
        # split the headers.
        safe_subject = subject.replace("\r", " ").replace("\n", " ")
        self._send(
            cfg, safe_subject, html_body, to_override=to_address, stop_url=stop_url
        )

    def send_sign_in_code(
        self,
        smtp: "SmtpConfig",  # noqa: F821
        to_address: str,
        code: str,
        purpose: str = "sign_in",
    ) -> None:
        """Email a sign-in code. Raises if it can't be sent, so the person is
        told now: they are waiting for it."""
        self._send_account_email(
            smtp,
            to_address,
            build_sign_in_code_email(code, purpose),
            context="Sign-in code",
            raise_on_failure=True,
        )

    def send_account_notice(
        self,
        smtp: "SmtpConfig",  # noqa: F821
        to_address: str,
        email: tuple[str, str, str],
    ) -> None:
        """Email what changed about how someone signs in. A failure is logged:
        the change is made by then."""
        self._send_account_email(smtp, to_address, email, context="Account notice")

    def send_addon_email(
        self,
        smtp: "SmtpConfig",  # noqa: F821
        to_address: str,
        email: tuple[str, str, str],
    ) -> None:
        """An email an add-on wrote (``app.addons.facts``). Raises if it can't
        be sent, so the add-on's job can try again."""
        self._send_account_email(
            smtp, to_address, email, context="Add-on email", raise_on_failure=True
        )

    def _send_account_email(
        self,
        smtp: "SmtpConfig",  # noqa: F821
        to_address: str,
        email: tuple[str, str, str],
        **how,
    ) -> None:
        subject, html_body, text_body = email
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = smtp.from_address
        msg["To"] = to_address
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        self._deliver(smtp, to_address, msg, **how)

    def send_digest(
        self,
        *,
        to_address: str,
        subject: str,
        html_body: str,
        text_body: str,
        stop_url: str | None = None,
    ) -> None:
        """Email one person their weekly digest (#11): a multipart message with
        a plain-text part and an HTML part, both built by
        ``digest_service.build_digest_email``. ``stop_url`` is their signed stop
        page, whose one-click twin goes in the RFC 8058 ``List-Unsubscribe``
        headers. No-ops silently without SMTP."""
        cfg = self._load_config()
        if cfg is None:
            return
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject.replace("\r", " ").replace("\n", " ")
        msg["From"] = cfg.from_address
        msg["To"] = to_address
        # A relative link (no APP_URL set) cannot be a List-Unsubscribe target.
        if stop_url and stop_url.startswith(("http://", "https://")):
            for key, value in unsubscribe_headers(stop_url, cfg.from_address).items():
                msg[key] = value
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        self._deliver(cfg, to_address, msg, context="Weekly digest")

    def send_recap(
        self,
        *,
        to_address: str,
        session_title: str,
        campaign_name: str,
        summary: str,
        stop_url: str | None = None,
    ) -> None:
        """Email one person the post-session recap (EX-039), through the one
        template. Pass the title, campaign name and summary raw:
        ``build_recap_email`` escapes them.
        """
        cfg = self._load_config()
        if cfg is None:
            return

        html_body, _text_body = build_recap_email(
            session_title=session_title,
            campaign_name=campaign_name,
            summary=summary,
            stop_url=stop_url,
        )
        subject_title = session_title.replace("\r", " ").replace("\n", " ")
        subject = f"[Wayside Table] Session recap: {subject_title}"
        # Unlike every other send_* here, a recap's failure must reach its
        # caller: ``send_recap_email`` records per-recipient success/failure
        # on the session (#380), which a swallowed exception would lie about.
        self._send(
            cfg,
            subject,
            html_body,
            to_override=to_address,
            stop_url=stop_url,
            raise_on_failure=True,
        )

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
        stop_url: str | None = None,
        raise_on_failure: bool = False,
    ) -> None:
        to_addr = to_override or cfg.from_address
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = cfg.from_address
        msg["To"] = to_addr
        if stop_url:
            for key, value in unsubscribe_headers(stop_url, cfg.from_address).items():
                msg[key] = value
        msg.attach(MIMEText(html_body, "html"))
        self._deliver(cfg, to_addr, msg, raise_on_failure=raise_on_failure)

    @staticmethod
    def _deliver(
        cfg: "SmtpConfig",  # noqa: F821
        to_addr: str,
        msg: MIMEMultipart,
        *,
        context: str = "Email",
        raise_on_failure: bool = False,
    ) -> None:
        """Send a fully-built message via smtplib. Shared transport for every
        send_* method above so the TLS/login/sendmail logic lives in one place.

        Swallows and logs by default, like every other outbound side effect in
        this codebase — a duplicate send on retry is worse than a missed one.
        ``raise_on_failure`` opts a caller back into seeing the exception, for
        the one sender (the recap) whose caller has to record per-recipient
        success or failure rather than merely attempt it (#380).
        """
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
            if raise_on_failure:
                raise


# Module-level singleton
email_backend = EmailNotificationBackend()
