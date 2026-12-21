from contextlib import closing

import streamlit as st

from src.brand import BRAND
from src.fleet_data import (
    FLEET_CHART_HEIGHT,
    SYNTHETIC_CAPTION,
    open_fleet,
)
from src.fleet_seed import FLEET_NOW
from src.insights_data import (
    MOVING_WINDOW,
    agent_choices,
    default_agent,
    degrading,
    degrading_caption,
    delegation_chain,
    flagged_line,
    idle_agents,
    leaderboard,
    trend,
)

TREND_GREY = "#9CA3AF"

st.title("🔭 Fleet Insights")
st.caption(f"Joins, chains, ranks and trends, as of {FLEET_NOW} UTC")

with closing(open_fleet()) as conn:
    idle = idle_agents(conn)
    names = agent_choices(conn)
    start = default_agent(conn)
    board = leaderboard(conn)
    flagged = degrading(conn)
    rule_note = degrading_caption(conn)

st.divider()
st.subheader("💤 Idle agents (no task ever)")
if idle["Agent"]:
    st.dataframe(idle, hide_index=True)
else:
    st.info("Every agent has run at least one task.")
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🔗 Delegation chain")
ids = list(names)
chosen = st.selectbox(
    "Agent",
    ids,
    index=ids.index(start),
    format_func=lambda i: f"{names[i].strip()} (id {i})",
)
with closing(open_fleet()) as conn:
    chain = delegation_chain(conn, chosen)
    runs = trend(conn, chosen)
st.dataframe(chain, hide_index=True)
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🏁 Leaderboard (avg run_time_s, fastest first)")
st.dataframe(board, hide_index=True)
st.caption("Tied agents share a place (DENSE_RANK).")
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader(f"📈 Run time trend for {names[chosen].strip()}")
if runs["Run"]:
    st.line_chart(
        runs,
        x="Run",
        y=["run_time_s", f"{MOVING_WINDOW}-run average"],
        height=FLEET_CHART_HEIGHT,
        color=[TREND_GREY, BRAND.accent],
    )
else:
    st.info("This agent has no finished runs yet.")
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("⚠️ Degrading (last 3 runs each slower)")
st.info(flagged_line(len(flagged["Agent id"])))
st.dataframe(
    {k: v for k, v in flagged.items() if k != "Agent id"},
    hide_index=True,
)
st.caption(rule_note)
st.caption(SYNTHETIC_CAPTION)
