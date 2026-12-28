from contextlib import closing

import streamlit as st

from src.brand import BRAND
from src.fleet_data import (
    FLEET_CHART_HEIGHT,
    SEARCH_DEFAULT,
    SEARCH_LIMIT,
    SYNTHETIC_CAPTION,
    breaches_by_hour,
    db_labels,
    open_fleet,
    queued_tasks,
    search_notes,
    sla_cards,
    slowest_agents,
)
from src.fleet_seed import FLEET_NOW

labels = db_labels()

st.title("🛰 Fleet")
st.caption(f"Fleet memory in {labels['db']}, as of {FLEET_NOW} UTC")

with closing(open_fleet()) as conn:
    cards = sla_cards(conn)
    slowest = slowest_agents(conn)
    queue = queued_tasks(conn)
    by_hour = breaches_by_hour(conn)

st.divider()
st.subheader("📏 SLA by task (lead_time_s)")
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("SLA_OK (< 60 s)", cards["SLA_OK"])
c2.metric("SLA_WARN (< 300 s)", cards["SLA_WARN"])
c3.metric("SLA_BREACH (300-900 s)", cards["SLA_BREACH"])
c4.metric("SLA_CRITICAL (> 900 s)", cards["SLA_CRITICAL"])
c5.metric("Breach rate", f"{cards['breach_rate_pct']}%")
c6.metric("Active agents", cards["active_agents"])
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🐢 Slowest 10 agents (run_time_s)")
st.dataframe(slowest, hide_index=True)
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("⏳ Queued over 5 minutes")
if queue["Task"]:
    st.dataframe(queue, hide_index=True)
else:
    st.info("No task has waited over 5 minutes.")
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🕒 Breaches by hour of day (UTC)")
st.bar_chart(
    by_hour,
    x="Hour (UTC)",
    y="Breaches",
    height=FLEET_CHART_HEIGHT,
    color=BRAND.accent,
)
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🔎 Search incident notes")
words = st.text_input(
    "Words to find (stemmed: 'failing' finds 'failed')",
    SEARCH_DEFAULT,
)
with closing(open_fleet()) as conn:
    found = search_notes(conn, words)
if found["Incident"]:
    st.dataframe(found, hide_index=True)
    shown = len(found["Incident"])
    rank = labels["rank"]
    st.caption(f"{shown} best by {rank} (limit {SEARCH_LIMIT})")
else:
    st.info("No incident note matches those words.")
st.caption(SYNTHETIC_CAPTION)
