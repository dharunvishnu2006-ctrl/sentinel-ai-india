"""Reports, read from the replica only (v2 B5).

DATABASE_URL_REPORTS names the replica. If it is unset, down or
really a primary, ReplicaUnavailable says so. Nothing here ever
opens DATABASE_URL: a slow report must not reach the primary.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from src.db import to_db_time
from src.pg import (
    REPORTS_ENV,
    PgConfigError,
    pg_configured,
    reports_engine,
    require_url,
)
from src.queries import run

STAGES = (
    ("Created", "created"),
    ("Started", "started"),
    ("Finished", "finished"),
    ("Finished within SLA", "within_sla"),
)
NOT_USED = "The primary was not used instead."


class ReplicaUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Reports:
    last_change: str | None
    receiving: bool
    regions: dict[str, list]
    agents: dict[str, dict[str, list]]
    funnel: dict[str, list]
    failed: int
    cohorts: dict[str, list]


def open_reports() -> Connection:
    # Return a replica connection, or explain.
    if not pg_configured(REPORTS_ENV):
        raise ReplicaUnavailable(
            f"No reports database: {REPORTS_ENV} is not set. {NOT_USED}"
        )
    try:
        conn = reports_engine(require_url(REPORTS_ENV)).connect()
    except PgConfigError as error:
        raise ReplicaUnavailable(f"{error}. {NOT_USED}") from None
    except SQLAlchemyError:
        # Never show the driver's text: it names hosts.
        raise ReplicaUnavailable(
            f"The reports replica is down or unreachable. {NOT_USED}"
        ) from None
    try:
        in_recovery = run(conn, "pg_replica_state")[0]["in_recovery"]
    except SQLAlchemyError:
        conn.close()
        raise ReplicaUnavailable(
            f"The reports replica stopped answering. {NOT_USED}"
        ) from None
    if not in_recovery:
        conn.close()
        raise ReplicaUnavailable(
            f"{REPORTS_ENV} points at a primary, not a replica. "
            "Reports are off until it is corrected."
        )
    return conn


def percent(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _shown(value: Any) -> float | None:
    # Keep "no data" apart from zero.
    return None if value is None else float(value)


def _totals(
    rows: list[Any],
    label: str,
    names: list[str],
) -> dict[str, list]:
    return {
        label: names,
        "Tasks": [int(r["n_tasks"]) for r in rows],
        "Finished": [int(r["n_finished"]) for r in rows],
        "Failed": [int(r["n_failed"]) for r in rows],
        "SLA breaches": [int(r["n_breaches"]) for r in rows],
        "Avg lead_time_s": [_shown(r["avg_lead_time_s"]) for r in rows],
    }


def rollup(
    conn: Connection,
) -> tuple[dict[str, list], dict[str, dict[str, list]]]:
    # Split one ROLLUP into two views.
    rows = run(conn, "pg_report_rollup")
    top = [r for r in rows if r["level"] != "agent"]
    labels = [r["region"] or "Whole fleet" for r in top]
    by_region: dict[str, list[Any]] = {}
    for row in rows:
        if row["level"] == "agent":
            by_region.setdefault(row["region"], []).append(row)
    agents = {
        region: _totals(
            found,
            "Agent",
            [r["name"] or "(unassigned)" for r in found],
        )
        for region, found in by_region.items()
    }
    return _totals(top, "Region", labels), agents


def funnel(conn: Connection) -> tuple[dict[str, list], int]:
    # Compare each stage with the last.
    row = run(conn, "pg_report_funnel")[0]
    counts = [int(row[key]) for _, key in STAGES]
    before = [counts[0], *counts[:-1]]
    lost = [b - n for b, n in zip(before, counts)]
    table: dict[str, list] = {
        "Stage": [label for label, _ in STAGES],
        "Tasks": counts,
        "Lost at this stage": lost,
        "Lost (%)": [percent(x, b) for x, b in zip(lost, before)],
    }
    return table, int(row["failed"])


def cohorts(conn: Connection) -> dict[str, list]:
    rows = run(conn, "pg_report_cohorts")
    weeks: list[date] = [r["joined_week"] for r in rows]
    return {
        "Joined in week of": [w.isoformat() for w in weeks],
        "Agents": [int(r["n_agents"]) for r in rows],
        "Tasks": [int(r["n_tasks"]) for r in rows],
        "Tasks per agent": [float(r["tasks_per_agent"]) for r in rows],
        "Failed (%)": [_shown(r["failed_pct"]) for r in rows],
        "SLA breaches (%)": [_shown(r["breach_pct"]) for r in rows],
        "Avg run_time_s": [_shown(r["avg_run_time_s"]) for r in rows],
    }


def load_reports() -> Reports:
    # Read every report in one visit.
    with closing(open_reports()) as conn:
        try:
            state = run(conn, "pg_replica_state")[0]
            regions, agents = rollup(conn)
            stages, failed = funnel(conn)
            joined = cohorts(conn)
        except SQLAlchemyError:
            raise ReplicaUnavailable(
                f"The reports replica failed during a report. {NOT_USED}"
            ) from None
    last = state["last_change_at"]
    return Reports(
        last_change=to_db_time(last) if last else None,
        receiving=bool(state["receiving"]),
        regions=regions,
        agents=agents,
        funnel=stages,
        failed=failed,
        cohorts=joined,
    )
