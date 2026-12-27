"""Finding, checking and starting with an add-on (#1143, step 1)."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.addons import loader, migrate
from app.config import settings

BACKEND = Path(__file__).resolve().parents[2]
EXAMPLE = Path(__file__).parent / "example"
NAMES = (
    "create",
    "wrong_version",
    "misnamed_schedule",
    "misnamed_job",
    "no_script",
    "crashes",
    "not_an_addon",
)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """The example add-on, as pip would leave it: a package and its metadata."""
    info = tmp_path / "wayside_example-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: wayside-example\nVersion: 1.0\n"
    )
    lines = "\n".join(f"{name} = wayside_example:{name}" for name in NAMES)
    (info / "entry_points.txt").write_text(f"[{loader.GROUP}]\n{lines}\n")
    paths = [str(tmp_path), str(EXAMPLE)]
    for path in paths:
        monkeypatch.syspath_prepend(path)
    loader.current.cache_clear()
    yield paths
    loader.current.cache_clear()


def use(monkeypatch, name):
    monkeypatch.setattr(settings, "addon", name)
    loader.current.cache_clear()


def start(code: str, name: str, paths=()) -> subprocess.CompletedProcess:
    """A process of its own, as the server's are."""
    env = os.environ | {
        "QB_ADDON": name,
        "PYTHONPATH": os.pathsep.join([str(BACKEND), *paths]),
    }
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_no_add_on_is_the_default(installed):
    assert settings.addon == ""
    assert loader.current() is None, "installed and not named: ignored"


def test_a_named_add_on_is_loaded_once(installed, monkeypatch):
    use(monkeypatch, "create")
    assert loader.current() is loader.current()
    assert loader.current().task_modules == ["wayside_example.jobs"]


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("nothing-here", "no installed package has that name"),
        ("wrong_version", "is for add-on version"),
        ("misnamed_schedule", "must start with 'addon.'"),
        ("no_script", "there is no file"),
        ("crashes", "failed to load: KeyError('no key')"),
        ("not_an_addon", "didn't return"),
    ],
)
def test_an_add_on_that_cant_be_used_says_why(installed, monkeypatch, name, says):
    use(monkeypatch, name)
    with pytest.raises(loader.AddonError) as caught:
        loader.current()
    assert says in str(caught.value)


@pytest.mark.parametrize("module", ["app.main", "app.tasks.celery_app"])
def test_nothing_starts_without_the_add_on_it_names(module):
    ended = start(f"import {module}", "nothing-here")
    assert ended.returncode != 0
    assert "QB_ADDON is 'nothing-here'" in ended.stderr


def test_the_web_process_serves_its_routes(installed):
    ended = start(
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "print(TestClient(app).get('/api/addon/hello').json())",
        "create",
        installed,
    )
    assert "from the add-on" in ended.stdout, ended.stderr


def test_the_web_process_serves_its_pages(installed):
    ended = start(
        "from fastapi.testclient import TestClient\n"
        "from app.addons import current\n"
        "from app.main import app\n"
        "script = current().pages.shown_to(is_admin=False)['script']\n"
        "got = TestClient(app).get(script)\n"
        "print(got.status_code, got.headers['content-type'],\n"
        "      got.headers['cache-control'], 'export function mount' in got.text)\n"
        "print(TestClient(app).get('/api/addon/ui/%2e%2e/__init__.py').status_code)",
        "create",
        installed,
    )
    assert ended.stdout.split() == [
        "200",
        "text/javascript;",
        "charset=utf-8",
        "no-cache",
        "True",
        "404",
    ], ended.stderr


def test_the_worker_has_its_jobs_and_schedule(installed):
    ended = start(
        "from app.tasks.celery_app import celery_app as c\n"
        "print('addon.tick' in c.tasks, 'addon.tick' in c.conf.beat_schedule,\n"
        "      'poll-votes' in c.conf.beat_schedule)\n"
        "job = c.conf.beat_schedule['deliver-addon-events']['task']\n"
        "print(job in c.tasks)",
        "create",
        installed,
    )
    assert ended.stdout.split() == ["True"] * 4, ended.stderr


def test_a_job_named_like_the_apps_own_stops_the_worker(installed):
    ended = start("import app.tasks.celery_app", "misnamed_job", installed)
    assert ended.returncode != 0
    assert "must have a name that starts with 'addon.'" in ended.stderr


async def test_its_tables_are_in_a_schema_of_their_own(installed, monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    # The app signs in as a role that can't create tables, as in postgres/init.
    role = f"qb_addon_{uuid.uuid4().hex[:8]}"
    app_url = make_url(url).set(username=role).render_as_string(hide_password=False)
    monkeypatch.setattr(settings, "database_url", app_url)
    monkeypatch.setattr(settings, "database_migrate_url", url)
    assert await migrate.run() is False, "no add-on: nothing to do"
    use(monkeypatch, "create")
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as db:
        await db.execute(text(f"create role {role}"))
    try:
        assert await migrate.run() is True
        assert await migrate.run() is True, "a second time changes nothing"
        async with engine.connect() as db:
            tables = await db.execute(
                text(
                    "select table_schema, table_name from information_schema.tables "
                    "where table_name in ('notes', 'alembic_version') "
                    "and table_schema = 'addon' order by 2"
                )
            )
            assert [tuple(t) for t in tables] == [
                ("addon", "alembic_version"),
                ("addon", "notes"),
            ]
            assert await db.scalar(text("select to_regclass('public.notes')")) is None
            may = text(
                "select has_table_privilege(:role, 'addon.notes', 'insert'), "
                "has_schema_privilege(:role, 'addon', 'create')"
            )
            assert tuple((await db.execute(may, {"role": role})).one()) == (True, False)
    finally:
        async with engine.begin() as db:
            await db.execute(text("drop schema if exists addon cascade"))
            await db.execute(text(f"drop owned by {role}"))
            await db.execute(text(f"drop role {role}"))
        await engine.dispose()
