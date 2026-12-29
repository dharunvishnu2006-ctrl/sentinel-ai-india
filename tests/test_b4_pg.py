"""B4 tests against a real PostgreSQL database.

Skipped cleanly unless DATABASE_URL_TEST is set (environment or
.env) and psycopg is installed. The test database is upgraded to
the migrations_pg head and filled from the session's SQLite fleet.
Tests that write roll their transaction back.
"""

import os
import re
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from dotenv import dotenv_values
from sqlalchemy.exc import DBAPIError, IntegrityError

from src import fleet_data, insights_data
from src.db import DB_TIME, ROOT, connect, execute, migrate
from src.fleet_data import fts_phrase
from src.fleet_seed import FLEET_NOW, UNKNOWN_IDS
from src.pg import (
    APP_ENV,
    TEST_ENV,
    downgrade_pg,
    env_engine,
    make_pg_engine,
    migrate_pg,
)
from src.pg_copy import copy_fleet, split_capabilities
from src.queries import run

SEARCH_WORDS = ("failing", "timeout", "disk full", "memory")
CHECK_AGENT = 5
FLEET_TABLES = sorted(
    [
        "agents",
        "tasks",
        "events",
        "incidents",
        "routing_log",
        "agent_status_history",
        "heartbeats",
        "fleet_meta",
        "task_logs",
    ]
)
PARTITIONS = [
    "task_logs_2026_10",
    "task_logs_2026_11",
    "task_logs_2026_12",
    "task_logs_default",
]
ALL_TABLES = sorted(FLEET_TABLES + PARTITIONS)
PARTITION = re.compile(r"\btask_logs_(?:\d{4}_\d{2}|default)\b")


def _test_url() -> str | None:
    # Read only the test variable.
    url = os.environ.get(TEST_ENV) or dotenv_values(ROOT / ".env").get(TEST_ENV)
    return url.strip() if url and url.strip() else None


TEST_URL = _test_url()
pytestmark = pytest.mark.skipif(TEST_URL is None, reason=f"{TEST_ENV} is not set")


@pytest.fixture(scope="module")
def pg_engine():
    pytest.importorskip("psycopg")
    assert TEST_URL is not None
    migrate_pg(TEST_URL)
    engine = make_pg_engine(TEST_URL)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def copied(pg_engine, fleet_db):
    with closing(connect(fleet_db)) as source:
        return copy_fleet(source, pg_engine)


@pytest.fixture
def pg(pg_engine, copied):
    with pg_engine.connect() as conn:
        yield conn


@pytest.fixture
def pg_tx(pg_engine, copied):
    # Roll back whatever the test wrote.
    with pg_engine.connect() as conn:
        tx = conn.begin()
        try:
            yield conn
        finally:
            tx.rollback()


@pytest.fixture
def lite(fleet_db):
    with closing(connect(fleet_db)) as conn:
        yield conn


def _norm(value: Any) -> Any:
    # Compare values, not driver types.
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime(DB_TIME)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    return value


# --- Role and schema --------------------------------------------------


def test_not_superuser(pg):
    role = run(pg, "pg_current_role")[0]
    assert role["is_superuser"] == "off"
    assert role["role_name"] != "postgres"


def test_columns_have_real_types(pg):
    def types(table):
        rows = run(pg, "pg_column_types", table_name=table)
        return {r["column_name"]: r["data_type"] for r in rows}

    stamp = "timestamp with time zone"
    assert types("tasks")["created_at"] == stamp
    assert types("agents")["capabilities"] == "jsonb"
    assert types("events")["id"] == "uuid"
    assert types("agent_status_history")["is_current"] == "boolean"
    assert types("routing_log")["cap_match"] == "boolean"
    assert types("incidents")["notes_tsv"] == "tsvector"


# --- The copy ---------------------------------------------------------


def test_migrate_counts_match_both_sides(copied):
    assert copied.sqlite_counts == copied.pg_counts
    assert copied.pg_counts["tasks"] > 0
    assert copied.pg_counts["fleet_meta"] == 1


