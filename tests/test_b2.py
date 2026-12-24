import hashlib
import logging
import re
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import bootstrap
from src.bootstrap import ensure_fleet_db, stored_seed_version
from src.db import connect, init_schema, to_db_time
from src.fleet_data import SYNTHETIC_CAPTION, sla_cards
from src.fleet_seed import FLEET_SEED_VERSION
from src.insights_data import (
    CHAIN_LIMIT,
    chain_python_loop,
    chance_odds,
    default_agent,
    degrading,
    degrading_caption,
    delegation_chain,
    flagged_line,
)
from src.queries import all_queries, load, run

ROOT = Path(__file__).resolve().parents[1]
PAGE = str(ROOT / "views" / "insights.py")
BASE = datetime(2026, 12, 1, 12, 0, 0)
RECRUIT_IDS = [201, 202, 203, 204, 205, 206]
TRAPS = {"lag_without_order"}


@pytest.fixture
def db(tmp_path):
    with closing(connect(tmp_path / "t.db")) as conn:
        init_schema(conn)
        yield conn


@pytest.fixture(scope="module")
def seeded(fleet_db):
    with closing(connect(fleet_db)) as conn:
        yield conn


def add_agent(conn, agent_id, supervisor_id=None, kind="scanner", rack="rack-01"):
    run(
        conn,
        "insert_agent",
        id=agent_id,
        name=f"{kind}-{agent_id:03d}",
        kind=kind,
        rack=rack,
        supervisor_id=supervisor_id,
        capabilities="scan,triage",
        created_at=to_db_time(BASE - timedelta(days=30)),
    )


def add_run(conn, task_id, agent_id, run_s, finish_s=None, made_s=None):
    # Insert one finished task run.
    finish = task_id * 1000 if finish_s is None else finish_s
    made = finish - run_s - 1 if made_s is None else made_s
    run(
        conn,
        "insert_task",
        id=task_id,
        agent_id=agent_id,
        urgency=3,
        name="scan subnet",
        status="done",
        created_at=to_db_time(BASE + timedelta(seconds=made)),
        started_at=to_db_time(BASE + timedelta(seconds=finish - run_s)),
        finished_at=to_db_time(BASE + timedelta(seconds=finish)),
    )


def add_runs(conn, agent_runs):
    # Insert runs per agent, in order.
    task_id = 0
    for agent_id, times in agent_runs.items():
        for run_s in times:
            task_id += 1
            add_run(conn, task_id, agent_id, run_s)


def make_b1_file(path):
    # Build agents, no version, no B2 tables.
    with closing(connect(path)) as conn:
        init_schema(conn)
        for agent_id in (1, 2, 3):
            add_agent(conn, agent_id)
        add_run(conn, 1, 1, 10)
        run(conn, "drop_heartbeats")
        run(conn, "drop_fleet_meta")
        conn.commit()


def checksum(conn):
    digest = hashlib.sha256()
    for row in run(conn, "task_rows_in_order"):
        digest.update(repr(tuple(row)).encode())
    return digest.hexdigest()


def by(rows, key):
    return [r[key] for r in rows]


# --- Seed version and upgrade -----------------------------------------


def test_b1_database_upgraded_on_start(tmp_path, caplog):
    path = tmp_path / "fleet.db"
    make_b1_file(path)
    with caplog.at_level(logging.INFO, logger="sentinel.bootstrap"):
        counts = ensure_fleet_db(path)
    assert counts["agents"] == 206
    assert counts["heartbeats"] > 0
    with closing(connect(path)) as conn:
        assert stored_seed_version(conn) == FLEET_SEED_VERSION
    expected = f"rebuilt: seed version 1 -> {FLEET_SEED_VERSION}"
    assert expected in caplog.text


def test_current_database_left_alone(tmp_path, caplog, monkeypatch):
    path = tmp_path / "fleet.db"
    first = ensure_fleet_db(path)
    with closing(connect(path)) as conn:
        before = checksum(conn)

    def boom(*args, **kwargs):
        raise AssertionError("seed must not run")

    monkeypatch.setattr(bootstrap, "seed", boom)
    with caplog.at_level(logging.INFO, logger="sentinel.bootstrap"):
        second = ensure_fleet_db(path)
    assert second == first
    with closing(connect(path)) as conn:
        assert checksum(conn) == before
    assert "rebuilt" not in caplog.text
    assert "already seeded" in caplog.text


def test_failed_rebuild_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "fleet.db"
    make_b1_file(path)

    def half_seed(conn, size="standard"):
        add_agent(conn, 50)
        raise RuntimeError("seed failed halfway")

    monkeypatch.setattr(bootstrap, "seed", half_seed)
    with pytest.raises(RuntimeError):
        ensure_fleet_db(path)
    with closing(connect(path)) as conn:
        assert by(run(conn, "agent_names"), "id") == [1, 2, 3]
        assert run(conn, "get_seed_version") == []
        assert stored_seed_version(conn) == 1


