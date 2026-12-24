"""Tests for the build-or-pull detection in scripts/migrate-safe.sh (#1045).

`make migrate-safe` has to fetch the new release before it runs anything from
it, and how depends on the host: an image host pulls, a source build builds.
The script asks Compose, by reading whether the rendered `migrate` service has a
`build:` section. That is the one piece of logic in it that can be wrong
without a Docker daemon, so it is run here against rendered-config text shaped
like `docker compose config` output.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "migrate-safe.sh"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")

_SOURCE_BUILD = """\
name: quest-board
services:
  backend:
    build:
      context: /srv/qb
      dockerfile: Dockerfile
      target: backend-prod
  migrate:
    build:
      context: /srv/qb
      dockerfile: Dockerfile
      target: backend-prod
    command:
      - sh
  worker:
    image: x
"""

_IMAGE_HOST = """\
name: quest-board
services:
  backend:
    image: git.example/quest-board-backend:4.5.0
  migrate:
    image: git.example/quest-board-backend:4.5.0
    command:
      - sh
  worker:
    build:
      context: /srv/qb
"""


def _migrate_has_build(config: str) -> bool:
    result = subprocess.run(
        ["sh", "-c", f". {_SCRIPT} && migrate_has_build"],
        input=config,
        capture_output=True,
        text=True,
        env={"MIGRATE_SAFE_SOURCE": "1", "PATH": "/usr/bin:/bin:/usr/local/bin"},
    )
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


def test_a_migrate_service_with_a_build_section_is_a_source_build():
    assert _migrate_has_build(_SOURCE_BUILD) is True


def test_an_image_host_is_not_a_source_build():
    assert _migrate_has_build(_IMAGE_HOST) is False


def test_another_service_having_a_build_section_does_not_count():
    """Only the migrate service decides. `worker` building while `migrate` has
    an image is not what this host's migration runs from."""
    assert _migrate_has_build(_IMAGE_HOST) is False


def test_a_key_that_only_resembles_build_does_not_count():
    config = _SOURCE_BUILD.replace(
        "  migrate:\n    build:", "  migrate:\n    image: y\n    xbuild:"
    )
    assert _migrate_has_build(config) is False


# ── The order of the steps, and stopping at the first failure (#1675) ────────

_FETCH = {
    _SOURCE_BUILD: "compose build migrate backend",
    _IMAGE_HOST: "compose pull migrate backend",
}
_PREFLIGHT = "compose run --rm --no-deps -T backend python -m app.cli db_preflight"
_BACKUP = "compose run --rm --no-deps -T backend python -m app.cli backup_now"
_MIGRATE = "compose run --rm --no-deps -T migrate"


def _run_script(tmp_path: Path, config: str, fails: str = "none of them"):
    """Run the whole script against a stand-in `docker` that logs what it is
    asked. Returns the result and the commands, without `compose config`."""
    log = tmp_path / "log"
    (tmp_path / "config").write_text(config, encoding="utf-8")
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$STUB/log"\n'
        '[ "$*" = "compose config" ] && cat "$STUB/config"\n'
        '[ "$*" != "$FAILS" ]\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)
    result = subprocess.run(
        ["sh", str(_SCRIPT)],
        capture_output=True,
        text=True,
        env={
            "STUB": str(tmp_path),
            "FAILS": fails,
            "PATH": f"{tmp_path}:/usr/bin:/bin",
        },
    )
    commands = log.read_text(encoding="utf-8").splitlines()
    assert commands[0] == "compose config"
    return result, commands[1:]


@pytest.mark.parametrize("config", [_SOURCE_BUILD, _IMAGE_HOST])
def test_it_fetches_checks_backs_up_and_only_then_migrates(tmp_path, config):
    result, commands = _run_script(tmp_path, config)
    assert result.returncode == 0, result.stderr
    assert commands == [_FETCH[config], _PREFLIGHT, _BACKUP, _MIGRATE]


@pytest.mark.parametrize("step", [_FETCH[_IMAGE_HOST], _PREFLIGHT, _BACKUP])
def test_a_step_that_fails_is_the_last_one(tmp_path, step):
    """Above all: no backup, no migration."""
    result, commands = _run_script(tmp_path, _IMAGE_HOST, fails=step)
    assert result.returncode != 0
    assert commands[-1] == step
    assert "migrate-safe stopped" in result.stderr


def test_a_failed_migration_is_not_reported_as_done(tmp_path):
    result, _ = _run_script(tmp_path, _IMAGE_HOST, fails=_MIGRATE)
    assert result.returncode != 0
    assert "migrate-safe done" not in result.stdout
