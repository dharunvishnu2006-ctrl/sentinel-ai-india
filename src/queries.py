import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

QUERY_DIR = Path(__file__).resolve().parents[1] / "db" / "queries"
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


@lru_cache(maxsize=1)
def all_queries() -> dict[str, str]:
    # Read every query file once.
    found: dict[str, str] = {}
    for path in sorted(QUERY_DIR.glob("*.sql")):
        for name, sql in parse_queries(path.read_text("utf-8")).items():
            if name in found:
                raise QueryError(f"duplicate query name: {name}")
            found[name] = sql
    return found


def load(name: str) -> str:
    try:
        return all_queries()[name]
    except KeyError:
        raise QueryError(f"unknown query: {name}") from None


def run(
    conn: sqlite3.Connection,
    query: str,
    /,
    **params: Any,
) -> list[sqlite3.Row]:
    # Bind parameters; never format text.
    return conn.execute(load(query), params).fetchall()


def run_many(
    conn: sqlite3.Connection,
    name: str,
    rows: Iterable[Mapping[str, Any]],
) -> None:
    conn.executemany(load(name), rows)
