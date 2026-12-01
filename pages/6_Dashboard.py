"""Dashboard page: the main numbers of the last run. Owner: Ranime."""
import pandas as pd
import streamlit as st

from ui_common import run_models, setup_page

setup_page("Dashboard")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

if st.session_state.result is None:
    st.info("No results yet. Run the models to fill the dashboard.")
    if st.button("Run the models"):
        if run_models():
            st.rerun()
    st.stop()

result = st.session_state.result
k = result["kpis"]
tables = result["tables"]

# 1. Costs
st.subheader("Costs")
c = st.columns(5)
c[0].metric("Total cost", k["total_cost"])
c[1].metric("Capex (servers)", k["capex"])
c[2].metric("Energy", k["energy_cost"])
c[3].metric("Start-ups", k["startup_cost"])
c[4].metric("Unserved penalty", k["unserved_penalty"])

# 2. Servers and service quality
st.subheader("Servers and service quality")
c = st.columns(6)
c[0].metric("Servers used", k["servers_used"])
c[1].metric("Average servers ON", k["avg_servers_on"])
c[2].metric("Average utilisation (%)", k["avg_utilisation_pct"])
c[3].metric("Unserved demand (%)", k["unserved_pct"])
c[4].metric("Average latency (ms)", k["avg_latency_ms"])
c[5].metric("p95 latency (ms)", k["p95_latency_ms"])

# 3. Energy
st.subheader("Energy")
c = st.columns(3)
c[0].metric("Energy (kWh)", k["energy_kwh"])
c[1].metric("CO2 (kg)", k["co2_kg"])
c[2].metric("Renewable share (%)", k["renewable_pct"])

# 4. Charts built from the result tables
left, right = st.columns(2)
with left:
    st.markdown("**Cost breakdown**")
    breakdown = pd.Series({"Capex": k["capex"], "Energy": k["energy_cost"],
                           "Start-ups": k["startup_cost"], "Unserved": k["unserved_penalty"]}, name="cost")
    st.bar_chart(breakdown)
    st.markdown("**Servers ON per period**")
    servers_on = tables["schedule"].groupby("period")["on"].sum().rename("servers ON")
    st.line_chart(servers_on)
with right:
    st.markdown("**Power by source (kW) per period**")
    energy = tables["energy"].pivot_table(index="period", columns="source", values="kw", aggfunc="sum").fillna(0)
    st.area_chart(energy)
    st.markdown("**Services hosted per data center**")
    hosted = tables["placement"].groupby("dc_id")["service_id"].count().rename("replicas")
    st.bar_chart(hosted)

# 5. Raw tables
with st.expander("Result tables"):
    for name, table in tables.items():
        st.markdown(f"**{name}**")
        st.dataframe(table)

st.caption(f"Solve time: {k['solve_s']} s. Feedback margin: {k['feedback_margin']}.")