def test_recruits_are_idle_and_active(seeded):
    assert by(run(seeded, "idle_agents"), "id") == RECRUIT_IDS
    active = by(run(seeded, "active_agents"), "id")
    assert set(RECRUIT_IDS) <= set(active)
    assert sla_cards(seeded)["active_agents"] == 199


def test_b1_task_numbers_unchanged(seeded):
    cards = sla_cards(seeded)
    assert cards["SLA_OK"] == 6803
    assert cards["SLA_WARN"] == 2988
    assert cards["SLA_BREACH"] + cards["SLA_CRITICAL"] == 295
    assert cards["breach_rate_pct"] == 2.92


# --- Joins ------------------------------------------------------------


def test_idle_agents_appear_in_left_join(db):
    for agent_id in (1, 2, 3):
        add_agent(db, agent_id)
    add_runs(db, {1: [10, 20], 2: [30]})
    inner = run(db, "count_agents_inner_tasks")[0]["n"]
    left = run(db, "count_agents_left_tasks")[0]["n"]
    idle = by(run(db, "idle_agents"), "id")
    assert (inner, left) == (3, 4)
    assert left - inner == len(idle)
    assert idle == [3]
    rows = run(db, "agents_left_tasks")
    assert [r["task_id"] for r in rows if r["agent_id"] == 3] == [None]
    assert 3 not in by(run(db, "agents_inner_tasks"), "agent_id")


def test_seeded_left_minus_inner_is_idle(seeded):
    inner = run(seeded, "count_agents_inner_tasks")[0]["n"]
    left = run(seeded, "count_agents_left_tasks")[0]["n"]
    assert left - inner == len(RECRUIT_IDS)


def test_full_outer_join_finds_both_orphans(db):
    add_agent(db, 1)
    add_agent(db, 2)
    for agent_id in (1, 99):
        run(db, "insert_heartbeat", agent_id=agent_id, at=to_db_time(BASE))
    coverage = {
        (r["agent_id"], r["beat_agent_id"]): r["coverage"]
        for r in run(db, "heartbeat_coverage")
    }
    assert coverage == {
        (1, 1): "ok",
        (2, None): "no_heartbeat",
        (None, 99): "unknown_agent",
    }
    orphans = run(db, "heartbeat_orphans")
    assert by(orphans, "coverage") == ["no_heartbeat", "unknown_agent"]


def test_self_join_names_supervisor(db):
    add_agent(db, 1)
    add_agent(db, 2, supervisor_id=1)
    rows = run(db, "agent_supervisor")
    assert by(rows, "supervisor_name") == [None, "scanner-001"]


def test_correlated_join_and_cte_agree(db):
    for agent_id in (1, 2, 3):
        add_agent(db, agent_id)
    # Make fleet mean 25 s.
    add_runs(db, {1: [10, 10], 2: [20], 3: [60]})
    for name in (
        "slower_than_fleet_correlated",
        "slower_than_fleet_join",
        "slower_than_fleet_cte",
    ):
        rows = run(db, name)
        assert by(rows, "agent_id") == [3], name
        assert rows[0]["avg_run_time_s"] == 60


def test_seeded_slower_than_fleet_agree(seeded):
    found = [
        by(run(seeded, name), "agent_id")
        for name in (
            "slower_than_fleet_correlated",
            "slower_than_fleet_join",
            "slower_than_fleet_cte",
        )
    ]
    assert found[0] and found[0] == found[1] == found[2]


def test_offline_failures_joins_three_tables(db):
    add_agent(db, 1)
    run(
        db,
        "insert_event",
        agent_id=1,
        kind="status_change",
        payload="offline",
        at=to_db_time(BASE),
    )
    for task_id, made in ((1, 60), (2, 2000)):
        run(
            db,
            "insert_task",
            id=task_id,
            agent_id=1,
            urgency=3,
            name="scan subnet",
            status="failed",
            created_at=to_db_time(BASE + timedelta(seconds=made)),
            started_at=to_db_time(BASE + timedelta(seconds=made + 1)),
            finished_at=to_db_time(BASE + timedelta(seconds=made + 5)),
        )
    assert by(run(db, "offline_failures"), "task_id") == [1]


# --- CTEs and chains --------------------------------------------------


def test_overloaded_cte_threshold(db):
    add_agent(db, 1)
    add_agent(db, 2)
    add_runs(db, {1: [10] * 21, 2: [10] * 20})
    rows = run(db, "overloaded_agents")
    assert by(rows, "agent_id") == [1]
    assert rows[0]["n_tasks"] == 21


