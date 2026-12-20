import sqlite3
from typing import Any

from src.bootstrap import ensure_fleet_db
from src.db import connect, fleet_db_path
from src.fleet_seed import FLEET_NOW
from src.queries import run

GRADES = ("SLA_OK", "SLA_WARN", "SLA_BREACH", "SLA_CRITICAL")
FLEET_CHART_HEIGHT = 220
SYNTHETIC_CAPTION = "Synthetic fleet (scripts/seed_fleet.py)"


def open_fleet() -> sqlite3.Connection:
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


def _names(conn: sqlite3.Connection) -> dict[int, str]:
    return {row["id"]: row["name"] for row in run(conn, "agent_names")}


def slowest_agents(conn: sqlite3.Connection) -> dict[str, list]:
    names = _names(conn)
    rows = run(conn, "slowest_10")
    return {
        "Agent": [names[r["agent_id"]] for r in rows],
        "Runs": [int(r["n_runs"]) for r in rows],
        "Avg run_time_s": [float(r["avg_run_time_s"]) for r in rows],
    }


def queued_tasks(
    conn: sqlite3.Connection,
    now: str = FLEET_NOW,
) -> dict[str, list]:
    names = _names(conn)
    rows = run(conn, "queued_over_5_min", now=now)
    return {
        "Task": [int(r["id"]) for r in rows],
        "Agent": [names[r["agent_id"]] for r in rows],
        "Urgency": [int(r["urgency"]) for r in rows],
        "Name": [r["name"] for r in rows],
        "Created (UTC)": [r["created_at"] for r in rows],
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
