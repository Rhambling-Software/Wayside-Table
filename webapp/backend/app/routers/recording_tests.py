"""Test the bot (D124, #824, lane 10): start, watch, stop, keep or delete.

Mounted under ``/api``. A campaign's GMs only (D146: never Admin). The page is
lane 10's 7a; this is its server.

* ``POST /campaigns/{id}/recording-tests {keep}`` → 202 with the test. The row
  is committed *before* the bot is asked, so the bot's handoff always finds it;
  a refusal deletes it again. 400 when the campaign has no Discord server, 503
  when the bot is not set up or cannot be reached, and 409 in words when a
  recording (a session or a test) is already running in that server, when
  nobody is in a voice channel, or when the bot is too old to run tests (its
  404 for ``/record/test``).
* ``GET …/recording-tests`` — the kept runs, and any still running.
* ``GET …/recording-tests/{tid}`` — polled every two seconds while it runs,
  with what the bot is saying right now merged in as ``live``.
* ``POST …/{tid}/stop`` — stop early. The run carries on with what it has.
* ``DELETE …/{tid}`` — close the results (the page calls this for an unkept
  run) or delete a kept one. Irreversible; the page asks first (D12).

The bot's side is ``POST /record/test`` on its internal HTTP server — not part
of the bot API contract — and it hands the audio back through ``POST
/api/bot/recording-tests/{id}/audio`` (``app.routers.bot``), which queues
``process_recording_test``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use
from app.addons import policy
from app.auth.dependencies import require_gm
from app.auth.limits import AI
from app.database import get_db
from app.models.campaign import Campaign
from app.models.recording_test import (
    FINISHED_STATUSES,
    TEST_HANDING_OVER,
    TEST_RECORDING,
    TEST_SECONDS,
    RecordingTest,
)
from app.models.user import User
from app.schemas.recording_test import (
    RecordingTestCreate,
    RecordingTestLive,
    RecordingTestOut,
)
from app.services import recording_test_service

log = logging.getLogger(__name__)

router = APIRouter(tags=["recording-tests"])

NO_DISCORD = "This campaign isn't connected to a Discord server."
BOT_TOO_OLD = "The bot needs updating before it can run a test."
#: How long a test may be quiet on the status channel before the page is told
#: it has moved on to the handoff. The bot publishes on starting and every two
#: seconds after, so this only covers the first publish arriving.
LIVE_GRACE = timedelta(seconds=5)


async def _bot(db: AsyncSession) -> tuple[str, str]:
    from app.services.settings_service import get_bot_api_key, get_bot_url

    return (await get_bot_url(db) or "").rstrip("/"), await get_bot_api_key(db) or ""


async def _not_set_up(db: AsyncSession) -> str:
    admin = await recording_test_service._administrator(db)
    return f"The bot isn't set up on this server. Only {admin} can set it up."


async def _unreachable(db: AsyncSession) -> str:
    admin = await recording_test_service._administrator(db)
    return (
        "Couldn't reach the bot. Try again in a minute; if it keeps happening, "
        f"{admin} can check it."
    )


def _detail_of(resp) -> str:
    try:
        detail = resp.json().get("detail")
    except Exception:  # noqa: BLE001 — aiohttp's 404 is text, not JSON
        return ""
    return detail if isinstance(detail, str) else ""


async def _cached_status(guild_id: str) -> tuple[bool, dict | None]:
    """``(answered, payload)``: whether Redis answered, and what the bot said."""
    from app.services.bot_pubsub import get_cached_recording_status

    try:
        return True, await get_cached_recording_status(guild_id)
    except Exception:  # noqa: BLE001 — Redis down is "we do not know"
        return False, None


async def _busy_sentence(
    db: AsyncSession, campaign: Campaign, payload: dict | None
) -> str | None:
    """ "Already recording Hollow & Ash in this server", or None if it is free."""
    from app.services import recording_presence

    if not isinstance(payload, dict) or not payload.get("active"):
        return None
    if recording_presence.is_test(payload):
        who = payload.get("started_by") or "Someone"
        for_what = payload.get("campaign_name")
        return f"{who} is already testing the bot in this server" + (
            f" for {for_what}." if for_what else "."
        )
    other = await recording_presence.describe_other(db, payload)
    if other.get("campaign_name") and other.get("campaign_name") != campaign.name:
        which = other["campaign_name"]
    elif other.get("number") is not None:
        which = f"Session {other['number']}"
    else:
        which = other.get("title") or "another session"
    return f"Already recording {which} in this server."


async def _test_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, test_id: uuid.UUID
) -> RecordingTest:
    test = await db.get(RecordingTest, test_id)
    if test is None or test.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that bot test. Check the link and try again.",
        )
    return test


def _audio_damaged(health) -> bool:
    """The bot's live verdict on the audio (#1492 follow-up), strictly: only an
    explicit ``damaged: true`` counts, so an older bot reads as no news."""
    return isinstance(health, dict) and health.get("damaged") is True


async def _out(
    db: AsyncSession,
    test: RecordingTest,
    *,
    payload: dict | None = None,
    answered: bool = False,
) -> RecordingTestOut:
    """The row as the page reads it, with the bot's live word merged in."""
    starter = await db.get(User, test.started_by) if test.started_by else None
    shown_status = test.status
    live = None
    if test.status == TEST_RECORDING and answered:
        if (
            isinstance(payload, dict)
            and payload.get("active")
            and str(payload.get("test_id")) == str(test.id)
        ):
            elapsed = payload.get("elapsed_seconds")
            live = RecordingTestLive(
                elapsed_seconds=int(elapsed)
                if isinstance(elapsed, (int, float))
                else 0,
                heard=await recording_test_service.describe_heard(
                    db,
                    test.campaign_id,
                    list(payload.get("speakers") or []),
                    list(payload.get("uncaptured_members") or []),
                ),
                audio_damaged=_audio_damaged(payload.get("audio_health")),
            )
        else:
            created = test.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - created > LIVE_GRACE:
                # The bot has stopped saying it records this test, and the
                # handoff has not arrived yet: that is the handoff.
                shown_status = TEST_HANDING_OVER
    recording_stage = (test.stages or {}).get(TEST_RECORDING) or {}
    return RecordingTestOut(
        id=test.id,
        campaign_id=test.campaign_id,
        started_by_name=starter.effective_display_name if starter else None,
        keep=test.keep,
        seconds=test.seconds,
        status=shown_status,
        failed_stage=test.failed_stage,
        error=test.error,
        stages=test.stages or {},
        heard=test.heard,
        voice_channel=test.voice_channel,
        announced_in=recording_stage.get("announced_in"),
        transcript=test.transcript,
        summary=test.summary,
        audio_deleted=test.audio_deleted_at is not None,
        created_at=test.created_at,
        finished_at=test.finished_at,
        live=live,
    )


