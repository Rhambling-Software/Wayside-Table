"""Write and read per-session cost and usage telemetry (#357).

Two jobs, deliberately in one module because they are two halves of one claim:
:func:`record_session_usage` is the only thing that writes a
:class:`~app.models.session_usage.SessionUsage` row, and the report functions
are the only things that read them. Both live outside ``process_audio`` so that
"does a run record the right numbers" is a test against a function rather than a
test that runs a whole Celery task with a fake Whisper and a fake LLM.

## Recording must never cost a session

The write is wrapped in a savepoint and swallows its own errors, the same
inversion :func:`~app.tasks.recording_tasks._persist_summarisation_run` uses and
for the same reason: a ``flush()`` that raises leaves the ``AsyncSession``
needing a rollback, and merely catching the exception does not clear that — the
next commit, the one carrying the transcript and the summary the GM actually
asked for, would fail with ``PendingRollbackError``. Losing the artifact to
protect the telemetry about it would be exactly backwards.

Returns the row on success and ``None`` on failure, so a caller that wants to
assert something was recorded can, and the task can ignore it.

## Costs are priced on the way in

:func:`~app.services.ai_pricing.estimate_costs` runs here, once, and the result
is stored alongside the rate table's date. Reading a row later needs no pricing
logic at all, and a rate change next quarter does not silently restate what last
quarter cost.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session
from app.models.session_usage import (
    USAGE_STATUS_FAILED,
    USAGE_STATUS_SUCCEEDED,
    SessionUsage,
)
from app.services import ai_use
from app.services.ai_pricing import (
    PRICING_AS_OF,
    SELF_HOSTED_ASR,
    SELF_HOSTED_LLM,
    estimate_costs,
)
from app.services.usage_meter import UsageMeter, current_meter, meter_scope

log = logging.getLogger(__name__)

#: Most individual runs returned by a report.
#:
#: The rollups are computed over *every* row in the window — capping them would
#: quietly under-report a busy month — but the per-session list is a "recent
#: activity" table on an admin page and does not need to be the whole window.
MAX_REPORT_SESSIONS = 200

#: What Admin calls each feature (``ai_use.Feature``) that isn't a recording.
FEATURE_LABELS: dict[str, str] = {
    "ask": "A question asked with /ask",
    "names.describe": "A name’s description",
    "session.titles": "Session title suggestions",
    "sheet.convert": "Converting a character sheet",
    "summary.regenerate": "Writing a summary again",
    "wiki.draft": "A wiki draft",
    "wiki.facts": "Suggested facts",
    "wiki.merge": "Merging into a wiki page",
    "wiki.relationships": "Suggested wiki links",
    "wiki.suggestions": "Suggested wiki updates",
    "wiki.summary": "A wiki page’s short summary",
    "workbench": "A Prep tool",
    "workbench.plan": "A session’s plan",
    "workbench.pool": "Prep ideas made ahead of time",
}


# ── Who actually served a run ─────────────────────────────────────────────────
#
# A stored config says what an operator *chose*; these say what ran. The two
# differ whenever the provider select is left on "Detect from the URL", which
# is its default, and the difference is not cosmetic: the configured string is
# empty there, and an empty ASR provider is read as the bundled server, so a
# managed run against Groq was recorded as free compute (#502).
#
# Here rather than in ``process_audio`` for the reason the module docstring
# gives: "does a run record the right provider" should be a test against a
# function, not a test that runs a whole Celery task with a fake Whisper.
#
# Neither raises. A provider name that does not resolve is a misconfiguration
# the run itself will report far better than a telemetry helper could, and
# losing the whole usage row to it would be the tail wagging the dog. The
# configured string is kept as the fallback in that case: it is wrong for
# pricing, but it is what the operator typed, and it names the typo.


def _host_of(endpoint_url: str | None) -> str | None:
    """The ``host:port`` of *endpoint_url*, or None if there is nothing to read.

    ``provider_slots.endpoint_host`` deliberately, rather than a second nearly
    identical parse: the concurrency limiter already treats that string as the
    identity of a box, and two disagreeing notions of "which endpoint" is how a
    run gets scheduled against one thing and priced as another. Its
    ``"unspecified"`` sentinel is mapped to None — useful as a slot key, noise
    in a column somebody reads.
    """
    from app.services import provider_slots

    host = provider_slots.endpoint_host(endpoint_url or "")
    return None if host == "unspecified" else host


def resolve_asr_identity(whisper_cfg) -> tuple[str | None, str | None, str | None]:
    """``(adapter name, model, host)`` for a Whisper config, resolved.

    The model is the one that will actually *serve*, in three fallbacks:

    1. The id that will be **requested**. The OpenAI-compatible adapter fills a
       blank from a per-host default (``whisper-1`` on OpenAI,
       ``whisper-large-v3-turbo`` on Groq), and the invoice is for the resolved
       id, not the empty field. Read through ``resolve_model()`` where the
       adapter offers it — duck-typed, like ``asr.resolve_capabilities``.
    2. Failing that, the model the endpoint **reported** for itself. The
       bundled server takes no model parameter — it loads one at startup — so
       until #508 this column was empty on every self-hosted run, and "which
       model transcribed this" was unanswerable for exactly the deployments
       where it changes without anyone editing a setting. Its ``/health`` names
       it, discovery already reads it (:class:`~app.providers.asr.AsrCapabilities`
       carries it), and ``provider.capabilities`` is a *read* of the last probe
       — no request, so this stays free to call on the pipeline's hot path.
    3. ``None``. An endpoint nobody has probed and no model configured is
       genuinely unknown, and unknown is not a blank string.

    That third case is why the call site matters: ``capabilities`` is
    pessimistic until something probes, so a caller wanting the reported model
    should resolve identity *after* a probe has happened rather than before —
    see ``process_audio``, which resolves once early so a failed run still
    names its provider, and again once the vocabulary step has probed.
    """
    if whisper_cfg is None:
        return None, None, None

    from app.providers.registry import asr_provider_for

    host = _host_of(getattr(whisper_cfg, "endpoint_url", ""))
    configured_model = (getattr(whisper_cfg, "model", "") or "").strip() or None
    try:
        provider = asr_provider_for(whisper_cfg)
    except Exception as exc:  # noqa: BLE001 — telemetry must not cost a session
        log.warning("Could not resolve the ASR provider for usage telemetry: %s", exc)
        return (getattr(whisper_cfg, "provider", "") or None), configured_model, host

    capabilities = provider.capabilities
    resolve_model = getattr(provider, "resolve_model", None)
    model = configured_model
    if resolve_model is not None:
        try:
            model = resolve_model() or configured_model
        except Exception:  # noqa: BLE001 — no model configured and no default
            # ``AsrModelNotConfigured``. The run is about to fail on it and say
            # so properly; recording the blank is the honest thing here.
            model = configured_model
    return capabilities.name, (model or getattr(capabilities, "model", None)), host


def resolve_llm_identity(llm_cfg) -> tuple[str | None, str | None, str | None]:
    """``(adapter name, model, host)`` for an LLM config, resolved.

    Only ever a *fallback*: every metered call records
    ``provider.capabilities.name`` itself, so this is what a run that died
    before its first LLM call gets. That is precisely the run worth being right
    about — transcription is the expensive half and it finished long before the
    failure did.
    """
    if llm_cfg is None:
        return None, None, None

    from app.providers.registry import llm_provider_for

    host = _host_of(getattr(llm_cfg, "endpoint_url", ""))
    model = (getattr(llm_cfg, "model", "") or "").strip() or None
    try:
        return llm_provider_for(llm_cfg).capabilities.name, model, host
    except Exception as exc:  # noqa: BLE001 — telemetry must not cost a session
        log.warning("Could not resolve the LLM provider for usage telemetry: %s", exc)
        return (getattr(llm_cfg, "provider", "") or None), model, host


def own_keys(whisper_cfg=None, llm_cfg=None) -> dict[str, bool]:
    """Which halves ran on the campaign's own AI settings, for the row."""
    return {
        "asr_own_keys": bool(getattr(whisper_cfg, "campaign_address", False)),
        "llm_own_keys": bool(getattr(llm_cfg, "campaign_address", False)),
    }


