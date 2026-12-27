"""``python -m app.addons.migrate``: bring the add-on's own tables up to date.

Run by the ``migrate`` service after the app's own migrations. The add-on's
tables and their ``alembic_version`` are in the ``addon`` schema, so the two
histories never meet. With no add-on it does nothing, and it never removes the
schema: a server that turns its add-on off keeps the data.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.addons.loader import current
from app.config import settings

SCHEMA = "addon"


def _prepare(connection: Connection, app_role: str) -> None:
    """The schema, and the app's own role allowed to use what is made in it, as
    in ``public`` (postgres/init). Nothing else is granted."""
    role = connection.dialect.identifier_preparer.quote_identifier(app_role)
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    connection.execute(text(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {role}"))
    for kind, rights in (
        ("TABLES", "SELECT, INSERT, UPDATE, DELETE"),
        ("SEQUENCES", "USAGE, SELECT"),
    ):
        connection.execute(
            text(
                f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
                f"GRANT {rights} ON {kind} TO {role}"
            )
        )
    # A table named without a schema is the add-on's, never the app's.
    connection.execute(text(f"SET LOCAL search_path TO {SCHEMA}"))


def upgrade(connection: Connection, folder: Path, app_role: str) -> None:
    """In the caller's transaction: all of it happens, or none."""
    _prepare(connection, app_role)
    script = ScriptDirectory(str(folder))
    with EnvironmentContext(
        Config(), script, fn=lambda rev, _context: script._upgrade_revs("heads", rev)
    ) as env:
        env.configure(connection=connection, version_table_schema=SCHEMA)
        env.run_migrations()


async def run() -> bool:
    """Whether there was anything to bring up to date."""
    addon = current()
    if addon is None or addon.migrations is None:
        return False
    engine = create_async_engine(settings.database_migrate_url, poolclass=NullPool)
    app_role = make_url(settings.database_url).username or ""
    try:
        async with engine.begin() as connection:
            await connection.run_sync(upgrade, addon.migrations, app_role)
    finally:
        await engine.dispose()
    return True


if __name__ == "__main__":
    print("Add-on tables: up to date." if asyncio.run(run()) else "No add-on tables.")
