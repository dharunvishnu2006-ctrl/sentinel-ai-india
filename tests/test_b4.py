"""B4 tests that need no PostgreSQL server."""

import os
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.db import ROOT, connect, execute, migrate, to_db_time
from src.fleet_data import db_labels, open_fleet
from src.pg import APP_ENV, LARGE_ENV, PgConfigError, require_url
from src.pg_copy import (
    COPY_ORDER,
    CopyError,
    convert_row,
    event_uuid,
    split_capabilities,
    to_flag,
)
from src.queries import (
    PG_DIR,
    POSTGRESQL,
    QueryError,
    all_queries,
    load,
    merge_overrides,
    overridden_names,
    read_folder,
    run,
)

BRANCH = re.compile(r"'(\w+)'(?: AS tbl)?,\s*'(\w+)'(?: AS col)?,")
FAKE_PG = "postgresql+psycopg://u:p@localhost/x"
URL_WITH_PASSWORD = re.compile(r"postgres\w*(\+\w+)?://[^/\s:]+:[^@\s]+@")
SCANNED = [
    *sorted((ROOT / "src").glob("*.py")),
    *sorted((ROOT / "tests").glob("*.py")),
    *sorted((ROOT / "scripts").glob("*.py")),
    *sorted((ROOT / "migrations_pg").rglob("*.py")),
    *sorted((ROOT / "db" / "queries").rglob("*.sql")),
    ROOT / "alembic_pg.ini",
]
# Fixture text below is built so it never matches.
SELF = Path(__file__).resolve()


# --- Query loader -----------------------------------------------------


def test_pg_override_replaces_same_name():
    merged = merge_overrides(
        {"a": "SELECT 1", "b": "SELECT 2"},
        {"a": "SELECT 10", "pg_only": "SELECT 3"},
    )
    assert merged == {
        "a": "SELECT 10",
        "b": "SELECT 2",
        "pg_only": "SELECT 3",
    }


def test_pg_dir_rejects_unknown_name():
    with pytest.raises(QueryError):
        merge_overrides({"a": "SELECT 1"}, {"typo_name": "SELECT 1"})


def test_sqlite_never_sees_pg_queries():
    assert "pg_is_superuser" not in all_queries()
    with pytest.raises(QueryError):
        load("pg_is_superuser")
    assert "unixepoch" in load("sla_grade_counts")


def test_overrides_listed_and_portable():
    names = overridden_names()
    assert names == sorted(
        [
            "active_agents",
            "breaches_by_hour",
            "degrading_agents",
            "leaderboard",
            "moving_avg_7",
            "notes_fts",
            "notes_fts_ids",
            "queued_over_5_min_named",
            "slowest_10_named",
            "sla_grade_counts",
        ]
    )
    for name in names:
        pg_sql = load(name, POSTGRESQL)
        assert pg_sql != load(name)
    # Portable queries stay one copy.
    assert load("agent_names", POSTGRESQL) == load("agent_names")


def test_pg_queries_free_of_sqlite_syntax():
    sqlite_only = re.compile(
        r"unixepoch|strftime|\bMATCH\b|bm25|PRAGMA|\btypeof|::",
        re.I,
    )
    for name in read_folder(PG_DIR):
        assert not sqlite_only.search(load(name, POSTGRESQL)), name


def test_pg_comments_hold_no_bind_names():
    # SQLAlchemy binds :name even in comments.
    bind = re.compile(r"(?<![:\w]):\w")
    for name, sql in read_folder(PG_DIR).items():
        for line in sql.splitlines():
            if line.strip().startswith("--"):
                assert not bind.search(line), name


def test_pg_query_files_follow_hygiene():
    for path in sorted(PG_DIR.glob("*.sql")):
        text = path.read_text("utf-8")
        assert "{" not in text and "%s" not in text, path
        assert not re.search(r"SELECT\s+\*", text, re.I), path


# --- Environment ------------------------------------------------------


def test_sqlite_tests_do_not_see_database_url():
    assert APP_ENV not in os.environ
    assert LARGE_ENV not in os.environ
    conn = open_fleet()
    try:
        assert isinstance(conn, sqlite3.Connection)
    finally:
        conn.close()


def test_require_url_names_variable_not_value(monkeypatch):
    monkeypatch.setenv(APP_ENV, "sqlite:///secret-path.db")
    with pytest.raises(PgConfigError) as err:
        require_url(APP_ENV)
    assert APP_ENV in str(err.value)
    assert "secret-path" not in str(err.value)
    monkeypatch.setenv(APP_ENV, FAKE_PG)
    assert require_url(APP_ENV) == FAKE_PG


def test_no_url_in_repo():
    for path in SCANNED:
        if path.resolve() == SELF:
            continue
        text = path.read_text("utf-8")
        assert not URL_WITH_PASSWORD.search(text), path


# --- Type test (SQLite side) ------------------------------------------


def _schema_columns(conn):
    found = set()
    for table in COPY_ORDER:
        for col in execute(conn, "table_columns", table):
            found.add((table, col["name"]))
    return found


def test_typeof_mismatches_covers_every_column(fleet_db):
    covered = set(BRANCH.findall(load("typeof_mismatches")))
    with closing(connect(fleet_db)) as conn:
        assert covered == _schema_columns(conn)


def test_seeded_fleet_has_no_type_mismatch(fleet_db):
    with closing(connect(fleet_db)) as conn:
        assert run(conn, "typeof_mismatches") == []