async def record_session_usage(
    db: AsyncSession,
    *,
    session_id: uuid.UUID | None = None,
    recording_test_id: uuid.UUID | None = None,
    purpose: str = "session",
    campaign_id: uuid.UUID,
    started_at: datetime,
    finished_at: datetime,
    status: str,
    retry_count: int = 0,
    audio_seconds_submitted: float = 0.0,
    audio_seconds_transcribed: float = 0.0,
    asr_provider: str | None = None,
    asr_model: str | None = None,
    asr_endpoint_host: str | None = None,
    asr_seconds: float = 0.0,
    meter: UsageMeter | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_endpoint_host: str | None = None,
    asr_own_keys: bool = False,
    llm_own_keys: bool = False,
    owner_id: uuid.UUID | None = None,
    transcript_saved: bool = False,
) -> SessionUsage | None:
    """Write one row describing what a processing run consumed.

    *session_id* or *recording_test_id* (D227): a row belongs to exactly one,
    matching *purpose*. A caller for a real session passes *session_id* and
    leaves *purpose* at its default; ``process_recording_test`` passes
    *recording_test_id* and ``purpose="test"`` — see
    ``app.models.session_usage.USAGE_PURPOSE_TEST``. Getting the pairing wrong
    is a programming error the database's own CHECK will refuse, not something
    this function silently corrects: telemetry must not cost a run, but it also
    must not lie about what it is.

    *asr_provider* must be the **resolved adapter name**, not the configured
    provider string (#502). They differ whenever the operator left the select
    on "Detect from the URL", and the configured value is then empty — which
    :func:`_is_self_hosted` reads as the bundled server, so a managed run was
    reported as free compute. Callers resolve it; this function stores what it
    is given, because it cannot tell the two apart by looking.

    *asr_model* and *asr_endpoint_host* are what make a managed run priceable
    at all: the adapter name is a wire shape shared by OpenAI, Groq and every
    compatible self-hosted server, so the rate lives at (host, model). See
    :data:`~app.services.ai_pricing.ASR_HOURLY_USD`.

    *meter* is the :class:`~app.services.usage_meter.UsageMeter` the run's LLM
    phases were metered with; its provider and model win over *llm_provider* /
    *llm_model*, which are used only as a fallback. That ordering matters on a
    failed run: a run that died before its first LLM call has an empty meter,
    and "which provider would this have used" is still worth recording — which
    is why the fallback is now resolved rather than configured too.

    *status* is ``succeeded`` or ``failed``. Failures are recorded because they
    cost money — transcription is the expensive half and it completes long
    before most failures do.

    *owner_id* and *transcript_saved* are for an add-on only: whose campaign it
    was when the run began, for one that takes long, and whether a transcript was
    kept although the run failed.

    Never raises. Returns the row, or ``None`` if it could not be written.
    """
    if status not in (USAGE_STATUS_SUCCEEDED, USAGE_STATUS_FAILED):
        # Not worth raising over: a bad status is a programming error in the
        # caller, and refusing to record the run would punish the session for it.
        log.warning("Unexpected session usage status %r; recording as failed", status)
        status = USAGE_STATUS_FAILED

    meter = meter if meter is not None else UsageMeter()
    row = SessionUsage(
        session_id=session_id,
        recording_test_id=recording_test_id,
        purpose=purpose,
        campaign_id=campaign_id,
        started_at=started_at,
        finished_at=finished_at,
        wall_clock_seconds=max(0.0, (finished_at - started_at).total_seconds()),
        retry_count=int(retry_count or 0),
        audio_seconds_submitted=float(audio_seconds_submitted or 0.0),
        audio_seconds_transcribed=float(audio_seconds_transcribed or 0.0),
        asr_provider=(asr_provider or None),
        asr_model=(asr_model or None),
        asr_endpoint_host=(asr_endpoint_host or None),
        asr_own_keys=bool(asr_own_keys),
        asr_seconds=float(asr_seconds or 0.0),
        llm_provider=(meter.provider or llm_provider or None),
        llm_model=(meter.model or llm_model or None),
        llm_endpoint_host=(llm_endpoint_host or None),
        llm_own_keys=bool(llm_own_keys),
        llm_calls=int(meter.calls),
        llm_prompt_tokens=int(meter.prompt_tokens),
        llm_completion_tokens=int(meter.completion_tokens),
        llm_cached_tokens=int(meter.cached_tokens),
        llm_seconds=float(meter.seconds),
        status=status,
        by_administrator=ai_use.by_administrator.get(),
    )
    row.began_with_owner = owner_id
    row.transcript_saved = transcript_saved
    asr_cost, llm_cost, is_estimate, as_of = estimate_costs(
        row,
        # A meter filled in by hand has totals and no requests behind them.
        llm_requests=(meter.requests if len(meter.requests) == meter.calls else None),
    )
    row.asr_cost_usd = asr_cost
    row.llm_cost_usd = llm_cost
    row.cost_is_estimate = is_estimate
    row.pricing_as_of = as_of

    try:
        # A savepoint, not a bare try/except: see the module docstring. Catching
        # the error is not enough to leave the session usable.
        async with db.begin_nested():
            db.add(row)
            await db.flush()
    except Exception as exc:  # noqa: BLE001 — telemetry must not cost a session
        log.warning(
            "Could not record usage telemetry for %s (session=%s): %s",
            purpose,
            session_id,
            exc,
        )
        return None

    log.info(
        "AI usage (%s, session=%s status=%s): %.0fs audio submitted, "
        "%.0fs transcribed (%.0f%% saved by VAD), %.0fs ASR, %d LLM call(s) / "
        "%d prompt + %d completion tokens in %.0fs, estimated cost %s",
        purpose,
        session_id,
        status,
        row.audio_seconds_submitted,
        row.audio_seconds_transcribed,
        row.vad_reduction_pct,
        row.asr_seconds,
        row.llm_calls,
        row.llm_prompt_tokens,
        row.llm_completion_tokens,
        row.llm_seconds,
        f"${row.est_cost_usd}" if row.est_cost_usd is not None else "n/a (self-hosted)",
    )
    return row


