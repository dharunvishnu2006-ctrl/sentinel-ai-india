import ast
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.bootstrap import rebuild_fts
from src.db import (
    Agent,
    Task,
    add_agent,
    agents_with_tasks,
    connect,
    count_statements,
    downgrade,
    execute,
    init_schema,
    list_tasks,
    make_engine,
    migrate,
    open_db,
    session_scope,
    to_db_time,
)
from src.fleet_data import fts_phrase, search_notes
from src.queries import load, run

ROOT = Path(__file__).resolve().parents[1]
BASE = datetime(2026, 12, 1, 12, 0, 0)
HEAD = "0005"
FTS = "incident_notes_fts"
# Scan these for SQL in f-strings.
SCANNED = [
    *sorted((ROOT / "src").glob("*.py")),
    *sorted((ROOT / "scripts").glob("*.py")),
    *sorted((ROOT / "views").glob("*.py")),
    *sorted((ROOT / "migrations").rglob("*.py")),
    ROOT / "app.py",
    ROOT / "main.py",
    ROOT / "seed_db.py",
]
# Match SQL shapes, not lone words.
SQL_IN_TEXT = re.compile(
    r"\bSELECT\s.+\sFROM\s"
    r"|\bINSERT\s+INTO\s"
    r"|\bUPDATE\s+\w+\s+SET\s"
    r"|\bDELETE\s+FROM\s"
    r"|\b(CREATE|DROP)\s+(\w+\s+)?(TABLE|INDEX|VIEW|TRIGGER)\b"
    r"|\bALTER\s+TABLE\s"
    r"|\bPRAGMA\s+\w"
    r"|\bWHERE\s+\w+\s*(=|<|>|!=|LIKE\b|IN\b|IS\b|MATCH\b)",
    re.IGNORECASE,
)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "t.db"
    with closing(connect(path)) as conn:
        init_schema(conn)
    return path


@pytest.fixture
def db(db_path):
    with closing(connect(db_path)) as conn:
        yield conn


@pytest.fixture(scope="module")
def seeded(fleet_db):
    with closing(connect(fleet_db)) as conn:
        yield conn


def add_raw_agent(conn, agent_id, name, rack="rack-01"):
    run(
        conn,
        "insert_agent",
        id=agent_id,
        name=name,
        kind="scanner",
        rack=rack,
        supervisor_id=None,
        capabilities="scan,triage",
        created_at=to_db_time(BASE - timedelta(days=30)),
    )


def add_task(conn, task_id, agent_id, status="done", hours=0):
    made = to_db_time(BASE + timedelta(hours=hours))
    run(
        conn,
        "insert_task",
        id=task_id,
        agent_id=agent_id,
        urgency=3,
        name="scan subnet",
        status=status,
        created_at=made,
        started_at=made,
        finished_at=made if status in ("done", "failed") else None,
    )


def add_incident(conn, agent_id, notes):
    run(
        conn,
        "insert_incident",
        agent_id=agent_id,
        opened_at=to_db_time(BASE),
        severity=2,
        signals="{}",
        notes=notes,
    )


def ids(rows):
    return [r["id"] for r in rows]


# --- Names: clean, duplicates, versions -------------------------------


def test_name_clean_on_insert(db):
    raw = {
        1: "  SCANNER-001 ",
        2: "Scanner   -    002",
        3: "scanner-003",
        4: "\tscanner-004",
    }
    for agent_id, name in raw.items():
        add_raw_agent(db, agent_id, name)
    clean = {r["id"]: r["name_clean"] for r in run(db, "agent_regions")}
    assert clean[1] == "scanner-001"
    assert clean[2] == "scanner - 002"
    assert clean[3] == "scanner-003"
    # TRIM strips spaces only, not tabs.
    assert clean[4] == "\tscanner-004"
    for agent_id, name in raw.items():
        again = execute(db, "clean_name", name)[0]["name_clean"]
        assert again == clean[agent_id]


