"""Measure v2 B5 on the large PostgreSQL fleet.

1. Replica lag: commit on the primary, time the replay.
2. 100 assignments with no report running, with reports running
   on the primary, then with reports running on the replica.

Primary: DATABASE_URL_LARGE. Replica: DATABASE_URL_REPORTS with the
database name swapped for the large one (a replica copies every
database). Without a replica those parts are reported as NOT
MEASURED and the exit code is 1. Only names are printed, never
a URL. The script's own tasks and events are removed at the end.
Copy the numbers into docs/design.md by hand.
"""

import os
import random
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import Engine, make_url  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from src.assignment import assign_task  # noqa: E402
from src.fleet_seed import FLEET_NOW, N_AGENTS, SEED  # noqa: E402
from src.pg import (  # noqa: E402
    LARGE_ENV,
    REPORTS_ENV,
    REPORTS_TIMEOUT_S,
    db_name,
    make_pg_engine,
    migrate_pg,
    pg_configured,
    require_url,
)
from src.queries import run  # noqa: E402

TASK_NAME = "b5 measure"
ASSIGNMENTS = 100
ROUNDS = 3
WORKERS = 2
REPORTS = ("pg_report_rollup", "pg_report_funnel", "pg_report_cohorts")
LAG_LIMIT_S = 10.0
WARM_LIMIT_S = 60.0
NO_REPORT = "no report"
ON_PRIMARY = "report on primary"
ON_REPLICA = "report on replica"


def section(title: str) -> None:
    print()
    print(f"=== {title} ===")


def p95(times: list[float]) -> float:
    return statistics.quantiles(times, n=20)[-1]


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            "tasks": int(run(conn, "count_tasks")[0]["n"]),
            "events": int(run(conn, "count_events")[0]["n"]),
            "wrong loads": len(run(conn, "pg_open_task_count_errors")),
        }


def clean_up(engine: Engine) -> None:
    with engine.begin() as conn:
        run(conn, "pg_delete_events_of_named_tasks", name=TASK_NAME)
        run(conn, "pg_delete_named_tasks", name=TASK_NAME)


def new_tasks(engine: Engine, n: int) -> list[int]:
    ids = []
    with engine.begin() as conn:
        for _ in range(n):
            row = run(
                conn,
                "pg_insert_unassigned_task",
                name=TASK_NAME,
                at=FLEET_NOW,
            )[0]
            ids.append(int(row["id"]))
    return ids


def assign_all(engine: Engine, rng: random.Random) -> list[float]:
    # Time each assignment, commit included.
    times = []
    for task_id in new_tasks(engine, ASSIGNMENTS):
        agent = rng.randint(1, N_AGENTS)
        started = time.perf_counter()
        assign_task(task_id, agent, FLEET_NOW, engine=engine)
        times.append((time.perf_counter() - started) * 1000)
    return times


class ReportLoad:
    """Run the three reports in a loop on one database."""

    def __init__(self, engine: Engine | None) -> None:
        self.engine = engine
        self.stop = threading.Event()
        self.times: list[float] = []
        self.errors: list[str] = []
        self.warm = [threading.Event() for _ in range(WORKERS)]
        self.threads: list[threading.Thread] = []

    def _work(self, engine: Engine, warm: threading.Event) -> None:
        try:
            with engine.connect() as conn:
                while not self.stop.is_set():
                    started = time.perf_counter()
                    for name in REPORTS:
                        run(conn, name)
                    # End the snapshot after each set.
                    conn.rollback()
                    took = (time.perf_counter() - started) * 1000
                    self.times.append(took)
                    warm.set()
        except SQLAlchemyError as error:
            self.errors.append(type(error).__name__)
            warm.set()

    def __enter__(self) -> "ReportLoad":
        if self.engine is not None:
            for warm in self.warm:
                thread = threading.Thread(
                    target=self._work,
                    args=(self.engine, warm),
                )
                self.threads.append(thread)
                thread.start()
            for warm in self.warm:
                warm.wait(WARM_LIMIT_S)
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join()


def open_replica(large_url: str) -> tuple[Engine | None, str]:
    # Return the replica, or the reason.
    if not pg_configured(REPORTS_ENV):
        return None, f"{REPORTS_ENV} is not set"
    url = make_url(require_url(REPORTS_ENV))
    url = url.set(database=db_name(large_url))
    engine = make_pg_engine(
        url.render_as_string(hide_password=False),
        timeout_s=REPORTS_TIMEOUT_S,
    )
    try:
        with engine.connect() as conn:
            state = run(conn, "pg_replica_state")[0]
    except SQLAlchemyError as error:
        engine.dispose()
        kind = type(error).__name__
        return None, f"the replica cannot be read ({kind})"
    if not state["in_recovery"]:
        engine.dispose()
        return None, f"{REPORTS_ENV} points at a primary"
    if not state["receiving"]:
        engine.dispose()
        return None, "the replica is not connected to its primary"
    return engine, ""


