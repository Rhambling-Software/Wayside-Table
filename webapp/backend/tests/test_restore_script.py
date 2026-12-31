"""Tests for scripts/restore.sh (#1671).

What a restore does to a real PostgreSQL was proved by hand on a throwaway
stack. What is held here is what the script promises whatever the database says:
the live database is only ever renamed, never dropped or restored over, and
only after every check has passed. `docker compose` is replaced by a stub that
records each call and can be told to fail one.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "restore.sh"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")

# Each call is one line in $LOG: the arguments, then " <<< " and the SQL if it
# ran psql. A call whose line matches $FAIL_ON (a grep pattern) fails.
_STUB = """\
#!/bin/sh
line=$(printf '%s ' "$@" | tr '\\n' ' ')
case "$line" in
    *psql*) line="$line<<< $(cat)" ;;
    *pg_restore*) cat >/dev/null ;;
esac
printf '%s\\n' "$line" >> "$LOG"
if [ -n "${FAIL_ON:-}" ] && printf '%s' "$line" | grep -q -e "$FAIL_ON"; then exit 1; fi
case "$line" in
    *"printenv POSTGRES_DB"*) echo questboard ;;
    *"from alembic_version"*) echo abc123 ;;
    *"from users"*) echo 7 ;;
    *"from pg_tables"*) echo "${LIVE_TABLES:-129}" ;;
esac
"""


@pytest.fixture
def restore(tmp_path):
    stub = tmp_path / "compose"
    stub.write_text(_STUB)
    stub.chmod(0o755)
    dump = tmp_path / "questboard_20260101T030000Z.dump"
    dump.write_bytes(b"PGDMP")
    log = tmp_path / "calls.log"

    def run(**env):
        log.write_text("")
        result = subprocess.run(
            ["sh", str(_SCRIPT)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "COMPOSE": str(stub),
                "LOG": str(log),
                "FILE": str(dump),
                "YES": "1",
                **env,
            },
        )
        return result, log.read_text().splitlines()

    return run


def _index(calls: list[str], pattern: str) -> int:
    hits = [i for i, call in enumerate(calls) if re.search(pattern, call)]
    assert len(hits) == 1, (pattern, calls)
    return hits[0]


def _touches_the_live_database(calls: list[str]) -> list[str]:
    """The calls that change the live database, by name or by restoring into it."""
    return [
        call
        for call in calls
        if re.search(r'(alter|drop) database (if exists )?"questboard"', call)
        or re.search(r"pg_restore --single.* questboard $", call)
    ]


def test_it_checks_then_restores_beside_then_swaps(restore):
    result, calls = restore()

    assert result.returncode == 0, result.stderr
    order = [
        _index(calls, r"pg_restore --list"),
        _index(calls, r"^stop bot beat worker recordings backend"),
        _index(calls, r'create database "questboard_restoring"'),
        _index(calls, r"pg_restore --single-transaction --exit-on-error"),
        _index(calls, r"init\.sh"),
        _index(calls, r"alembic show abc123"),
        _index(calls, r"set role questboard; select count"),
        _index(calls, r'rename to "questboard_before_restore_\d+"'),
    ]
    assert order == sorted(order)
    # Both names change in one transaction, so there is no moment without one.
    swap = calls[order[-1]]
    assert "<<< begin;" in swap and swap.rstrip().endswith("commit;")
    assert 'alter database "questboard_restoring" rename to "questboard"' in swap


def test_the_database_that_was_live_is_kept_and_named(restore):
    result, calls = restore()

    kept = re.search(r"questboard_before_restore_\d+", result.stdout).group()
    assert not [c for c in calls if "drop database" in c and kept in c]
    assert f'dropdb -U "$POSTGRES_USER" {kept}' in result.stdout


def test_it_says_how_to_delete_again_what_people_deleted(restore, tmp_path):
    dump = tmp_path / "questboard_manual_20261230T021500Z.dump"
    dump.write_bytes(b"PGDMP")
    result, _ = restore(FILE=str(dump))

    assert result.returncode == 0, result.stderr
    assert "delete_again --since 20261230T021500Z\n" in result.stdout


def test_an_empty_database_on_a_new_host_is_not_kept(restore):
    result, calls = restore(LIVE_TABLES="0")

    assert result.returncode == 0, result.stderr
    assert _index(calls, r'drop database "questboard_before_restore_\d+"')
    assert "is kept" not in result.stdout


@pytest.mark.parametrize(
    "failing",
    [
        "pg_restore --list",
        "^stop ",
        "create database",
        "pg_restore --single-transaction",
        "init.sh",
        "alembic show",
        "set role questboard",
        "pg_terminate_backend",
    ],
)
def test_a_failure_before_the_swap_leaves_the_live_database_alone(restore, failing):
    result, calls = restore(FAIL_ON=failing)

    assert result.returncode != 0
    assert _touches_the_live_database(calls) == []
    assert "The live database was not changed." in result.stderr
    if any('create database "questboard_restoring"' in c for c in calls):
        assert 'drop database if exists "questboard_restoring"' in calls[-1]


def test_nothing_is_stopped_for_a_file_that_is_not_a_backup(restore):
    _, calls = restore(FAIL_ON="pg_restore --list")

    assert not [c for c in calls if c.startswith("stop ")]


def test_it_does_not_go_on_without_an_answer(restore):
    """stdin is not a terminal here, as in a cron job or a pipe."""
    result, calls = restore(YES="")

    assert result.returncode != 0
    assert "YES=1" in result.stderr
    assert not [c for c in calls if c.startswith("stop ")]


def test_it_asks_which_backup(restore):
    result, calls = restore(FILE="")

    assert result.returncode != 0
    assert "make restore FILE=" in result.stderr
    assert calls == []


def test_the_guide_restores_with_the_script():
    """The guide's own `pg_restore --clean` into the live database was the bug."""
    guide = (_ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    commands = "\n".join(re.findall(r"```bash\n(.*?)```", guide, flags=re.S))

    assert "make restore FILE=" in commands
    assert "pg_restore --clean" not in commands
