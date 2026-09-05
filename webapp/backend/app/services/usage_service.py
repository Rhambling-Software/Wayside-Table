"""Write and read per-session cost and usage telemetry (#357).

Two jobs, deliberately in one module because they are two halves of one claim:
:func:`record_session_usage` is the only thing that writes a
:class:`~app.models.session_usage.SessionUsage` row, and the report functions
are the only things that read them. Both live outside ``process_audio`` so that
"does a run record the right numbers" is a test against a function rather than a
test that runs a whole Celery task with a fake Whisper and a fake LLM.

## Recording must never cost a session

The write is wrapped in a savepoint and swallows its own errors, the same
inversion :func:`~app.tasks.reminder_tasks._persist_summarisation_run` uses and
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

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session
from app.models.session_usage import (
    USAGE_STATUS_FAILED,
    USAGE_STATUS_SUCCEEDED,
    SessionUsage,
)
from app.services.ai_pricing import (
    PRICING_AS_OF,
    SELF_HOSTED_ASR,
    SELF_HOSTED_LLM,
    estimate_costs,
)
from app.services.usage_meter import UsageMeter

log = logging.getLogger(__name__)

#: Most individual runs returned by a report.
#:
#: The rollups are computed over *every* row in the window — capping them would
#: quietly under-report a busy month — but the per-session list is a "recent
#: activity" table on an admin page and does not need to be the whole window.
MAX_REPORT_SESSIONS = 200


async def record_session_usage(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    campaign_id: uuid.UUID,
    started_at: datetime,
    finished_at: datetime,
    status: str,
    retry_count: int = 0,
    audio_seconds_submitted: float = 0.0,
    audio_seconds_transcribed: float = 0.0,
    asr_provider: str | None = None,
    asr_seconds: float = 0.0,
    meter: UsageMeter | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> SessionUsage | None:
    """Write one row describing what a processing run consumed.

    *meter* is the :class:`~app.services.usage_meter.UsageMeter` the run's LLM
    phases were metered with; its provider and model win over *llm_provider* /
    *llm_model*, which are the configured values and are used only as a fallback.
    That ordering matters on a failed run: a run that died before its first LLM
    call has an empty meter, and "which provider was configured when this failed"
    is still worth recording.

    *status* is ``succeeded`` or ``failed``. Failures are recorded because they
    cost money — transcription is the expensive half and it completes long
    before most failures do.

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
        campaign_id=campaign_id,
        started_at=started_at,
        finished_at=finished_at,
        wall_clock_seconds=max(0.0, (finished_at - started_at).total_seconds()),
        retry_count=int(retry_count or 0),
        audio_seconds_submitted=float(audio_seconds_submitted or 0.0),
        audio_seconds_transcribed=float(audio_seconds_transcribed or 0.0),
        asr_provider=(asr_provider or None),
        asr_seconds=float(asr_seconds or 0.0),
        llm_provider=(meter.provider or llm_provider or None),
        llm_model=(meter.model or llm_model or None),
        llm_calls=int(meter.calls),
        llm_prompt_tokens=int(meter.prompt_tokens),
        llm_completion_tokens=int(meter.completion_tokens),
        llm_cached_tokens=int(meter.cached_tokens),
        llm_seconds=float(meter.seconds),
        status=status,
    )
    asr_cost, llm_cost, is_estimate, as_of = estimate_costs(row)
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
            "Could not record usage telemetry for session %s: %s", session_id, exc
        )
        return None

    log.info(
        "process_audio usage (session=%s status=%s): %.0fs audio submitted, "
        "%.0fs transcribed (%.0f%% saved by VAD), %.0fs ASR, %d LLM call(s) / "
        "%d prompt + %d completion tokens in %.0fs, estimated cost %s",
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
        "session_id": str(row.session_id),
        "session_title": session_title,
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
        "asr_seconds": round(float(row.asr_seconds or 0.0), 1),
        "llm_provider": row.llm_provider,
        "llm_model": row.llm_model,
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
