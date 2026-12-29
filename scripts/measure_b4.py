"""Measure v2 B4 Part B on the large PostgreSQL fleet.

Target: DATABASE_URL_LARGE (.env). Only the database name is
printed, never the URL. Run scripts/migrate_to_pg.py with
--target-env DATABASE_URL_LARGE first.

Re-runnable: candidates (b4_try_*) are created and dropped one
at a time; scratch tables are TEMP or dropped. No candidate won
on the large fleet, so there is no revision 0003: a run that
finds a winner says so, and the decision goes back to the owner.
Times are medians of EXPLAIN (ANALYZE, BUFFERS) Execution Time
unless a line says wall clock. Copy the numbers into
docs/design.md by hand.
"""

import re
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import Connection, Engine, text  # noqa: E402

from src.fleet_seed import FLEET_NOW  # noqa: E402
from src.pg import (  # noqa: E402
    LARGE_ENV,
    POOL_SIZE,
    MAX_OVERFLOW,
    db_name,
    make_pg_engine,
    migrate_pg,
    require_url,
)
from src.queries import POSTGRESQL, load, run  # noqa: E402

REPEATS = 7
INSERT_REPEATS = 5
# Win: 20% faster, never 25% slower.
WIN_RATIO = 0.80
LOSS_RATIO = 1.25
TARGETS_SLOWEST = 3
LEADERBOARD = "leaderboard"
INSERT_ROWS = 10_000
GIN_ROWS = 100_000
GIN_CAP = '["triage"]'
POOL_QUERIES = 50
WRITERS = 2
WRITES_EACH = 1_000
SQLITE_TIMEOUT_S = 5.0
CHECK_AGENT = 5
# One day, for the created_at-only query.
DAY_START = "2026-11-10 00:00:00+00"
DAY_STOP = "2026-11-11 00:00:00+00"
# Every query the Fleet and Insights pages run.
DASHBOARD: tuple[tuple[str, dict[str, Any]], ...] = (
    ("active_agents", {}),
    ("sla_grade_counts", {}),
    ("breaches_by_hour", {}),
    ("slowest_10_named", {}),
    ("queued_over_5_min_named", {"now": FLEET_NOW}),
    ("notes_fts", {"q": "failing", "limit": 20}),
    ("idle_agents", {}),
    ("agent_names", {}),
    ("delegation_chain", {"agent_id": CHECK_AGENT}),
    ("supervisor_of", {"agent_id": CHECK_AGENT}),
    ("leaderboard", {}),
    ("moving_avg_7", {"agent_id": CHECK_AGENT}),
    ("degrading_agents", {}),
    ("agents_with_min_runs", {"min_runs": 4}),
)
PARAMS = dict(DASHBOARD)
# Candidate key -> index name while tried.
CANDIDATES = {
    "agent_cover": "b4_try_agent_cover",
    "agent_finished": "b4_try_agent_finished",
    "finished_cover": "b4_try_finished_cover",
    "agent_created": "b4_try_agent_created",
}
# Candidate key -> same index on the insert copy.
INSERT_INDEXES = {key: f"pg_b4_ins_index_{key}" for key in CANDIDATES}
BASE_INSERT_INDEXES = (
    "pg_b4_ins_index_agent",
    "pg_b4_ins_index_created",
    "pg_b4_ins_index_status",
)
EXEC_TIME = re.compile(r"Execution Time: ([\d.]+) ms")
NODE = re.compile(
    r"((?:Parallel )?(?:Seq Scan|Index Only Scan|Index Scan"
    r"|Bitmap Index Scan|Bitmap Heap Scan)"
    r"(?: using \w+)? on \w+|Incremental Sort|Sort(?= )|HashAggregate"
    r"|GroupAggregate)"
)
ESTIMATE = re.compile(r"rows=(\d+) width=\d+\) \(actual [^)]*rows=(\d+)")
HEAP_FETCHES = re.compile(r"Heap Fetches: (\d+)")


# --- Helpers ----------------------------------------------------------


def pg(name: str) -> str:
    return load(name, POSTGRESQL)


def explain(conn: Connection, name: str, **params: Any) -> list[str]:
    # Join stored prefix to stored query.
    sql = pg("pg_explain_analyze") + "\n" + pg(name)
    return [r[0] for r in conn.execute(text(sql), params)]