def test_typeof_lists_bad_sqlite_values(tmp_path):
    path = tmp_path / "typed.db"
    migrate(path)
    with closing(connect(path)) as conn:
        # SQLite keeps 'seven' in an INTEGER column.
        run(conn, "insert_heartbeat", agent_id="seven", at="2026-12-01")
        rows = [tuple(r) for r in run(conn, "typeof_mismatches")]
    assert rows == [("heartbeats", "agent_id", 1, "text", "integer")]


# --- Copy conversions -------------------------------------------------


def test_capabilities_split_to_list():
    assert split_capabilities("scan,triage") == ["scan", "triage"]
    assert split_capabilities("scan, triage,") == ["scan", "triage"]
    row = convert_row(
        "agents",
        {"capabilities": "scan,triage", "created_at": "2026-10-12 21:41:20"},
    )
    assert row["capabilities"] == '["scan", "triage"]'
    assert row["created_at"] == datetime(2026, 10, 12, 21, 41, 20, tzinfo=timezone.utc)


def test_flags_and_event_ids_convert_strictly():
    assert to_flag(0) is False and to_flag(1) is True
    for bad in ("1", 2, None, True):
        with pytest.raises(CopyError):
            to_flag(bad)
    assert event_uuid(7) == event_uuid(7)
    assert isinstance(event_uuid(7), uuid.UUID)
    assert event_uuid(7) != event_uuid(8)


def test_bad_time_text_stops_copy():
    with pytest.raises(ValueError):
        convert_row("heartbeats", {"id": 1, "agent_id": 1, "at": "later"})


# --- Exact half-up averages -------------------------------------------

BASE = datetime(2026, 12, 1, 12, 0, 0)
# 38 x 228 + 2 x 237 = 9138; 9138 / 40 = 228.45.
HALFWAY_RUNS = [228] * 38 + [237] * 2
HALFWAY_SHOWN = 228.5
AVG_QUERIES = (
    "slowest_10",
    "slowest_10_named",
    "leaderboard",
    "rank_side_by_side",
    "best_per_kind",
    "rank_distribution",
    "fastest_per_rack",
    "slower_than_fleet_correlated",
    "slower_than_fleet_join",
    "slower_than_fleet_cte",
)


@pytest.fixture
def empty_db(tmp_path):
    path = tmp_path / "half.db"
    migrate(path)
    with closing(connect(path)) as conn:
        yield conn


def _agent(conn, agent_id, kind="scanner", rack="rack-01"):
    run(
        conn,
        "insert_agent",
        id=agent_id,
        name=f"{kind}-{agent_id:03d}",
        kind=kind,
        rack=rack,
        supervisor_id=None,
        capabilities="scan,triage",
        created_at=to_db_time(BASE - timedelta(days=30)),
    )


def _runs(conn, agent_id, times, first_id):
    # Lead time = run time + 1 s.
    for i, run_s in enumerate(times):
        task_id = first_id + i
        finish = BASE + timedelta(seconds=task_id * 1000)
        run(
            conn,
            "insert_task",
            id=task_id,
            agent_id=agent_id,
            urgency=3,
            name="scan subnet",
            status="done",
            created_at=to_db_time(finish - timedelta(seconds=run_s + 1)),
            started_at=to_db_time(finish - timedelta(seconds=run_s)),
            finished_at=to_db_time(finish),
        )


def test_halfway_average_shows_half_up(empty_db):
    _agent(empty_db, 1)
    # Agent 2: own kind and rack.
    _agent(empty_db, 2, kind="router", rack="rack-02")
    _runs(empty_db, 1, HALFWAY_RUNS, 1)
    # Agent 2 pulls the fleet mean down.
    _runs(empty_db, 2, [10], 100)
    for name in AVG_QUERIES:
        rows = {r["agent_id"]: r for r in run(empty_db, name)}
        assert rows[1]["avg_run_time_s"] == HALFWAY_SHOWN, name


def test_halfway_sla_averages_show_half_up(empty_db):
    _agent(empty_db, 1)
    # 57 x 228 + 3 x 237 = 13707; / 60 = 228.45.
    _runs(empty_db, 1, [228] * 57 + [237] * 3, 1)
    row = run(empty_db, "sla_by_agent")[0]
    assert row["avg_run_time_s"] == 228.5
    # Lead adds 1 s each: 13767 / 60 = 229.45.
    assert row["avg_lead_time_s"] == 229.5


def test_halfway_percent_rank_rounds_up(empty_db):
    # 41 agents: 100 * 23 / 40 = 57.5 exactly.
    for agent_id in range(1, 42):
        _agent(empty_db, agent_id)
        _runs(empty_db, agent_id, [agent_id], agent_id)
    pct = {r["agent_id"]: r["slower_than_pct"] for r in run(empty_db, "leaderboard")}
    assert pct[24] == 58
    assert pct[1] == 0 and pct[41] == 100


# --- Page labels and times --------------------------------------------


def test_labels_name_the_database(monkeypatch):
    assert db_labels() == {"db": "SQLite", "rank": "bm25"}
    monkeypatch.setenv(APP_ENV, FAKE_PG)
    assert db_labels() == {"db": "PostgreSQL", "rank": "ts_rank"}


def test_aware_time_shows_like_sqlite():
    aware = datetime(2026, 12, 1, 9, 30, 5, tzinfo=timezone.utc)
    assert to_db_time(aware) == "2026-12-01 09:30:05"
    assert to_db_time("2026-12-01 09:30:05") == "2026-12-01 09:30:05"
