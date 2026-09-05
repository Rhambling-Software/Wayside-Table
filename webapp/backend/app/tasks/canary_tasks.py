"""A monthly round trip against the configured providers (#359).

The conformance suite proves the *adapters* are correct against fakes. It
cannot prove that the box at the other end of the operator's endpoint URL is
still there, still speaks the same dialect, and still accepts the key it was
given six months ago. Nothing else does either: every provider call in this
product happens on a path a GM triggered, so a self-hoster whose Whisper server
died in April finds out when a session fails to transcribe in July, with a
recording already made.

So: one cheap round trip a month, against whatever is actually configured, with
the result written where an admin can read it.

## What it does, and what it deliberately does not

It transcribes one second of synthesized silence and asks the LLM to reply with
"OK". Both are the smallest request the respective contract allows, which keeps
this affordable against a metered provider and makes an empty answer a
legitimate pass on the ASR side — silence transcribes to nothing.

It does **not** score quality, retry, alert, or page anyone. A canary that
retried would hide exactly the intermittent failure worth seeing, and a canary
that alerted would need somewhere to alert to, which this product does not have
(#420 aside). It records ``ran_at``/``asr_ok``/``llm_ok``/``error`` and logs a
WARNING. The operator-facing read is the panel in #358; the key is public so
that panel can find it.

## Why the fallback path in particular

The milestone's promise is that a managed provider's price rise, rate limit or
outage becomes an adapter switch rather than an emergency. That is only true if
the self-hosted path is known to work *before* it is needed. This is the thing
that knows.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.config import ai_timeouts
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

#: ``app_settings`` key holding the last canary result.
#:
#: Defined here rather than in ``settings_service`` because this is the only
#: writer and the value is task state, not configuration — nothing reads it to
#: decide behaviour. The admin panel (#358) imports this constant so the string
#: is never written twice.
CANARY_SETTING_KEY = "provider_canary"

#: One second at the pipeline's own sample rate. Long enough to be a real
#: request, short enough that a metered ASR provider rounds it to nothing.
_CANARY_SECONDS = 1.0
_CANARY_RATE = 16000

#: A short timeout, unlike the pipeline's. A monthly health check that hangs
#: for five minutes against a dead endpoint is a worker slot spent learning
#: nothing it would not have learned in thirty seconds.
#:
#: Scaled by the AI profile at call time (#353). A minute is short *for a GPU*;
#: on a CPU-only deployment the smallest possible generation does not finish in
#: one, so a fixed minute would have made this canary report a healthy endpoint
#: dead every month — the exact failure the task exists to distinguish.
_CANARY_LLM_TIMEOUT = 60.0

_CANARY_SYSTEM_PROMPT = "You are a health check. Reply with the single word OK."
_CANARY_PROMPT = "Reply with OK."

# Provider messages can carry a fragment of an upstream response body. Bound it:
# this string is stored in the database and shown to an admin.
_ERROR_LIMIT = 300


@celery_app.task(name="app.tasks.canary_tasks.provider_canary")
def provider_canary() -> dict:
    """Round-trip the configured ASR and LLM providers; record the outcome."""
    return asyncio.run(_provider_canary_async())


def _truncate(message: str) -> str:
    message = " ".join(str(message).split())
    return message[:_ERROR_LIMIT]


async def _check_asr(whisper) -> tuple[bool | None, str, str]:
    """Return ``(ok, provider_name, error)`` for the ASR side.

    ``ok`` is ``None`` for "nothing configured", which is not a failure — a
    deployment that has never set up transcription is not broken, and reporting
    it as red would train the operator to ignore the field.
    """
    import tempfile
    from pathlib import Path

    from app.providers.asr import transcribe_to_completion
    from app.providers.registry import resolve_asr_provider

    if whisper is None:
        return None, "", "ASR endpoint is not configured"

    try:
        provider = resolve_asr_provider(
            whisper.endpoint_url,
            provider=whisper.provider,
            api_key=whisper.api_key,
        )
    except Exception as exc:
        return False, whisper.provider or "", _truncate(exc)

    name = provider.capabilities.name
    try:
        with tempfile.TemporaryDirectory(prefix="qb-canary-") as tmp:
            path = _write_silence(Path(tmp) / "canary.wav")
            result = await transcribe_to_completion(
                provider,
                track_id="provider-canary",
                audio_path=path,
                poll_interval=1.0,
                # Bound the wait: this is a health check, and an asynchronous
                # provider that has not answered in a minute has answered.
                max_polls=60,
            )
    except Exception as exc:
        return False, name, _truncate(exc)

    # An empty transcript is a pass. The input is silence; a provider that
    # invented words for it would be the more alarming result.
    if result.track_id != "provider-canary":
        return False, name, "provider returned a different track id than it was given"
    return True, name, ""


def _write_silence(path):
    """Write one second of 16 kHz mono silence — the format the bot produces."""
    import struct
    import wave

    frames = int(_CANARY_RATE * _CANARY_SECONDS)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_CANARY_RATE)
        wf.writeframes(struct.pack("<%dh" % frames, *([0] * frames)))
    return path


async def _check_llm(llm_cfg) -> tuple[bool | None, str, str]:
    """Return ``(ok, provider_name, error)`` for the LLM side."""
    from app.providers.registry import llm_provider_for
    from app.services.llm_service import generate_structured_text

    if llm_cfg is None:
        return None, "", "LLM endpoint is not configured"

    try:
        name = llm_provider_for(llm_cfg).capabilities.name
    except Exception as exc:
        return False, llm_cfg.provider or "", _truncate(exc)

    try:
        text = await generate_structured_text(
            _CANARY_PROMPT,
            llm_cfg,
            system_prompt=_CANARY_SYSTEM_PROMPT,
            # Prose, not JSON: the smallest request the contract allows, and
            # the one that does not depend on the model being able to hold a
            # schema. ``max_tokens=None`` because a local reasoning model
            # spends its budget thinking before it writes, and a small cap
            # returns empty rather than short (#232).
            json_mode=False,
            max_tokens=None,
            timeout=ai_timeouts().scaled(_CANARY_LLM_TIMEOUT),
        )
    except Exception as exc:
        return False, name, _truncate(exc)

    # Any non-empty answer passes. "Okay!" is a healthy model; grading the
    # wording would make this a quality test, which it is not.
    if not (text or "").strip():
        return False, name, "provider returned an empty response"
    return True, name, ""


async def _provider_canary_async() -> dict:
    from app.database import task_session
    from app.services import settings_service

    async with task_session() as db:
        # Instance-scoped by design (#128). The canary answers "is this
        # deployment's AI configuration still working", which is the operator's
        # question about their own endpoints. Fanning it out over every
        # campaign's provider would spend other people's money on a monthly
        # schedule, without anyone having asked for it.
        whisper = await settings_service.get_whisper_config(db)
        llm_cfg = await settings_service.get_llm_config(db)

    asr_ok, asr_provider, asr_error = await _check_asr(whisper)
    llm_ok, llm_provider, llm_error = await _check_llm(llm_cfg)

    problems = []
    if asr_error:
        problems.append(f"asr: {asr_error}")
    if llm_error:
        problems.append(f"llm: {llm_error}")

    record = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "asr_ok": asr_ok,
        "llm_ok": llm_ok,
        "asr_provider": asr_provider,
        "llm_provider": llm_provider,
        "error": "; ".join(problems),
    }

    if asr_ok is False or llm_ok is False:
        logger.warning(
            "provider_canary: a configured provider failed its round trip "
            "(asr=%s via %r, llm=%s via %r): %s",
            asr_ok,
            asr_provider,
            llm_ok,
            llm_provider,
            record["error"],
        )
    else:
        logger.info(
            "provider_canary: asr=%s via %r, llm=%s via %r",
            asr_ok,
            asr_provider,
            llm_ok,
            llm_provider,
        )

    # Written last and in its own session, so a failure above is still
    # recorded: the whole value of this task is in the months it says "no".
    async with task_session() as db:
        await settings_service.set_setting(db, CANARY_SETTING_KEY, record)

    return record
