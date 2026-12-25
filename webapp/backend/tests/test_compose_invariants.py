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


def _named_volumes(name: str) -> set[str]:
    return set(
        re.findall(
            r"^      - ([a-z0-9_]+):/", "\n".join(_services(name).values()), re.M
        )
    )


def _declared(name: str) -> set[str]:
    text = (_ROOT / name).read_text(encoding="utf-8")
    block = re.search(r"^volumes:\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    return (
        set(re.findall(r"^  ([a-z0-9_]+):", block.group(1), re.M)) if block else set()
    )


@pytest.mark.parametrize("name", [*_PRODUCTION, "docker-compose.dev.yml"])
def test_every_named_volume_is_declared(name):
    """Compose refuses the whole project otherwise (#1676)."""
    assert _named_volumes(name) <= _declared("docker-compose.yml") | _declared(name)


def test_the_database_is_up_only_when_it_answers_over_the_network():
    """The first start's temporary server answers on its socket alone (#1676)."""
    assert "pg_isready -h 127.0.0.1 " in _services("docker-compose.yml")["db"]


def test_the_database_passwords_are_never_put_into_the_sql():
    sql = (_ROOT / "webapp/postgres/init.sh").read_text(encoding="utf-8")
    assert "<<-'EOSQL'" in sql
    assert ":'app_password'" in sql and ":'migrate_password'" in sql


# ── Who is given which secret (#1677) ─────────────────────────────────────────

_NOT_THE_APPS = {
    "POSTGRES_PASSWORD",
    "POSTGRES_APP_PASSWORD",
    "POSTGRES_MIGRATE_PASSWORD",
    "DISCORD_BOT_TOKEN",
}


@pytest.mark.parametrize("name", _PRODUCTION)
def test_only_the_app_is_given_the_whole_env_file(name):
    given = {
        s
        for s, body in _services(name).items()
        if re.search(r"^    env_file:", body, re.M)
    }
    assert given <= {"migrate", "backend", "worker", "beat"}


@pytest.mark.parametrize("name", _PRODUCTION)
def test_the_public_web_server_is_given_no_setting(name):
    assert not re.search(
        r"^    environment:", _services(name).get("frontend", ""), re.M
    )


@pytest.mark.parametrize("service", ["migrate", "backend", "worker", "beat"])
def test_the_app_is_not_handed_the_other_containers_secrets(service):
    assert (
        "    environment: *not-the-apps\n" in _services("docker-compose.yml")[service]
    )
    text = (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    block = re.search(r"^x-not-the-apps: &not-the-apps\n((?:  \S.*\n)+)", text, re.M)
    assert (
        block
        and set(re.findall(r'^  (\w+): ""$', block.group(1), re.M)) == _NOT_THE_APPS
    )


def test_the_bot_is_given_every_setting_it_reads():
    """It has no env_file, so a setting missing here would be silently ignored."""
    config = (_ROOT / "bot/questboard_bot/config.py").read_text(encoding="utf-8")
    settings = config.split("class Settings", 1)[1]
    fields = {
        f.upper()
        for f in re.findall(r"^    ([a-z_]+): (?:str|int|bool|float)", settings, re.M)
    }
    given = set(
        re.findall(r"^      ([A-Z_]+):", _services("docker-compose.yml")["bot"], re.M)
    )
    assert "DISCORD_BOT_TOKEN" in fields
    assert given == fields


def test_no_env_file_or_database_dump_enters_an_image_build():
    lines = (_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {"**/.env", "**/.env.*", "backups"} <= set(lines)
