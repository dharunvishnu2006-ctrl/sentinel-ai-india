import ast
import hashlib
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.bootstrap import ensure_fleet_db, fleet_counts
from src.db import connect, init_schema, to_db_time
from src.fleet_seed import FLEET_NOW, seed
from src.queries import QUERY_DIR, QueryError, all_queries, load, run
from src.status import set_status, status_at

ROOT = Path(__file__).resolve().parents[1]
APP_CODE = [
    *sorted((ROOT / "src").glob("*.py")),
    *sorted((ROOT / "views").glob("*.py")),
    *sorted((ROOT / "scripts").glob("*.py")),
    ROOT / "app.py",
    ROOT / "main.py",
    ROOT / "seed_db.py",
]
SQL_FILES = sorted(QUERY_DIR.glob("*.sql"))
SQL_WORDS = "SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|PRAGMA"
SQL_START = re.compile(rf"^\s*({SQL_WORDS})\s")
BASE = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def db(tmp_path):
    with closing(connect(tmp_path / "t.db")) as conn:
        init_schema(conn)
        yield conn


@pytest.fixture(scope="module")
def seeded(fleet_db):
    with closing(connect(fleet_db)) as conn:
        yield conn


def add_agent(conn, agent_id=1, supervisor_id=None):
    run(
        conn,
        "insert_agent",
        id=agent_id,
        name=f"scanner-{agent_id:03d}",
        kind="scanner",
        rack="rack-01",
        supervisor_id=supervisor_id,
        capabilities="scan,triage",
        created_at=to_db_time(BASE - timedelta(days=30)),
    )


def add_task(conn, task_id, agent_id, created, started, finished):
    # Insert one task with offsets.
    def at(seconds):
        if seconds is None:
            return None
        return to_db_time(BASE + timedelta(seconds=seconds))

    if finished is not None:
        status = "done"
    elif started is not None:
        status = "running"
    else:
        status = "queued"
    run(
        conn,
        "insert_task",
        id=task_id,
        agent_id=agent_id,
        urgency=3,
        name="scan subnet",
        status=status,
        created_at=at(created),
        started_at=at(started),
        finished_at=at(finished),
    )


# --- Foreign keys -----------------------------------------------------


def test_foreign_keys_on_every_connection(tmp_path):
    with closing(connect(tmp_path / "a.db")) as conn:
        assert run(conn, "foreign_keys_state")[0][0] == 1


def test_foreign_keys_enforced(db):
    add_agent(db, 1)
    add_task(db, 1, 1, 0, 1, 5)
    db.commit()
    with pytest.raises(sqlite3.IntegrityError):
        run(db, "delete_agent", id=1)


def test_task_needs_real_agent(db):
    with pytest.raises(sqlite3.IntegrityError):
        add_task(db, 1, 999, 0, 1, 5)


# --- Status history (SCD Type 2) --------------------------------------


def test_status_history_never_overwritten(db):
    add_agent(db, 1)
    set_status(db, 1, "active", BASE)
    set_status(db, 1, "degraded", BASE + timedelta(hours=1))
    set_status(db, 1, "offline", BASE + timedelta(hours=2))
    rows = run(db, "status_history", agent_id=1)
    assert [r["status"] for r in rows] == [
        "active",
        "degraded",
        "offline",
    ]
    assert [r["is_current"] for r in rows] == [0, 0, 1]
    assert rows[0]["valid_to"] == rows[1]["valid_from"]
    assert rows[1]["valid_to"] == rows[2]["valid_from"]
    assert rows[2]["valid_to"] is None


def test_set_status_never_updates_status(db):
    add_agent(db, 1)
    seen: list[str] = []
    db.set_trace_callback(seen.append)
    set_status(db, 1, "active", BASE)
    set_status(db, 1, "degraded", BASE + timedelta(hours=1))
    db.set_trace_callback(None)
    updates = [s for s in seen if s.lstrip().upper().startswith("UPDATE")]
    assert updates
    for sql in updates:
        set_part = re.search(r"SET(.*?)WHERE", sql, re.S | re.I)
        assert set_part
        assert not re.search(r"\bstatus\b", set_part.group(1))


def test_one_current_row_per_agent(db):
    add_agent(db, 1)
    row = dict(agent_id=1, status="active", valid_to=None, is_current=1)
    run(db, "insert_status", valid_from=to_db_time(BASE), **row)
    with pytest.raises(sqlite3.IntegrityError):
        later = to_db_time(BASE + timedelta(hours=1))
        run(db, "insert_status", valid_from=later, **row)


def test_status_at_past_time(db):
    add_agent(db, 1)
    now = BASE
    set_status(db, 1, "active", now - timedelta(hours=3))
    set_status(db, 1, "degraded", now - timedelta(hours=1))
    assert status_at(db, 1, now - timedelta(hours=2)) == "active"
    assert status_at(db, 1, now) == "degraded"
    assert status_at(db, 1, now - timedelta(hours=5)) is None


def test_set_status_rejects_unknown(db):
    add_agent(db, 1)
    with pytest.raises(ValueError):
        set_status(db, 1, "sleeping", BASE)


# --- Query hygiene ----------------------------------------------------


def test_no_select_star_in_app_code():
    star = re.compile(r"SELECT\s+\*", re.I)
    for path in [*APP_CODE, *SQL_FILES, ROOT / "db" / "schema.sql"]:
        text = path.read_text(encoding="utf-8")
        assert not star.search(text), path


def test_no_inline_sql_in_python():
    for path in APP_CODE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant):
                continue
            if isinstance(node.value, str):
                assert not SQL_START.match(node.value), path


