"""Asking the add-on before a campaign's AI is used (``ai.run``, #1143).

:func:`ask` goes beside every place that picks a campaign's model and then
calls it, and ``tests/addons/test_ai_questions.py`` fails for a place without
it. Queued work is asked about twice: at the button (:func:`button`), so the
person hears a no at once, and in the worker.

Work that has started always finishes (D420). A job of several tasks is asked
about once, in the first; so is a recording, for both of its models, before
its audio is sent anywhere.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import loader, policy
from app.models.room_recording import RoomRecordingPart
from app.models.session import Session
from app.models.session_usage import SessionUsage

#: What the AI is used for. An add-on sees these, so one is never renamed.
Feature = Literal[
    "ask",
    "names.describe",
    "recording.summary",
    "recording.test",
    "recording.transcript",
    "session.titles",
    "sheet.convert",
    "summary.regenerate",
    "wiki.draft",
    "wiki.facts",
    "wiki.merge",
    "wiki.relationships",
    "wiki.suggestions",
    "wiki.summary",
    "workbench",
    # A session's plan, which is a tool too and a far longer one.
    "workbench.plan",
    # Ideas made ahead of time, which nobody pressed a button for.
    "workbench.pool",
]


#: An administrator started the work at hand from Admin (#1396). An add-on is
#: told so, with the question and with what was used.
by_administrator: ContextVar[bool] = ContextVar("by_administrator", default=False)


@contextmanager
def for_administrator(yes: bool = True) -> Iterator[None]:
    before = by_administrator.set(yes)
    try:
        yield
    finally:
        by_administrator.reset(before)


def from_admin() -> dict:
    """What a job is queued with, so that its worker knows too."""
    return {"by_administrator": True} if by_administrator.get() else {}


class AiOff(policy.AddonRefused):
    """The campaign has AI features off (#1857). Handled as an add-on's no is:
    a 409 with the sentence, and a job ends without trying again."""

    def __init__(self) -> None:
        from app.services import settings_service

        super().__init__(policy.Refuse(settings_service.AI_OFF))


async def refuse_if_off(db: AsyncSession, campaign_id: uuid.UUID | None) -> None:
    from app.services import settings_service

    if await settings_service.ai_is_off(db, campaign_id):
        raise AiOff()


async def ask(
    db: AsyncSession,
    campaign_id: uuid.UUID | None,
    feature: Feature,
    config,
    *,
    actor_id: uuid.UUID | None = None,
    recording: Session | None = None,
    seconds: int | None = None,
) -> None:
    """Raise :class:`policy.AddonRefused` or :class:`policy.AddonUnavailable`
    unless *config*, the model that was picked, may be used. No model is no
    question: the caller has its own words for that, and says them after this,
    which knows if it is because AI features are off. *recording* is the session
    whose recording it reads, *seconds* long."""
    if config is None:
        await refuse_if_off(db, campaign_id)
        return
    if loader.current() is None or campaign_id is None:
        return
    await policy.require_for(
        db,
        "ai.run",
        campaign_id,
        actor_id=actor_id,
        feature=feature,
        own_keys=bool(config.campaign_address),
        by_administrator=by_administrator.get(),
        **(await _about(db, recording, seconds) if recording is not None else {}),
    )


async def owner_of(db: AsyncSession, campaign_id: uuid.UUID) -> uuid.UUID | None:
    """Whose campaign it is as a long run begins, for ``record_session_usage``."""
    from app.models.campaign import Campaign

    return await db.scalar(select(Campaign.owner_id).where(Campaign.id == campaign_id))


async def _about(db: AsyncSession, session: Session, seconds: int | None) -> dict:
    return {
        "session_id": session.id,
        "audio_seconds": seconds or session.recorded_seconds,
        "begun": await _begun(db, session),
    }


async def _begun(db: AsyncSession, session: Session) -> bool:
    """Recorded live, and never summarized. Only a recording's own runs carry
    its session, and one that only transcribed made no summary."""
    made = select(SessionUsage.id).where(
        SessionUsage.session_id == session.id,
        SessionUsage.status == "succeeded",
        SessionUsage.llm_calls > 0,
    )
    if await db.scalar(select(exists(made))):
        return False
    if session.recording_source != "room":
        return True
    # Of the sound that arrived, all of it by microphone. A file put beside it
    # was promised nothing, and neither was a microphone that sent no sound.
    kinds = await db.scalars(
        select(RoomRecordingPart.kind)
        .where(
            RoomRecordingPart.session_id == session.id,
            RoomRecordingPart.bytes_received > 0,
        )
        .distinct()
    )
    return set(kinds) == {"mic"}


async def allowed(
    db: AsyncSession, campaign_id: uuid.UUID | None, feature: Feature, config
) -> bool:
    """:func:`ask`, for an extra that is left out when the answer is no."""
    try:
        await ask(db, campaign_id, feature, config)
    except policy.AddonRefused:
        return False
    return True


async def button(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    feature: Feature,
    *,
    actor_id: uuid.UUID | None,
    model: Literal["llm", "whisper"] = "llm",
    recording: Session | None = None,
    seconds: int | None = None,
) -> None:
    """Ask as someone presses the button, for work a worker will do."""
    await refuse_if_off(db, campaign_id)
    if loader.current() is None:
        return
    from app.services import settings_service

    pick = (
        settings_service.get_llm_config
        if model == "llm"
        else settings_service.get_whisper_config
    )
    config = await pick(db, campaign_id=campaign_id)
    await ask(
        db,
        campaign_id,
        feature,
        config,
        actor_id=actor_id,
        recording=recording,
        seconds=seconds,
    )


async def recording_button(
    db: AsyncSession,
    session: Session,
    *,
    actor_id: uuid.UUID | None,
    transcribe: bool = True,
    seconds: int | None = None,
) -> None:
    """:func:`button` for a recording: what will read it, then what will write
    its summary."""
    about = {"actor_id": actor_id, "recording": session, "seconds": seconds}
    if transcribe:
        await button(
            db, session.campaign_id, "recording.transcript", model="whisper", **about
        )
    await button(db, session.campaign_id, "recording.summary", **about)


async def recording_start(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    live: bool = True,
) -> None:
    """Ask before a recording starts (``recording.start``). ``own_keys`` says
    that none of its AI is this server's, and *live* that it isn't an uploaded
    file."""
    await refuse_if_off(db, campaign_id)
    if loader.current() is None:
        return
    from app.services import settings_service

    models = (
        await settings_service.get_whisper_config(db, campaign_id=campaign_id),
        await settings_service.get_llm_config(db, campaign_id=campaign_id),
    )
    await policy.require_for(
        db,
        "recording.start",
        campaign_id,
        actor_id=actor_id,
        session_id=session_id,
        live=live,
        own_keys=all(model is None or model.campaign_address for model in models),
    )
