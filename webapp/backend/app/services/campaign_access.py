"""Read-only campaigns (#1143, docs/design/add-on-seam.md, section 2).

A read-only campaign can be read, exported, handed on, archived and deleted, and
not changed. :func:`check` is the one place that refuses. The app notes what each
request is about to do (:func:`request_is`, before every route), and every way of
finding a campaign for a request calls :func:`check` or :func:`check_id`. A person
is checked for membership first: the reason is for members.
``tests/test_read_only_campaigns.py`` fails for a new route that does neither.

Work of the worker's own is not checked here: what has begun, such as a
recording, is always finished. What it would start by itself goes quiet with
``Campaign.is_quiet``, and retention deletes nothing.
"""

from __future__ import annotations

import contextvars
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from starlette.requests import HTTPConnection

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.map import Atlas, Map
from app.models.session import Session

DEFAULT_REASON = "This campaign is read-only for now."

#: Routes that work in a read-only campaign, by the name of their function.
ALLOWED = frozenset(
    {
        # They only read, or work something out.
        "check_calendar",
        "check_note_audience",
        "level_up_preview",
        "mark_discussion_read",
        "preview_audience_change",
        # Taking the campaign elsewhere.
        "save_setup_file",
        "start_clone",
        # Leaving, and taking away what someone was given.
        "delete_campaign_ai_settings",
        "decline_join_request",
        "leave_campaign",
        "remove_foundry_gm",
        "remove_member",
        "revoke_invite",
        "revoke_share_token",
        "unpair_foundry_world",
        # Whose campaign it is, and whether it goes on.
        "accept_ownership_offer",
        "archive_campaign",
        "cancel_ownership_offer",
        "decline_ownership_offer",
        "delete_campaign",
        "offer_ownership",
        "restore_campaign",
        # A person's own privacy, and what they are told.
        "clear_my_transcript_feedback",
        "delete_discussion_post",
        "discard_recording",
        "delete_recording_test",
        "follow_discussion",
        "mute_campaign",
        "bot_delete_transcript_feedback",
        # Quiet rather than refused: the bot takes reactions off by itself.
        "bot_withdraw_attendance",
        # Safety comes before everything else.
        "accept_submission",
        "add_entry",
        "bot_safety_submission",
        "dismiss_submission",
        "remove_entry",
        "restore_entry",
        "send_to_the_gms",
        "update_entry",
        # A recording that has begun is finished. create_part and
        # bot_recording_started refuse a new one themselves.
        "append_chunk",
        "bot_recording_started",
        "bot_recording_test_audio",
        "bot_set_reveal_message",
        "bot_add_reveal_dm_message",
        "close_part",
        "create_part",
        "discard_part",
        "finish_recording",
        "name_line",
        "save_voices",
        "session_record_stop",
        "stop_recording_test",
        "write_summary",
        # Taking down what is on show.
        "end_break",
        "end_turns",
        "revoke_handout_reveal",
        "revoke_session_reveal",
        "take_it_back",
        "take_lines_down",
        "unpair_screen",
    }
)

#: The changing request being answered. None while reading, and in the worker.
_changing: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "campaign_changing_route", default=None
)


async def request_is(connection: HTTPConnection) -> None:
    """Note what this request does, for :func:`check`. Async, so it is noted in
    the request's own context and not in a thread's."""
    scope = connection.scope
    changes = scope.get("method") not in (None, "GET", "HEAD", "OPTIONS")
    name = getattr(scope.get("endpoint"), "__name__", "")
    _changing.set(name if changes else None)


def refusal(
    reason: str | None, status_code: int = status.HTTP_403_FORBIDDEN
) -> HTTPException:
    return HTTPException(status_code=status_code, detail=reason or DEFAULT_REASON)


def check(campaign: Campaign | None) -> None:
    """Refuse this request if it changes a read-only campaign."""
    if campaign is not None and campaign.read_only_since is not None and _is_change():
        raise refusal(campaign.read_only_reason)


async def check_id(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """:func:`check`, for a campaign that hasn't been read."""
    if _is_change():
        await refuse(db, campaign_id)


def _is_change() -> bool:
    route = _changing.get()
    return route is not None and route not in ALLOWED


async def is_read_only(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    return await read_only_since(db, campaign_id) is not None


async def read_only_since(db: AsyncSession, campaign_id: uuid.UUID) -> datetime | None:
    return await db.scalar(
        select(Campaign.read_only_since).where(Campaign.id == campaign_id)
    )


async def refuse(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    status_code: int = status.HTTP_403_FORBIDDEN,
) -> None:
    """Refuse if *campaign_id* is read-only, whatever the request is."""
    row = (
        await db.execute(
            select(Campaign.read_only_since, Campaign.read_only_reason).where(
                Campaign.id == campaign_id
            )
        )
    ).one_or_none()
    if row is not None and row.read_only_since is not None:
        raise refusal(row.read_only_reason, status_code)


async def set_read_only(
    db: AsyncSession, campaign_id: uuid.UUID, reason: str = DEFAULT_REASON
) -> None:
    """Make the campaign read-only. Its members read *reason*, a sentence, at
    the top of the campaign and wherever a change is refused. Calling it again
    changes the reason. The caller commits."""
    await db.execute(
        update(Campaign)
        .where(Campaign.id == campaign_id)
        .values(
            read_only_since=func.coalesce(
                Campaign.read_only_since, datetime.now(timezone.utc)
            ),
            read_only_reason=reason.strip()[:300] or DEFAULT_REASON,
        )
    )


async def clear_read_only(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Let the campaign be changed again. The caller commits.

    What was due to be deleted meanwhile is warned about anew, so its GMs get
    the full notice (``app.retention``). What was in the trash couldn't be restored
    meanwhile, so it keeps the days it had left.
    """
    since = await db.scalar(
        select(Campaign.read_only_since)
        .where(Campaign.id == campaign_id)
        .with_for_update()
    )
    if since is None:
        return
    await db.execute(
        update(Campaign)
        .where(Campaign.id == campaign_id)
        .values(read_only_since=None, read_only_reason=None)
    )
    await db.execute(
        update(Session)
        .where(Session.campaign_id == campaign_id)
        .values(audio_deletion_warned_at=None, transcript_deletion_warned_at=None)
    )
    now = datetime.now(timezone.utc)
    for model in (LoreEntry, Map, Atlas):
        await db.execute(
            update(model)
            .where(model.campaign_id == campaign_id, model.deleted_at.is_not(None))
            .values(
                deleted_at=model.deleted_at
                + (now - func.greatest(model.deleted_at, since))
            )
        )