def test_recursive_cte_stops_on_cycle(db):
    add_agent(db, 1)
    add_agent(db, 2, supervisor_id=1)
    add_agent(db, 3, supervisor_id=2)
    run(db, "set_supervisor", agent_id=1, supervisor_id=3)
    rows = run(db, "delegation_chain", agent_id=3)
    depths = by(rows, "depth")
    assert depths == list(range(CHAIN_LIMIT + 1))
    assert max(depths) == 10
    assert by(rows, "agent_id")[:4] == [3, 2, 1, 3]
    assert chain_python_loop(db, 3) == by(rows, "agent_id")


def test_chain_sql_matches_python_loop(seeded):
    for agent_id in (1, 7, 30, 150, 203):
        rows = run(seeded, "delegation_chain", agent_id=agent_id)
        assert by(rows, "agent_id") == chain_python_loop(seeded, agent_id)
        assert rows[-1]["supervisor_id"] is None
    shown = delegation_chain(seeded, 150)
    assert shown["Depth"] == [0, 1, 2]
    assert shown["Reports to"][-1] == "-"


# --- Ranking ----------------------------------------------------------


def test_dense_rank_ties_share_a_rank(db):
    for agent_id in (1, 2, 3, 4):
        add_agent(db, agent_id)
    add_runs(db, {1: [10], 2: [20], 3: [20], 4: [30]})
    rows = {r["agent_id"]: r for r in run(db, "rank_side_by_side")}
    tied = rows[2], rows[3]
    assert tied[0]["by_row_number"] != tied[1]["by_row_number"]
    assert tied[0]["by_rank"] == tied[1]["by_rank"] == 2
    assert tied[0]["by_dense_rank"] == tied[1]["by_dense_rank"] == 2
    assert rows[4]["by_rank"] == 4
    assert rows[4]["by_dense_rank"] == 3
    board = {r["agent_id"]: r["place"] for r in run(db, "leaderboard")}
    assert board == {1: 1, 2: 2, 3: 2, 4: 3}


def test_leaderboard_never_uses_row_number():
    sql = load("leaderboard")
    assert not re.search(r"ROW_NUMBER\s*\(", sql, re.I)
    assert re.search(r"DENSE_RANK\s*\(", sql, re.I)


def test_slower_than_pct_direction(db):
    for agent_id in (1, 2, 3, 4, 5):
        add_agent(db, agent_id)
    add_runs(db, {1: [10], 2: [20], 3: [30], 4: [40], 5: [50]})
    rows = run(db, "leaderboard")
    pct = {r["agent_id"]: r["slower_than_pct"] for r in rows}
    assert pct[1] == 0
    assert pct[5] == 100 == max(pct.values())
    ordered = [pct[a] for a in (1, 2, 3, 4, 5)]
    assert ordered == sorted(set(ordered))
    assert ordered == [0, 25, 50, 75, 100]


def test_best_per_kind_keeps_ties(db):
    add_agent(db, 1, kind="scanner")
    add_agent(db, 2, kind="scanner")
    add_agent(db, 3, kind="profiler")
    add_agent(db, 4, kind="profiler")
    add_runs(db, {1: [10], 2: [20], 3: [15], 4: [15]})
    rows = run(db, "best_per_kind")
    assert [(r["kind"], r["agent_id"]) for r in rows] == [
        ("profiler", 3),
        ("profiler", 4),
        ("scanner", 1),
    ]


def test_fastest_per_rack_keeps_ties(db):
    add_agent(db, 1, rack="rack-01")
    add_agent(db, 2, rack="rack-01")
    add_agent(db, 3, rack="rack-01")
    add_agent(db, 4, rack="rack-02")
    add_agent(db, 5, rack="rack-02")

    add_runs(
        db,
        {
            1: [10],
            2: [10],
            3: [20],
            4: [15],
            5: [25],
        },
    )

    rows = run(db, "fastest_per_rack")

    assert [(r["rack"], r["agent_id"]) for r in rows] == [
        ("rack-01", 1),
        ("rack-01", 2),
        ("rack-02", 4),
    ]

    assert all(r["rack_place"] == 1 for r in rows)


def test_percent_rank_and_ntile(db):
    for agent_id in (1, 2, 3, 4):
        add_agent(db, agent_id)
    add_runs(db, {1: [10], 2: [20], 3: [30], 4: [40]})
    rows = run(db, "rank_distribution")
    assert by(rows, "pct_rank") == pytest.approx([0, 1 / 3, 2 / 3, 1])
    assert by(rows, "cume_dist") == pytest.approx([0.25, 0.5, 0.75, 1])
    assert by(rows, "quartile") == [1, 2, 3, 4]


# --- Trends -----------------------------------------------------------


