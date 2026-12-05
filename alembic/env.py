"""Migrations run as `lender_owner`, which owns every table; the app's own role,
`lender_app`, then gets reads and writes on them and nothing else: no DDL, no
ownership, and no access to Sentrara's database at all (provisioning grants
it CONNECT on `lender` only)."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from lender.config import get_settings
from lender.models import Base

OWNER = "lender_owner"
APP = "lender_app"

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
config.set_main_option("sqlalchemy.url", get_settings().database_url)


def _grant(connection: Connection) -> None:
    present = connection.execute(
        text("SELECT count(*) FROM pg_roles WHERE rolname = :r"), {"r": APP}
    ).scalar_one()
    if not present:
        return
    connection.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, {APP}"))
    connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP}"))
    for table in Base.metadata.tables:
        if connection.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar():
            connection.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP}"))


def do_run_migrations(connection: Connection) -> None:
    switch = connection.execute(
        text(
            "SELECT current_user <> :o AND pg_has_role(current_user, :o, 'MEMBER') "
            "FROM pg_roles WHERE rolname = :o"
        ),
        {"o": OWNER},
    ).scalar()
    if switch:
        connection.execute(text(f"SET ROLE {OWNER}"))
    connection.commit()
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
        _grant(connection)


async def run() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


asyncio.run(run())
