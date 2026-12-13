"""Streamlit entry point (home page). Owner: Person 5.   Run:  streamlit run app.py"""
import streamlit as st

from ui_common import region_label, run_models, setup_page
from ui_region import region_picker
from ui_style import card, download_results, kpi_row, page_links

setup_page("Cloud / Data Center Resource Management")
st.markdown("Plan **where services run**, **which servers are switched on** each hour, and **how traffic and "
            "energy are routed**, then test what-if scenarios. Seven optimisation modules work on the same data.")

data, result = st.session_state.data, st.session_state.result

# ---------------------------------------------------------------------------- three steps
c1, c2, c3 = st.columns(3)
with c1, card():
    st.markdown("#### 1. Choose the region")
    st.caption("Pick the country or area, or build your own (or load your files) on the Data page.")
    picked = region_picker(compact=True, key="home_region")
    if picked:
        st.session_state.data, st.session_state.data_source = picked
        st.session_state.result = None
        st.rerun()
    if data is not None:
        n_srv, n_svc = len(data["servers"]), len(data["services"])
        where = region_label(data)
        st.success(f"{where + ': ' if where else ''}{len(data['datacenters'])} data centers, {n_srv} servers, "
                   f"{n_svc} services, {len(data['regions'])} regions, {int(data['meta'].periods.iloc[0])} periods.")
with c2, card():
    st.markdown("#### 2. Run the models")
    st.caption("M1 places the services, M2 switches the servers on and off, M3 routes traffic and chooses the energy.")
    if st.button("Run the models", type="primary" if data is not None and result is None else "secondary",
                 disabled=data is None):
        if run_models():
            st.rerun()
    if result is not None:
        st.success(f"Done in {result['kpis']['solve_s']} s.")
with c3, card():
    st.markdown("#### 3. Explore")
    st.caption("Look at each module, compare scenarios, and read the dashboard.")
    st.write("Start with the **Dashboard**, then try a scenario." if result is not None
             else "Available once the models have run.")

# ---------------------------------------------------------------------------- main results
if result is not None:
    k = result["kpis"]
    st.subheader("The result in one look")
    kpi_row(k, ["total_cost", "servers_used", "unserved_pct", "avg_latency_ms"])
    kpi_row(k, ["avg_utilisation_pct", "energy_kwh", "co2_kg", "renewable_pct"])
    download_results(result)

st.subheader("Go to")
page_links([("pages/1_Data.py", "Data", "📁"), ("pages/2_Placement.py", "Placement", "📍"),
            ("pages/3_Autoscaling.py", "Autoscaling", "📈"), ("pages/4_Routing_Energy.py", "Routing and energy", "⚡"),
            ("pages/5_Scenarios.py", "Scenarios", "🧪")])
page_links([("pages/6_Dashboard.py", "Dashboard", "📊"), ("pages/7_Resilience.py", "Resilience", "🔒"),
            ("pages/8_Maintenance.py", "Maintenance", "🔧"), ("pages/9_Migration.py", "Migration", "🚚"),
            ("pages/10_Storage.py", "Storage", "🔋")])

with st.expander("The seven modules"):
    st.markdown(
        "| Module | Type | Question |\n|---|---|---|\n"
        "| M1 Placement | PLNE | Which servers do we buy, and where does each replica run? |\n"
        "| M2 Autoscaling | PLM | Which servers are ON in each period? |\n"
        "| M3 Routing and energy | PL | Where does traffic go, and which energy sources are used? |\n"
        "| M4 Resilience | PLM | Which backup data center for each region (N-1 rule)? |\n"
        "| M5 Maintenance | PLM | When is each server taken out of service? |\n"
        "| M6 Migration | PLNE | After a change, what do we move and what do we buy? |\n"
        "| M7 Battery storage | PLM | Is a battery worth it, how big, and when does it work? |")
