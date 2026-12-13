"""Resilience page (M4): primary and backup data center of every region. Owner: Person 5 (new module)."""
import streamlit as st

from models.common import InfeasibleError
from models.m4_resilience import solve_m4
from ui_style import bar, download_table, show_dataset_map
from ui_common import run_models, setup_page, solve_when_changed

setup_page("Resilience")
st.caption("What happens if one data center fails? Every region gets a primary and a backup data center. "
           "The model keeps latency low and checks that no surviving data center is overloaded after any "
           "single failure (the N-1 rule). Model type: PLM (binary choices + continuous overload).")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()
if st.session_state.result is None:
    st.info("M4 starts from the placement of M1. Run the models first.")
    if st.button("Run the models"):
        if run_models():
            st.rerun()
    st.stop()

result = st.session_state.result

with st.expander("M4 parameters", expanded=True):
    c = st.columns(4)
    max_lat = c[0].slider("Max latency to the backup (ms)", 5, 100, 40)
    beta = c[1].slider("Weight of the backup latency", 0.0, 1.0, 0.2, 0.05,
                       help="0 = only the normal latency counts, 1 = backup latency counts as much.")
    spare = c[2].checkbox("Count the spare servers", value=False,
                          help="Off: only the servers chosen by M1 can take extra traffic. "
                               "On: every server of the data center can be switched on after a failure.")
    pen = c[3].number_input("Overload penalty", 1.0, 500.0, 50.0,
                            help="Cost of one vCPU of overload. High value = the model avoids overload.")

m4_key = (id(result), max_lat, beta, spare, pen)
if solve_when_changed("m4", m4_key, st.button("Solve M4")):
    try:
        with st.spinner("Solving M4..."):
            st.session_state.m4 = solve_m4(st.session_state.data, result, st.session_state.params,
                                           max_backup_latency=max_lat, failover_weight=beta,
                                           overload_penalty=pen, use_spare=spare)
            st.session_state.m4_for = m4_key
    except InfeasibleError as e:
        st.session_state.m4 = None
        st.error(str(e))

r4 = st.session_state.get("m4")
if r4 is None or st.session_state.get("m4_for") != m4_key:
    st.info("Click **Solve M4** to compute primary and backup assignments.")
    show_dataset_map(st.session_state.data, "m4_preview", height=310)
    st.stop()

k = r4["kpis"]
c = st.columns(5)
c[0].metric("Survives any single failure", "Yes" if k["resilient"] else "No")
c[1].metric("Worst utilisation (%)", k["worst_utilisation_pct"])
c[2].metric("Total overload (vCPU)", k["total_overload"])
c[3].metric("Latency, normal (ms)", k["avg_latency_primary_ms"])
c[4].metric("Latency, after failure (ms)", k["avg_latency_backup_ms"])
if k["resilient"]:
    st.success("No data center is overloaded after the failure of any single data center.")
else:
    st.warning("At least one failure overloads a data center. Add servers, count the spare servers, "
               "or accept a higher latency to the backup.")

loads = r4["loads"]
st.subheader("Utilisation of each data center after a failure")
st.caption("Each group of bars is one failure case. Above 100 % = overloaded.")
pivot = loads.pivot_table(index="failed_dc", columns="dc_id", values="utilisation_pct")
bar(pivot, None, "Data center that fails", "Utilisation (%)", hline=100, hline_label="capacity limit", description="Load after each single-site failure; above 100% indicates overload.")

left, right = st.columns(2)
with left:
    st.subheader("Primary and backup of each region")
    st.dataframe(r4["assignment"], hide_index=True)
with right:
    st.subheader("Load after each failure")
    st.dataframe(loads, hide_index=True)
download_table(r4["assignment"], "resilience_plan.csv")
st.caption(f"Solver: {r4['n_vars']} variables, {r4['n_constrs']} constraints.")
