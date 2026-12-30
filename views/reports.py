import streamlit as st

from src.fleet_data import SYNTHETIC_CAPTION
from src.reports_data import ReplicaUnavailable, load_reports

st.title("📑 Reports")

# Check the replica before showing anything.
try:
    reports = load_reports()
except ReplicaUnavailable as error:
    st.error(str(error))
    st.stop()

st.caption("Read from the PostgreSQL replica, never from the primary")
if reports.last_change:
    st.caption(f"Last change on the replica: {reports.last_change} UTC")
else:
    st.caption("The replica has copied no change since it started")
if not reports.receiving:
    st.warning(
        "The replica is not connected to the primary. "
        "These reports may be out of date."
    )

st.divider()
st.subheader("🗺 Totals by region")
st.dataframe(reports.regions, hide_index=True)
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🤖 Totals by agent")
if reports.agents:
    region = st.selectbox("Region", list(reports.agents))
    st.dataframe(reports.agents[region], hide_index=True)
else:
    st.info("There are no tasks yet.")
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("🔻 Task funnel")
st.dataframe(reports.funnel, hide_index=True)
st.caption(
    f"Finished includes {reports.failed:,} failed tasks. "
    "Within SLA means a lead time under 300 s."
)
st.caption(SYNTHETIC_CAPTION)

st.divider()
st.subheader("📅 Agents by joining week")
st.dataframe(reports.cohorts, hide_index=True)
st.caption("Weeks start on Monday (UTC). Percentages: of finished tasks.")
st.caption(SYNTHETIC_CAPTION)
