"""Celery application instance for Quest Board.

Workers are launched by the `worker` Docker service:
    celery -A app.tasks.celery_app worker --loglevel=info

The beat scheduler (for ETA-based task dispatch) runs in the `beat` service:
    celery -A app.tasks.celery_app beat --loglevel=info

Redis is used as both the broker (database 1) and the result backend (database 2).
All serialization is JSON to avoid pickle-related security risks.
"""

from celery import Celery
from celery.signals import task_failure

from app.config import settings
from app.metrics import celery_task_failed_total

celery_app = Celery(
    "quest_board",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    # Modules containing task definitions — imported by workers on startup
    include=["app.tasks.reminder_tasks", "app.tasks.planning_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=[
        "json"
    ],  # Reject non-JSON content to prevent deserialization attacks
    timezone="UTC",
    enable_utc=True,
    # Redis ETA tasks are re-delivered when their invisibility window expires.
    # Reminders can be scheduled up to 7 days out, so the visibility timeout
    # must exceed that delay or duplicate reminder executions can occur.
    broker_transport_options={
        "visibility_timeout": 8 * 24 * 3600,
        # Bound how long publishing a task can block. Several enqueues happen
        # inline on user-facing request paths (approving a lore proposal, for
        # one), and with Celery's defaults an unreachable broker made a single
        # .delay() take ~2 minutes to fail — measured, not estimated. That turns
        # "Redis is down" into an HTTP request that appears to hang.
        "socket_connect_timeout": 2,
        "socket_timeout": 2,
        "retry_on_timeout": False,
    },
    # Fire-and-forget enqueues would rather fail fast and be logged than stall
    # the request that triggered them; the callers all treat a failed enqueue as
    # non-fatal.
    task_publish_retry_policy={
        "max_retries": 2,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 0.5,
    },
    result_backend_transport_options={
        "visibility_timeout": 8 * 24 * 3600,
    },
    # Periodic tasks (requires celery beat worker)
    beat_schedule={
        "poll-session-reminders": {
            "task": "app.tasks.reminder_tasks.poll_session_reminders",
            "schedule": 60.0,  # every minute
        },
        "auto-complete-sessions": {
            "task": "app.tasks.reminder_tasks.auto_complete_sessions",
            "schedule": 300.0,  # every 5 minutes
        },
        "poll-session-at-risk": {
            "task": "app.tasks.reminder_tasks.poll_session_at_risk",
            "schedule": 300.0,  # every 5 minutes
        },
        "materialize-session-series": {
            "task": "app.tasks.reminder_tasks.materialize_session_series",
            "schedule": 3600.0,  # every hour (rolling 28-day materialization window)
        },
        "enforce-retention": {
            # Configurable audio/transcript retention (#119). Subsumes the legacy
            # cleanup_trashed_audio grace-period sweep; idempotent + state-driven.
            "task": "app.tasks.reminder_tasks.enforce_retention",
            "schedule": 86400.0,  # every 24 hours
        },
        "run-scheduled-backup": {
            "task": "app.tasks.reminder_tasks.run_scheduled_backup",
            "schedule": 86400.0,  # every 24 hours (no-ops if disabled in settings)
        },
        "prune-audit-log": {
            "task": "app.tasks.reminder_tasks.prune_audit_log",
            "schedule": 2592000.0,  # every 30 days (monthly; idempotent, state-driven)
        },
        "prune-generation-results": {
            # GM Workbench scratchpad retention (#138): sweeps UNPINNED generation
            # results older than 30 days; pinned rows are kept. Idempotent.
            "task": "app.tasks.reminder_tasks.prune_generation_results",
            "schedule": 86400.0,  # every 24 hours
        },
    },
)


@task_failure.connect
def _record_task_failure(sender=None, **kwargs) -> None:
    """Increment celery_task_failed_total for every task that raises.

    Registered once here (rather than in each task) so newly added tasks are
    covered automatically. ``sender`` is the Task instance; fall back to
    "unknown" if Celery ever calls this without one.
    """
    task_name = getattr(sender, "name", None) or "unknown"
    celery_task_failed_total.labels(task_name=task_name).inc()
