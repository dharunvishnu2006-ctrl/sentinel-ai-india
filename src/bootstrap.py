import logging
import sqlite3
from pathlib import Path

from src.db import connect, fleet_db_path, migrate
from src.fleet_seed import FLEET_SEED_VERSION, seed
from src.queries import run

COUNT_QUERIES = {
    "agents": "count_agents",
    "tasks": "count_tasks",
    "events": "count_events",
    "incidents": "count_incidents",
    "routing_log": "count_routing_log",
    "agent_status_history": "count_status_history",
    "heartbeats": "count_heartbeats",
}
# Delete children before their parents.
CLEAR_QUERIES = (
    "clear_routing_log",
    "clear_tasks",
    "clear_incidents",
    "clear_events",
    "clear_status_history",
    "clear_heartbeats",
    "clear_agents",
)
# B1 files carry no version row.
B1_SEED_VERSION = 1

logger = logging.getLogger("sentinel.bootstrap")


def fleet_counts(conn: sqlite3.Connection) -> dict[str, int]:
    found = {}
    for table, query in COUNT_QUERIES.items():
        found[table] = int(run(conn, query)[0]["n"])
    return found


def stored_seed_version(conn: sqlite3.Connection) -> int | None:
    # Read version; None means empty.
    rows = run(conn, "get_seed_version")
    if rows:
        return int(rows[0]["value"])
    if run(conn, "count_agents")[0]["n"] > 0:
        return B1_SEED_VERSION
    return None


def rebuild_fts(conn: sqlite3.Connection) -> None:
    # Refill notes index; triggers wait for B5.
    with conn:
        run(conn, "rebuild_notes_fts")


def rebuild_fleet(conn: sqlite3.Connection, size: str) -> None:
    # Clear and reseed in one transaction.
    with conn:
        for query in CLEAR_QUERIES:
            run(conn, query)
        seed(conn, size=size)


def ensure_fleet_db(
    path: str | Path | None = None, size: str = "standard"
) -> dict[str, int]:
    # Migrate, seed once, rebuild on change.
    target = Path(path) if path else fleet_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    migrate(target)
    conn = connect(target)
    try:
        stored = stored_seed_version(conn)
        if stored is None:
            with conn:
                seed(conn, size=size)
            action = "seeded"
        elif stored != FLEET_SEED_VERSION:
            rebuild_fleet(conn, size)
            action = "rebuilt"
            logger.info(
                "fleet db %s rebuilt: seed version %s -> %s",
                target.name,
                stored,
                FLEET_SEED_VERSION,
            )
        else:
            action = "already seeded"
            rebuild_fts(conn)
        counts = fleet_counts(conn)
    finally:
        conn.close()
    logger.info("fleet db %s %s: %s", target.name, action, counts)
    return counts