def measure_lag(
    primary: Engine,
    replica: Engine,
    rng: random.Random,
) -> None:
    section(f"1. Replica lag, {ASSIGNMENTS} commits")
    lags = []
    ids = new_tasks(primary, ASSIGNMENTS)
    with primary.connect() as p, replica.connect() as r:
        reader = r.execution_options(isolation_level="AUTOCOMMIT")
        writer = p.execution_options(isolation_level="AUTOCOMMIT")
        for task_id in ids:
            agent = rng.randint(1, N_AGENTS)
            assign_task(task_id, agent, FLEET_NOW, engine=primary)
            started = time.perf_counter()
            lsn = run(writer, "pg_wal_position")[0]["lsn"]
            while not run(reader, "pg_wal_replayed", lsn=lsn)[0]["done"]:
                if time.perf_counter() - started > LAG_LIMIT_S:
                    raise SystemExit("the replica stopped replaying")
            lags.append((time.perf_counter() - started) * 1000)
    print("  From commit on the primary to replayed on the replica")
    print(
        f"  median {statistics.median(lags):.2f} ms,"
        f" p95 {p95(lags):.2f} ms, worst {max(lags):.2f} ms"
    )


def measure_assignments(
    primary: Engine,
    replica: Engine | None,
    rng: random.Random,
) -> None:
    section(f"2. {ASSIGNMENTS} assignments x {ROUNDS} rounds")
    print(f"  Load: {WORKERS} workers looping {len(REPORTS)} reports")
    print(f"  This computer has {os.cpu_count()} logical CPUs")
    modes: list[tuple[str, Engine | None]] = [
        (NO_REPORT, None),
        (ON_PRIMARY, primary),
    ]
    if replica is not None:
        modes.append((ON_REPLICA, replica))
    times: dict[str, list[float]] = {label: [] for label, _ in modes}
    medians: dict[str, list[float]] = {label: [] for label, _ in modes}
    reports: dict[str, list[float]] = {label: [] for label, _ in modes}
    # Warm the pool; throw these away.
    assign_all(primary, rng)
    for turn in range(ROUNDS):
        # Rotate, so no mode always goes first.
        shift = turn % len(modes)
        for label, engine in modes[shift:] + modes[:shift]:
            with ReportLoad(engine) as load:
                found = assign_all(primary, rng)
            if load.errors:
                raise SystemExit(f"{label}: report failed {load.errors}")
            times[label] += found
            medians[label].append(statistics.median(found))
            reports[label] += load.times
    base = statistics.median(times[NO_REPORT])
    print(f"  {'':<19}{'median':>9}{'p95':>10}{"vs none":>9}  each round")
    for label, _ in modes:
        mid = statistics.median(times[label])
        each = ", ".join(f"{m:.2f}" for m in medians[label])
        print(
            f"  {label:<19}{mid:6.2f} ms{p95(times[label]):7.2f} ms"
            f"{'x' + format(mid / base, '.2f'):>9}  {each}"
        )
    for label, _ in modes[1:]:
        print(
            f"  {label}: {len(reports[label])} report sets,"
            f" median {statistics.median(reports[label]):.0f} ms each"
        )


def main() -> int:
    load_dotenv(ROOT / ".env")
    url = require_url(LARGE_ENV)
    print(f"Primary: {db_name(url)} via {LARGE_ENV}")
    migrate_pg(url)
    primary = make_pg_engine(url)
    replica, reason = open_replica(url)
    rng = random.Random(SEED)  # nosec B311
    try:
        clean_up(primary)
        before = counts(primary)
        with primary.connect() as conn:
            revision = run(conn, "pg_alembic_revision")[0]["version_num"]
        print(f"Revision {revision}; tasks {before['tasks']:,}")
        if before["tasks"] == 0:
            raise SystemExit("empty: run scripts/migrate_to_pg.py")
        if replica is None:
            section("1. Replica lag")
            print(f"  NOT MEASURED: {reason}")
        else:
            measure_lag(primary, replica, rng)
        measure_assignments(primary, replica, rng)
        if replica is None:
            print(f"  {ON_REPLICA}: NOT MEASURED: {reason}")
    finally:
        clean_up(primary)
        after = counts(primary)
        primary.dispose()
        if replica is not None:
            replica.dispose()
    section("3. Left as found")
    print(f"  before {before}")
    print(f"  after  {after}")
    if after != before or after["wrong loads"]:
        print("  FAILED: the counts differ")
        return 1
    return 0 if replica is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
