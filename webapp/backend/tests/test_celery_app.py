"""Tests for Celery app wiring: the task_failure signal -> metrics hook."""

from app.metrics import celery_task_failed_total
from app.tasks.celery_app import _record_task_failure


class _FakeTask:
    name = "app.tasks.reminder_tasks.some_task"


def test_task_failure_signal_handler_increments_labelled_counter():
    before = celery_task_failed_total.labels(task_name=_FakeTask.name)._value.get()

    _record_task_failure(sender=_FakeTask())

    after = celery_task_failed_total.labels(task_name=_FakeTask.name)._value.get()
    assert after == before + 1


def test_task_failure_signal_handler_falls_back_to_unknown_without_sender():
    before = celery_task_failed_total.labels(task_name="unknown")._value.get()

    _record_task_failure(sender=None)

    after = celery_task_failed_total.labels(task_name="unknown")._value.get()
    assert after == before + 1


def test_task_failure_signal_is_registered_with_celery():
    """The handler must actually be connected to Celery's task_failure signal,
    not just defined, so every task is covered without per-task wiring.
    Emit the real signal (rather than calling the handler directly) to prove
    the `@task_failure.connect` registration works end to end.
    """
    from celery.signals import task_failure

    fake_task = _FakeTask()
    before = celery_task_failed_total.labels(task_name=fake_task.name)._value.get()

    task_failure.send(sender=fake_task)

    after = celery_task_failed_total.labels(task_name=fake_task.name)._value.get()
    assert after == before + 1


# ── Broker publish must fail fast, not stall a request path (#286/#287) ───────


def test_broker_publish_is_bounded():
    """Several enqueues run inline on user-facing request paths (approving a
    lore proposal, for one). With Celery's defaults a single .delay() against an
    unreachable broker took ~2 minutes to fail, which presents to the GM as a
    hung request rather than a degraded background job.
    """
    from app.tasks.celery_app import celery_app

    opts = celery_app.conf.broker_transport_options
    assert opts["socket_connect_timeout"] <= 5
    assert opts["socket_timeout"] <= 5

    policy = celery_app.conf.task_publish_retry_policy
    assert policy["max_retries"] <= 3
    assert policy["interval_max"] <= 1

    # Worst case: connect + per-retry interval. Keep it inside a request budget.
    worst_case = (
        opts["socket_connect_timeout"] * (policy["max_retries"] + 1)
        + policy["interval_max"] * policy["max_retries"]
    )
    assert worst_case < 15, f"a failed enqueue could block ~{worst_case}s"


def test_visibility_timeout_still_exceeds_the_longest_eta():
    """Bounding the socket timeouts must not disturb the ETA window: reminders
    are scheduled up to 7 days out and would be re-delivered early otherwise."""
    from app.tasks.celery_app import celery_app

    assert (
        celery_app.conf.broker_transport_options["visibility_timeout"] > 7 * 24 * 3600
    )
