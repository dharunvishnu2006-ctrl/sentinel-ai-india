"""PostgreSQL connection settings (v2 B4).

DATABASE_URL set -> the app reads PostgreSQL; unset -> SQLite.
URLs come from the environment only. Nothing here prints one:
messages name the variable and the database, never the URL.
"""

import os
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, make_url
from sqlalchemy.pool import NullPool

from src.queries import POSTGRESQL, load

APP_ENV = "DATABASE_URL"
TEST_ENV = "DATABASE_URL_TEST"
LARGE_ENV = "DATABASE_URL_LARGE"
# B5: the read replica, reports only.
REPORTS_ENV = "DATABASE_URL_REPORTS"
REPORTS_TIMEOUT_S = 3
PG_DRIVER = "postgresql+psycopg"
POOL_SIZE = 2
MAX_OVERFLOW = 8
# Make every session speak UTC.
UTC_OPTIONS = "-c timezone=UTC"
ALEMBIC_PG_INI = "alembic_pg.ini"


class PgConfigError(RuntimeError):
    pass


def database_url(env: str = APP_ENV) -> str | None:
    # Read one variable; blank means unset.
    value = os.environ.get(env, "").strip()
    return value or None


def pg_configured(env: str = APP_ENV) -> bool:
    return database_url(env) is not None


def require_url(env: str) -> str:
    # Fail early, naming only the variable.
    url = database_url(env)
    if url is None:
        raise PgConfigError(f"{env} is not set")
    if make_url(url).drivername != PG_DRIVER:
        raise PgConfigError(f"{env} must start {PG_DRIVER}://")
    return url


def db_name(url: str) -> str:
    # Show the database name, nothing else.
    return make_url(url).database or "?"


def _refuse_superuser(dbapi_conn: Any, _record: Any) -> None:
    # Check each new connection's role.
    with dbapi_conn.cursor() as cur:
        cur.execute(load("pg_is_superuser", POSTGRESQL))
        (flag,) = cur.fetchone()
    # End the check's implicit transaction.
    dbapi_conn.rollback()
    if flag != "off":
        dbapi_conn.close()
        raise PgConfigError("refusing to run as a superuser")


def make_pg_engine(
    url: str,
    pool: bool = True,
    timeout_s: int | None = None,
) -> Engine:
    # Pool 2 + 8 overflow, or none.
    if make_url(url).drivername != PG_DRIVER:
        raise PgConfigError(f"URL must start {PG_DRIVER}://")
    options: dict[str, Any] = {
        "connect_args": {"options": UTC_OPTIONS},
        "hide_parameters": True,
    }
    if timeout_s is not None:
        options["connect_args"]["connect_timeout"] = timeout_s
        # Notice a server that restarted.
        options["pool_pre_ping"] = True
    if pool:
        options["pool_size"] = POOL_SIZE
        options["max_overflow"] = MAX_OVERFLOW
    else:
        options["poolclass"] = NullPool
    engine = create_engine(url, **options)
    event.listen(engine, "connect", _refuse_superuser)
    return engine


@lru_cache(maxsize=None)
def env_engine(env: str = APP_ENV) -> Engine:
    # Share one pooled engine per variable.
    return make_pg_engine(require_url(env))


@lru_cache(maxsize=None)
def reports_engine(url: str) -> Engine:
    # Connect afresh on every page load.
    return make_pg_engine(url, pool=False, timeout_s=REPORTS_TIMEOUT_S)


def _pg_config(url: str) -> Any:
    # Point the Alembic config at one URL.
    from alembic.config import Config

    from src.db import ROOT

    cfg = Config(str(ROOT / ALEMBIC_PG_INI))
    cfg.attributes["url"] = url
    return cfg


def migrate_pg(url: str, revision: str = "head") -> None:
    # Upgrade one database to a revision.
    from alembic import command

    command.upgrade(_pg_config(url), revision)


def downgrade_pg(url: str, revision: str) -> None:
    # Downgrade one database to a revision.
    from alembic import command

    command.downgrade(_pg_config(url), revision)
