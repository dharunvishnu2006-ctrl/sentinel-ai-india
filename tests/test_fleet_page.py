from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from src import fleet_data
from src.fleet_data import (
    FLEET_CHART_HEIGHT,
    SEARCH_DEFAULT,
    SYNTHETIC_CAPTION,
)

ROOT = Path(__file__).resolve().parents[1]
PAGE = str(ROOT / "views" / "fleet.py")
# B3 adds the notes search panel.
PANELS = [
    "📏 SLA by task (lead_time_s)",
    "🐢 Slowest 10 agents (run_time_s)",
    "⏳ Queued over 5 minutes",
    "🕒 Breaches by hour of day (UTC)",
    "🔎 Search incident notes",
]


def _run_fleet_page():
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.run()
    assert not at.exception
    return at


def test_fleet_bar_charts_fixed_height():
    calls = []
    real = st.bar_chart

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    with patch("streamlit.bar_chart", spy):
        _run_fleet_page()
    assert FLEET_CHART_HEIGHT == 220
    assert calls
    for kwargs in calls:
        assert kwargs.get("height") == 220


def test_fleet_panels_carry_synthetic_caption():
    at = _run_fleet_page()
    captions = [c.value for c in at.caption]
    assert [s.value for s in at.subheader] == PANELS
    assert captions.count(SYNTHETIC_CAPTION) == len(PANELS)


def test_fleet_cards_match_database():
    at = _run_fleet_page()
    shown = {m.label: m.value for m in at.metric}

    with closing(fleet_data.open_fleet()) as conn:
        cards = fleet_data.sla_cards(conn)
        by_hour = fleet_data.breaches_by_hour(conn)

    assert shown["SLA_OK (< 60 s)"] == str(cards["SLA_OK"])
    assert shown["SLA_WARN (< 300 s)"] == str(cards["SLA_WARN"])
    assert shown["SLA_BREACH (300-900 s)"] == str(cards["SLA_BREACH"])
    assert shown["SLA_CRITICAL (> 900 s)"] == str(cards["SLA_CRITICAL"])
    assert shown["Breach rate"] == f"{cards['breach_rate_pct']}%"
    assert shown["Active agents"] == str(cards["active_agents"])

    assert sum(by_hour["Breaches"]) == (cards["SLA_BREACH"] + cards["SLA_CRITICAL"])


def test_fleet_data_loaders():
    with closing(fleet_data.open_fleet()) as conn:
        slowest = fleet_data.slowest_agents(conn)
        queue = fleet_data.queued_tasks(conn)
        by_hour = fleet_data.breaches_by_hour(conn)
    assert list(slowest) == ["Agent", "Runs", "Avg run_time_s"]
    assert len(slowest["Agent"]) == 10
    assert list(queue)[0] == "Task" and "Queued (s)" in queue
    assert all(s > 300 for s in queue["Queued (s)"])
    assert by_hour["Hour (UTC)"] == list(range(24))
    assert sum(by_hour["Breaches"]) > 0


def test_fleet_page_search_box():
    at = _run_fleet_page()
    box = at.text_input[0]
    assert box.value == SEARCH_DEFAULT
    box.input("failing").run()
    assert not at.exception
    shown = at.dataframe[-1].value
    with closing(fleet_data.open_fleet()) as conn:
        expected = fleet_data.search_notes(conn, "failing")
    assert expected["Incident"]
    assert list(shown["Incident"]) == expected["Incident"]
    assert all("failed" in n.lower() for n in shown["Notes"])


def test_fleet_page_search_no_match():
    at = _run_fleet_page()
    at.text_input[0].input("zebra").run()
    assert not at.exception
    assert len(at.dataframe) == 2
    assert at.info[-1].value == "No incident note matches those words."


DB_TIME_TEXT = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"


def test_fleet_page_names_sqlite():
    at = _run_fleet_page()
    captions = [c.value for c in at.caption]
    assert captions[0].startswith("Fleet memory in SQLite,")
    assert any(" best by bm25 " in c for c in captions)
    assert not any("PostgreSQL" in c or "ts_rank" in c for c in captions)


def test_fleet_page_times_plain_utc():
    at = _run_fleet_page()
    queue, found = at.dataframe[1].value, at.dataframe[2].value
    assert len(queue) and len(found)
    assert queue["Created (UTC)"].str.match(DB_TIME_TEXT).all()
    assert found["Opened (UTC)"].str.match(DB_TIME_TEXT).all()