def test_orm_insert_cleans_name_too(db_path):
    with session_scope(db_path) as session:
        add_agent(
            session,
            id=7,
            name=" ROUTER  -  007 ",
            kind="router",
            rack="rack-02",
            supervisor_id=None,
            capabilities="route",
            created_at=to_db_time(BASE),
        )
    with session_scope(db_path) as session:
        agent = session.get(Agent, 7)
        assert agent is not None
        assert agent.name == " ROUTER  -  007 "
        assert agent.name_clean == "router - 007"


def test_clashing_clean_names_both_insert(db):
    add_raw_agent(db, 1, "scanner-001")
    add_raw_agent(db, 2, " SCANNER-001 ")
    add_raw_agent(db, 3, "scanner-003")
    db.commit()
    rows = execute(db, "duplicate_clean_names")
    assert ids(rows) == [1, 2]
    assert {r["name_clean"] for r in rows} == {"scanner-001"}
    assert all(r["n"] == 2 for r in rows)
    assert run(db, "count_agents")[0]["n"] == 3


def test_seed_finds_three_duplicates(seeded):
    rows = execute(seeded, "duplicate_clean_names")
    groups = {r["name_clean"] for r in rows}
    assert len(groups) == 3
    assert len(rows) == 6
    assert all(r["n"] == 2 for r in rows)
    raw = [r["name"] for r in rows]
    assert len(set(raw)) == len(raw)


def test_version_parsed_from_name(seeded):
    found = {r["id"]: r for r in execute(seeded, "agent_versions")}
    assert found[201]["version"] == "2.3"
    assert found[201]["product"] == "cloudshield-agent"
    # Read the messy recruit cleanly.
    assert found[203]["version"] == "2.4"
    assert found[203]["product"] == "cloudshield-agent"
    assert found[204]["version"] == "1.10"
    assert found[1]["version"] is None
    assert found[1]["product"] is None
    versioned = [r for r in found.values() if r["version"]]
    assert len(versioned) == 6


def test_version_needs_digit_after_v(db):
    add_raw_agent(db, 1, "router vnext")
    add_raw_agent(db, 2, "router v7")
    found = {r["id"]: r["version"] for r in execute(db, "agent_versions")}
    assert found == {1: None, 2: "7"}


def test_seed_regions_follow_racks(seeded):
    rows = run(seeded, "agent_regions")
    assert all(r["region"] for r in rows)
    by_rack = {r["rack"]: r["region"] for r in rows}
    assert by_rack["rack-01"] == "north"
    assert by_rack["rack-06"] == "south"
    assert by_rack["rack-15"] == "east"
    assert by_rack["rack-20"] == "west"


# --- Full-text search -------------------------------------------------


def test_fulltext_matches_stemmed_word(seeded):
    rows = execute(seeded, "notes_fts", "failing", -1)
    assert rows
    assert all("failed" in r["notes"].lower() for r in rows)
    assert execute(seeded, "notes_like", "failing") == []
    scores = [r["score"] for r in rows]
    assert scores == sorted(scores)


def test_like_and_fts_agree_on_timeout(seeded):
    like = ids(execute(seeded, "notes_like", "timeout"))
    fts = sorted(ids(execute(seeded, "notes_fts", "timeout", -1)))
    assert like
    assert like == fts


def test_like_plan_is_full_scan(seeded):
    plan = [r["detail"] for r in execute(seeded, "explain_notes_like", "x")]
    assert "SCAN incidents" in plan


def test_fts_plan_uses_index(seeded):
    rows = execute(seeded, "explain_notes_fts", "timeout", -1)
    plan = [r["detail"] for r in rows]
    assert any(d.startswith(f"SCAN {FTS} VIRTUAL TABLE") for d in plan)
    assert not any(d in ("SCAN i", "SCAN incidents") for d in plan)


