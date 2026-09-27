"""A time, as the person reading it would say it (#736, lane 10 §3.2).

Every email used to print UTC ("Monday, September 22 2026 at 19:00 UTC"),
which is right for nobody who does not live on the meridian. One rule instead,
for everything that leaves the instance as text:

1. the reader's own ``users.timezone``;
2. else the campaign's ``timezone`` — the zone the group plays in, which is
   the best guess for a member who never set one;
3. else UTC.

Always with the zone's abbreviation, so a reader in a different zone from the
one the time was written for can tell: "Mon 22 Sep, 8:00 PM BST".

Built by hand rather than with ``strftime`` for the same reasons as the bell's
own ``_day``/``_clock`` (``notification_service``): ``%-d`` is a GNU extension
and ``%a``/``%b`` follow the process locale.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _zone_named(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def reader_zone(user=None, campaign=None) -> ZoneInfo:
    """The zone to show a time in for *user*, reading about *campaign*."""
    return (
        _zone_named(getattr(user, "timezone", None))
        or _zone_named(getattr(campaign, "timezone", None))
        or ZoneInfo("UTC")
    )


def format_in_zone(moment: datetime, zone: ZoneInfo) -> str:
    """ "Mon 22 Sep, 8:00 PM BST" in *zone*."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(zone)
    hour = local.hour % 12 or 12
    meridiem = "AM" if local.hour < 12 else "PM"
    abbreviation = local.tzname() or "UTC"
    return (
        f"{_DAYS[local.weekday()]} {local.day} {_MONTHS[local.month - 1]}, "
        f"{hour}:{local.minute:02d} {meridiem} {abbreviation}"
    )


def format_for_reader(moment: datetime, user=None, campaign=None) -> str:
    """*moment* as *user* would read it: their zone, the campaign's, or UTC."""
    return format_in_zone(moment, reader_zone(user, campaign))
