"""Streamlit entry point. Owner: Person 5.   Run:  streamlit run app.py"""
import streamlit as st

from ui_common import setup_page, load_sample_data, run_models

setup_page("Cloud / Data Center Resource Management")

st.write("Plan where services run, which servers are on each hour, and how traffic and energy are routed.")

col1, col2 = st.columns(2)
if col1.button("Load sample dataset"):
    load_sample_data()
    st.success("Sample dataset loaded.")
if col2.button("Run the models"):
    if run_models():
        st.success("Done.")

result = st.session_state.result
if result is not None:
    k = result["kpis"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total cost", k["total_cost"])
    c2.metric("Servers used", k["servers_used"])
    c3.metric("Unserved demand (%)", k["unserved_pct"])
    c4.metric("Average latency (ms)", k["avg_latency_ms"])
