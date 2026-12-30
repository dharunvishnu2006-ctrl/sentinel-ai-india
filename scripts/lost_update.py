"""Show a lost update, then the row lock that stops it (v2 B5).

Runs on DATABASE_URL_TEST unless --target-env names another
variable. It makes its own task and removes it afterwards.
Only the database name is printed, never the URL.
"""

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import Engine  # noqa: E402

from src.assignment import (  # noqa: E402
    Assignment,
    TaskTaken,
    assign_on,
    assign_task,
    event_payload,
)
from src.fleet_seed import FLEET_NOW  # noqa: E402
from src.pg import (  # noqa: E402
    TEST_ENV,
    db_name,
    make_pg_engine,
    migrate_pg,
    require_url,
)
from src.queries import run  # noqa: E402

TASK_NAME = "b5 lost update demo"
AGENT_A = 5
AGENT_B = 9
WAIT_LIMIT_S = 10.0
POLL_S = 0.01


def new_task(engine: Engine, name: str) -> int:
    # Commit one queued task, no agent.
    with engine.begin() as conn:
        rows = run(
            conn,
            "pg_insert_unassigned_task",
            name=name,
            at=FLEET_NOW,
        )
    return int(rows[0]["id"])


def remove_tasks(engine: Engine, name: str) -> None:
    # Delete the script's events, then tasks.
    with engine.begin() as conn:
        run(conn, "pg_delete_events_of_named_tasks", name=name)
        run(conn, "pg_delete_named_tasks", name=name)


def owner(engine: Engine, task_id: int) -> int | None:
    with engine.connect() as conn:
        found = run(conn, "pg_trap_read_task", task_id=task_id)
    return found[0]["agent_id"]


def event_agents(engine: Engine, task_id: int) -> list[int]:
    # List every agent told "yours".
    with engine.connect() as conn:
        rows = run(conn, "pg_task_events", payload=event_payload(task_id))
    return sorted(int(r["agent_id"]) for r in rows)


def wait_until_blocked(engine: Engine, pid: int) -> None:
    # Ask PostgreSQL who waits on pid.
    deadline = time.perf_counter() + WAIT_LIMIT_S
    while time.perf_counter() < deadline:
        # Reconnect: activity is cached per transaction.
        with engine.connect() as conn:
            if run(conn, "pg_blocked_by", pid=pid)[0]["n"] > 0:
                return
        time.sleep(POLL_S)
    raise TimeoutError("the second connection never waited")


def lose_an_update(engine: Engine) -> int:
    # Read twice, then write twice.
    task_id = new_task(engine, TASK_NAME)
    with engine.connect() as a, engine.connect() as b:
        for label, conn in (("A", a), ("B", b)):
            row = run(conn, "pg_trap_read_task", task_id=task_id)[0]
            agent = row["agent_id"]
            print(f"  {label} reads task {task_id}: agent {agent}")
        for label, conn, agent in (("A", a, AGENT_A), ("B", b, AGENT_B)):
            run(conn, "pg_set_task_agent", task_id=task_id, agent_id=agent)
            run(
                conn,
                "pg_insert_assigned_event",
                agent_id=agent,
                payload=event_payload(task_id),
                at=FLEET_NOW,
            )
            conn.commit()
            print(f"  {label} writes agent {agent} and commits: no error")
    return task_id


def race_with_lock(
    engine: Engine, name: str
) -> tuple[int, Assignment, list[Exception], float]:
    # Hold A's lock until B waits.
    task_id = new_task(engine, name)
    caught: list[Exception] = []
    waited: list[float] = []

    def second() -> None:
        started = time.perf_counter()
        try:
            assign_task(task_id, AGENT_B, FLEET_NOW, engine=engine)
        except Exception as error:
            caught.append(error)
        waited.append((time.perf_counter() - started) * 1000)

    thread = threading.Thread(target=second)
    with engine.connect() as a:
        pid = int(run(a, "pg_my_pid")[0]["pid"])
        won = assign_on(a, task_id, AGENT_A, FLEET_NOW)
        thread.start()
        try:
            wait_until_blocked(engine, pid)
            a.commit()
        finally:
            # Free the lock, then join.
            a.rollback()
            thread.join()
    return task_id, won, caught, waited[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-env",
        default=TEST_ENV,
        help="variable holding the target URL (default: DATABASE_URL_TEST)",
    )
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env")
    url = require_url(args.target_env)
    print(f"Database: {db_name(url)} via {args.target_env}")
    migrate_pg(url)
    engine = make_pg_engine(url)
    try:
        remove_tasks(engine, TASK_NAME)
        print()
        print("=== 1. No lock: both read, both write ===")
        task_id = lose_an_update(engine)
        told = event_agents(engine, task_id)
        final = owner(engine, task_id)
        lost = [agent for agent in told if agent != final]
        print(f"  Events say agents {told} own task {task_id}")
        print(f"  The task row says agent {final}")
        print(f"  LOST UPDATE: agent {lost}'s assignment is gone")
        print()
        print("=== 2. Row lock (FOR UPDATE): the second one waits ===")
        task_id, won, caught, ms = race_with_lock(engine, TASK_NAME)
        print(f"  A assigns task {task_id} to agent {won.agent_id}")
        print("  B asks for the same task: PostgreSQL shows B waiting")
        print(f"  A commits; B had waited {ms:.0f} ms in all")
        refused = len(caught) == 1 and isinstance(caught[0], TaskTaken)
        for error in caught:
            print(f"  B stops: {type(error).__name__}: {error}")
        told = event_agents(engine, task_id)
        final = owner(engine, task_id)
        print(f"  Events say agents {told}; the task row says {final}")
        good = refused and told == [final] == [AGENT_A]
        print(f"  {'OK: nothing lost' if good else 'FAILED'}")
    finally:
        remove_tasks(engine, TASK_NAME)
        engine.dispose()
    return 0 if good and lost else 1


if __name__ == "__main__":
    raise SystemExit(main())
