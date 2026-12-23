"""Whether a campaign's Discord notifications are actually landing (#369).

``Campaign.notification_channel_id`` is a snowflake a GM types into a text box.
When it is wrong — a typo, a deleted channel, a channel the bot cannot see or
cannot post in — the bot resolved nothing, logged a warning nobody reads, and
the stream consumer acked the event as delivered. Every notification that
campaign would ever send vanished, permanently and silently.

This module owns the durable record of that outcome. The bot writes it through
``POST /api/bot/campaigns/{id}/delivery-status`` after each attempt whose result
differs from the last one it reported, and the GM's "Test channel" button writes
it from the answer the bot gives synchronously. ``CampaignResponse`` exposes it
and the campaign page turns ``state == "failing"`` into a banner.

The reason codes are a closed set so the frontend could branch on them, but the
``message`` is what is actually rendered: it is written where the failure
happens, by the side that knows which permission is missing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign

DeliveryState = Literal["ok", "failing"]

# Every way channel resolution or the post itself can fail, as the bot reports
# them. Anything outside this set is stored as "unknown" rather than rejected:
# an older/newer bot inventing a reason must not cost us the record that a
# delivery failed, which is the whole point of the column.
KNOWN_REASONS: frozenset[str] = frozenset(
    {
        "invalid_id",  # not a snowflake at all
        "not_found",  # Discord has no such channel (deleted, or bot not in guild)
        "forbidden",  # bot cannot see the channel
        "not_text",  # resolves, but to a voice channel / category / thread type
        "cannot_send",  # bot can see it but cannot post in it
        "cannot_react",  # posted, but the bot may not add the reactions
        "unknown",  # anything else, with the detail in `message`
    }
)


def normalise_reason(reason: str | None) -> str | None:
    """Map *reason* onto the known set, or None when there is nothing to record."""
    if not reason:
        return None
    return reason if reason in KNOWN_REASONS else "unknown"


def build_status(
    *,
    state: DeliveryState,
    reason: str | None = None,
    channel_id: str | None = None,
    event_type: str | None = None,
    message: str | None = None,
) -> dict:
    """Build the JSON blob stored on ``Campaign.discord_delivery_status``.

    ``at`` is stamped here, server-side: the bot's clock is a different machine
    and a status timestamped from it could read as being in the future.
    """
    return {
        "state": state,
        "reason": normalise_reason(reason) if state == "failing" else None,
        "channel_id": channel_id or None,
        "event_type": event_type or None,
        "at": datetime.now(timezone.utc).isoformat(),
        "message": (message or "").strip() or None,
    }


async def record_delivery_status(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    state: DeliveryState,
    reason: str | None = None,
    channel_id: str | None = None,
    event_type: str | None = None,
    message: str | None = None,
) -> Campaign | None:
    """Store the outcome of a delivery attempt on the campaign.

    Returns the campaign, or None if it no longer exists — a campaign deleted
    between the failed post and this call is not an error worth raising at the
    bot, which cannot do anything about it either way.
    """
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        return None

    campaign.discord_delivery_status = build_status(
        state=state,
        reason=reason,
        channel_id=channel_id,
        event_type=event_type,
        message=message,
    )
    await db.commit()
    return campaign
