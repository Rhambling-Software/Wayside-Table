"""The affirmation an importer makes, and the record kept of it (#553 §4).

The text lives here, in one place, and is served to the client by
``GET /api/content-packs/affirmation`` so that what a person reads is provably
what the server stores the hash of. An import that does not carry the current
version is refused with the text in ``detail``, which is what makes the refusal
useful: the client can render exactly what needs agreeing to without having
hard-coded it.

The version is a date string rather than an integer so that a later revision of
the wording is self-describing in an audit row that may be read years after it
was written. Bumping it invalidates nothing already imported — the stored
version and hash say which wording that pack's importer actually agreed to, and
that is the point of storing them.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

AFFIRMATION_VERSION = "2026-12"

AFFIRMATION_TEXT = (
    "I confirm that I am allowed to load this content into Wayside Table, "
    "because I made it, because its license permits it, or because I am "
    "otherwise entitled to use it here, and that I am responsible for it. "
    "I understand that the operator of this Wayside Table may remove content in "
    "response to a rightsholder's request."
)

AFFIRMATION_TEXT_SHA256 = hashlib.sha256(AFFIRMATION_TEXT.encode("utf-8")).hexdigest()


class AffirmationRequired(Exception):
    """The request did not carry a current, accepted affirmation.

    Carries the wording so the router can put it *beside* the message rather
    than the caller having to look it up — but beside it, not inside it.
    Every error body in Wayside Table is ``{"detail": "<human-readable>"}``
    (CLAUDE.md, "Error response format"), and clients rely on that: the web
    client's shared fetch wrapper puts ``detail`` straight into an ``Error``'s
    message, so an object there reads as "[object Object]" on screen. The text
    to agree to therefore travels as a sibling key.
    """

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)

    @property
    def detail(self) -> str:
        """The message, and only the message: this is the 422's ``detail``."""
        return self.reason

    @property
    def payload(self) -> dict:
        """The whole 422 body — the message, and the wording beside it.

        Assembled here rather than at the two router call sites, so the shape
        cannot drift between the URL path and the upload path.
        """
        return {
            "detail": self.reason,
            "affirmation": {
                "version": AFFIRMATION_VERSION,
                "text": AFFIRMATION_TEXT,
            },
        }


def current() -> dict:
    """Return the affirmation as the API serves it."""
    return {
        "version": AFFIRMATION_VERSION,
        "text": AFFIRMATION_TEXT,
        "text_sha256": AFFIRMATION_TEXT_SHA256,
    }


def check(affirmed: bool | None, affirmation_version: str | None) -> None:
    """Raise :class:`AffirmationRequired` unless the current text was accepted."""
    if not affirmed:
        raise AffirmationRequired(
            "This import must be affirmed before it can be accepted."
        )
    if affirmation_version != AFFIRMATION_VERSION:
        raise AffirmationRequired(
            "The affirmation has changed since this page was loaded. "
            "Read it again and confirm."
        )


def record(user_id: uuid.UUID | None) -> dict:
    """Return the JSON stored on the pack: version, time, user, text hash."""
    return {
        "version": AFFIRMATION_VERSION,
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "user_id": str(user_id) if user_id else None,
        "text_sha256": AFFIRMATION_TEXT_SHA256,
    }
