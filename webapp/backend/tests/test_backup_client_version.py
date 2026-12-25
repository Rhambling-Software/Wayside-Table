"""The backup client must be able to write something this server can restore (#429).

Production ran pg_dump 17 against a PostgreSQL 16 server for an unknown length
of time. The job exited zero, ``backup_logs`` recorded success, and the files
were the right size — and ``pg_restore`` 16 refused every one of them outright
with "unsupported version (1.16) in file header". Nothing compared the two
versions, so the only way to discover it was to attempt a restore.
"""

import pytest

from app.services.backup_client_service import (
    BackupClientMismatchError,
    check_dump_client_compatibility,
    parse_pg_dump_major,
    server_major_from_version_num,
)


# ── Version parsing ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "output,expected",
    [
        ("pg_dump (PostgreSQL) 16.15", 16),
        ("pg_dump (PostgreSQL) 17.10", 17),
        # The PGDG build carries a vendor suffix containing more numbers — the
        # parser must take the version, not the last number on the line.
        ("pg_dump (PostgreSQL) 16.15 (Debian 16.15-1.pgdg13+2)", 16),
        ("pg_dump (PostgreSQL) 17.11 (Debian 17.11-0+deb13u1)", 17),
        ("pg_dump (PostgreSQL) 18beta1", 18),
    ],
)
def test_parse_pg_dump_major(output, expected):
    assert parse_pg_dump_major(output) == expected


def test_parse_pg_dump_major_on_nonsense():
    assert parse_pg_dump_major("command not found") is None
    assert parse_pg_dump_major("") is None


@pytest.mark.parametrize(
    "num,expected",
    [(160015, 16), (170010, 17), (150004, 15), (None, None), (0, None)],
)
def test_server_major_from_version_num(num, expected):
    assert server_major_from_version_num(num) == expected


# ── The check itself ──────────────────────────────────────────────────────────


def test_a_newer_client_than_the_server_is_refused():
    """The production condition, and the dangerous direction."""
    with pytest.raises(BackupClientMismatchError) as exc:
        check_dump_client_compatibility(17, 16)

    message = str(exc.value)
    assert "17" in message and "16" in message
    # The message must name the symptom an operator would otherwise meet during
    # a recovery, so the two are connectable.
    assert "unsupported version" in message


def test_matching_versions_pass():
    check_dump_client_compatibility(16, 16)


def test_an_older_client_is_allowed(caplog):
    """Not refused here: pg_dump itself refuses a newer server, and the warning
    says so."""
    check_dump_client_compatibility(15, 16)
    assert "this backup will fail" in caplog.text


def test_unknown_versions_do_not_block_the_backup(caplog):
    """A parse failure must not become a total loss of backups.

    Refusing to back up because a version string could not be read would be a
    worse failure than the one being guarded against.
    """
    with caplog.at_level("WARNING"):
        check_dump_client_compatibility(None, 16)
        check_dump_client_compatibility(16, None)
        check_dump_client_compatibility(None, None)

    assert len([r for r in caplog.records if "unverified" in r.message]) == 3


def test_the_image_and_the_compose_db_agree():
    """The Dockerfile's PG_MAJOR must track the db service's image.

    They are set in two different files and nothing but this connects them —
    which is exactly how they drifted apart in the first place.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")

    pg_major = re.search(r"^ARG PG_MAJOR=(\d+)", dockerfile, re.MULTILINE)
    assert pg_major, "Dockerfile no longer declares ARG PG_MAJOR"

    db_image = re.search(r"image:\s*postgres:(\d+)", compose)
    assert db_image, "docker-compose.yml no longer pins a postgres image"

    assert pg_major.group(1) == db_image.group(1), (
        f"Dockerfile installs postgresql-client-{pg_major.group(1)} but the db "
        f"service runs postgres:{db_image.group(1)} — dumps written by the "
        "backend would not be restorable by the server (#429). Move both."
    )

    # A third pin since the journeys harness (#726): its `db` is built rather
    # than pulled, so the init script can be baked in instead of bind-mounted,
    # and the FROM is another copy of the same decision. A stack whose postgres
    # is a major behind the one production runs would be a stack that cannot
    # catch this class of bug at all.
    e2e_db = re.search(r"^FROM postgres:(\d+)\S* AS e2e-db", dockerfile, re.MULTILINE)
    assert e2e_db, "Dockerfile no longer builds an `e2e-db` stage from a postgres image"
    assert e2e_db.group(1) == db_image.group(1), (
        f"The e2e stack's db is postgres:{e2e_db.group(1)} but the real one is "
        f"postgres:{db_image.group(1)}. Move both (#726, #429)."
    )


def test_the_db_mounts_the_new_data_directory_layout():
    """postgres 18's image keeps the cluster in /var/lib/postgresql/18/docker.

    The volume is therefore mounted at /var/lib/postgresql, and it is a NEW
    volume, because 18 finds nothing at that path in a 16 volume, runs initdb,
    and leaves an empty database where the data used to be (#1245). The e2e
    stack, which replaces the db service's volumes, must agree with the real one.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    e2e = (root / "docker-compose.e2e.yml").read_text(encoding="utf-8")

    mount = r"- postgres18_data:/var/lib/postgresql\s*$"
    db = compose.split("\n  db:\n", 1)[1].split("\n  redis:\n", 1)[0]
    assert re.search(
        mount, db, re.MULTILINE
    ), "the db service must mount postgres18_data at /var/lib/postgresql"
    assert "/var/lib/postgresql/data" not in db, (
        "the 18 image's PGDATA is /var/lib/postgresql/18/docker; mounting the "
        "volume at .../data starts an empty cluster"
    )
    assert re.search(
        mount, e2e, re.MULTILINE
    ), "the e2e stack's db must mount postgres18_data at /var/lib/postgresql too"
    # The old volume stays declared: the guard reads it, and it is the rollback.
    assert re.search(r"^  postgres_data:\s*$", compose, re.MULTILINE)
    assert re.search(r"^  postgres18_data:\s*$", compose, re.MULTILINE)
    # db and migrate start only after the guard has passed.
    assert "pg-upgrade-guard:\n        condition: service_completed_successfully" in db
