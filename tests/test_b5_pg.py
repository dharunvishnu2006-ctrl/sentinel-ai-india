"""B5 tests against a real PostgreSQL database.

Skipped unless DATABASE_URL_TEST is set, like tests/test_b4_pg.py.
assign_task commits, so those tests use named tasks that are
removed afterwards; the others roll back.
"""

from contextlib import closing
from datetime import datetime, timedelta
from itertools import permutations

import pytest
from sqlalchemy.exc import DBAPIError, IntegrityError

from scripts.lost_update import (
    AGENT_A,
    event_agents,
    new_task,
    owner,
    race_with_lock,
    remove_tasks,
)
from src import fleet_data, reports_data
from src.assignment import (
    AgentNotFound,
    HalfwayFailure,
    TaskNotFound,
    TaskTaken,
    assign_task,
)
from src.db import connect
from src.fleet_seed import FLEET_NOW
from src.pg import (
    REPORTS_ENV,
    downgrade_pg,
    make_pg_engine,
    migrate_pg,
    reports_engine,
)
from src.pg_copy import copy_fleet
from src.queries import run
from tests.test_b4_pg import TEST_ENV, TEST_URL

pytestmark = pytest.mark.skipif(
    TEST_URL is None,
    reason=f"{TEST_ENV} is not set",
)
NAME = "b5 test task"
AGENT = 5
OTHER = 9
STATUSES = ("queued", "running", "done", "failed")
ALLOWED = {
    ("queued", "running"),
    ("running", "done"),
    ("running", "failed"),
}
TRIGGERS = [
    "tasks_count_delete",
    "tasks_count_insert",
    "tasks_count_update",
    "tasks_status_rules",
    "tasks_time_rules",
]


@pytest.fixture(scope="module")
def engine(fleet_db):
    pytest.importorskip("psycopg")
    assert TEST_URL is not None
    migrate_pg(TEST_URL)
    found = make_pg_engine(TEST_URL)
    with closing(connect(fleet_db)) as source:
        copy_fleet(source, found)
    yield found
    found.dispose()


@pytest.fixture
def task_id(engine):
    # Commit one unassigned task, then remove.
    remove_tasks(engine, NAME)
    yield new_task(engine, NAME)
    remove_tasks(engine, NAME)


@pytest.fixture
def pg_tx(engine):
    # Roll back whatever the test wrote.
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            yield conn
        finally:
            tx.rollback()


def _load(conn, agent_id) -> int:
    rows = run(conn, "pg_open_task_count", agent_id=agent_id)
    return int(rows[0]["open_task_count"])


def _loads_correct(conn) -> bool:
    return run(conn, "pg_open_task_count_errors") == []


def _add(conn, status="queued", agent_id=AGENT) -> int:
    rows = run(
        conn,
        "pg_test_insert_task",
        agent_id=agent_id,
        name=NAME,
        status=status,
        at=FLEET_NOW,
    )
    return int(rows[0]["id"])


def _set_status(conn, task_id, status) -> None:
    run(conn, "pg_test_set_status", task_id=task_id, status=status)


# --- assign_task ------------------------------------------------------


def test_assign_task_writes_task_load_and_event(engine, task_id):
    with engine.connect() as conn:
        before = _load(conn, AGENT)
    done = assign_task(task_id, AGENT, FLEET_NOW, engine=engine)
    assert (done.task_id, done.agent_id) == (task_id, AGENT)
    assert owner(engine, task_id) == AGENT
    assert event_agents(engine, task_id) == [AGENT]
    with engine.connect() as conn:
        # One more, not two.
        assert _load(conn, AGENT) == before + 1
        assert _loads_correct(conn)


def test_assignment_is_atomic(engine, task_id):
    with engine.connect() as conn:
        before = _load(conn, AGENT)
    with pytest.raises(HalfwayFailure):
        assign_task(
            task_id,
            AGENT,
            FLEET_NOW,
            fail_halfway=True,
            engine=engine,
        )
    assert owner(engine, task_id) is None
    assert event_agents(engine, task_id) == []
    with engine.connect() as conn:
        assert _load(conn, AGENT) == before
    # The task can still be assigned.
    assign_task(task_id, AGENT, FLEET_NOW, engine=engine)
    assert owner(engine, task_id) == AGENT