def test_null_comparison_uses_is_null(seeded):
    bad = re.compile(r"(=|!=|<>)\s*NULL\b", re.I)
    for name, sql in all_queries().items():
        if name == "finished_neq_null":
            continue
        assert not bad.search(sql), name
    rows = run(seeded, "task_rows_in_order")
    open_tasks = sum(1 for r in rows if r["finished_at"] is None)
    assert open_tasks > 0
    assert run(seeded, "finished_neq_null")[0]["n"] == 0
    assert run(seeded, "finished_is_null")[0]["n"] == open_tasks


def test_queries_use_bound_params(db):
    with pytest.raises(sqlite3.ProgrammingError):
        run(db, "status_at", agent_id=1)
    for path in SQL_FILES:
        text = path.read_text(encoding="utf-8")
        assert "{" not in text and "%s" not in text, path


def test_unknown_query_name_raises():
    with pytest.raises(QueryError):
        load("no_such_query")


# --- SLA and fleet queries --------------------------------------------


def test_sla_grades_match_thresholds(db):
    add_agent(db, 1)
    leads = {
        1: 59,
        2: 60,
        3: 299,
        4: 300,
        5: 900,
        6: 901,
    }
    for task_id, lead in leads.items():
        add_task(db, task_id, 1, 0, 0, lead)

    grades = {r["id"]: r["sla_grade"] for r in run(db, "task_sla")}

    assert grades == {
        1: "SLA_OK",
        2: "SLA_WARN",
        3: "SLA_WARN",
        4: "SLA_BREACH",
        5: "SLA_BREACH",
        6: "SLA_CRITICAL",
    }


def test_grade_uses_lead_time_not_run_time(db):
    add_agent(db, 1)
    add_task(db, 1, 1, 0, 290, 310)
    row = run(db, "task_sla")[0]
    assert row["lead_time_s"] == 310
    assert row["sla_grade"] == "SLA_BREACH"


def test_slowest_10_uses_run_time(db):
    add_agent(db, 1)
    add_agent(db, 2)
    add_task(db, 1, 1, 0, 500, 510)
    add_task(db, 2, 2, 0, 1, 101)
    rows = run(db, "slowest_10")
    assert [r["agent_id"] for r in rows] == [2, 1]
    assert rows[0]["avg_run_time_s"] == 100
    assert rows[1]["avg_run_time_s"] == 10


def test_slowest_10_on_seeded_fleet(seeded):
    rows = run(seeded, "slowest_10")
    assert len(rows) == 10
    averages = [r["avg_run_time_s"] for r in rows]
    assert averages == sorted(averages, reverse=True)


def test_sla_having_filters_small_agents(db):
    add_agent(db, 1)
    add_agent(db, 2)
    task_id = 0
    for agent_id, n in ((1, 51), (2, 50)):
        for _ in range(n):
            task_id += 1
            add_task(db, task_id, agent_id, 0, 1, 10)
    rows = run(db, "sla_by_agent")
    assert [r["agent_id"] for r in rows] == [1]
    assert rows[0]["n_tasks"] == 51
    assert rows[0]["sla_grade"] == "SLA_OK"


def test_queued_over_5_min(db):
    add_agent(db, 1)
    add_task(db, 1, 1, -301, None, None)
    add_task(db, 2, 1, -300, None, None)
    add_task(db, 3, 1, -900, -800, None)
    rows = run(db, "queued_over_5_min", now=to_db_time(BASE))
    assert [r["id"] for r in rows] == [1]
    assert rows[0]["queued_s"] == 301


# --- Seed and bootstrap -----------------------------------------------


def _seed_memory():
    conn = connect(":memory:")
    init_schema(conn)
    seed(conn)
    return conn


def _checksum(conn):
    digest = hashlib.sha256()
    for row in run(conn, "task_rows_in_order"):
        digest.update(repr(tuple(row)).encode())
    return digest.hexdigest()


def test_seed_is_deterministic():
    with closing(_seed_memory()) as a, closing(_seed_memory()) as b:
        assert fleet_counts(a) == fleet_counts(b)
        assert _checksum(a) == _checksum(b)


def test_seed_shape(seeded):
    counts = fleet_counts(seeded)
    # Count 200 B1 agents plus 6 recruits.
    assert counts["agents"] == 206
    assert 9_000 <= counts["tasks"] <= 11_000
    assert counts["incidents"] == 2_000
    assert counts["routing_log"] == counts["tasks"]


def test_seed_breach_rate_near_3_percent(seeded):
    grades = [r["sla_grade"] for r in run(seeded, "task_sla")]
    rate = grades.count("SLA_BREACH") / len(grades)
    assert 0.025 <= rate <= 0.035


def test_seed_has_messy_names(seeded):
    names = [r["name"] for r in run(seeded, "agent_names")]
    assert any(n != n.strip() for n in names)
    assert any(n.strip() != n.strip().lower() for n in names)
    assert len(set(names)) == len(names)


def test_seed_has_queue_at_anchor(seeded):
    assert run(seeded, "queued_over_5_min", now=FLEET_NOW)


def test_bootstrap_twice_same_counts(tmp_path):
    path = tmp_path / "fleet.db"
    first = ensure_fleet_db(path)
    second = ensure_fleet_db(path)
    assert first == second
    # Count 200 B1 agents plus 6 recruits.
    assert first["agents"] == 206


# --- v1.1 kept --------------------------------------------------------


def test_v1_api_unchanged():
    from src.api import app

    data = app.test_client().get("/status").get_json()
    assert data == {"cloudshield": 12, "autopilot": 5}
