import sqlite3
from typing import Any

from src.bootstrap import ensure_fleet_db
from src.db import connect, execute, fleet_db_path, to_db_time
from src.fleet_seed import FLEET_NOW
from src.pg import env_engine, pg_configured
from src.queries import run

GRADES = ("SLA_OK", "SLA_WARN", "SLA_BREACH", "SLA_CRITICAL")
FLEET_CHART_HEIGHT = 220
SYNTHETIC_CAPTION = "Synthetic fleet (scripts/seed_fleet.py)"
SEARCH_DEFAULT = "failing"
SEARCH_LIMIT = 20
# Name each database and its rank.
DB_LABELS = {
    "sqlite": {"db": "SQLite", "rank": "bm25"},
    "postgresql": {"db": "PostgreSQL", "rank": "ts_rank"},
}


def db_labels() -> dict[str, str]:
    # Match the database open_fleet picks.
    return DB_LABELS["postgresql" if pg_configured() else "sqlite"]


def open_fleet() -> Any:
    # PostgreSQL when DATABASE_URL is set.
    if pg_configured():
        return env_engine().connect()
    # Build first if the file is missing.
    path = fleet_db_path()
    if not path.exists():
        ensure_fleet_db(path)
    return connect(path)


def sla_cards(conn: sqlite3.Connection) -> dict[str, Any]:
    # Count finished tasks per grade.
    counts = {grade: 0 for grade in GRADES}
    for row in run(conn, "sla_grade_counts"):
        counts[row["sla_grade"]] = int(row["n_tasks"])

    finished = sum(counts.values())
    breaches = counts["SLA_BREACH"] + counts["SLA_CRITICAL"]
    rate = round(100 * breaches / finished, 2) if finished else 0.0

    return {
        **counts,
        "finished": finished,
        "breach_rate_pct": rate,
        "active_agents": len(run(conn, "active_agents")),
    }


def slowest_agents(conn: sqlite3.Connection) -> dict[str, list]:
    # Join agent names in SQL.
    rows = run(conn, "slowest_10_named")
    return {
        "Agent": [r["name"] for r in rows],
        "Runs": [int(r["n_runs"]) for r in rows],
        "Avg run_time_s": [float(r["avg_run_time_s"]) for r in rows],
    }


def queued_tasks(
    conn: sqlite3.Connection,
    now: str = FLEET_NOW,
) -> dict[str, list]:
    rows = run(conn, "queued_over_5_min_named", now=now)
    return {
        "Task": [int(r["id"]) for r in rows],
        "Agent": [r["name"] for r in rows],
        "Urgency": [int(r["urgency"]) for r in rows],
        "Name": [r["task_name"] for r in rows],
        "Created (UTC)": [to_db_time(r["created_at"]) for r in rows],
        "Queued (s)": [int(r["queued_s"]) for r in rows],
    }


def breaches_by_hour(conn: sqlite3.Connection) -> dict[str, list]:
    # Fill quiet hours with zero.
    rows = run(conn, "breaches_by_hour")
    found = {int(r["hour"]): int(r["breaches"]) for r in rows}
    hours = list(range(24))
    return {
        "Hour (UTC)": hours,
        "Breaches": [found.get(h, 0) for h in hours],
    }


def fts_phrase(text: str) -> str:
    # Quote each word for FTS5 MATCH.
    words = text.split()
    return " ".join('"' + w.replace('"', '""') + '"' for w in words)


def search_notes(
    conn: Any,
    text: str,
    limit: int = SEARCH_LIMIT,
) -> dict[str, list]:
    # Rank by bm25, or ts_rank on PostgreSQL.
    if not text.split():
        rows: Any = []
    elif isinstance(conn, sqlite3.Connection):
        rows = execute(conn, "notes_fts", fts_phrase(text), limit)
    else:
        rows = run(conn, "notes_fts", q=text, limit=limit)
    return {
        "Incident": [int(r["id"]) for r in rows],
        "Agent": [r["agent"] for r in rows],
        "Opened (UTC)": [to_db_time(r["opened_at"]) for r in rows],
        "Severity": [int(r["severity"]) for r in rows],
        "Notes": [r["notes"] for r in rows],
    }
