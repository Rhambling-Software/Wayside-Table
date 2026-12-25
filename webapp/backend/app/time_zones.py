"""Time zone names people and files give Wayside Table (#1637).

A zone name reaches the server from a browser, an import file or a setup
archive, and is read much later by a task nobody is watching. A name nothing
can look up used to be saved happily and then fail there, so it is checked
where it arrives instead.

``zoneinfo`` reads the operating system's zone files first and the ``tzdata``
package after them. The package is a requirement, not a convenience: the base
image leaves out the older names (``Asia/Calcutta``, ``Europe/Kiev``) that
browsers still report.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UNKNOWN_ZONE = (
    "Wayside Table doesn't know that time zone. "
    "Choose one from the list, such as Europe/London."
)


def zone_named(name: str | None) -> ZoneInfo | None:
    """The zone called *name*, or None when there is no such zone."""
    if not name or not isinstance(name, str):
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        # ValueError is a name that isn't a relative path ("../x"); OSError is
        # one that lands on a directory ("America").
        return None


def known_zone_or_none(name: str | None) -> str | None:
    """A schema validator: the name unchanged, None for no zone, or a refusal."""
    if name is None or not name.strip():
        return None
    if zone_named(name) is None:
        raise ValueError(UNKNOWN_ZONE)
    return name
