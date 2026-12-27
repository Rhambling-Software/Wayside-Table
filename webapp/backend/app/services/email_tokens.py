"""Stateless tokens for the things an email lets you do signed out
(lane 10 PR 3, #736, D154/D155; the third is #1148).

Both the "stop these emails" link and the "answer from here" buttons carry a
token instead of a session: the reader who clicks either is, by construction,
not signed in anywhere the browser that opens the link. Nothing is stored when
one is issued — no database row to clean up, no id to leak in a URL — and
nothing here can be revoked early; the itsdangerous-style shape (HMAC over a
compact JSON payload, base64url, dot-joined) buys unguessability from
``SECRET_KEY``, not a server-side kill switch. If the secret is ever rotated,
every outstanding token simply stops verifying — the caller reads that as "old"
and says so, which is a safe failure mode for a link that expects to be used
once.

Neither token carries its own expiry. **A stop token has none**: a "stop these
emails" link at the bottom of a six-month-old email should still work — nobody
expects an unsubscribe link to expire. **An answer token is checked live**
against the session it names: ``GET/POST /api/email/answer`` looks up
``confirmed_time`` at read time and refuses once it has passed, so "valid
until the session starts" is a database fact, not something baked into the
token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone

from app.config import settings

_STOP = "stop"
_ANSWER = "answer"
_RESTORE = "restore"


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _key() -> bytes:
    """A key of these tokens' own, derived from ``SECRET_KEY``.

    Never the secret itself: anything else in the app that HMACs data a
    visitor chooses under the raw secret would otherwise be minting valid
    email tokens. The label pins the purpose; bump its version to void every
    outstanding link at once.
    """
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        b"questboard/email-token/v1",
        hashlib.sha256,
    ).digest()


def _sign(body_b64: str) -> str:
    mac = hmac.new(_key(), body_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64_encode(mac)


def _make(payload: dict) -> str:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body_b64 = _b64_encode(body)
    return f"{body_b64}.{_sign(body_b64)}"


def _read(token: str) -> dict | None:
    """The payload, or ``None`` for anything malformed, tampered with, or
    signed under a since-rotated secret — "old", in the reader's terms."""
    if not token or "." not in token:
        return None
    body_b64, _, signature = token.partition(".")
    if not hmac.compare_digest(signature, _sign(body_b64)):
        return None
    try:
        return json.loads(_b64_decode(body_b64))
    except (ValueError, UnicodeDecodeError):
        return None


# ── "Stop these emails" (O7) ────────────────────────────────────────────────


def stop_what(category: str) -> str:
    """The token's ``what`` for a grid cell's email column."""
    return f"{category}:email"


#: The one ``what`` that is not a grid cell: the calendar-invite flag, which
#: has no category of its own (see ``notification_settings_service``'s module
#: docstring — it is a column beside the grid, not a row in it).
CALENDAR_INVITES_WHAT = "calendar_invites"


#: The weekly digest (#11): ``users.digest_email_opt_in``, also not a grid cell.
DIGEST_WHAT = "digest"


def make_stop_token(user_id: uuid.UUID, what: str) -> str:
    return _make({"k": _STOP, "u": str(user_id), "w": what})


def read_stop_token(token: str) -> tuple[uuid.UUID, str] | None:
    """``(user_id, what)``, or ``None`` for a bad or old token."""
    data = _read(token)
    if not data or data.get("k") != _STOP:
        return None
    try:
        return uuid.UUID(data["u"]), str(data["w"])
    except (KeyError, TypeError, ValueError):
        return None


# ── Answering "Are you in?" (O8) ────────────────────────────────────────────


def make_answer_token(user_id: uuid.UUID, session_id: uuid.UUID) -> str:
    return _make({"k": _ANSWER, "u": str(user_id), "s": str(session_id)})


def read_answer_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """``(user_id, session_id)``, or ``None`` for a bad or old token.

    Says nothing about whether the session has started — the caller checks
    that live, against the row the id names.
    """
    data = _read(token)
    if not data or data.get("k") != _ANSWER:
        return None
    try:
        return uuid.UUID(data["u"]), uuid.UUID(data["s"])
    except (KeyError, TypeError, ValueError):
        return None


# ── "Restore this address" (#1148) ──────────────────────────────────────────


def make_restore_token(
    user_id: uuid.UUID, address: str, made: datetime, until: datetime
) -> str:
    """The way back to *address*, sent to it when the account stopped using it.
    Unlike the two above, this one ends: it can take an account back."""
    return _make(
        {
            "k": _RESTORE,
            "u": str(user_id),
            "a": address,
            "m": made.timestamp(),
            "x": int(until.timestamp()),
        }
    )


def read_restore_token(token: str) -> tuple[uuid.UUID, str, datetime, datetime] | None:
    """``(user_id, address, made, until)``, or ``None`` for a bad or old token.
    The caller checks ``users.restore_links_ended``."""
    data = _read(token)
    if not data or data.get("k") != _RESTORE:
        return None
    try:
        made = datetime.fromtimestamp(data["m"], timezone.utc)
        until = datetime.fromtimestamp(data["x"], timezone.utc)
        if until <= datetime.now(timezone.utc):
            return None
        return uuid.UUID(data["u"]), str(data["a"]), made, until
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None
