"""Guard against reintroducing the pooled ``AsyncSessionLocal`` inside Celery tasks.

Celery spins up a fresh event loop per task invocation, so a task body must use
``task_session()`` (a throw-away NullPool engine per call), never the pooled
global ``AsyncSessionLocal`` — a pooled connection opened under a previous task's
now-closed loop, reused under a new loop, makes asyncpg raise
``Future ... attached to a different loop``. See #129.
"""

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
