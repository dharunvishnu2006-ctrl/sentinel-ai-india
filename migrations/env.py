"""Run fleet migrations; foreign keys stay off."""

import logging

from alembic import context
from sqlalchemy import create_engine

from src.db import fleet_db_path, sqlite_url

config = context.config
if config.cmd_opts is not None:
    # Show progress on the command line.
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-5.5s [%(name)s] %(message)s",
    )


def run_migrations() -> None:
    if context.is_offline_mode():
        raise SystemExit("offline mode is not supported")
    path = config.attributes.get("db_path") or fleet_db_path()
    # Keep foreign keys off here.
    engine = create_engine(sqlite_url(path))
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