def plan_of(conn: Connection, name: str, **params: Any) -> list[str]:
    # Run a stored EXPLAIN query.
    return [r["QUERY PLAN"] for r in run(conn, name, **params)]


def exec_ms(lines: list[str]) -> float:
    for line in reversed(lines):
        found = EXEC_TIME.search(line)
        if found:
            return float(found.group(1))
    raise SystemExit("no Execution Time in plan")


def median_plan(job: Callable[[], list[str]], repeats: int = REPEATS):
    # Keep the plan of the median run.
    runs = sorted((exec_ms(p), p) for p in (job() for _ in range(repeats)))
    return runs[len(runs) // 2]


def wall_ms(job: Callable[[], Any], repeats: int) -> float:
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        job()
        times.append((time.perf_counter() - started) * 1000)
    return statistics.median(times)


def nodes(lines: list[str]) -> list[str]:
    # List scans, sorts and aggregates.
    found: list[str] = []
    for line in lines:
        # Plan steps carry a cost estimate.
        match = NODE.search(line) if "(cost=" in line else None
        if match:
            found.append(match.group(1))
    return found


def shape(lines: list[str]) -> str:
    seen = nodes(lines)
    fetches = [m.group(1) for m in map(HEAP_FETCHES.search, lines) if m]
    extra = f"; heap fetches {', '.join(fetches)}" if fetches else ""
    return "; ".join(seen) + extra


def show_plan(lines: list[str]) -> None:
    for line in lines:
        print(f"      {line}")


def section(title: str) -> None:
    print()
    print(f"=== {title} ===")


def query_ms(conn: Connection, name: str) -> tuple[float, list[str]]:
    return median_plan(lambda: explain(conn, name, **PARAMS[name]))


def vacuum_fleet(conn: Connection) -> float:
    started = time.perf_counter()
    for name in (
        "pg_vacuum_analyze_tasks",
        "pg_vacuum_analyze_agents",
        "pg_vacuum_analyze_task_logs",
    ):
        run(conn, name)
    return (time.perf_counter() - started) * 1000


# --- 1. Baseline ------------------------------------------------------


def baseline(conn: Connection) -> tuple[list[str], dict[str, float]]:
    section("1. Baseline: every dashboard query")
    print(f"Median of {REPEATS} EXPLAIN (ANALYZE, BUFFERS) runs")
    times: dict[str, float] = {}
    plans: dict[str, list[str]] = {}
    for name, _ in DASHBOARD:
        times[name], plans[name] = query_ms(conn, name)
    ranked = sorted(times, key=lambda n: times[n], reverse=True)
    for name in ranked:
        print(f"  {name:<26}{times[name]:9.2f} ms  {shape(plans[name])}")
    targets = ranked[:TARGETS_SLOWEST]
    if LEADERBOARD not in targets:
        targets.append(LEADERBOARD)
    print(f"Targets: the {TARGETS_SLOWEST} slowest + {LEADERBOARD}:")
    for name in targets:
        print(f"  {name}: {times[name]:.2f} ms")
        show_plan(plans[name])
    return targets, times


# --- 2. Candidate indexes, one at a time ------------------------------


def forced(conn: Connection, name: str) -> str:
    # Time it with seq scans off.
    run(conn, "pg_b4_seqscan_off")
    try:
        ms, lines = query_ms(conn, name)
    finally:
        run(conn, "pg_b4_seqscan_reset")
    scans = [n for n in nodes(lines) if "Scan" in n]
    return f"; forced {ms:.2f} ms via {', '.join(scans)}"


def try_candidates(
    conn: Connection,
    targets: list[str],
    before: dict[str, float],
) -> list[str]:
    section("2. Candidate indexes, one at a time")
    print(
        f"Win: a target that uses it {100 * (1 - WIN_RATIO):.0f}% faster,"
        f" none {100 * (LOSS_RATIO - 1):.0f}% slower"
    )
    print("'forced' = enable_seqscan off for that query only:")
    print("a diagnostic of the planner's choice, never a win")
    winners: list[str] = []
    for key, index in CANDIDATES.items():
        run(conn, f"pg_b4_try_create_{key}")
        run(conn, "pg_analyze_tasks")
        size = run(conn, "pg_index_size", index_name=index)[0]["bytes"]
        print(f"  {index} ({size / 1024 / 1024:.1f} MiB)")
        ratios, gains = [], []
        for name in targets:
            ms, lines = query_ms(conn, name)
            ratio = ms / before[name]
            ratios.append(ratio)
            used = index in "\n".join(lines)
            if used:
                gains.append(ratio)
            note = "uses it" if used else "not used" + forced(conn, name)
            print(
                f"    {name:<24}{before[name]:8.2f} -> {ms:8.2f} ms"
                f"  x{ratio:.2f}  {note}"
            )
        run(conn, f"pg_b4_try_drop_{key}")
        won = bool(gains) and min(gains) <= WIN_RATIO
        won = won and max(ratios) < LOSS_RATIO
        print(f"    -> {'WIN' if won else 'no win'}")
        if won:
            winners.append(key)
    run(conn, "pg_analyze_tasks")
    return winners


# --- 3. Verdict -------------------------------------------------------


def verdict(winners: list[str]) -> None:
    section("3. Verdict")
    if not winners:
        print("No candidate won: no revision 0003, tasks keeps")
        print("the 0001 indexes. Every candidate above was dropped.")
        return
    names = ", ".join(CANDIDATES[k] for k in winners)
    print(f"WINNERS: {names}")
    print("No revision 0003 holds them: decide before adding one.")


# --- 4. Composite (agent_id, created_at) ------------------------------


def composite(conn: Connection) -> None:
    section("4. Composite index (agent_id, created_at), TEMP copy")
    print("PostgreSQL 17 has no skip scan; the copy has only this index")
    run(conn, "pg_b4_comp_create")
    run(conn, "pg_b4_comp_index")
    run(conn, "pg_b4_comp_analyze")
    ms, lines = median_plan(
        lambda: plan_of(conn, "pg_b4_comp_by_agent", agent_id=CHECK_AGENT)
    )
    print(f"  agent_id = {CHECK_AGENT}: {ms:.2f} ms  {shape(lines)}")
    show_plan(lines)
    ms, lines = median_plan(
        lambda: plan_of(conn, "pg_b4_comp_by_created", start=DAY_START, stop=DAY_STOP)
    )
    print(f"  created_at, one day alone: {ms:.2f} ms  {shape(lines)}")
    show_plan(lines)
    run(conn, "pg_b4_comp_drop")


# --- 5. Inserts with and without the new indexes ----------------------


def inserts(conn: Connection, winners: list[str]) -> None:
    section(f"5. {INSERT_ROWS:,} inserts, TEMP copy of tasks")
    print(f"One INSERT ... SELECT; wall clock, median of {INSERT_REPEATS}")
    missing = [k for k in winners if k not in INSERT_INDEXES]
    if missing:
        raise SystemExit(f"no insert index for {missing}")
    run(conn, "pg_b4_ins_drop")
    run(conn, "pg_b4_ins_create")
    for name in BASE_INSERT_INDEXES:
        run(conn, name)

    def one_round() -> None:
        run(conn, "pg_b4_ins_empty")
        run(conn, "pg_b4_ins_rows", n=INSERT_ROWS)

    without = wall_ms(one_round, INSERT_REPEATS)
    base = len(BASE_INSERT_INDEXES)
    print(f"  {f'0001 indexes only ({base})':<26}{without:8.2f} ms")
    for label, keys in (
        ("+ winners", winners),
        ("+ all 4 candidates", list(CANDIDATES)),
    ):
        if not keys:
            print(f"  {label}: none to add")
            continue
        run(conn, "pg_b4_ins_drop_new")
        for key in keys:
            run(conn, INSERT_INDEXES[key])
        ms = wall_ms(one_round, INSERT_REPEATS)
        total = f"{label} ({base + len(keys)})"
        print(f"  {total:<26}{ms:8.2f} ms  x{ms / without:.2f}")
    run(conn, "pg_b4_ins_drop")


# --- 6. JSONB and GIN -------------------------------------------------


def gin(conn: Connection) -> None:
    section("6. JSONB containment and GIN")
    print(f"Query: capabilities @> '{GIN_CAP}'")
    run(conn, "pg_b4_gin_drop_small")
    run(conn, "pg_b4_gin_small_create")
    run(conn, "pg_b4_gin_small_index")
    run(conn, "pg_b4_gin_small_analyze")
    ms, lines = median_plan(
        lambda: plan_of(conn, "pg_b4_gin_small_explain", cap=GIN_CAP)
    )
    print(f"  206 agents, GIN present: {ms:.3f} ms  {shape(lines)}")
    print("  206 agents fit in a few pages, so PostgreSQL rightly")
    print("  prefers a Seq Scan even with a GIN index.")
    run(conn, "pg_b4_gin_drop_big")
    run(conn, "pg_b4_gin_big_create")
    run(conn, "pg_b4_gin_big_fill", rows=GIN_ROWS)
    run(conn, "pg_b4_gin_big_analyze")
    ms_seq, lines = median_plan(
        lambda: plan_of(conn, "pg_b4_gin_big_explain", cap=GIN_CAP)
    )
    print(f"  {GIN_ROWS:,} rows, no GIN:  {ms_seq:8.2f} ms  {shape(lines)}")
    started = time.perf_counter()
    run(conn, "pg_b4_gin_big_index")
    build_ms = (time.perf_counter() - started) * 1000
    run(conn, "pg_b4_gin_big_analyze")
    ms_gin, lines = median_plan(
        lambda: plan_of(conn, "pg_b4_gin_big_explain", cap=GIN_CAP)
    )
    print(f"  {GIN_ROWS:,} rows, GIN:     {ms_gin:8.2f} ms  {shape(lines)}")
    print(f"  GIN build {build_ms:.0f} ms; speed-up x{ms_seq / ms_gin:.1f}")
    show_plan(lines)
    run(conn, "pg_b4_gin_drop_small")
    run(conn, "pg_b4_gin_drop_big")


# --- 7. Connection pool -----------------------------------------------


def pool(url: str) -> None:
    section(f"8. Pool off and on, {POOL_QUERIES} dashboard queries")
    print("Each query opens and closes a connection; wall clock")
    names = [DASHBOARD[i % len(DASHBOARD)] for i in range(POOL_QUERIES)]
    modes = (("pool off (NullPool)", False), ("pool on", True))
    for label, pooled in modes:
        engine = make_pg_engine(url, pool=pooled)
        try:
            started = time.perf_counter()
            for name, params in names:
                with engine.connect() as conn:
                    run(conn, name, **params)
            ms = (time.perf_counter() - started) * 1000
        finally:
            engine.dispose()
        each = ms / POOL_QUERIES
        print(f"  {label:<20}{ms:9.1f} ms  {each:6.2f} ms each")
    print(f"  pool_size={POOL_SIZE}, max_overflow={MAX_OVERFLOW}")


# --- 8. VACUUM ANALYZE ------------------------------------------------


def vacuum(conn: Connection) -> None:
    section("7. VACUUM ANALYZE, before and after (TEMP copy)")
    print("Autovacuum skips TEMP tables: 'before' has no statistics")
    print("and no visibility map, so the heap must be read even")
    print(f"though the index holds every column. Agent {CHECK_AGENT}.")
    run(conn, "pg_b4_vac_drop")
    run(conn, "pg_b4_vac_create")
    run(conn, "pg_b4_vac_index")
    for label in ("before", "after"):
        if label == "after":
            started = time.perf_counter()
            run(conn, "pg_b4_vac_run")
            took = (time.perf_counter() - started) * 1000
            print(f"  VACUUM ANALYZE took {took:.0f} ms")
        ms, lines = median_plan(
            lambda: plan_of(conn, "pg_b4_vac_explain", agent_id=CHECK_AGENT)
        )
        scan = next(line for line in lines if "Scan" in line)
        estimate = ESTIMATE.search(scan)
        guess = (
            f"scan estimate {estimate.group(1)}" f" rows, actual {estimate.group(2)}"
            if estimate
            else "no estimate"
        )
        print(f"  {label:<7}{ms:8.2f} ms  {guess}")
        print(f"  {'':<7}{shape(lines)}")
    run(conn, "pg_b4_vac_drop")
    took = vacuum_fleet(conn)
    print(f"  VACUUM ANALYZE of tasks, agents, task_logs: {took:.0f} ms")


# --- 9. Two writers ---------------------------------------------------


def write_many(job: Callable[[int], int]) -> tuple[float, list[int]]:
    # Run writers in threads; count errors.
    errors = [0] * WRITERS
    threads = [
        threading.Thread(target=lambda w=w: errors.__setitem__(w, job(w)))
        for w in range(WRITERS)
    ]
    started = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return (time.perf_counter() - started) * 1000, errors


def sqlite_writer(
    path: Path,
    messages: list[str],
) -> Callable[[int], int]:
    def job(writer: int) -> int:
        failed = 0
        conn = sqlite3.connect(str(path), timeout=SQLITE_TIMEOUT_S)
        with closing(conn):
            for n in range(WRITES_EACH):
                try:
                    run(conn, "writers_insert", writer=writer, n=n)
                    conn.commit()
                except sqlite3.OperationalError as error:
                    conn.rollback()
                    messages.append(str(error))
                    failed += 1
        return failed

    return job


def pg_writer(engine: Engine) -> Callable[[int], int]:
    def job(writer: int) -> int:
        with engine.connect() as conn:
            for n in range(WRITES_EACH):
                run(conn, "writers_insert", writer=writer, n=n)
                conn.commit()
        return 0

    return job


def writers(url: str) -> None:
    section(f"9. Two writers x {WRITES_EACH:,} inserts, one commit each")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "writers.db"
        with closing(sqlite3.connect(str(path))) as conn:
            run(conn, "writers_drop")
            run(conn, "writers_create")
            conn.commit()
        messages: list[str] = []
        ms, errors = write_many(sqlite_writer(path, messages))
        with closing(sqlite3.connect(str(path))) as conn:
            counts = [r[1] for r in run(conn, "writers_count")]
        mode = f"rollback journal, timeout {SQLITE_TIMEOUT_S:.0f} s"
        print(
            f"  SQLite ({mode}):" f" {ms:8.1f} ms, rows {counts}, failed {sum(errors)}"
        )
        for text_ in sorted(set(messages)):
            print(f"    {messages.count(text_)} x {text_}")
    engine = make_pg_engine(url)
    try:
        with engine.begin() as conn:
            run(conn, "writers_drop")
            run(conn, "writers_create")
        ms, errors = write_many(pg_writer(engine))
        with engine.begin() as conn:
            counts = [r["n"] for r in run(conn, "writers_count")]
            run(conn, "writers_drop")
    finally:
        engine.dispose()
    print(
        f"  PostgreSQL (row locks):{'':<14}"
        f" {ms:8.1f} ms, rows {counts}, failed {sum(errors)}"
    )


# --- Main -------------------------------------------------------------


def main() -> int:
    load_dotenv(ROOT / ".env")
    url = require_url(LARGE_ENV)
    print(f"Database: {db_name(url)} via {LARGE_ENV}")
    migrate_pg(url)
    engine = make_pg_engine(url, pool=False)
    try:
        with engine.connect() as raw:
            conn = raw.execution_options(isolation_level="AUTOCOMMIT")
            role = run(conn, "pg_current_role")[0]
            version = run(conn, "pg_server_version")[0]["version"]
            tasks = run(conn, "count_tasks")[0]["n"]
            revision = run(conn, "pg_alembic_revision")[0]["version_num"]
            print(
                f"Role {role['role_name']}, superuser"
                f" {role['is_superuser']}; PostgreSQL {version}"
            )
            print(f"Revision {revision}; tasks {tasks:,}")
            if tasks == 0:
                raise SystemExit("empty: run scripts/migrate_to_pg.py")
            for key in CANDIDATES:
                run(conn, f"pg_b4_try_drop_{key}")
            print(f"VACUUM ANALYZE first: {vacuum_fleet(conn):.0f} ms")
            targets, before = baseline(conn)
            winners = try_candidates(conn, targets, before)
            verdict(winners)
            composite(conn)
            inserts(conn, winners)
            gin(conn)
            vacuum(conn)
        pool(url)
        writers(url)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