def test_second_assigner_is_refused(engine, task_id):
    # The helper fails unless B waits.
    raced, won, caught, _ = race_with_lock(engine, NAME)
    assert won.agent_id == AGENT_A
    assert [type(e) for e in caught] == [TaskTaken]
    assert owner(engine, raced) == AGENT_A
    assert event_agents(engine, raced) == [AGENT_A]
    with engine.connect() as conn:
        assert _loads_correct(conn)


def test_unknown_agent_is_refused(engine, task_id):
    with pytest.raises(AgentNotFound):
        assign_task(task_id, 999_999, FLEET_NOW, engine=engine)
    assert owner(engine, task_id) is None
    with pytest.raises(TaskNotFound):
        assign_task(999_999_999, AGENT, FLEET_NOW, engine=engine)


# --- Status rules -----------------------------------------------------


@pytest.mark.parametrize(("old", "new"), permutations(STATUSES, 2))
def test_invalid_status_transition_blocked(pg_tx, old, new):
    task = _add(pg_tx, old)
    if (old, new) in ALLOWED:
        _set_status(pg_tx, task, new)
        row = run(pg_tx, "pg_trap_read_task", task_id=task)[0]
        assert row["status"] == new
        return
    text = f"task {task}: status cannot go from {old} to {new}"
    with pytest.raises(IntegrityError, match=text):
        _set_status(pg_tx, task, new)


def test_only_queued_tasks_may_lack_agent(pg_tx):
    task = _add(pg_tx, "queued", agent_id=None)
    with pytest.raises(IntegrityError, match="tasks_agent_unless_queued"):
        _set_status(pg_tx, task, "running")


# --- open_task_count --------------------------------------------------


def test_open_task_count_correct_after_copy(pg_tx):
    assert _loads_correct(pg_tx)
    # The seed leaves some tasks open.
    assert run(pg_tx, "pg_test_total_load")[0]["n"] > 0


def test_open_task_count_follows_assignments(pg_tx):
    first, second = _load(pg_tx, AGENT), _load(pg_tx, OTHER)

    def check(on_agent, on_other):
        assert _load(pg_tx, AGENT) == first + on_agent
        assert _load(pg_tx, OTHER) == second + on_other
        assert _loads_correct(pg_tx)

    def give(task, agent):
        run(pg_tx, "pg_set_task_agent", task_id=task, agent_id=agent)

    task = _add(pg_tx, agent_id=None)
    check(0, 0)
    give(task, AGENT)
    check(1, 0)
    _set_status(pg_tx, task, "running")
    check(1, 0)
    give(task, OTHER)
    check(0, 1)
    _set_status(pg_tx, task, "done")
    check(0, 0)
    # Moving a finished task counts nothing.
    give(task, AGENT)
    check(0, 0)
    _add(pg_tx)
    check(1, 0)
    _add(pg_tx, "done")
    check(1, 0)
    run(pg_tx, "pg_delete_named_tasks", name=NAME)
    check(0, 0)


# --- Pages and reports ------------------------------------------------


def test_unassigned_task_shows_on_fleet_page(engine, task_id):
    later = "2027-01-01 00:00:00"
    with engine.connect() as conn:
        queue = fleet_data.queued_tasks(conn, now=later)
    shown = dict(zip(queue["Task"], queue["Agent"]))
    assert shown[task_id] == "(unassigned)"


def test_rollup_total_equals_task_count(engine, task_id):
    with engine.connect() as conn:
        regions, agents = reports_data.rollup(conn)
        total = run(conn, "count_tasks")[0]["n"]
    assert regions["Region"][0] == "Whole fleet"
    for column in ("Tasks", "Finished", "Failed", "SLA breaches"):
        whole, *parts = regions[column]
        assert whole == sum(parts), column
        assert whole == sum(sum(a[column]) for a in agents.values())
    assert regions["Tasks"][0] == total
    assert agents["(unassigned)"]["Tasks"] == [1]


def test_funnel_agrees_with_sla_cards(engine):
    with engine.connect() as conn:
        table, failed = reports_data.funnel(conn)
        cards = fleet_data.sla_cards(conn)
    created, started, finished, within = table["Tasks"]
    assert created >= started >= finished >= within > 0
    assert within == cards["SLA_OK"] + cards["SLA_WARN"]
    late = cards["SLA_BREACH"] + cards["SLA_CRITICAL"]
    assert table["Lost at this stage"] == [
        0,
        created - started,
        started - finished,
        late,
    ]
    assert failed > 0


