"""What the compose files promise, and no other test noticed losing (#1675):
nothing runs before the migrations, no private service has a public port, and
the app's database role cannot change the schema."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_PRODUCTION = [
    "docker-compose.yml",
    "docker-compose.images.yml",
    "docker-compose.prod.yml",
    "docker-compose.override.yml",
]


def _services(name: str) -> dict[str, str]:
    """Each service's own lines, comments left out."""
    text = "\n".join(
        line
        for line in (_ROOT / name).read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    block = re.search(r"^services:\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    if block is None:
        return {}
    parts = re.split(r"^  ([a-z0-9-]+):[^\n]*\n", block.group(1), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


_AFTER_MIGRATE = re.compile(
    r"^      migrate:\n        condition: service_completed_successfully$", re.M
)


@pytest.mark.parametrize("service", ["backend", "worker", "beat"])
def test_nothing_starts_before_the_migrations_finish(service):
    assert _AFTER_MIGRATE.search(_services("docker-compose.yml")[service])


def test_the_journeys_worker_waits_for_them_too():
    """Its overlay replaces the whole `depends_on`, so it has to say it again."""
    assert _AFTER_MIGRATE.search(_services("docker-compose.e2e.yml")["worker"])


@pytest.mark.parametrize("name", _PRODUCTION)
def test_only_the_frontend_publishes_a_port(name):
    published = {
        service
        for service, body in _services(name).items()
        if re.search(r"^    (ports:|network_mode:)", body, re.M)
    }
    assert published <= {"frontend"}


def test_the_port_check_can_see_a_port():
    """The development overlay publishes the bot's on purpose."""
    assert re.search(r"^    ports:", _services("docker-compose.dev.yml")["bot"], re.M)
    assert re.search(r"^    ports:", _services("docker-compose.yml")["frontend"], re.M)
    assert {"db", "redis", "bot"} <= set(_services("docker-compose.yml"))


def test_the_apps_database_role_cannot_change_the_schema():
    sql = (_ROOT / "webapp/postgres/init.sh").read_text(encoding="utf-8")
    assert "    REVOKE CREATE ON SCHEMA public FROM questboard;" in sql
    grants = re.findall(r"GRANT ([^;]+?) ON SCHEMA public TO questboard;", sql)
    assert grants == ["USAGE"]
    assert not re.search(r"GRANT questboard_migrate TO questboard\b", sql)
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE" in sql