def test_fts_rows_match_incidents(seeded):
    indexed = run(seeded, "count_notes_fts")[0]["n"]
    assert indexed == run(seeded, "count_incidents")[0]["n"] == 2000
    run(seeded, "check_notes_fts")


def test_new_incident_waits_for_rebuild(db):
    # Document the limit: no triggers.
    add_raw_agent(db, 1, "scanner-001")
    add_incident(db, 1, "Upstream timeout on queue")
    db.commit()
    assert run(db, "count_notes_fts")[0]["n"] == 0
    assert execute(db, "notes_fts", "timeout", -1) == []
    rebuild_fts(db)
    assert run(db, "count_notes_fts")[0]["n"] == 1
    assert len(execute(db, "notes_fts", "timeout", -1)) == 1


def test_search_input_is_quoted(seeded):
    assert fts_phrase('fail" OR x') == '"fail""" "OR" "x"'
    assert fts_phrase("   ") == ""
    for text in ('fail" OR notes:*', "NEAR(", "-timeout", "*"):
        found = search_notes(seeded, text)
        assert isinstance(found["Incident"], list)
    assert search_notes(seeded, "")["Incident"] == []


def test_search_notes_ranks_and_limits(seeded):
    found = search_notes(seeded, "timeout", limit=5)
    assert len(found["Incident"]) == 5
    assert all("timeout" in n.lower() for n in found["Notes"])


# --- Core and ORM -----------------------------------------------------


def test_list_tasks_filters(db_path):
    with closing(connect(db_path)) as conn:
        add_raw_agent(conn, 1, "scanner-001")
        add_raw_agent(conn, 2, "scanner-002")
        add_task(conn, 1, 1, "done", hours=0)
        add_task(conn, 2, 1, "failed", hours=1)
        add_task(conn, 3, 2, "failed", hours=2)
        add_task(conn, 4, 2, "queued", hours=3)
        conn.commit()
    engine = make_engine(db_path)
    try:
        with engine.connect() as conn:
            assert ids(list_tasks(conn)) == [1, 2, 3, 4]
            assert ids(list_tasks(conn, agent=1)) == [1, 2]
            assert ids(list_tasks(conn, status="failed")) == [2, 3]
            since = BASE + timedelta(hours=2)
            assert ids(list_tasks(conn, since=since)) == [3, 4]
            both = list_tasks(conn, agent=2, status="failed")
            assert ids(both) == [3]
            every = list_tasks(
                conn,
                agent=2,
                status="queued",
                since=since,
            )
            assert ids(every) == [4]
    finally:
        engine.dispose()


def test_list_tasks_binds_filter_values(db_path):
    engine = make_engine(db_path)
    try:
        with count_statements(engine) as seen:
            with engine.connect() as conn:
                list_tasks(conn, status="x' OR '1'='1")
        assert len(seen) == 1
        assert "?" in seen[0]
        assert "OR '1'" not in seen[0]
    finally:
        engine.dispose()


def test_orm_relationships(db_path):
    with closing(connect(db_path)) as conn:
        add_raw_agent(conn, 1, "scanner-001")
        add_task(conn, 1, 1)
        add_task(conn, 2, 1, "failed")
        conn.commit()
    with session_scope(db_path) as session:
        agent = session.get(Agent, 1)
        assert agent is not None
        assert [t.id for t in agent.tasks] == [1, 2]
        task = session.get(Task, 2)
        assert task is not None
        assert task.agent is agent


def test_orm_enforces_foreign_keys(db_path):
    with pytest.raises(Exception, match="FOREIGN KEY"):
        with session_scope(db_path) as session:
            session.add(
                Task(
                    id=1,
                    agent_id=99,
                    urgency=3,
                    name="scan subnet",
                    status="queued",
                    created_at=to_db_time(BASE),
                )
            )


