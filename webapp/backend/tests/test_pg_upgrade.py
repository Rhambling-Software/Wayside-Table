"""The PostgreSQL 16 -> 18 guard and the helpers in scripts/pg-upgrade.sh (#1245).

The guard is the `pg-upgrade-guard` service in docker-compose.yml: a one-shot
that must stop the stack when the old volume holds a 16 cluster and the new 18
volume holds none, because a plain start would otherwise initdb an empty
database and the app would look as if its data had gone. Its script is inline in
the compose file (a bind-mounted file does not exist on the journeys runner), so
the test pulls it out of the file and runs it with `sh` against temp
directories standing in for the two volumes. It is the shipped text that runs,
not a copy of it.

The upgrade itself needs Docker and is rehearsed by hand (docs/OPERATIONS.md).
"""

import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_COMPOSE = _ROOT / "docker-compose.yml"
_SCRIPT = _ROOT / "scripts" / "pg-upgrade.sh"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")


def _guard_script() -> str:
    """The guard's inline script from docker-compose.yml, as sh would receive it."""
    text = _COMPOSE.read_text(encoding="utf-8")
    block = text.split("\n  pg-upgrade-guard:\n", 1)[1]
    lines = block.split("\n    command:\n      - |\n", 1)[1].split("\n")
    body = []
    for line in lines:
        if line.strip() and not line.startswith("        "):
            break
        body.append(line[8:])
    # Compose turns `$$` into `$`; sh must see the single-dollar form.
    return "\n".join(body).replace("$$", "$")


def _run_guard(old: Path, new: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", "-c", _guard_script()],
        env={"GUARD_OLD": str(old), "GUARD_NEW": str(new), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


@pytest.fixture
def volumes(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    return old, new


def _old_cluster(old: Path, version: str = "16") -> None:
    (old / "PG_VERSION").write_text(f"{version}\n")
    (old / "base").mkdir()


def _new_cluster(new: Path) -> None:
    data = new / "18" / "docker"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("18\n")


def test_old_cluster_and_empty_new_volume_stops_the_stack(volumes):
    old, new = volumes
    _old_cluster(old)

    result = _run_guard(old, new)

    assert result.returncode != 0
    assert "make pg-upgrade" in result.stdout
    assert "PostgreSQL 16" in result.stdout


def test_fresh_install_passes(volumes):
    """Neither volume has data: nothing to upgrade, the stack starts."""
    old, new = volumes

    result = _run_guard(old, new)

    assert result.returncode == 0, result.stdout + result.stderr


def test_upgraded_install_passes(volumes):
    """The new volume holds a cluster; the old one is kept as the archive."""
    old, new = volumes
    _old_cluster(old)
    _new_cluster(new)

    result = _run_guard(old, new)

    assert result.returncode == 0, result.stdout + result.stderr


def test_new_install_on_18_only_passes(volumes):
    old, new = volumes
    _new_cluster(new)

    assert _run_guard(old, new).returncode == 0


def test_a_new_volume_with_no_cluster_in_it_does_not_count_as_upgraded(volumes):
    """Stray files are not a database: an aborted run must not unlock the stack."""
    old, new = volumes
    _old_cluster(old)
    (new / "18").mkdir()
    (new / "lost+found").mkdir()

    assert _run_guard(old, new).returncode != 0


def test_an_old_cluster_in_a_pgdata_subdirectory_still_stops_the_stack(volumes):
    """PGDATA=/var/lib/postgresql/data/pgdata hides PG_VERSION one level down.

    Passing would let 18 initdb an empty cluster and migrate an empty schema,
    the very failure the guard exists for, so anything in the old volume counts.
    """
    old, new = volumes
    (old / "pgdata").mkdir()
    _old_cluster(old / "pgdata")

    result = _run_guard(old, new)

    assert result.returncode != 0
    assert "make pg-upgrade" in result.stdout


def test_the_script_refuses_one_volume_for_both():
    text = _SCRIPT.read_text(encoding="utf-8")
    assert '[ "$OLD_VOLUME" != "$NEW_VOLUME" ]' in text


def test_a_failure_before_postgres_18_starts_leaves_the_old_db_alone():
    """Cleanup removes db only once step 5 has started the 18 one (review of #1299)."""
    text = _SCRIPT.read_text(encoding="utf-8")
    cleanup = text[text.index("cleanup() {") : text.index("volume_cat() {")]
    assert 'if [ "$NEW_DB_STARTED" = "1" ]; then' in cleanup
    assert cleanup.index('NEW_DB_STARTED" = "1"') < cleanup.index("rm -sf db")
    main = text[text.index("main() {") :]
    assert main.index("NEW_DB_STARTED=1") > main.index('step "5/7')


def test_the_guard_is_found_in_the_compose_file():
    script = _guard_script()
    assert "PG_VERSION" in script and "make pg-upgrade" in script


def _source(function_call: str, stdin: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", "-c", f". {_SCRIPT} && {function_call}"],
        env={"PG_UPGRADE_SOURCE": "1", "PATH": "/usr/bin:/bin"},
        input=stdin,
        capture_output=True,
        text=True,
    )


_CONFIG = """\
name: quest-board
services:
  backend:
    environment:
      POSTGRES_USER: not-this-one
  db:
    environment:
      POSTGRES_DB: questboard
      POSTGRES_PASSWORD: secret
      POSTGRES_USER: questboard_admin
    image: postgres:18-alpine
  redis:
    environment:
      POSTGRES_USER: nor-this
"""


def test_the_db_users_are_read_from_the_db_service_only():
    assert _source("db_env POSTGRES_USER", _CONFIG).stdout.strip() == "questboard_admin"
    assert _source("db_env POSTGRES_DB", _CONFIG).stdout.strip() == "questboard"
    assert _source("db_env NOT_THERE", _CONFIG).stdout.strip() == ""


def test_the_project_name_is_read_from_the_rendered_config():
    assert _source("project_name", _CONFIG).stdout.strip() == "quest-board"


def test_the_script_is_valid_sh():
    result = subprocess.run(["sh", "-n", str(_SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def _count_sql() -> str:
    """The script's table-count query, as psql receives it."""
    line = next(
        ln
        for ln in _SCRIPT.read_text(encoding="utf-8").splitlines()
        if ln.startswith('COUNT_SQL="')
    )
    return line[len('COUNT_SQL="') : -1].replace('\\"', '"')


async def test_the_table_count_query_runs_on_a_real_database(db):
    """The dev rehearsal of 4.7.0-rc1 stopped at step 4: ``order by 1 collate
    "C"`` reads 1 as the integer literal, which takes no collation. Nothing ran
    the query before; this runs it, on the suite's own PostgreSQL."""
    from sqlalchemy import text

    rows = (await db.execute(text(_count_sql()))).scalars().all()
    names = [r.split("\t")[0] for r in rows]
    assert names, "the suite's schema has tables"
    assert names == sorted(names), "ordered by table name, byte order"
    assert all(r.split("\t")[1].isdigit() for r in rows)
