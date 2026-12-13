"""Dashboard page: the main numbers and charts of the last run. Owner: Person 5."""
import streamlit as st

from ui_common import run_models, setup_page
from ui_style import bar, donut, download_results, kpi_row, line, currency_unit

setup_page("Dashboard")
st.caption("All the key figures of the last run. Hover a chart for exact values.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

if st.session_state.result is None:
    st.info("No results yet. Run the models to fill the dashboard.")
    if st.button("Run the models", type="primary"):
        if run_models():
            st.rerun()
    st.stop()

result = st.session_state.result
k = result["kpis"]
tables = result["tables"]

st.subheader("Costs")
kpi_row(k, ["total_cost", "capex", "energy_cost", "startup_cost", "unserved_penalty"])
st.subheader("Servers and service quality")
kpi_row(k, ["servers_used", "avg_servers_on", "avg_utilisation_pct", "unserved_pct", "avg_latency_ms", "p95_latency_ms"])
st.subheader("Energy")
kpi_row(k, ["energy_kwh", "co2_kg", "renewable_pct"])

st.divider()
left, right = st.columns(2)
with left:
    import pandas as pd
    costs = pd.Series({"Purchase (capex)": k["capex"], "Energy": k["energy_cost"], "Start-ups": k["startup_cost"],
                       "Unserved penalty": k["unserved_penalty"]})
    donut(costs[costs > 0], f"Where the money goes ({currency_unit()})", description="Breakdown of model-horizon cost: amortised servers, energy, startups and unmet demand.")
    on = tables["schedule"].groupby("period")["on"].sum().rename("Servers ON").to_frame()
    line(on, "Servers switched on in each period", "Period", "Servers", step=True, description="M2 chooses how many servers are active at each period.")
with right:
    energy = tables["energy"].pivot_table(index="period", columns="source", values="kw", aggfunc="sum").fillna(0)
    line(energy, "Power by source", "Period", "Power (kW)", area=True, description="Power supplied by each energy source as demand changes.")
    hosted = tables["placement"].groupby("dc_id")["service_id"].count().rename("Replicas").to_frame()
    bar(hosted, "Service replicas hosted in each data center", "Data center", "Replicas", description="M1 distributes service copies among candidate data centers.")

st.divider()
download_results(result)
with st.expander("Result tables"):
    for name, table in tables.items():
        st.markdown(f"**{name}**")
        st.dataframe(table, hide_index=True)

st.caption(f"Solve time: {k['solve_s']} s. Capacity margin from the feedback loop: x{k['feedback_margin']}.")
