"""Time B2 joins, CTEs, chains and ranking (median of many runs)."""

import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.db import connect, fleet_db_path  # noqa: E402
from src.insights_data import chain_python_loop  # noqa: E402
from src.queries import run  # noqa: E402

LARGE_DB = ROOT / "data" / "sentinel_large.db"
REPEATS = 20
TENTH = Decimal("0.1")


def median_ms(job: Callable[[], Any]) -> tuple[float, Any]:
    # Time many runs, keep the median.
    timings = []
    result = None
    for _ in range(REPEATS):
        started = time.perf_counter()
        result = job()
        timings.append((time.perf_counter() - started) * 1000)
    return statistics.median(timings), result


def line(label: str, ms: float, note: str = "") -> None:
    print(f"  {label:<26}{ms:9.2f} ms  {note}")


def join_counts(conn: sqlite3.Connection, title: str) -> None:
    # Show INNER vs LEFT row counts.
    inner_ms, inner = median_ms(lambda: run(conn, "count_agents_inner_tasks")[0]["n"])
    left_ms, left = median_ms(lambda: run(conn, "count_agents_left_tasks")[0]["n"])
    idle = len(run(conn, "idle_agents"))
    print(f"{title}: agents JOIN tasks")
    line("INNER JOIN rows", inner_ms, f"{inner:,}")
    line("LEFT JOIN rows", left_ms, f"{left:,}")
    print(f"  difference {left - inner}, idle agents {idle}")
    if left - inner != idle:
        raise SystemExit("LEFT - INNER is not the idle count")


def slower_than_fleet(conn: sqlite3.Connection) -> None:
    # Compare correlated, JOIN and CTE forms.
    print("Agents slower than the fleet average")
    found = []
    for name in (
        "slower_than_fleet_correlated",
        "slower_than_fleet_join",
        "slower_than_fleet_cte",
    ):
        ms, rows = median_ms(lambda: run(conn, name))
        ids = [r["agent_id"] for r in rows]
        found.append(ids)
        line(name.removeprefix("slower_than_fleet_"), ms, f"{len(ids)}")
    if not found[0] == found[1] == found[2]:
        raise SystemExit("slower-than-fleet forms disagree")


def chains(conn: sqlite3.Connection) -> None:
    # Walk every agent's chain both ways.
    ids = [r["id"] for r in run(conn, "agent_names")]

    def one_chain(agent_id: int) -> list[int]:
        rows = run(conn, "delegation_chain", agent_id=agent_id)
        return [r["agent_id"] for r in rows]

    def recursive() -> list[list[int]]:
        return [one_chain(i) for i in ids]

    def loop() -> list[list[int]]:
        return [chain_python_loop(conn, i) for i in ids]

    sql_ms, sql_chains = median_ms(recursive)
    py_ms, py_chains = median_ms(loop)
    if sql_chains != py_chains:
        raise SystemExit("chains disagree")
    levels = sum(len(c) for c in sql_chains)
    print(f"Delegation chains for all {len(ids)} agents ({levels} rows)")
    line("recursive CTE", sql_ms, f"{len(ids)} queries")
    line("Python loop", py_ms, f"{levels} queries")
    print(f"  ratio {py_ms / sql_ms:.1f}x")


def python_places(conn: sqlite3.Connection) -> dict[int, int]:
    # Fetch all runs, average, sort.
    sums: dict[int, int] = defaultdict(int)
    counts: dict[int, int] = defaultdict(int)
    for r in run(conn, "finished_run_times"):
        sums[r["agent_id"]] += r["run_time_s"]
        counts[r["agent_id"]] += 1
    # Round half up, exact; float ROUND may not.
    avg = {
        a: (Decimal(sums[a]) / counts[a]).quantize(TENTH, ROUND_HALF_UP) for a in sums
    }
    places: dict[int, int] = {}
    place, last = 0, Decimal(-1)
    for agent_id in sorted(avg, key=lambda a: (avg[a], a)):
        if avg[agent_id] != last:
            place, last = place + 1, avg[agent_id]
        places[agent_id] = place
    return places


def ranking(conn: sqlite3.Connection) -> None:
    # Compare SQL DENSE_RANK with Python sort.
    def sql_places() -> dict[int, int]:
        rows = run(conn, "leaderboard")
        return {r["agent_id"]: r["place"] for r in rows}

    sql_ms, sql = median_ms(sql_places)
    py_ms, py = median_ms(lambda: python_places(conn))
    runs = len(run(conn, "finished_run_times"))
    differ = sum(1 for a in sql if sql[a] != py.get(a))
    tied = len(sql) - len(set(sql.values()))
    print(f"Leaderboard on {runs:,} finished runs, {len(sql)} agents")
    line("SQL DENSE_RANK", sql_ms)
    line("fetch + Python sort", py_ms)
    print(f"  ratio {py_ms / sql_ms:.1f}x, agents in a tie {tied}")
    print(f"  places that differ: {differ}")
    if differ:
        raise SystemExit("rankings disagree")


def main() -> int:
    standard = fleet_db_path()
    ensure_fleet_db(standard)
    ensure_fleet_db(LARGE_DB, size="large")
    print(f"Median of {REPEATS} runs each\n")
    with closing(connect(standard)) as conn:
        join_counts(conn, "Standard fleet")
    print()
    with closing(connect(LARGE_DB)) as conn:
        join_counts(conn, "Large fleet")
        print()
        slower_than_fleet(conn)
        print()
        chains(conn)
        print()
        ranking(conn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