def test_sequences_reset_after_copy(pg_tx, copied):
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = run(pg_tx, "pg_insert_heartbeat_returning", agent_id=1, at=at)
    assert rows[0]["id"] == copied.next_ids["heartbeats"]
    assert copied.next_ids["heartbeats"] == copied.pg_counts["heartbeats"] + 1


def test_heartbeats_keep_unknown_ids(pg):
    found = [r["agent_id"] for r in run(pg, "pg_unknown_heartbeat_ids")]
    assert found == sorted(UNKNOWN_IDS)


def test_one_current_status_enforced(pg_tx):
    first = run(pg_tx, "pg_first_current_status")[0]
    later = first["valid_from"] + timedelta(seconds=1)
    with pytest.raises(IntegrityError):
        run(
            pg_tx,
            "pg_insert_current_status",
            agent_id=first["agent_id"],
            valid_from=later,
        )


# --- Types ------------------------------------------------------------


def test_integer_column_rejects_text(pg_tx, tmp_path):
    # SQLite: 'seven' is stored and listed.
    path = tmp_path / "typed.db"
    migrate(path)
    with closing(connect(path)) as conn:
        run(conn, "insert_heartbeat", agent_id="seven", at=FLEET_NOW)
        bad = [tuple(r) for r in run(conn, "typeof_mismatches")]
    assert bad == [("heartbeats", "agent_id", 1, "text", "integer")]
    # PostgreSQL: the same insert is refused.
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with pytest.raises(DBAPIError, match="integer"):
        run(pg_tx, "insert_heartbeat", agent_id="seven", at=at)


def test_jsonb_containment_finds_agents(pg, lite):
    found = run(pg, "pg_agents_with_capability", cap='["triage"]')
    expected = [
        r["id"]
        for r in run(lite, "copy_agents")
        if "triage" in split_capabilities(r["capabilities"])
    ]
    assert expected
    assert [r["id"] for r in found] == expected
    assert all("triage" in r["capabilities"] for r in found)


# --- Search -----------------------------------------------------------


@pytest.mark.parametrize("words", SEARCH_WORDS)
def test_search_finds_same_incidents(pg, lite, words):
    lite_ids = {r["id"] for r in execute(lite, "notes_fts_ids", fts_phrase(words))}
    pg_ids = {r["id"] for r in run(pg, "notes_fts_ids", q=words)}
    assert pg_ids == lite_ids


def test_tsvector_needs_no_rebuild(pg_tx):
    run(
        pg_tx,
        "pg_insert_incidents",
        id=999_999,
        agent_id=1,
        opened_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        severity=2,
        signals="[]",
        notes="zebracorn outage on rack 7",
    )
    ids = [r["id"] for r in run(pg_tx, "notes_fts_ids", q="zebracorn")]
    assert ids == [999_999]


# --- task_logs (0002) -------------------------------------------------


def _scanned_partitions(pg, start: str, stop: str) -> set[str]:
    plan = run(pg, "pg_explain_task_logs_week", start=start, stop=stop)
    lines = [r["QUERY PLAN"] for r in plan]
    return {m for line in lines for m in PARTITION.findall(line)}


def test_task_logs_built_from_tasks(pg):
    expected = run(pg, "pg_expected_task_logs")[0]["n"]
    assert run(pg, "pg_count_task_logs")[0]["n"] == expected > 0
    rows = run(pg, "pg_task_logs_partitions")
    parts = [r["partition_name"] for r in rows]
    assert parts == PARTITIONS


@pytest.mark.parametrize(
    ("start", "stop", "expected"),
    [
        # Inside November: one partition.
        ("2026-11-02", "2026-11-09", {"task_logs_2026_11"}),
        # Across a month end: two.
        (
            "2026-11-28",
            "2026-12-05",
            {"task_logs_2026_11", "task_logs_2026_12"},
        ),
    ],
)
def test_partition_pruned_for_one_week(pg, start, stop, expected):
    assert _scanned_partitions(pg, start, stop) == expected
    week = run(pg, "pg_task_logs_week", start=start, stop=stop)
    assert sum(r["n"] for r in week) > 0