@router.post(
    "/campaigns/{campaign_id}/recording-tests",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RecordingTestOut,
    dependencies=[AI],
)
async def start_recording_test(
    campaign_id: uuid.UUID,
    data: RecordingTestCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Ask the bot to record a 30-second test in the campaign's voice channel."""
    await ai_use.refuse_if_off(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not campaign.guild_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NO_DISCORD)
    bot_url, bot_key = await _bot(db)
    if not bot_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=await _not_set_up(db),
        )

    _, payload = await _cached_status(campaign.guild_id)
    busy = await _busy_sentence(db, campaign, payload)
    if busy is None:
        # Redis may be down, or a test only just started: the database knows
        # about this campaign's own.
        running = await db.scalar(
            select(RecordingTest).where(
                RecordingTest.campaign_id == campaign_id,
                RecordingTest.status == TEST_RECORDING,
            )
        )
        if running is not None:
            starter = (
                await db.get(User, running.started_by) if running.started_by else None
            )
            who = starter.effective_display_name if starter else "Someone"
            busy = f"{who} is already testing the bot for this campaign."
    if busy is not None:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": busy}
        )

    await policy.require(
        policy.Question(
            "recording.start",
            campaign_id=campaign_id,
            owner_id=campaign.owner_id,
            actor_id=current_user.id,
        )
    )
    await ai_use.button(
        db, campaign_id, "recording.test", actor_id=current_user.id, model="whisper"
    )
    await ai_use.button(db, campaign_id, "recording.test", actor_id=current_user.id)

    now = datetime.now(timezone.utc)
    test = RecordingTest(
        campaign_id=campaign_id,
        started_by=current_user.id,
        keep=data.keep,
        seconds=TEST_SECONDS,
        status=TEST_RECORDING,
    )
    recording_test_service.stamp(test, TEST_RECORDING, started=now)
    db.add(test)
    # Committed before the bot is asked: it hands the audio back to this row
    # thirty seconds from now, and must find it.
    await db.commit()

    request = {
        "test_id": str(test.id),
        "guild_id": campaign.guild_id,
        "seconds": test.seconds,
        "campaign_name": campaign.name,
        "started_by": current_user.effective_display_name,
        "chime": bool(campaign.recording_chime),
    }
    if campaign.notification_channel_id:
        request["channel_id"] = campaign.notification_channel_id

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{bot_url}/record/test", json=request, headers={"X-Bot-Key": bot_key}
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not reach the bot to start test %s: %s", test.id, exc)
        await _discard(db, test)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=await _unreachable(db),
        ) from exc

    if resp.status_code != 200:
        await _discard(db, test)
        if resp.status_code == 404:
            detail = BOT_TOO_OLD
        elif resp.status_code == 409:
            detail = _detail_of(resp) or "The bot couldn't start the test."
        else:
            log.warning(
                "The bot refused test %s with HTTP %s", test.id, resp.status_code
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=await _unreachable(db),
            )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": detail}
        )

    try:
        started = resp.json()
    except Exception:  # noqa: BLE001
        started = {}
    if not isinstance(started, dict):
        started = {}
    test.voice_channel = started.get("voice_channel") or None
    recording_test_service.stamp(
        test, TEST_RECORDING, announced_in=started.get("announced_in")
    )
    await db.commit()
    return await _out(db, test)


