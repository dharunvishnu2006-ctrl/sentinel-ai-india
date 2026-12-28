"""Run PostgreSQL fleet migrations (v2 B4)."""

import logging

from alembic import context

from src.pg import APP_ENV, make_pg_engine, require_url

config = context.config
if config.cmd_opts is not None:
    # Show progress on the command line.
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-5.5s [%(name)s] %(message)s",
    )


def target_url() -> str:
    # Prefer the caller's URL, else .env.
    url = config.attributes.get("url")
    if url:
        return str(url)
    from dotenv import load_dotenv

    load_dotenv()
    return require_url(APP_ENV)


def run_migrations() -> None:
    if context.is_offline_mode():
        raise SystemExit("offline mode is not supported")
    engine = make_pg_engine(target_url(), pool=False)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