def test_lag_needs_order_by(db):
    add_agent(db, 1)
    # Insert ids in reverse time order.
    for task_id, run_s in ((1, 40), (2, 30), (3, 20), (4, 10)):
        add_run(db, task_id, 1, run_s, finish_s=10_000 - task_id * 100)
    good = run(db, "run_lag", agent_id=1)
    trap = run(db, "lag_without_order", agent_id=1)
    assert by(good, "run_time_s") == [10, 20, 30, 40]
    assert by(good, "prev_run_time_s") == [None, 10, 20, 30]
    assert by(trap, "prev_run_time_s") != by(good, "prev_run_time_s")


def test_degrading_agent_found(db):
    for agent_id in (1, 2, 3, 4):
        add_agent(db, agent_id)
    add_runs(
        db,
        {
            1: [50, 10, 20, 30, 40],
            2: [40, 30, 20, 10],
            3: [10, 20, 30, 25],
            4: [10, 20, 30],
        },
    )
    rows = run(db, "degrading_agents")
    assert by(rows, "agent_id") == [1]
    row = rows[0]
    last4 = [row[k] for k in ("prev3", "prev2", "prev1")]
    assert last4 + [row["last_run_time_s"]] == [10, 20, 30, 40]


def test_first_value_baseline(db):
    add_agent(db, 1)
    add_runs(db, {1: [10, 25, 5]})
    rows = run(db, "baseline_first_value", agent_id=1)
    assert by(rows, "baseline_s") == [10, 10, 10]
    assert by(rows, "vs_baseline_s") == [0, 15, -5]


def test_last_value_default_frame_trap(db):
    add_agent(db, 1)
    add_runs(db, {1: [10, 20, 30]})
    trap = run(db, "last_value_default_frame", agent_id=1)
    full = run(db, "last_value_full_frame", agent_id=1)
    assert by(trap, "last_run_time_s") == [10, 20, 30]
    assert by(full, "last_run_time_s") == [30, 30, 30]


def test_moving_average_and_running_total(db):
    add_agent(db, 1)
    add_runs(db, {1: [10, 20, 30, 40, 50, 60, 70, 80]})
    rows = run(db, "moving_avg_7", agent_id=1)
    averages = by(rows, "moving_avg_7_s")
    assert by(rows, "run_no") == list(range(1, 9))
    assert averages[0] == 10
    assert averages[6] == 40
    assert averages[7] == 50
    totals = by(run(db, "running_total_tasks"), "running_total")
    assert totals[-1] == 8
    assert totals == sorted(totals)


def test_running_total_across_days(db):
    add_agent(db, 1)
    day = 86_400
    for task_id, made in enumerate((0, 60, day, day + 60, day + 120), 1):
        add_run(db, task_id, 1, 5, finish_s=made + 10, made_s=made)
    rows = run(db, "running_total_tasks")
    assert by(rows, "n_tasks") == [2, 3]
    assert by(rows, "running_total") == [2, 5]


def _over_clauses(sql):
    # Return the text inside each OVER.
    found = []
    for mark in re.finditer(r"OVER\s*\(", sql, re.I):
        depth, i = 1, mark.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(sql[i], 0)
            i += 1
        found.append(sql[mark.end() : i - 1])
    return found


def test_window_functions_have_order_by():
    checked = 0
    for name, sql in all_queries().items():
        for clause in _over_clauses(sql):
            has_order = "ORDER BY" in clause.upper()
            if name in TRAPS:
                assert not has_order, name
            else:
                assert has_order, name
                checked += 1
    assert checked >= 20


# --- Page -------------------------------------------------------------


def test_insights_page_runs(seeded):
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.run()
    assert not at.exception
    assert len(at.subheader) == 5
    captions = [c.value for c in at.caption]
    assert captions.count(SYNTHETIC_CAPTION) == len(at.subheader)
    assert at.selectbox[0].value == default_agent(seeded)
    # Count flags; never name one agent.
    n_flagged = len(degrading(seeded)["Agent id"])
    line = f"{n_flagged} agents flagged by the rule, not diagnosed."
    assert line in [i.value for i in at.info]
    assert not at.warning and not at.success
    assert degrading_caption(seeded) in captions
    at.selectbox[0].set_value(RECRUIT_IDS[0]).run()
    assert not at.exception
    assert line in [i.value for i in at.info]


def test_degrading_caption_states_chance_rate(seeded):
    assert chance_odds() == 24
    note = degrading_caption(seeded)
    assert note.startswith("Simple rule: the last 3 runs each slower.")
    assert "about 1 in 24 agents trip it by chance" in note
    assert "(about 8 of 199)" in note
    assert "a prompt to look, not a diagnosis" in note
    assert note.endswith("A statistical check arrives in S26.")


def test_flagged_line_wording():
    assert flagged_line(1) == "1 agent flagged by the rule, not diagnosed."
    assert flagged_line(6) == "6 agents flagged by the rule, not diagnosed."
