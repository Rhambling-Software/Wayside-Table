"""Conditional writes, so a stale editor cannot silently erase newer content (#403).

Every mutable row was written last-write-wins with no version check, so two
people — or a person and a background job — touching the same row moments apart
meant one of them simply vanished. No error, no merge, no trace.

The sharpest case in practice is a private session note. The web page loads the
note once at mount and saves a **full replacement**; the Discord ``/note``
command appends server-side. A player who opens the session on a laptop, types
notes from their phone all evening, then clicks Save on the laptop out of habit
replaces the evening's notes with what the page loaded hours earlier.

The fix here is a precondition, not an append. Appending is what the issue
suggested and it is wrong for a full-text editor: a GM fixing a typo would get
their whole note duplicated rather than corrected. A precondition refuses the
write instead, and the client turns that into "this changed elsewhere — reload".
Nothing is lost, and nothing is silently doubled.

``expected_updated_at`` is deliberately **optional**. The bot's own append path
is already correct and needs no token, older clients keep working, and adding a
required field would be a breaking API change for a purely additive guarantee.
The protection is real because the clients that do full replacements send it;
the ones that do not are the ones that never clobbered anything.
"""

from datetime import datetime, timezone

from fastapi import HTTPException, status


def _as_utc(value: datetime) -> datetime:
    """Compare in one timezone.

    Values read back from Postgres carry tzinfo, but a naive datetime can reach
    us from a client or a fixture, and comparing the two raises. Treating naive
    input as UTC matches how every timestamp in this codebase is stored.
    """
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def unchanged_since(current: datetime | None, expected: datetime | None) -> bool:
    """Whether the row is still the one the client saw.

    ``expected`` is what the client last saw. ``None`` means the client made no
    claim, so there is nothing to check and the write proceeds — see the module
    docstring for why that is the default rather than a hole.

    Compared for exact equality. Both sides are microsecond-precision
    timestamps that survive a JSON round-trip intact, so any difference at all
    means the row genuinely moved on.
    """
    if expected is None:
        return True
    return current is not None and _as_utc(current) == _as_utc(expected)


def require_unmodified_since(
    current: datetime | None,
    expected: datetime | None,
    *,
    what: str,
) -> None:
    """Reject a write whose base version is stale (:func:`unchanged_since`)."""
    if unchanged_since(current, expected):
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"Someone changed this {what} after you opened it. Reload to see the current version before you save."
        ),
    )
