"""The email backend reads SMTP settings through ``task_session()`` (#129, #730).

``EmailNotificationBackend._load_config`` is called from Celery tasks — the
session confirmation, the reminders, the calendar invites, the notification
emails and the test email — and
runs its read on an event loop of its own. It used the pooled
``AsyncSessionLocal``, whose connections outlive that loop: the first call in a
worker process worked, and every later one failed with "attached to a
different loop", which the method logged and returned as "no SMTP". So a
campaign without Discord was told its session was confirmed only by whichever
worker process had never loaded the config before. J2's no-Discord journey
found it (#730).

Unit-level on purpose: the failure is the pooled engine outliving a loop, and
the property worth pinning is that this method never touches that engine and
survives being called twice in one process. The journey proves the email
actually arrives.
"""

from contextlib import asynccontextmanager
from unittest.mock import patch

from app.notifications.email import EmailNotificationBackend


def test_load_config_reads_through_task_session_on_every_call():
    sentinel_db = object()
    config = object()
    opened: list[object] = []

    @asynccontextmanager
    async def fake_task_session():
        opened.append(sentinel_db)
        yield sentinel_db

    async def fake_get_smtp_config(db):
        assert db is sentinel_db, "the SMTP read must use the task's own session"
        return config

    def pooled(*_args, **_kwargs):
        raise AssertionError(
            "_load_config opened the pooled engine, whose connections are bound "
            "to whichever loop first used them (#129)"
        )

    backend = EmailNotificationBackend()
    with (
        patch("app.database.task_session", fake_task_session),
        patch("app.database.AsyncSessionLocal", pooled),
        patch("app.services.settings_service.get_smtp_config", fake_get_smtp_config),
    ):
        # Twice, in one process: the second call is the one that used to fail.
        assert backend._load_config() is config
        assert backend._load_config() is config

    assert len(opened) == 2