def test_cohorts_cover_every_agent(engine):
    with engine.connect() as conn:
        table = reports_data.cohorts(conn)
        agents = run(conn, "count_agents")[0]["n"]
        tasks = run(conn, "count_tasks")[0]["n"]
    weeks = table["Joined in week of"]
    assert weeks == sorted(set(weeks)) and len(weeks) > 1
    assert sum(table["Agents"]) == agents
    assert sum(table["Tasks"]) == tasks


def test_reports_page_refuses_a_primary(engine, monkeypatch):
    from tests.test_b5 import _page_error

    monkeypatch.setenv(REPORTS_ENV, TEST_URL)
    assert "points at a primary" in _page_error()


def test_reports_page_shows_every_report(engine, monkeypatch):
    # Stand in for a replica we lack here.
    from streamlit.testing.v1 import AppTest

    from tests.test_b5 import PAGE

    monkeypatch.setattr(reports_data, "open_reports", engine.connect)
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.run()
    assert not at.exception and not at.error
    assert len(at.dataframe) == 4
    # The test server receives no WAL: say so.
    assert "not connected to the primary" in at.warning[0].value


def test_reports_page_rechecks_a_stopped_replica(engine, monkeypatch):
    # Refuse new connections, keep old ones.
    import psycopg
    from streamlit.testing.v1 import AppTest

    from tests.test_b5 import PAGE

    def as_replica(conn, name, **params):
        rows = run(conn, name, **params)
        if name == "pg_replica_state":
            return [{**rows[0], "in_recovery": True}]
        return rows

    def refuse(*args, **kwargs):
        text = "the database system is shutting down"
        raise psycopg.OperationalError(text)

    monkeypatch.setenv(REPORTS_ENV, TEST_URL)
    monkeypatch.setattr(reports_data, "run", as_replica)
    reports_engine.cache_clear()
    try:
        at = AppTest.from_file(PAGE, default_timeout=60)
        at.run()
        assert not at.exception and not at.error
        assert len(at.dataframe) == 4
        monkeypatch.setattr(psycopg, "connect", refuse)
        at.run()
        assert not at.exception
        assert [e.value for e in at.error] == [
            "The reports replica is down or unreachable. "
            "The primary was not used instead."
        ]
        # Show no table, time or warning.
        assert not at.dataframe and not at.caption and not at.warning
    finally:
        reports_engine(TEST_URL).dispose()
        reports_engine.cache_clear()


def _set_times(conn, task_id, started, finished):
    run(
        conn,
        "pg_test_set_times",
        task_id=task_id,
        started_at=started,
        finished_at=finished,
    )


def test_task_cannot_finish_before_it_started(pg_tx):
    task_id = _add(pg_tx, "done")

    base_time = datetime.fromisoformat(FLEET_NOW)

    # Valid timestamps: must pass.
    _set_times(
        pg_tx,
        task_id,
        base_time,
        base_time + timedelta(minutes=5),
    )

    # Invalid timestamps: must fail.
    with pytest.raises(
        IntegrityError,
        match="finished_at cannot be before started_at",
    ):
        _set_times(
            pg_tx,
            task_id,
            base_time + timedelta(minutes=5),
            base_time,
        )


# --- Downgrade (keep last) --------------------------------------------


def _names(engine, query, column) -> list[str]:
    with engine.connect() as conn:
        return [r[column] for r in run(conn, query)]


def test_b5_downgrade_removes_triggers(engine, task_id):
    def triggers():
        return _names(engine, "pg_task_triggers", "trigger_name")

    def functions():
        return _names(engine, "pg_task_functions", "function_name")

    def columns():
        with engine.connect() as conn:
            rows = run(conn, "pg_column_types", table_name="agents")
        return [r["column_name"] for r in rows]

    assert triggers() == TRIGGERS and len(functions()) == 2
    engine.dispose()
    try:
        # An unassigned task blocks the way back.
        with pytest.raises(DBAPIError, match="null values"):
            downgrade_pg(TEST_URL, "0003")
        assert triggers() == TRIGGERS
        remove_tasks(engine, NAME)
        engine.dispose()
        downgrade_pg(TEST_URL, "0003")
        assert triggers() == [] and functions() == []
        assert "open_task_count" not in columns()
    finally:
        engine.dispose()
        migrate_pg(TEST_URL)
    assert triggers() == TRIGGERS
    with engine.connect() as conn:
        assert _loads_correct(conn)
