"""Measure what this deployment's AI hardware can actually do (#353, #354).

Everything else in this area *declares*. ``app.providers`` declares what an
adapter supports, ``capability_service`` (#358) turns those declarations into
gaps a GM would notice, and ``canary_tasks`` (#359) proves the endpoint is still
answering. None of them measures **speed**, and speed is the whole question a
self-hoster has before they buy anything:

    "What hardware do I need, and how long will a session take on it?"

Until this module the only way to answer that was to record a three-hour
session and be disappointed. That is a bad way to find out that a 3B model on
four CPU cores needs four hours to summarise an evening — or, just as usefully,
that it needs twenty minutes and the deployment is fine.

## What it measures, and why so little of it

One ``/health`` round trip against ASR, and one small prose generation against
the LLM. That is deliberately the smallest thing that yields a number:

- **ASR** is not benchmarked here at all. A synthetic clip's real-time factor
  says nothing useful — Whisper's per-request overhead dominates a short one —
  so the RTF reported is taken from ``session_usage`` (#357), which holds the
  real thing: seconds of provider time per second of audio, on this operator's
  own recordings. With no runs yet, this says "not yet measured" rather than
  inventing a figure. A measurement of nothing is worse than an absence.

- **The LLM** gets a fixed ~300-token prompt and a small output cap, and the
  rate is completion tokens over wall clock. Wall clock, not the provider's own
  ``timings`` block, because wall clock is what a GM waits and because three of
  the four providers do not report timings at all. The cap is a capability
  question rather than a constant: a reasoning model spends its whole budget
  thinking before it writes anything, so a provider that declares ``reasoning``
  gets :data:`PROBE_MAX_TOKENS_REASONING` and one that turns out to need it
  anyway is retried once with the same (#507).

  **The model does not have to finish.** A generation that used its whole
  budget thinking decoded every one of those tokens at the endpoint's real
  rate, so it is a throughput sample and is reported as one — with a note
  saying where it came from. Requiring a finished sentence is what made the
  bundled reasoning stack unmeasurable, and it is unachievable there at any
  cap: on this prompt qwen3.5 thinks for as long as it is allowed to.

## The bands are throughput, not silicon

The obvious classification — "is there a GPU?" — is not answerable over HTTP
and turns out not to be the interesting question either. Measured on the
reference hardware (docs/OPERATIONS.md → "Hardware profiles"):

    RTX 3090, qwen3.5-9B Q8            49.7 tok/s wall clock
    Ryzen 7 9800X3D (8 threads), 3B Q4 15.6 tok/s wall clock
    6 generic QEMU vCPUs (no AVX2), 3B  0.3 tok/s wall clock

A fast desktop CPU is not "CPU-class" in any sense that matters: it summarises
a session in minutes and needs no special timeouts. A CPU without AVX2 is a
different machine entirely — two orders of magnitude down, and not viable at
any timeout. So the bands are named for what the deployment *does*, and only
the bottom one implies the longer :func:`app.config.ai_timeouts` profile.

## Stored, not streamed

The result goes to one ``app_settings`` row with its ``ran_at``, so the panel
that reads it can say "as measured on <date>" rather than re-running a
measurement every time someone opens Admin. It is also what ``QB_AI_PROFILE=auto``
resolves against.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.config import (
    AI_PROFILE_CPU,
    AI_PROFILE_GPU,
    ai_timeouts,
    set_observed_profile,
)

log = logging.getLogger(__name__)

#: ``app_settings`` key holding the last preflight result.
#:
#: Beside ``canary_tasks.CANARY_SETTING_KEY`` and for the same reasons: this is
#: measurement state, not configuration, and nothing else writes it. The admin
#: panel and :func:`refresh_ai_profile` import the constant rather than
#: spelling the string again.
PREFLIGHT_SETTING_KEY = "ai_preflight"


# ── The bands ────────────────────────────────────────────────────────────────
#
# Boundaries in completion tokens per second, wall clock, from the probe below.
#
# The lower boundary is the one that changes behaviour, so it is the one with a
# reason. Take the CPU tier's own recommended shape — a 3B model in an 8k window
# — and one beat-extraction call is roughly a 5,700-token prompt and an
# 800-token answer. At 10 tok/s with the prefill ratio measured below that is
# about 250 seconds, which already crowds the 300-second GPU-profile timeout;
# below 10 it exceeds it, and the run fails rather than merely taking a while.
# So 10, not the 8 first proposed: erring high costs a slower notice that a hung
# endpoint is hung, erring low costs a working deployment that reports failure.
#
# The upper boundary separates "a GPU is doing this" from "something is". 40 was
# proposed and is kept — the measured 3090 sits at 49.7 and a mid-range card
# with a 7-9B model lands in the twenties and thirties, which is the middle
# band, where it belongs.
PROFILE_CPU_MAX_TOKENS_PER_SECOND = 10.0
PROFILE_MODEST_MAX_TOKENS_PER_SECOND = 40.0

#: Under :data:`PROFILE_CPU_MAX_TOKENS_PER_SECOND`. Needs the ``cpu`` timeouts.
PROFILE_CPU = "cpu"
#: A modest GPU **or a fast modern CPU**. Named for throughput, not silicon.
PROFILE_MODEST = "modest"
#: Over :data:`PROFILE_MODEST_MAX_TOKENS_PER_SECOND`.
PROFILE_WORKSTATION = "workstation"
#: Nothing was measurable — no LLM configured, or the probe failed.
PROFILE_UNKNOWN = "unknown"

PROFILE_LABELS = {
    PROFILE_CPU: "CPU-class",
    PROFILE_MODEST: "Modest GPU or fast CPU",
    PROFILE_WORKSTATION: "Workstation-class GPU",
    PROFILE_UNKNOWN: "Not measured",
}


def classify_profile(tokens_per_second: float | None) -> str:
    """Which band *tokens_per_second* falls in."""
    if tokens_per_second is None or tokens_per_second <= 0:
        return PROFILE_UNKNOWN
    if tokens_per_second < PROFILE_CPU_MAX_TOKENS_PER_SECOND:
        return PROFILE_CPU
    if tokens_per_second < PROFILE_MODEST_MAX_TOKENS_PER_SECOND:
        return PROFILE_MODEST
    return PROFILE_WORKSTATION


def timeout_profile_for(profile: str) -> str:
    """The :mod:`app.config` timeout profile a measured band implies.

    Only the bottom band asks for the longer deadlines. ``unknown`` maps to
    ``gpu`` so a failed probe never silently relaxes every timeout in the
    product — an endpoint that could not answer the probe's small request at
    all is a configuration problem, not a slow one.
    """
    return AI_PROFILE_CPU if profile == PROFILE_CPU else AI_PROFILE_GPU


# ── The representative session ───────────────────────────────────────────────
#
# 3.5 hours, five speakers — the same session ``capability_service`` sizes its
# chunking gap against, and the same one docs/OPERATIONS.md quotes times for.
# Imported from there rather than restated, so the two cannot drift.

REPRESENTATIVE_SESSION_HOURS = 3.5
REPRESENTATIVE_SPEAKERS = 5

#: Track-seconds submitted for that session: every speaker's whole recording.
#: Five players recorded for three and a half hours is seventeen and a half
#: track-hours, and ASR is billed and timed on all of them.
REPRESENTATIVE_TRACK_SECONDS = (
    REPRESENTATIVE_SESSION_HOURS * 3600 * REPRESENTATIVE_SPEAKERS
)

#: What one summarisation run generates for that session, when there is no
#: measured run to read instead: beats for a couple of dozen events across the
#: extraction windows, the composed summary, and the recovery pass. Round,
#: because it feeds an estimate whose useful precision is "minutes or hours".
REPRESENTATIVE_COMPLETION_TOKENS = 6_000

#: How much faster a provider reads prompt tokens than it writes completion
#: tokens. Measured, not assumed — ratios of ``prompt_per_second`` to
#: ``predicted_per_second`` on the reference endpoints were 31x (RTX 3090),
#: 11x (Ryzen 7 9800X3D) and 2.8x (the AVX2-less VM). Ten is the lowest of the
#: viable ones, rounded down, so the estimate errs long on real hardware and
#: does not pretend to model the pathological case at all.
#:
#: It exists because a summarisation prompt is ten times the size of its answer:
#: charging 60,000 transcript tokens at the *generation* rate would put a
#: working CPU deployment at an hour when it is really thirteen minutes, and an
#: estimate that wrong argues against a tier that actually works.
PREFILL_SPEEDUP = 10.0


def _representative_prompt_tokens() -> int:
    """Prompt tokens one summarisation run of the representative session reads.

    The transcript, once, through however many extraction windows it takes; the
    compose prompt is the rendered beats and is small beside it.
    """
    from app.services.capability_service import REPRESENTATIVE_TRANSCRIPT_TOKENS

    return REPRESENTATIVE_TRANSCRIPT_TOKENS


def estimate_llm_seconds(
    tokens_per_second: float | None,
    *,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
) -> float | None:
    """Seconds of LLM time for one summarisation run, or None if unmeasurable.

    Prompt and completion tokens are charged at different rates — see
    :data:`PREFILL_SPEEDUP` — because they genuinely are different rates, by an
    order of magnitude, on every endpoint measured.
    """
    if not tokens_per_second or tokens_per_second <= 0:
        return None
    prompt = _representative_prompt_tokens() if prompt_tokens is None else prompt_tokens
    completion = (
        REPRESENTATIVE_COMPLETION_TOKENS
        if completion_tokens is None
        else completion_tokens
    )
    return (completion / tokens_per_second) + (
        prompt / (tokens_per_second * PREFILL_SPEEDUP)
    )


def estimate_asr_seconds(
    realtime_factor: float | None, *, retained_fraction: float | None = None
) -> float | None:
    """Seconds of ASR time for the representative session, or None.

    ``realtime_factor`` is provider seconds per second of audio *sent*, so the
    VAD pre-pass has to be accounted for separately: a deployment that trims 70%
    of its audio does 30% of the transcription. ``retained_fraction`` is that
    share, measured from the same runs; ``None`` assumes nothing was trimmed,
    which over-estimates rather than under-.
    """
    if realtime_factor is None or realtime_factor <= 0:
        return None
    retained = (
        1.0 if retained_fraction is None else max(0.0, min(1.0, retained_fraction))
    )
    return REPRESENTATIVE_TRACK_SECONDS * retained * realtime_factor


# ── Probes ───────────────────────────────────────────────────────────────────

#: A fixed prompt, so two runs on the same box are comparable and a run on two
#: boxes is too. ~300 tokens of ordinary session-shaped prose: long enough that
#: prefill is not free, short enough that the slowest deployment worth
#: supporting still answers.
PROBE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. Answer in plain prose."
)
PROBE_PROMPT = (
    "A tabletop RPG group met for a long session. The party crossed a flooded "
    "causeway at dusk, argued about whether to trust a ferryman who asked for a "
    "memory instead of a coin, and eventually paid him with the name of a "
    "village one of them had burned. On the far bank they found a shrine with "
    "its roof caved in and a bell that rang without being struck. The cleric "
    "insisted on staying the night; the rogue disagreed and scouted ahead "
    "alone, which is how she found the tracks. Three sets, one of them "
    "dragging. By dawn the group had followed the tracks to a quarry where a "
    "company of mercenaries were breaking stone under guard, and the question "
    "of whether to free them or walk past occupied the rest of the evening. "
    "Write three sentences describing what happened, in order, naming who did "
    "what."
)

#: Output cap for the probe. Small enough to be cheap against a metered
#: provider, large enough that per-request overhead does not dominate the rate.
PROBE_MAX_TOKENS = 128

#: Output cap for the probe when the provider declares reasoning (#507).
#:
#: 128 tokens is not a *short* answer for a thinking model, it is no answer at
#: all: the whole budget goes on hidden reasoning and the endpoint returns
#: ``finish_reason='length'`` with empty content. That is what the bundled
#: llama.cpp stack does with qwen3.5 — the default self-hosted configuration —
#: so the panel reported "Not measured" on a deployment whose LLM summarises
#: full sessions perfectly well.
#:
#: **This is a rate sample, not room for an answer**, and that distinction is
#: the second half of #507. The first fix raised the cap to 2048 on the theory
#: that a thinking model would finish inside it. Live on the bundled stack it
#: spent all 2048 tokens thinking too — 60.9 seconds of it — and reported the
#: same failure. On this prompt the thinking is simply unbounded, so there is
#: no cap that is reliably "enough", and raising it further is the wrong lever
#: anyway: any budget big enough for a 3090 to finish inside is a deadline
#: timeout on a CPU box, where 2048 tokens at 5 tok/s is 400 seconds against a
#: 300-second structured-generation deadline.
#:
#: So :func:`_probe_llm_once` stopped needing an answer — an exhausted budget
#: that reports completion tokens *is* a throughput measurement — and the
#: budget became a sample size instead. 512 is large enough that per-request
#: overhead does not dominate the rate, and finishes in about 100 seconds at
#: 5 tok/s, comfortably inside the deadline on hardware slow enough to want the
#: CPU profile. It is still bounded rather than ``max_tokens=None`` (what the
#: prose paths once passed) because those are doing work worth
#: waiting for and this one is a measurement.
PROBE_MAX_TOKENS_REASONING = 512

#: What the record says when the rate came from a generation that ran out of
#: room before it produced an answer. Shown to an admin beside the number, so
#: it is a sentence rather than a code, and deliberately not alarming: nothing
#: went wrong, the probe simply measured decoding instead of eloquence.
PROBE_TRUNCATED_SAMPLE_NOTE = (
    "The model used its whole output budget thinking and never reached a "
    "visible answer, so this rate is measured from the tokens it did produce. "
    "That is the same decoding a real summary pays for."
)

#: Seconds allowed for the ``/health`` round trip. This one is not scaled by
#: the profile: a health endpoint that takes more than ten seconds to answer is
#: not a slow GPU, it is a problem.
HEALTH_TIMEOUT_SECONDS = 10.0

#: Provider errors can carry a fragment of an upstream body. Bounded, because
#: this is stored and shown to an admin.
_ERROR_LIMIT = 300


def _truncate(message) -> str:
    return " ".join(str(message).split())[:_ERROR_LIMIT]


async def probe_asr_health(endpoint_url: str, api_key: str = "") -> dict:
    """One ``GET {endpoint}/health``: did it answer, how fast, and what did it say.

    "Answered" means the connection completed and a status came back — a 404 is
    an answer. A managed provider that serves no health endpoint is therefore
    reported as reachable-without-health rather than as broken, which is the
    honest reading and the one that does not send an operator chasing a working
    endpoint.
    """
    import httpx

    url = f"{endpoint_url.rstrip('/')}/health"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=HEALTH_TIMEOUT_SECONDS) as client:
            resp = await client.get(url, headers=headers)
    except Exception as exc:
        return {
            "reachable": False,
            "status_code": None,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "reported": None,
            "error": _truncate(exc),
        }
    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    reported = None
    try:
        body = resp.json()
        if isinstance(body, dict):
            reported = body
    except Exception:
        reported = None
    return {
        "reachable": True,
        "status_code": resp.status_code,
        "elapsed_ms": elapsed_ms,
        "reported": reported,
        "error": "" if resp.status_code == 200 else f"HTTP {resp.status_code}",
    }


def _declares_reasoning(llm_config) -> bool:
    """Whether the provider configured for *llm_config* emits reasoning tokens.

    Resolved through the registry, the same way every generation path resolves
    it (#484), and never sniffed from the URL here: an operator who has pinned a
    provider must be probed with the adapter a real request would use, and the
    same endpoint can be a thinking model or not depending on what is behind it.

    A config the registry cannot resolve — an unknown provider name — is not
    this function's problem to report. It answers False and lets the generation
    call raise the real error, which is the one an operator can act on.
    """
    from app.providers.registry import llm_provider_for

    try:
        return bool(llm_provider_for(llm_config).capabilities.reasoning)
    except Exception as exc:  # noqa: BLE001 — the probe never raises
        log.debug("Could not resolve LLM capabilities for the preflight probe: %s", exc)
        return False


async def _probe_llm_once(llm_config, *, max_tokens: int) -> tuple[dict, bool]:
    """One timed generation. Returns ``(result, ran_out_of_output_budget)``.

    Goes through :func:`~app.services.llm_service.generate_structured_text` and
    not a hand-rolled request, so what is measured is the path a session
    actually takes — provider resolution, the prompt preflight, the transport
    quirks — rather than a simplified stand-in that could be fast for reasons
    the real path is not.

    **A finished sentence is not the success condition; reported tokens are**
    (#507). A generation that spent its whole budget thinking still decoded
    every one of those tokens at the endpoint's real rate, in wall clock this
    function timed, and that rate is the only thing the probe exists to obtain.
    So an exhausted budget with usage attached comes back ``ok`` with the rate
    filled in and ``visible_text`` False, and only a generation that reports no
    tokens at all is a failure. The alternative — insisting the model finish —
    is unachievable by construction on a reasoning model whose thinking is
    unbounded on this prompt, which is what the first attempt at #507 assumed
    away.
    """
    from app.services.llm_service import OutputBudgetExhausted, generate_structured_text
    from app.services.usage_meter import meter_scope

    def _failed(exc) -> dict:
        return {
            "ok": False,
            "visible_text": False,
            "note": "",
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "prompt_tokens": None,
            "completion_tokens": None,
            "tokens_per_second": None,
            "max_tokens": max_tokens,
            "error": _truncate(exc),
        }

    started = time.monotonic()
    text = ""
    raised_on_budget = False
    budget_error = ""
    with meter_scope() as meter:
        try:
            text = await generate_structured_text(
                PROBE_PROMPT,
                llm_config,
                system_prompt=PROBE_SYSTEM_PROMPT,
                json_mode=False,
                max_tokens=max_tokens,
            )
        except OutputBudgetExhausted as exc:
            # Not returned from here any more. llama.cpp raises where the other
            # three transports hand back an empty string (#232), and the two
            # shapes of the same event have to reach the same place — the
            # transport records the usage on the meter before raising, so both
            # arrive with the tokens intact.
            raised_on_budget = True
            budget_error = _truncate(exc)
        except Exception as exc:
            return _failed(exc), False
    elapsed = max(time.monotonic() - started, 1e-6)

    completion = int(getattr(meter, "completion_tokens", 0) or 0)
    prompt_tokens = int(getattr(meter, "prompt_tokens", 0) or 0)
    # A provider that reports no completion tokens leaves the rate unmeasurable
    # rather than zero. Estimating from the response length would be a guess
    # dressed as a measurement, and this whole module exists to avoid those.
    #
    # On a thinking model these tokens include the hidden reasoning, and that is
    # the figure to extrapolate from rather than a "visible tokens" one: they
    # are decoded at the same rate as the rest, and a real summarisation run
    # pays for them too — ``measure_llm_tokens_per_run`` counts them the same
    # way, because they come from the same meter. What is being measured is
    # throughput, not eloquence.
    rate = round(completion / elapsed, 2) if completion > 0 else None
    answered = bool((text or "").strip())
    # Read off the meter's normalised truncation flag rather than an error
    # message, so this cannot rot when the wording changes; the raise is the
    # same condition arriving by another route.
    exhausted = not answered and (raised_on_budget or bool(meter.truncated))

    if answered:
        ok, note, error = True, "", ""
    elif exhausted and rate is not None:
        # The measurement succeeded even though the sentence did not.
        ok, note, error = True, PROBE_TRUNCATED_SAMPLE_NOTE, ""
    else:
        # Nothing measurable: an endpoint that answers with neither text nor
        # usage is broken, and still says so.
        ok, note = False, ""
        error = budget_error or "provider returned an empty response"

    return {
        "ok": ok,
        # False when the rate came from a generation that ran out of room. The
        # panel explains that rather than leaving an operator to wonder why a
        # successful probe took a minute.
        "visible_text": answered,
        "note": note,
        "elapsed_seconds": round(elapsed, 3),
        "prompt_tokens": prompt_tokens or None,
        "completion_tokens": completion or None,
        "tokens_per_second": rate,
        "max_tokens": max_tokens,
        "error": error,
    }, exhausted


async def probe_llm(llm_config) -> dict:
    """One fixed prose generation, timed — with a budget sized to the provider.

    The output cap is a capability question, not a constant (#507). A reasoning
    model spends hidden thinking tokens out of the same budget as its answer, so
    128 tokens is not a small sample for one, it is a request that cannot report
    anything. Providers declare that (``LlmCapabilities.reasoning``), so the
    declaration chooses the budget: :data:`PROBE_MAX_TOKENS_REASONING` for a
    thinking model, the cheaper :data:`PROBE_MAX_TOKENS` otherwise.

    A provider that declared *no* reasoning and ran out of budget anyway is
    retried exactly once with the larger one, and the result says so. The
    declaration is per adapter and the model is the operator's choice, so
    "llama.cpp is a thinking model and OpenAI is not" is true of the common case
    and not of every case — a self-hoster who has pointed the OpenAI adapter at
    an o-series model, or Ollama at qwen3, is exactly who this catches. The
    retry is now for a *fairer sample* as much as for an answer: 128 tokens of
    thinking is short enough that per-request overhead colours the rate. One
    retry, never a loop.

    Never raises, and stays bounded: at worst two capped generations.
    """
    reasoning = _declares_reasoning(llm_config)
    budget = PROBE_MAX_TOKENS_REASONING if reasoning else PROBE_MAX_TOKENS
    result, exhausted = await _probe_llm_once(llm_config, max_tokens=budget)
    retried = False
    # Only the small budget is worth raising: a declared reasoning provider has
    # already had the large one, and re-sending it would cost another wait for
    # the same answer.
    if exhausted and not reasoning:
        log.info(
            "AI preflight: the LLM used its whole %d-token probe budget before "
            "producing visible text; retrying once with %d in case it is a "
            "reasoning model the provider does not declare as one.",
            budget,
            PROBE_MAX_TOKENS_REASONING,
        )
        retry, _ = await _probe_llm_once(
            llm_config, max_tokens=PROBE_MAX_TOKENS_REASONING
        )
        retried = True
        # Normally the retry is the better sample — more tokens, less overhead
        # per token — but never trade a measurement for a failure. If the
        # second attempt came back with nothing measurable (a timeout, a blip,
        # a provider that stopped answering), the first attempt's rate is still
        # the honest figure and is kept.
        if (
            retry["tokens_per_second"] is not None
            or result["tokens_per_second"] is None
        ):
            result = retry
    result["reasoning"] = reasoning
    result["retried_with_reasoning_budget"] = retried
    return result


# ── Real-time factor, from runs that already happened ────────────────────────

#: How many recent runs to average. Enough to smooth one unlucky evening,
#: few enough that a hardware change shows up within a month of play.
RTF_SAMPLE_RUNS = 10


async def measure_realtime_factor(db) -> dict:
    """ASR seconds per second of audio, from the most recent ``session_usage``.

    Returns ``{realtime_factor, retained_fraction, runs, basis}``. A deployment
    that has processed nothing gets ``None`` and "not yet measured" — the
    absence is the honest answer and the panel says so.
    """
    from sqlalchemy import select

    from app.models.session_usage import SessionUsage

    rows = (
        (
            await db.execute(
                select(SessionUsage)
                .where(SessionUsage.audio_seconds_transcribed > 0)
                .where(SessionUsage.asr_seconds > 0)
                .order_by(SessionUsage.started_at.desc())
                .limit(RTF_SAMPLE_RUNS)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return {
            "realtime_factor": None,
            "retained_fraction": None,
            "runs": 0,
            "basis": "not yet measured",
        }

    # Pooled, not a mean of per-run ratios: a five-minute test recording and a
    # four-hour session are not equally informative about throughput, and
    # averaging their ratios would weight them as though they were.
    asr_seconds = sum(float(r.asr_seconds or 0.0) for r in rows)
    transcribed = sum(float(r.audio_seconds_transcribed or 0.0) for r in rows)
    submitted = sum(float(r.audio_seconds_submitted or 0.0) for r in rows)
    retained = (transcribed / submitted) if submitted > 0 else None
    return {
        "realtime_factor": round(asr_seconds / transcribed, 4) if transcribed else None,
        "retained_fraction": round(retained, 4) if retained is not None else None,
        "runs": len(rows),
        "basis": f"measured over the last {len(rows)} run(s)",
    }


async def measure_llm_tokens_per_run(db) -> dict:
    """Prompt and completion tokens a real run of this deployment uses.

    Preferred over :data:`REPRESENTATIVE_COMPLETION_TOKENS` when it exists,
    because token counts depend on the model, the window and how chatty the
    prompts have become — all of which this deployment has already measured for
    itself.
    """
    from sqlalchemy import select

    from app.models.session_usage import SessionUsage

    rows = (
        (
            await db.execute(
                select(SessionUsage)
                .where(SessionUsage.llm_completion_tokens > 0)
                # A recording, not a page someone drafted (#1143).
                .where(SessionUsage.purpose.in_(("session", "test")))
                .order_by(SessionUsage.started_at.desc())
                .limit(RTF_SAMPLE_RUNS)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return {"prompt_tokens": None, "completion_tokens": None, "runs": 0}
    return {
        "prompt_tokens": int(
            sum(int(r.llm_prompt_tokens or 0) for r in rows) / len(rows)
        ),
        "completion_tokens": int(
            sum(int(r.llm_completion_tokens or 0) for r in rows) / len(rows)
        ),
        "runs": len(rows),
    }


# ── The whole thing ──────────────────────────────────────────────────────────


async def run_preflight(db) -> dict:
    """Measure, classify, extrapolate, store, and return the result."""
    from app.services import settings_service
    from app.services.capability_service import describe_ai_configuration

    description = await describe_ai_configuration(db)
    whisper = await settings_service.get_whisper_config(db)
    llm_config = await settings_service.get_llm_config(db)

    asr: dict = {
        "configured": whisper is not None,
        "provider": description["asr"].get("provider"),
        "capabilities": {
            key: description["asr"].get(key)
            for key in (
                "word_timestamps",
                "vocabulary",
                "max_audio_seconds",
                "max_bytes",
                "concurrency_limit",
                "async_completion",
            )
        }
        if description["asr"].get("configured")
        else {},
        "health": None,
    }
    if whisper is not None:
        asr["health"] = await probe_asr_health(whisper.endpoint_url, whisper.api_key)

    rtf = await measure_realtime_factor(db)
    asr.update(rtf)

    llm: dict = {
        "configured": llm_config is not None,
        "provider": description["llm"].get("provider"),
        "model": description["llm"].get("model"),
        "context_tokens": description["llm"].get("context_tokens"),
        "summarisation_chunks": description["llm"].get("summarisation_chunks"),
        "probe": None,
    }
    if llm_config is not None:
        llm["probe"] = await probe_llm(llm_config)

    # The rate, wherever it came from. Deliberately *not* gated on
    # ``probe["ok"]`` (#507): a probe whose model ran out of room before
    # answering still measured this deployment's decoding speed, and that is
    # the number every band, extrapolation and timeout decision below is made
    # of. ``tokens_per_second`` is absent exactly when nothing was measurable,
    # so its presence is the whole condition.
    tokens_per_second = (llm.get("probe") or {}).get("tokens_per_second")
    profile = classify_profile(tokens_per_second)

    observed = await measure_llm_tokens_per_run(db)
    llm_seconds = estimate_llm_seconds(
        tokens_per_second,
        prompt_tokens=observed["prompt_tokens"],
        completion_tokens=observed["completion_tokens"],
    )
    asr_seconds = estimate_asr_seconds(
        rtf["realtime_factor"], retained_fraction=rtf["retained_fraction"]
    )
    known = [s for s in (llm_seconds, asr_seconds) if s is not None]
    expected = {
        "hours": REPRESENTATIVE_SESSION_HOURS,
        "speakers": REPRESENTATIVE_SPEAKERS,
        "asr_seconds": round(asr_seconds) if asr_seconds is not None else None,
        "llm_seconds": round(llm_seconds) if llm_seconds is not None else None,
        # Partial on purpose. "The LLM half will take twenty minutes and we
        # cannot say about transcription yet" is a useful answer; refusing to
        # show either until both are known is not.
        "total_seconds": round(sum(known)) if known else None,
        "complete": llm_seconds is not None and asr_seconds is not None,
        "llm_basis": (
            f"extrapolated from {tokens_per_second} tok/s and "
            + (
                f"this deployment's last {observed['runs']} run(s)"
                if observed["runs"]
                else "a representative session"
            )
            if llm_seconds is not None
            else "not measured"
        ),
        "asr_basis": rtf["basis"],
    }

    timeouts = ai_timeouts()
    record = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "profile_label": PROFILE_LABELS[profile],
        "timeout_profile": timeout_profile_for(profile),
        "tokens_per_second": tokens_per_second,
        "asr": asr,
        "llm": llm,
        "expected_session": expected,
        "gaps": description["gaps"],
        "timeouts": {
            "configured_profile": timeouts.configured_profile,
            "effective_profile": timeouts.profile,
            "llm_seconds": timeouts.llm_seconds,
            "prose_seconds": timeouts.prose_seconds,
            "asr_seconds": timeouts.asr_seconds,
            "task_soft_time_limit_seconds": timeouts.task_soft_time_limit_seconds,
        },
        "bands": {
            "cpu_max_tokens_per_second": PROFILE_CPU_MAX_TOKENS_PER_SECOND,
            "modest_max_tokens_per_second": PROFILE_MODEST_MAX_TOKENS_PER_SECOND,
        },
    }

    await settings_service.set_setting(db, PREFLIGHT_SETTING_KEY, record)
    # Take effect in this process immediately; other processes pick it up at
    # their next start (see app.config's note on _observed_profile).
    set_observed_profile(record["timeout_profile"])
    log.info(
        "AI preflight: profile=%s (%s tok/s), asr rtf=%s, expected session=%ss",
        profile,
        tokens_per_second,
        rtf["realtime_factor"],
        expected["total_seconds"],
    )
    return record


async def get_preflight(db) -> dict | None:
    """The last stored result, or None if none has been run."""
    from app.services import settings_service

    return await settings_service.get_setting(db, PREFLIGHT_SETTING_KEY)


async def refresh_ai_profile(db) -> str:
    """Load the stored preflight's verdict into this process. Returns it.

    Called at application startup so a restart does not forget what the last
    preflight measured — ``QB_AI_PROFILE=auto`` is only worth having if it
    survives a deploy.
    """
    from app.config import resolve_ai_profile

    stored = await get_preflight(db)
    set_observed_profile((stored or {}).get("timeout_profile"))
    return resolve_ai_profile()
