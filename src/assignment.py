"""Assign one task to one agent, all or nothing (v2 B5).

One PostgreSQL transaction: lock the task row, set its agent,
write an event. The load, agents.open_task_count, is changed by
a trigger inside the same transaction, never by this module:
counting here as well would count every task twice.
Always the primary (DATABASE_URL), never the reports replica.
v1's greedy and backtracking functions stay in src/assign.py.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import IntegrityError

from src.pg import APP_ENV, env_engine
from src.queries import run

QUEUED = "queued"
FOREIGN_KEY_VIOLATION = "23503"


class AssignmentError(RuntimeError):
    pass


class TaskNotFound(AssignmentError):
    pass


class TaskTaken(AssignmentError):
    pass


class TaskNotQueued(AssignmentError):
    pass


class AgentNotFound(AssignmentError):
    pass


class HalfwayFailure(AssignmentError):
    pass


@dataclass(frozen=True)
class Assignment:
    task_id: int
    agent_id: int
    event_id: uuid.UUID


def event_payload(task_id: int) -> str:
    return f"task {task_id}"


def assign_on(
    conn: Connection,
    task_id: int,
    agent_id: int,
    now: datetime | str,
    fail_halfway: bool = False,
) -> Assignment:
    # Work inside the caller's transaction.
    rows = run(conn, "pg_lock_task", task_id=task_id)
    if not rows:
        raise TaskNotFound(f"task {task_id} does not exist")
    task = rows[0]
    if task["agent_id"] is not None:
        holder = task["agent_id"]
        raise TaskTaken(f"task {task_id} already has agent {holder}")
    if task["status"] != QUEUED:
        raise TaskNotQueued(f"task {task_id} is {task['status']}")
    try:
        run(conn, "pg_set_task_agent", task_id=task_id, agent_id=agent_id)
    except IntegrityError as error:
        code = getattr(error.orig, "sqlstate", None)
        if code == FOREIGN_KEY_VIOLATION:
            text = f"agent {agent_id} does not exist"
            raise AgentNotFound(text) from None
        raise
    if fail_halfway:
        raise HalfwayFailure(f"task {task_id}: stopped before the event")
    event = run(
        conn,
        "pg_insert_assigned_event",
        agent_id=agent_id,
        payload=event_payload(task_id),
        at=now,
    )
    return Assignment(task_id, agent_id, event[0]["id"])


def assign_task(
    task_id: int,
    agent_id: int,
    now: datetime | str,
    *,
    fail_halfway: bool = False,
    engine: Engine | None = None,
) -> Assignment:
    # Commit everything, or roll back everything.
    target = engine if engine is not None else env_engine(APP_ENV)
    with target.begin() as conn:
        return assign_on(conn, task_id, agent_id, now, fail_halfway)
