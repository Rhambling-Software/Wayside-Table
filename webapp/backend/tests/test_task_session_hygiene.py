"""Guard against reintroducing the pooled ``AsyncSessionLocal`` inside Celery tasks.

Celery spins up a fresh event loop per task invocation, so a task body must use
``task_session()`` (a throw-away NullPool engine per call), never the pooled
global ``AsyncSessionLocal`` — a pooled connection opened under a previous task's
now-closed loop, reused under a new loop, makes asyncpg raise
``Future ... attached to a different loop``. See #129.
"""

import re
from pathlib import Path

import app.tasks as tasks_pkg

TASKS_DIR = Path(tasks_pkg.__file__).parent


def test_no_pooled_sessionlocal_in_celery_tasks():
    offenders = []
    for py_file in sorted(TASKS_DIR.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        for lineno, line in enumerate(source.splitlines(), start=1):
            if "AsyncSessionLocal" in line:
                offenders.append(f"{py_file.name}:{lineno}: {line.strip()}")

    assert not offenders, (
        "Celery task modules must use task_session() (NullPool, per-call engine), "
        "not the pooled AsyncSessionLocal — see #129. Offending references:\n"
        + "\n".join(offenders)
    )


#: The only modules allowed the pooled engine: each runs on one event loop for
#: its whole life (the web process's startup, and a one-shot CLI command), so a
#: pooled connection can never outlive the loop that opened it.
POOLED_ALLOWED = {"database.py", "main.py", "cli.py"}

#: A use, not a mention: a call, or an import of the name. Prose in a docstring
#: that explains why the name is avoided is not an offence.
USE = re.compile(r"AsyncSessionLocal\s*\(|import\b.*\bAsyncSessionLocal\b")


def test_no_pooled_sessionlocal_anywhere_a_task_can_reach():
    """The same rule for everything outside ``app/tasks`` too (#814).

    The guard above looked only in ``app/tasks``, and the email backend
    (``app/notifications/email.py``) — called from task code — read its SMTP
    settings through the pooled engine. The first send in a worker process
    worked; every later one failed with "attached to a different loop", was
    logged as "no SMTP", and was silently skipped. Code a task can reach lives
    anywhere under ``app``, so the rule has to cover all of it.
    """
    app_dir = TASKS_DIR.parent
    offenders = []
    for py_file in sorted(app_dir.rglob("*.py")):
        if py_file.parent == app_dir and py_file.name in POOLED_ALLOWED:
            continue
        source = py_file.read_text(encoding="utf-8")
        for lineno, line in enumerate(source.splitlines(), start=1):
            if USE.search(line) and not line.lstrip().startswith("#"):
                rel = py_file.relative_to(app_dir)
                offenders.append(f"{rel}:{lineno}: {line.strip()}")

    assert not offenders, (
        "Only app/database.py, app/main.py and app/cli.py may use the pooled "
        "AsyncSessionLocal; anything a Celery task can call must use "
        "task_session() — see #129, #814. Offending references:\n"
        + "\n".join(offenders)
    )
