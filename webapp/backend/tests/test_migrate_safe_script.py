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
