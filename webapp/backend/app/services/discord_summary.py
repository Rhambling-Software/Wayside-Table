"""Whether a session's summary may appear in Discord (D96). One rule, two forms.

D96: a summary reaches the campaign's Discord channel only once a GM has
approved it. Before D96 a draft was posted the moment processing finished, so
a summary processed then is **already public**, and the owner's decision is
that it counts as cleared: gating it would hide from ``/recap`` what is still
sitting in the channel, and protect nothing.

So a summary is cleared for Discord when either is true:

- ``content_approved_at`` is set — a GM approved it; or
- ``summary_discord_message_id`` is set — the bot posted a draft of it before
  D96. Since D96 nothing writes a new one (the backend no longer asks for a
  draft), so this marks exactly the sessions whose summary went out that way.
  Nothing clears it either: approval sends it to the bot to delete that draft
  and leaves the column as it was.

Every route that hands summary text to the bot or posts it — the final
reminder's "Previously on", ``/recap`` and the session-completed embed (via
``GET /api/bot/sessions/{id}/summary``), ``/history``, and ``/ask`` — asks
this module, in Python or in SQL, and nowhere else.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, or_

from app.models.session import Session


def summary_cleared_for_discord(session: Session) -> bool:
    """True when this session's summary, if it has one, may be shown in Discord."""
    return (
        session.content_approved_at is not None
        or session.summary_discord_message_id is not None
    )


def summary_cleared_for_discord_sql() -> ColumnElement[bool]:
    """The same rule as a ``WHERE`` clause on ``sessions``."""
    return or_(
        Session.content_approved_at.is_not(None),
        Session.summary_discord_message_id.is_not(None),
    )
