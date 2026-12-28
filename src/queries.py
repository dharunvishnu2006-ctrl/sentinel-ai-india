import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

QUERY_DIR = Path(__file__).resolve().parents[1] / "db" / "queries"
# B4: PostgreSQL overrides, same names.
PG_DIR = QUERY_DIR / "pg"
PG_ONLY_PREFIX = "pg_"
SQLITE = "sqlite"
POSTGRESQL = "postgresql"
NAME_LINE = re.compile(r"^--\s*name:\s*(\w+)\s*$", re.MULTILINE)


class QueryError(LookupError):
    pass


def parse_queries(text: str) -> dict[str, str]:
    # Split one file into named blocks.
    found: dict[str, str] = {}
    marks = list(NAME_LINE.finditer(text))
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[mark.end() : end].strip()
        if not body:
            raise QueryError(f"empty query: {mark.group(1)}")
        found[mark.group(1)] = body
    return found


def read_folder(folder: Path) -> dict[str, str]:
    # Read one folder; names must be unique.
    found: dict[str, str] = {}
    for path in sorted(folder.glob("*.sql")):
        for name, sql in parse_queries(path.read_text("utf-8")).items():
            if name in found:
                raise QueryError(f"duplicate query name: {name}")
            found[name] = sql
    return found


def merge_overrides(
    base: Mapping[str, str],
    overrides: Mapping[str, str],
) -> dict[str, str]:
    # Replace same names; new names need pg_.
    merged = dict(base)
    for name, sql in overrides.items():
        if name not in base and not name.startswith(PG_ONLY_PREFIX):
            raise QueryError(f"override for unknown query: {name}")
        merged[name] = sql
    return merged


@lru_cache(maxsize=None)
def all_queries(dialect: str = SQLITE) -> dict[str, str]:
    # Read every query file once.
    base = read_folder(QUERY_DIR)
    if dialect == SQLITE:
        return base
    if dialect != POSTGRESQL:
        raise QueryError(f"unknown dialect: {dialect}")
    return merge_overrides(base, read_folder(PG_DIR))


def overridden_names() -> list[str]:
    # List base names PostgreSQL replaces.
    base = read_folder(QUERY_DIR)
    return sorted(n for n in read_folder(PG_DIR) if n in base)


def load(name: str, dialect: str = SQLITE) -> str:
    try:
        return all_queries(dialect)[name]
    except KeyError:
        raise QueryError(f"unknown query: {name}") from None


def run(
    conn: Any,
    query: str,
    /,
    **params: Any,
) -> list[Any]:
    # Bind parameters; never format text.
    if isinstance(conn, sqlite3.Connection):
        return conn.execute(load(query), params).fetchall()
    return run_sa(conn, query, params)


def run_sa(
    conn: Any,
    query: str,
    params: Mapping[str, Any],
) -> list[Any]:
    # Run on a SQLAlchemy connection.
    from sqlalchemy import text

    sql = text(load(query, conn.dialect.name))
    result = conn.execute(sql, dict(params))
    if not result.returns_rows:
        return []
    return list(result.mappings().all())


def run_many(
    conn: Any,
    name: str,
    rows: Iterable[Mapping[str, Any]],
) -> None:
    if isinstance(conn, sqlite3.Connection):
        conn.executemany(load(name), rows)
        return
    from sqlalchemy import text

    batch = [dict(r) for r in rows]
    if batch:
        conn.execute(text(load(name, conn.dialect.name)), batch)