# --- Parity -----------------------------------------------------------


def _dashboard(conn) -> dict[str, Any]:
    # Every loader the pages call.
    agent = insights_data.default_agent(conn)
    search = fleet_data.search_notes(conn, fleet_data.SEARCH_DEFAULT, 500)
    return {
        "sla_cards": fleet_data.sla_cards(conn),
        "slowest": fleet_data.slowest_agents(conn),
        "queued": fleet_data.queued_tasks(conn),
        "breaches_by_hour": fleet_data.breaches_by_hour(conn),
        "search_ids": sorted(search["Incident"]),
        "idle": insights_data.idle_agents(conn),
        "choices": insights_data.agent_choices(conn),
        "chain": insights_data.delegation_chain(conn, CHECK_AGENT),
        "chain_loop": insights_data.chain_python_loop(conn, CHECK_AGENT),
        "leaderboard": insights_data.leaderboard(conn),
        "default_agent": agent,
        "trend": insights_data.trend(conn, agent),
        "degrading": insights_data.degrading(conn),
        "caption": insights_data.degrading_caption(conn),
    }


def test_queries_agree_on_both_databases(pg, lite):
    lite_view = _norm(_dashboard(lite))
    pg_view = _norm(_dashboard(pg))
    for key, value in lite_view.items():
        assert pg_view[key] == value, key


def _opened_by_id(conn) -> dict[int, str]:
    found = fleet_data.search_notes(conn, fleet_data.SEARCH_DEFAULT, 500)
    return dict(zip(found["Incident"], found["Opened (UTC)"]))


def test_times_show_alike_without_norm(pg, lite):
    # Compare raw page values, no _norm.
    for loader, column in (
        (fleet_data.queued_tasks, "Created (UTC)"),
        (insights_data.idle_agents, "Joined (UTC)"),
    ):
        lite_times = loader(lite)[column]
        assert lite_times
        assert loader(pg)[column] == lite_times, column
    assert _opened_by_id(pg) == _opened_by_id(lite)


# --- The Fleet page on PostgreSQL -------------------------------------


@pytest.fixture
def app_on_pg(monkeypatch, copied):
    # Point the app at the test database.
    monkeypatch.setenv(APP_ENV, TEST_URL)
    env_engine.cache_clear()
    yield
    env_engine().dispose()
    env_engine.cache_clear()


def test_fleet_page_names_postgresql(app_on_pg):
    from streamlit.testing.v1 import AppTest

    page = str(ROOT / "views" / "fleet.py")
    at = AppTest.from_file(page, default_timeout=60)
    at.run()
    assert not at.exception
    captions = [c.value for c in at.caption]
    assert captions[0].startswith("Fleet memory in PostgreSQL,")
    assert any(" best by ts_rank " in c for c in captions)
    assert not any("SQLite" in c or "bm25" in c for c in captions)
    queue, found = at.dataframe[1].value, at.dataframe[2].value
    assert len(queue) and len(found)
    for column in (queue["Created (UTC)"], found["Opened (UTC)"]):
        assert not column.str.contains("+", regex=False).any()
        assert column.str.len().eq(len("2026-12-01 09:30:05")).all()


# --- Downgrade (keep last: it empties the database) -------------------


def _fleet_tables(engine) -> list[str]:
    with engine.connect() as conn:
        return [r["table_name"] for r in run(conn, "pg_fleet_tables")]


def test_pg_downgrade_works(pg_engine, copied, fleet_db):
    assert TEST_URL is not None
    migrate_pg(TEST_URL)
    assert _fleet_tables(pg_engine) == ALL_TABLES
    # Close idle connections before dropping tables.
    pg_engine.dispose()
    try:
        downgrade_pg(TEST_URL, "base")
        assert _fleet_tables(pg_engine) == []
    finally:
        # Restore head and data for later runs.
        migrate_pg(TEST_URL)
        with closing(connect(fleet_db)) as source:
            copy_fleet(source, pg_engine)
    assert _fleet_tables(pg_engine) == ALL_TABLES
