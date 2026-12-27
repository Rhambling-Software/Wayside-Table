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
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import loader, policy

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
]


async def ask(
    db: AsyncSession,
    campaign_id: uuid.UUID | None,
    feature: Feature,
    config,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Raise :class:`policy.AddonRefused` or :class:`policy.AddonUnavailable`
    unless *config*, the model that was picked, may be used. No model is no
    question: the caller has its own words for that."""
    if loader.current() is None or config is None or campaign_id is None:
        return
    await policy.require_for(
        db,
        "ai.run",
        campaign_id,
        actor_id=actor_id,
        feature=feature,
        own_keys=bool(config.campaign_address),
    )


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
) -> None:
    """Ask as someone presses the button, for work a worker will do."""
    if loader.current() is None:
        return
    from app.services import settings_service

    pick = (
        settings_service.get_llm_config
        if model == "llm"
        else settings_service.get_whisper_config
    )
    config = await pick(db, campaign_id=campaign_id)
    await ask(db, campaign_id, feature, config, actor_id=actor_id)


async def recording_button(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None,
    transcribe: bool = True,
) -> None:
    """:func:`button` for a recording: what will read it, then what will write
    its summary."""
    if transcribe:
        await button(
            db, campaign_id, "recording.transcript", actor_id=actor_id, model="whisper"
        )
    await button(db, campaign_id, "recording.summary", actor_id=actor_id)