def test_session_closed_after_error(db_path):
    opened = []
    with pytest.raises(RuntimeError):
        with session_scope(db_path) as session:
            opened.append(session)
            add_agent(
                session,
                id=1,
                name="scanner-001",
                kind="scanner",
                rack="rack-01",
                supervisor_id=None,
                capabilities="scan",
                created_at=to_db_time(BASE),
            )
            session.flush()
            raise RuntimeError("request failed")
    assert not opened[0].in_transaction()
    assert list(opened[0].identity_map) == []
    with closing(connect(db_path)) as conn:
        assert run(conn, "count_agents")[0]["n"] == 0


def test_no_n_plus_one_in_agent_listing(fleet_db):
    counts = {}
    results = {}
    for eager in ("lazy", "joined", "selectin"):
        with session_scope(fleet_db) as session:
            with count_statements(session.get_bind()) as seen:
                results[eager] = agents_with_tasks(session, 100, eager)
            counts[eager] = len(seen)
    assert counts["lazy"] == 101
    assert counts["joined"] == 1
    assert counts["selectin"] == 2
    assert results["lazy"] == results["joined"] == results["selectin"]
    assert len(results["lazy"]) == 100


def test_open_db_closes_on_error(db_path):
    with pytest.raises(ValueError):
        with open_db(db_path) as conn:
            raise ValueError("boom")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute(load("foreign_keys_state"))


# --- Injection --------------------------------------------------------


def test_sql_injection_fstring_vs_bound():
    name = "x' OR '1'='1"
    with closing(sqlite3.connect(":memory:")) as conn:
        execute(conn, "injection_create")
        for row_id, who in ((1, "alice"), (2, "bob"), (3, "carol")):
            execute(conn, "injection_insert", row_id, who)
        # The one allowed unsafe query.
        unsafe = "SELECT id, name FROM injection_demo " f"WHERE name = '{name}'"
        assert len(conn.execute(unsafe).fetchall()) == 3
        assert execute(conn, "injection_bound", name) == []
        assert len(execute(conn, "injection_bound", "bob")) == 1


def _sql_in_fstrings(source):
    # Find SQL in formatted strings.
    found = []
    for node in ast.walk(ast.parse(source)):
        parts = None
        if isinstance(node, ast.JoinedStr):
            parts = [
                v.value
                for v in node.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            ]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"
            and isinstance(node.func.value, ast.Constant)
            and isinstance(node.func.value.value, str)
        ):
            parts = [node.func.value.value]
        elif (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Mod)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
        ):
            parts = [node.left.value]
        if parts is not None and SQL_IN_TEXT.search(" ".join(parts)):
            found.append(node.lineno)
    return found


def test_fstring_detector_catches_planted_sql():
    planted = "\n".join(
        [
            "a = f\"SELECT id FROM t WHERE name = '{x}'\"",
            "b = 'DELETE FROM t WHERE id = {}'.format(x)",
            "c = 'UPDATE t SET a = %s' % x",
            "d = f'Took {s:.2f} s'",
            "e = f'Fleet database: {path}'",
            "f = f'  SQL WHERE     : {ms:7.2f} ms'",
            "g = f'{n} agents moved from {old} to {new}'",
            "h = 'drop table t where x = %s' % x",
            "i = f'CREATE VIRTUAL TABLE {name} USING fts5(x)'",
        ]
    )
    assert _sql_in_fstrings(planted) == [1, 2, 3, 8, 9]


def test_no_fstring_sql_anywhere():
    bad = {}
    for path in SCANNED:
        lines = _sql_in_fstrings(path.read_text(encoding="utf-8"))
        if lines:
            bad[str(path.relative_to(ROOT))] = lines
    assert bad == {}


# --- Alembic ----------------------------------------------------------


