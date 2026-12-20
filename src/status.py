import sqlite3
from datetime import datetime

from src.db import to_db_time
from src.queries import run

STATUSES = ("active", "degraded", "offline")


def set_status(
    conn: sqlite3.Connection,
    agent_id: int,
    status: str,
    at: datetime | str,
) -> None:
    # Close old row, insert new one.
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    stamp = to_db_time(at)
    with conn:
        run(conn, "close_current_status", agent_id=agent_id, at=stamp)
        run(
            conn,
            "insert_status",
            agent_id=agent_id,
            status=status,
            valid_from=stamp,
            valid_to=None,
            is_current=1,
        )


def status_at(
    conn: sqlite3.Connection, agent_id: int, when: datetime | str
) -> str | None:
    # Read the row valid then.
    rows = run(conn, "status_at", agent_id=agent_id, at=to_db_time(when))
    return rows[0]["status"] if rows else None
