"""Discord webhook notification backend.

Uses a synchronous httpx.post so it can be called from Celery tasks
without requiring an async event loop.
"""

import logging
from datetime import datetime, timezone

import httpx

from app.notifications.protocol import NotificationBackend
from app.services.url_policy_service import is_discord_webhook_url, url_host

logger = logging.getLogger(__name__)


def _fmt(dt: datetime) -> str:
    """Format a datetime for display in Discord embeds."""
    return dt.astimezone(timezone.utc).strftime("%a, %b %-d %Y at %H:%M UTC")


def _time_left(hours_until: float) -> str:
    """How long is left, in the largest unit that says it to the nearest one:
    "1 week", "3 days", "24 hours", "90 minutes" (#1638)."""
    minutes = max(1, round(hours_until * 60))
    if minutes < 120 and minutes != 60:
        count, unit = minutes, "minute"
    elif minutes < 48 * 60:
        count, unit = round(minutes / 60), "hour"
    elif minutes % (7 * 24 * 60) == 0:
        count, unit = minutes // (7 * 24 * 60), "week"
    else:
        count, unit = round(minutes / (24 * 60)), "day"
    return f"{count} {unit}" + ("" if count == 1 else "s")


class DiscordNotificationBackend:
    """Sends rich embeds to a Discord channel via webhook."""

    # Discord blurple
    _COLOR_INFO = 0x5865F2
    _COLOR_REMINDER = 0xF0A500
    _COLOR_CANCELED = 0xB3403A

    def send_confirmation(
        self,
        *,
        campaign_name: str,
        session_title: str,
        confirmed_time: datetime,
        webhook_url: str,
    ) -> None:
        payload = {
            "embeds": [
                {
                    "title": f"✅ Session Confirmed — {session_title}",
                    "color": self._COLOR_INFO,
                    "fields": [
                        {"name": "Campaign", "value": campaign_name, "inline": True},
                        {
                            "name": "When",
                            "value": _fmt(confirmed_time),
                            "inline": True,
                        },
                    ],
                    "footer": {"text": "Wayside Table"},
                }
            ]
        }
        self._post(webhook_url, payload, campaign_name=campaign_name)

    def send_cancellation(
        self,
        *,
        campaign_name: str,
        session_title: str,
        confirmed_time: datetime | None,
        reason: str,
        webhook_url: str,
    ) -> None:
        fields = [{"name": "Campaign", "value": campaign_name, "inline": True}]
        if confirmed_time is not None:
            fields.append(
                {"name": "Was", "value": _fmt(confirmed_time), "inline": True}
            )
        if reason:
            # An embed field holds 1,024 characters; one more and Discord
            # refuses the whole post.
            why = reason if len(reason) <= 1024 else f"{reason[:1023]}…"
            fields.append({"name": "Why", "value": why, "inline": False})
        payload = {
            "embeds": [
                {
                    "title": f"❌ Session Canceled — {session_title}",
                    "color": self._COLOR_CANCELED,
                    "fields": fields,
                    "footer": {"text": "Wayside Table"},
                }
            ]
        }
        self._post(webhook_url, payload, campaign_name=campaign_name)

    def send_reminder(
        self,
        *,
        campaign_name: str,
        session_title: str,
        confirmed_time: datetime,
        hours_until: float,
        webhook_url: str,
    ) -> None:
        label = _time_left(hours_until)
        payload = {
            "embeds": [
                {
                    "title": f"⏰ Reminder — {label} until {session_title}!",
                    "color": self._COLOR_REMINDER,
                    "fields": [
                        {"name": "Campaign", "value": campaign_name, "inline": True},
                        {
                            "name": "When",
                            "value": _fmt(confirmed_time),
                            "inline": True,
                        },
                    ],
                    "footer": {"text": "Wayside Table"},
                }
            ]
        }
        self._post(webhook_url, payload, campaign_name=campaign_name)

    @staticmethod
    def _post(webhook_url: str, payload: dict, *, campaign_name: str = "") -> None:
        # Re-validate at send time: rows written before write-time validation
        # existed would otherwise make this an SSRF primitive.
        if not is_discord_webhook_url(webhook_url):
            logger.warning(
                "Refusing to post notification to non-Discord webhook host "
                "(campaign=%s host=%s)",
                campaign_name or "<unknown>",
                url_host(webhook_url),
            )
            return
        try:
            resp = httpx.post(webhook_url, json=payload, timeout=10)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            # Log but don't crash the worker — notifications are best-effort.
            logger.warning("Discord webhook failed: %s", exc)


# Module-level singleton used by Celery tasks and the service layer.
discord_backend: NotificationBackend = DiscordNotificationBackend()