def _describe(conn):
    # Read the schema back as data.
    shape = {}
    for obj in execute(conn, "schema_objects"):
        name, kind = obj["name"], obj["type"]
        if kind != "table":
            shape[(kind, name)] = " ".join(obj["sql"].split())
            continue
        columns = [
            (
                c["name"],
                c["type"],
                bool(c["notnull"] or c["pk"]),
                c["dflt_value"],
                c["pk"],
            )
            for c in execute(conn, "table_columns", name)
        ]
        indexes = []
        for i in execute(conn, "table_indexes", name):
            cols = execute(conn, "index_columns", i["name"])
            indexes.append(
                (
                    i["name"],
                    i["unique"],
                    i["origin"],
                    i["partial"],
                    [c["name"] for c in cols],
                )
            )
        keys = [tuple(k) for k in execute(conn, "table_foreign_keys", name)]
        checks = (obj["sql"] or "").upper().count("CHECK (")
        shape[(kind, name)] = (columns, indexes, keys, checks)
    return shape


def test_db_rebuilds_from_migrations(tmp_path):
    built = tmp_path / "migrated.db"
    mirror = tmp_path / "schema.db"
    migrate(built)
    with closing(connect(mirror)) as conn:
        init_schema(conn)
    with closing(connect(built)) as a, closing(connect(mirror)) as b:
        assert execute(a, "alembic_head")[0]["version_num"] == HEAD
        shape = _describe(a)
        assert shape == _describe(b)
        assert ("table", FTS) in shape
        assert ("index", "agents_name_clean") in shape
        assert len(shape) > 20


def _columns(path, table="agents"):
    with closing(connect(path)) as conn:
        return [c["name"] for c in execute(conn, "table_columns", table)]


def _has_fts(path):
    with closing(connect(path)) as conn:
        names = {o["name"] for o in execute(conn, "schema_objects")}
    return FTS in names


def test_migration_downgrade_works(tmp_path):
    path = tmp_path / "fleet.db"
    migrate(path)

    with closing(connect(path)) as conn:
        add_raw_agent(conn, 1, "  SCANNER-001", rack="rack-20")
        conn.commit()

    # Undo 0005: notes column disappears.
    downgrade(path, "-1")
    assert "notes" not in _columns(path)
    assert _has_fts(path)
    assert "region" in _columns(path)

    # Undo through 0003: FTS and 0004 changes disappear.
    downgrade(path, "0003")
    assert not _has_fts(path)
    assert "region" in _columns(path)
    assert "name_clean" in _columns(path)

    # Undo to 0001: region and name_clean disappear.
    downgrade(path, "0001")
    assert "region" not in _columns(path)
    assert "name_clean" not in _columns(path)

    # Rebuild to the latest revision.
    migrate(path)

    assert _columns(path)[-3:] == ["region", "name_clean", "notes"]
    assert _has_fts(path)

    with closing(connect(path)) as conn:
        row = run(conn, "agent_regions")[0]
        assert (row["region"], row["name_clean"]) == (
            "west",
            "scanner-001",
        )
        assert execute(conn, "alembic_head")[0]["version_num"] == HEAD


def test_legacy_db_upgrades_in_place(tmp_path):
    path = tmp_path / "legacy.db"
    migrate(path, "0001")
    with closing(connect(path)) as conn:
        run(conn, "drop_alembic_version")
        run(
            conn,
            "legacy_insert_agent",
            id=1,
            name=" Router-001 ",
            kind="router",
            rack="rack-07",
            supervisor_id=None,
            capabilities="route",
            created_at=to_db_time(BASE),
        )
        add_incident(conn, 1, "Health check failed, restarted")
        conn.commit()
    migrate(path)
    with closing(connect(path)) as conn:
        row = run(conn, "agent_regions")[0]
        assert (row["region"], row["name_clean"]) == ("south", "router-001")
        assert run(conn, "count_notes_fts")[0]["n"] == 1
        assert len(execute(conn, "notes_fts", "failing", -1)) == 1
        assert execute(conn, "alembic_head")[0]["version_num"] == HEAD


def test_orm_columns_match_migrated_schema(tmp_path):
    path = tmp_path / "test.db"

    migrate(path)

    orm_columns = [column.name for column in Agent.__table__.columns]

    assert orm_columns == _columns(path)
