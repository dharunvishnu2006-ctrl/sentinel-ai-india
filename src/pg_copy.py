"""Copy the SQLite fleet into PostgreSQL (v2 B4).

One transaction: empty the target, copy every table, rebuild
task_logs from tasks, reset the id sequences, count both sides.
Any mismatch rolls it all back.
Python turns text times, 0/1 flags, comma lists and integer
event ids into real types; a value that will not convert stops
the copy, because that is a bad value SQLite let in.
"""

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import Engine

from src.db import DB_TIME
from src.queries import run, run_many

# Fix event UUIDs: same id, same UUID.
EVENT_NAMESPACE = uuid.UUID("5b1f0c2e-6a8d-4c3b-9e7f-20261219b4a0")
# Parents before children, for foreign keys.
COPY_ORDER = (
    "agents",
    "tasks",
    "events",
    "incidents",
    "routing_log",
    "agent_status_history",
    "heartbeats",
    "fleet_meta",
)
COUNT_QUERIES = {
    "agents": "count_agents",
    "tasks": "count_tasks",
    "events": "count_events",
    "incidents": "count_incidents",
    "routing_log": "count_routing_log",
    "agent_status_history": "count_status_history",
    "heartbeats": "count_heartbeats",
    "fleet_meta": "count_fleet_meta",
}
TIME_COLUMNS = {
    "agents": ("created_at",),
    "tasks": ("created_at", "started_at", "finished_at"),
    "events": ("at",),
    "incidents": ("opened_at",),
    "routing_log": ("at",),
    "agent_status_history": ("valid_from", "valid_to"),
    "heartbeats": ("at",),
}
FLAG_COLUMNS = {
    "routing_log": ("cap_match",),
    "agent_status_history": ("is_current",),
}
# Tables whose ids come from a sequence.
SEQUENCE_TABLES = ("agents", "tasks", "incidents", "heartbeats")
FLAGS = {0: False, 1: True}


class CopyError(RuntimeError):
    pass


@dataclass(frozen=True)
class CopyReport:
    sqlite_counts: dict[str, int]
    pg_counts: dict[str, int]
    next_ids: dict[str, int]
    # Tables built in PostgreSQL only.
    derived: dict[str, int] = field(default_factory=dict)


def to_utc(value: str | None) -> datetime | None:
    # Parse stored UTC text strictly.
    if value is None:
        return None
    return datetime.strptime(value, DB_TIME).replace(tzinfo=timezone.utc)


def to_flag(value: Any) -> bool:
    # Accept only integer 0 or 1.
    if type(value) is not int or value not in FLAGS:
        raise CopyError(f"not a 0/1 flag: {value!r}")
    return FLAGS[value]


def split_capabilities(text: str) -> list[str]:
    # Turn comma text into a list.
    return [c.strip() for c in text.split(",") if c.strip()]


def event_uuid(sqlite_id: int) -> uuid.UUID:
    return uuid.uuid5(EVENT_NAMESPACE, str(sqlite_id))


def convert_row(table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    # Give one SQLite row real types.
    out = dict(row)
    for col in TIME_COLUMNS.get(table, ()):
        out[col] = to_utc(out[col])
    for col in FLAG_COLUMNS.get(table, ()):
        out[col] = to_flag(out[col])
    if table == "agents":
        caps = split_capabilities(out["capabilities"])
        out["capabilities"] = json.dumps(caps)
    if table == "events":
        out["id"] = event_uuid(out["id"])
    return out


def count_rows(conn: Any) -> dict[str, int]:
    # Count every fleet table.
    return {t: int(run(conn, q)[0]["n"]) for t, q in COUNT_QUERIES.items()}


def copy_fleet(source: sqlite3.Connection, engine: Engine) -> CopyReport:
    # Copy all tables in one transaction.
    before = count_rows(source)
    next_ids: dict[str, int] = {}
    with engine.begin() as pg:
        run(pg, "pg_truncate_fleet")
        for table in COPY_ORDER:
            rows = run(source, f"copy_{table}")
            run_many(
                pg,
                f"pg_insert_{table}",
                (convert_row(table, r) for r in rows),
            )
        logs = fill_task_logs(pg)
        for table in SEQUENCE_TABLES:
            found = run(pg, f"pg_reset_seq_{table}")
            next_ids[table] = int(found[0]["next_id"])
        after = count_rows(pg)
        if after != before:
            # Raising here rolls back everything.
            raise CopyError(f"row counts differ: {before} vs {after}")
    return CopyReport(before, after, next_ids, {"task_logs": logs})


def fill_task_logs(pg: Any) -> int:
    # Derive status changes; check the count.
    run(pg, "pg_fill_task_logs")
    want = int(run(pg, "pg_expected_task_logs")[0]["n"])
    got = int(run(pg, "pg_count_task_logs")[0]["n"])
    if got != want:
        raise CopyError(f"task_logs has {got} rows, expected {want}")
    return got
