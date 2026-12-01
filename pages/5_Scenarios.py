"""Scenarios page. Owner: Person 5."""
from pathlib import Path

import streamlit as st

from core.scenarios import load_scenarios, run_scenarios
from ui_common import setup_page

setup_page("Scenarios")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

# data/scenarios.json sits at the project root, one level above pages/
SCENARIO_FILE = Path(__file__).resolve().parent.parent / "data" / "scenarios.json"
scenarios = load_scenarios(SCENARIO_FILE)
names = [s["name"] for s in scenarios]

chosen = st.multiselect("Scenarios to run (the Base case is always included)", names, default=names)

if st.button("Run scenarios"):
    selected = [s for s in scenarios if s["name"] in chosen]
    with st.spinner("Solving the base case and each scenario..."):
        kpis, results = run_scenarios(st.session_state.data, selected, st.session_state.params, verbose=False)
    st.session_state.scenario_kpis = kpis
    st.session_state.scenario_results = results

kpis = st.session_state.get("scenario_kpis")
if kpis is not None:
    st.subheader("Comparison of the KPIs")
    st.dataframe(kpis.set_index("scenario"))

    solved = kpis[kpis["status"] == "optimal"].set_index("scenario")
    st.subheader("Total cost by scenario")
    st.bar_chart(solved["total_cost"])

    failed = kpis[kpis["status"] != "optimal"]
    for _, row in failed.iterrows():
        st.error(f"{row['scenario']}: {row['status']}")