@contextlib.asynccontextmanager
async def recorded(
    campaign_id: uuid.UUID | None, feature: str, llm_cfg
) -> AsyncIterator[UsageMeter]:
    """Record what the model calls in this block use, as *feature* (#1143).

    For every AI feature that isn't a recording. It goes round the model call
    alone, so a run of several jobs leaves a row for each. A failure that used
    tokens is recorded too; a call that never reached the model isn't.

    The row is written in a session of its own: the caller's may be rolled back,
    and the tokens are spent all the same. Inside another meter's block that
    meter counts the calls, and nothing is written here.
    """
    outer = current_meter()
    if outer is not None:
        yield outer
        return
    if campaign_id is None:  # nobody's: the server's own checks
        yield UsageMeter()
        return
    started = datetime.now(timezone.utc)
    status = USAGE_STATUS_FAILED
    with meter_scope() as meter:
        try:
            yield meter
            status = USAGE_STATUS_SUCCEEDED
        finally:
            if meter.calls:
                await _record_feature(
                    campaign_id, feature, llm_cfg, meter, started, status
                )


async def _record_feature(
    campaign_id, feature: str, llm_cfg, meter: UsageMeter, started, status: str
) -> None:
    """Never raises: the answer matters more than the count of it."""
    from app.database import task_session

    finished = datetime.now(timezone.utc)
    meter.seconds = (finished - started).total_seconds()
    provider, model, host = resolve_llm_identity(llm_cfg)
    try:
        async with task_session() as db:
            # The caller may hold the campaign's row; don't wait on ourselves.
            await db.execute(text("SET LOCAL lock_timeout = '2s'"))
            await record_session_usage(
                db,
                purpose=feature,
                campaign_id=campaign_id,
                started_at=started,
                finished_at=finished,
                status=status,
                meter=meter,
                llm_provider=provider,
                llm_model=model,
                llm_endpoint_host=host,
                **own_keys(llm_cfg=llm_cfg),
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not record the AI usage of %s: %s", feature, exc)


# ── Reporting ─────────────────────────────────────────────────────────────────
#
# Aggregation happens in Python rather than SQL. The window is bounded by days
# and there is one row per processing run, so even a busy deployment is a few
# hundred rows — well inside "just read them" — and doing it here keeps the
# monthly bucketing, the None-versus-zero cost rule and the self-hosted test in
# one readable place instead of spread across three GROUP BY clauses that have
# to agree with each other.


def _usd(value: Decimal | None) -> float | None:
    """Money for JSON. ``None`` stays ``None`` — see the cost columns' docstring:
    unpriceable is not zero, and only one of them belongs in a total."""
    return None if value is None else round(float(value), 4)


def _is_self_hosted(row: SessionUsage) -> bool:
    """True when neither side of this run has a list rate to be priced against.

    Asked of the *providers*, not of the cost columns: a hosted run on a model
    the rate table has never heard of also has no cost, and telling an operator
    that their Claude usage is "self-hosted compute" would be a lie. The two
    cases look identical downstream unless they are separated here.

    Which only works because the columns hold *resolved* adapter names (#502).
    They used to hold the configured strings, so a sniffed managed endpoint
    stored ``""`` and landed in ``SELF_HOSTED_ASR`` — the lie above, told about
    the runs it costs the most to tell it about. ``""`` stays in that set for
    rows written before the fix and for runs with nothing configured at all;
    both are genuinely unpriceable, so "compute time" is still the right answer
    for them.
    """
    asr = (row.asr_provider or "").strip().lower()
    llm = (row.llm_provider or "").strip().lower()
    return asr in SELF_HOSTED_ASR and llm in SELF_HOSTED_LLM


def serialise_usage_row(
    row: SessionUsage,
    *,
    session_title: str | None = None,
    campaign_name: str | None = None,
) -> dict:
    """One run, as the admin page reads it."""
    return {
        "id": str(row.id),
        "session_id": str(row.session_id) if row.session_id is not None else None,
        "session_title": session_title,
        "purpose": row.purpose,
        "feature": FEATURE_LABELS.get(row.purpose),
        "recording_test_id": (
            str(row.recording_test_id) if row.recording_test_id is not None else None
        ),
        "campaign_id": str(row.campaign_id),
        "campaign_name": campaign_name,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "status": row.status,
        "retry_count": row.retry_count,
        "wall_clock_seconds": round(float(row.wall_clock_seconds or 0.0), 1),
        "audio_seconds_submitted": round(float(row.audio_seconds_submitted or 0.0), 1),
        "audio_seconds_transcribed": round(
            float(row.audio_seconds_transcribed or 0.0), 1
        ),
        "vad_reduction_pct": round(row.vad_reduction_pct, 1),
        "asr_provider": row.asr_provider,
        "asr_model": row.asr_model,
        "asr_endpoint_host": row.asr_endpoint_host,
        "asr_seconds": round(float(row.asr_seconds or 0.0), 1),
        "llm_provider": row.llm_provider,
        "llm_model": row.llm_model,
        "llm_endpoint_host": row.llm_endpoint_host,
        "llm_calls": row.llm_calls,
        "llm_prompt_tokens": row.llm_prompt_tokens,
        "llm_completion_tokens": row.llm_completion_tokens,
        "llm_cached_tokens": row.llm_cached_tokens,
        "llm_seconds": round(float(row.llm_seconds or 0.0), 1),
        "asr_cost_usd": _usd(row.asr_cost_usd),
        "llm_cost_usd": _usd(row.llm_cost_usd),
        "est_cost_usd": _usd(row.est_cost_usd),
        "cost_is_estimate": bool(row.cost_is_estimate),
        "pricing_as_of": row.pricing_as_of.isoformat() if row.pricing_as_of else None,
        "compute_seconds": round(row.compute_seconds, 1),
        "self_hosted": _is_self_hosted(row),
    }


async def _load_rows(
    db: AsyncSession,
    *,
    days: int,
    campaign_id: uuid.UUID | None = None,
) -> list[tuple[SessionUsage, str | None, str | None]]:
    """Usage rows in the window, each with its session title and campaign name.

    Outer joins on purpose. A usage row cannot outlive its session or campaign
    (both foreign keys cascade), but a report that silently dropped a cost row
    because a join did not match would under-state a bill, and under-stating a
    bill is the one failure mode this feature cannot have.
    """
    since = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
    stmt = (
        select(SessionUsage, Session.title, Campaign.name)
        .outerjoin(Session, Session.id == SessionUsage.session_id)
        .outerjoin(Campaign, Campaign.id == SessionUsage.campaign_id)
        .where(SessionUsage.started_at >= since)
        .order_by(SessionUsage.started_at.desc())
    )
    if campaign_id is not None:
        stmt = stmt.where(SessionUsage.campaign_id == campaign_id)
    return [tuple(r) for r in (await db.execute(stmt)).all()]


def _accumulate(bucket: dict, row: SessionUsage) -> None:
    bucket["sessions"] += 1
    bucket["audio_seconds_submitted"] += float(row.audio_seconds_submitted or 0.0)
    bucket["audio_seconds_transcribed"] += float(row.audio_seconds_transcribed or 0.0)
    bucket["llm_prompt_tokens"] += int(row.llm_prompt_tokens or 0)
    bucket["llm_completion_tokens"] += int(row.llm_completion_tokens or 0)
    bucket["llm_cached_tokens"] += int(row.llm_cached_tokens or 0)
    bucket["compute_seconds"] += row.compute_seconds
    cost = row.est_cost_usd
    if cost is not None:
        # Only a row that could be priced contributes. A group of entirely
        # self-hosted runs keeps ``est_cost_usd: None`` and is rendered as
        # compute time, rather than as a confident $0.00.
        bucket["est_cost_usd"] = (bucket["est_cost_usd"] or Decimal("0")) + cost


def _new_bucket() -> dict:
    return {
        "sessions": 0,
        "audio_seconds_submitted": 0.0,
        "audio_seconds_transcribed": 0.0,
        "llm_prompt_tokens": 0,
        "llm_completion_tokens": 0,
        "llm_cached_tokens": 0,
        "compute_seconds": 0.0,
        "est_cost_usd": None,
    }


def _vad_reduction_pct(submitted: float, transcribed: float) -> float:
    if submitted <= 0:
        return 0.0
    return max(0.0, min(100.0, (1.0 - (transcribed / submitted)) * 100.0))


def summarise_rows(rows: list[tuple[SessionUsage, str | None, str | None]]) -> dict:
    """Roll a window of usage rows up by campaign and by calendar month.

    Split out from the query so the shaping is testable against constructed rows
    and so both endpoints produce identically-shaped campaign entries.

    Months are bucketed on ``started_at`` **in UTC**, which is what every
    timestamp in this database is. A run that starts at 23:30 local on the last
    of the month may therefore land in the next month's bucket; the alternative
    is a per-viewer timezone, which would make two admins disagree about what
    January cost.
    """
    campaigns: dict[str, dict] = {}
    months: dict[str, dict] = {}

    for row, _session_title, campaign_name in rows:
        key = str(row.campaign_id)
        bucket = campaigns.setdefault(
            key,
            {**_new_bucket(), "campaign_id": key, "name": campaign_name},
        )
        if bucket["name"] is None:
            bucket["name"] = campaign_name
        _accumulate(bucket, row)

        month_key = row.started_at.astimezone(timezone.utc).strftime("%Y-%m")
        _accumulate(
            months.setdefault(month_key, {**_new_bucket(), "month": month_key}), row
        )

    campaign_rows = [
        {
            "campaign_id": b["campaign_id"],
            "name": b["name"],
            "sessions": b["sessions"],
            "audio_hours_submitted": round(b["audio_seconds_submitted"] / 3600.0, 2),
            "audio_hours_transcribed": round(
                b["audio_seconds_transcribed"] / 3600.0, 2
            ),
            "vad_reduction_pct": round(
                _vad_reduction_pct(
                    b["audio_seconds_submitted"], b["audio_seconds_transcribed"]
                ),
                1,
            ),
            "llm_prompt_tokens": b["llm_prompt_tokens"],
            "llm_completion_tokens": b["llm_completion_tokens"],
            "llm_cached_tokens": b["llm_cached_tokens"],
            "est_cost_usd": _usd(b["est_cost_usd"]),
            "compute_seconds": round(b["compute_seconds"], 1),
        }
        for b in campaigns.values()
    ]
    # Most expensive first, then most active — an operator opening this is
    # looking for what costs the most, and a self-hosted deployment (no costs at
    # all) still gets a stable, useful order.
    campaign_rows.sort(
        key=lambda c: (
            -(c["est_cost_usd"] or 0.0),
            -c["compute_seconds"],
            c["name"] or "",
        )
    )

    month_rows = [
        {
            "month": b["month"],
            "sessions": b["sessions"],
            "est_cost_usd": _usd(b["est_cost_usd"]),
            "compute_seconds": round(b["compute_seconds"], 1),
        }
        for b in months.values()
    ]
    month_rows.sort(key=lambda m: m["month"], reverse=True)

    return {"campaigns": campaign_rows, "months": month_rows}


async def usage_report(db: AsyncSession, *, days: int = 30) -> dict:
    """Everything the admin AI usage page shows for the last *days* days."""
    rows = await _load_rows(db, days=days)
    report = summarise_rows(rows)
    return {
        "days": int(days),
        "sessions": [
            serialise_usage_row(row, session_title=title, campaign_name=name)
            for row, title, name in rows[:MAX_REPORT_SESSIONS]
        ],
        "campaigns": report["campaigns"],
        "months": report["months"],
        "pricing_as_of": PRICING_AS_OF.isoformat(),
    }


async def campaign_usage_report(
    db: AsyncSession, campaign_id: uuid.UUID, *, days: int = 30
) -> dict:
    """One campaign's runs — "what does this customer cost" for a single group.

    Returns the same campaign rollup shape as :func:`usage_report` so the two
    can share a renderer, plus that campaign's individual runs.
    """
    rows = await _load_rows(db, days=days, campaign_id=campaign_id)
    report = summarise_rows(rows)
    campaign = await db.get(Campaign, campaign_id)
    return {
        "campaign_id": str(campaign_id),
        "name": campaign.name if campaign is not None else None,
        "days": int(days),
        "sessions": [
            serialise_usage_row(row, session_title=title, campaign_name=name)
            for row, title, name in rows[:MAX_REPORT_SESSIONS]
        ],
        # A list of at most one, but the same shape as the wider report's, so a
        # caller does not have to special-case the single-campaign view.
        "campaigns": report["campaigns"],
        "months": report["months"],
        "pricing_as_of": PRICING_AS_OF.isoformat(),
    }
