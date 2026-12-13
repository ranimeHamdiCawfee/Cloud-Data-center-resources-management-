"""Streamlit home page. Run: python -m streamlit run app.py."""
import streamlit as st
from ui_common import publish_dataset, region_label, run_models, setup_page
from ui_region import region_picker
from ui_style import card, download_results, kpi_row, page_links, show_dataset_map, currency_unit

setup_page("Cloud / Data Center Resource Management")
st.caption("Choose infrastructure, schedule servers, route traffic and energy, then compare scenarios.")
data = st.session_state.data
result = st.session_state.result

with st.expander("Generate a sample dataset" if data is None else "Change / generate a different dataset",
                 expanded=data is None):
    a, b = st.columns([2, 1])
    with a:
        picked = region_picker(compact=True, key="home_region")
        if picked and publish_dataset(picked[0], picked[1]):
            if picked[2]:
                run_models()
            st.rerun()
    with b:
        st.markdown("**Bring your own data**")
        st.write("Don't want simulated data? Upload CSV, Excel or JSON, add a city or edit a site on the Data page.")
        st.page_link("pages/1_Data.py", label="Open Data", icon="📁")

if data is not None:
    st.subheader("Active dataset")
    st.caption(st.session_state.get("data_source", region_label(data) or "Uploaded dataset"))
    cols = st.columns(4)
    for col, label, key in zip(cols, ["Data centers", "Demand regions", "Servers", "Services"],
                               ["datacenters", "regions", "servers", "services"]):
        col.metric(label, len(data[key]))
    if result is not None:
        st.subheader("Results")
        k = result["kpis"]
        kpi_row(k, ["total_cost", "servers_used", "unserved_pct", "avg_latency_ms"])
        kpi_row(k, ["avg_utilisation_pct", "energy_kwh", "co2_kg", "renewable_pct"])
        st.page_link("pages/6_Dashboard.py", label="Open dashboard", icon="📊")
        download_results(result)
        if st.checkbox("Show active locations on the map", key="home_show_map"):
            show_dataset_map(data, "home_map", height=340)
    else:
        show_dataset_map(data, "home_map", height=340)
        st.info("Choose Run M1–M3 in the top-right corner to calculate results.")

st.subheader("Explore the models")
page_links([("pages/1_Data.py", "Data", "📁"), ("pages/2_Placement.py", "M1 Placement", "📍"),
            ("pages/3_Autoscaling.py", "M2 Autoscaling", "📈"), ("pages/4_Routing_Energy.py", "M3 Routing", "⚡"),
            ("pages/5_Scenarios.py", "Scenarios", "🧪")])
page_links([("pages/6_Dashboard.py", "Dashboard", "📊"), ("pages/7_Resilience.py", "M4 Resilience", "🔒"),
            ("pages/8_Maintenance.py", "M5 Maintenance", "🔧"), ("pages/9_Migration.py", "M6 Migration", "🚚"),
            ("pages/10_Storage.py", "M7 Storage", "🔋")])
