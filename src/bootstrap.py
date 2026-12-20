import logging
import sqlite3
from pathlib import Path

from src.db import connect, fleet_db_path, init_schema
from src.fleet_seed import seed
from src.queries import run

COUNT_QUERIES = {
    "agents": "count_agents",
    "tasks": "count_tasks",
    "events": "count_events",
    "incidents": "count_incidents",
    "routing_log": "count_routing_log",
    "agent_status_history": "count_status_history",
}

logger = logging.getLogger("sentinel.bootstrap")


def fleet_counts(conn: sqlite3.Connection) -> dict[str, int]:
    found = {}
    for table, query in COUNT_QUERIES.items():
        found[table] = int(run(conn, query)[0]["n"])
    return found


def ensure_fleet_db(
    path: str | Path | None = None, size: str = "standard"
) -> dict[str, int]:
    # Seed once; later calls only count.
    target = Path(path) if path else fleet_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(target)
    try:
        init_schema(conn)
        seeded = False
        if run(conn, "count_agents")[0]["n"] == 0:
            with conn:
                seed(conn, size=size)
            seeded = True
        counts = fleet_counts(conn)
    finally:
        conn.close()
    action = "seeded" if seeded else "already seeded"
    logger.info("fleet db %s %s: %s", target.name, action, counts)
    return counts