async def _discard(db: AsyncSession, test: RecordingTest) -> None:
    """A start the bot refused leaves nothing behind."""
    await db.delete(test)
    await db.commit()


@router.get(
    "/campaigns/{campaign_id}/recording-tests",
    response_model=list[RecordingTestOut],
)
async def list_recording_tests(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The kept test runs, and any still running, newest first."""
    rows = (
        await db.scalars(
            select(RecordingTest)
            .where(
                RecordingTest.campaign_id == campaign_id,
                or_(
                    RecordingTest.keep.is_(True),
                    RecordingTest.status.not_in(tuple(FINISHED_STATUSES)),
                ),
            )
            .order_by(RecordingTest.created_at.desc())
        )
    ).all()
    return [await _out(db, test) for test in rows]


@router.get(
    "/campaigns/{campaign_id}/recording-tests/{test_id}",
    response_model=RecordingTestOut,
)
async def get_recording_test(
    campaign_id: uuid.UUID,
    test_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """One run. While it records, ``live`` is what the bot is saying now."""
    test = await _test_or_404(db, campaign_id, test_id)
    if test.status != TEST_RECORDING:
        return await _out(db, test)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not campaign.guild_id:
        return await _out(db, test)
    answered, payload = await _cached_status(campaign.guild_id)
    return await _out(db, test, payload=payload, answered=answered)


@router.post(
    "/campaigns/{campaign_id}/recording-tests/{test_id}/stop",
    response_model=RecordingTestOut,
)
async def stop_recording_test(
    campaign_id: uuid.UUID,
    test_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Stop early. What was captured so far is still transcribed."""
    test = await _test_or_404(db, campaign_id, test_id)
    if test.status != TEST_RECORDING:
        return await _out(db, test)
    campaign = await db.get(Campaign, campaign_id)
    bot_url, bot_key = await _bot(db)
    if campaign is None or not campaign.guild_id or not bot_url:
        return await _out(db, test)

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{bot_url}/record/stop",
                json={"guild_id": campaign.guild_id, "test_id": str(test.id)},
                headers={"X-Bot-Key": bot_key},
            )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=await _unreachable(db),
        ) from exc
    if resp.status_code == 200:
        # The bot can hand the audio over before it has answered here, so the
        # row is read again, and a test that has moved on is left as it is.
        await db.refresh(test, with_for_update=True)
        if test.status != TEST_RECORDING:
            return await _out(db, test)
        now = datetime.now(timezone.utc)
        recording_test_service.stamp(test, TEST_RECORDING, stopped_early=True)
        recording_test_service.stamp(test, TEST_HANDING_OVER, started=now)
        test.status = TEST_HANDING_OVER
        await db.commit()
    # A 409 is the bot saying it is not recording this test any more: it has
    # just finished on its own, and the handoff is on its way.
    return await _out(db, test)


@router.delete(
    "/campaigns/{campaign_id}/recording-tests/{test_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_recording_test(
    campaign_id: uuid.UUID,
    test_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Close the results, or delete a kept run. Takes the audio with it.

    A test still recording is stopped first, best-effort; its handoff then
    finds no row and the bot deletes what it captured.
    """
    test = await _test_or_404(db, campaign_id, test_id)
    if test.status == TEST_RECORDING:
        campaign = await db.get(Campaign, campaign_id)
        bot_url, bot_key = await _bot(db)
        if campaign is not None and campaign.guild_id and bot_url:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    await client.post(
                        f"{bot_url}/record/stop",
                        json={"guild_id": campaign.guild_id, "test_id": str(test.id)},
                        headers={"X-Bot-Key": bot_key},
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Could not stop test %s before deleting it: %s", test.id, exc
                )
    recording_test_service.delete_audio(test)
    await db.delete(test)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
