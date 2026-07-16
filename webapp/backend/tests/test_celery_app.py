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
