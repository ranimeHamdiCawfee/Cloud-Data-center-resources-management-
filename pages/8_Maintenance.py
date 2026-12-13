"""Maintenance page (M5): when to take each server out of service. Owner: Person 5 (new module)."""
import pandas as pd
import streamlit as st

from models.common import InfeasibleError
from core.pipeline import check_maintenance
from models.m5_maintenance import solve_m5
from ui_style import download_table, line, show_chart, theme_colors, money, money_label
from ui_common import run_models, setup_page, solve_when_changed

setup_page("Maintenance planning")
st.caption("Every server selected by M1 must be maintained once. The model chooses the start of each "
           "maintenance window: a night window costs more labour, a window at the demand peak is risky. "
           "It keeps enough capacity for the demand and limits the work done at the same time in one data "
           "center. Model type: PLM.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()
if st.session_state.result is None:
    st.info("M5 starts from the placement of M1. Run the models first.")
    if st.button("Run the models"):
        if run_models():
            st.rerun()
    st.stop()

result = st.session_state.result

with st.expander("M5 parameters", expanded=True):
    c = st.columns(5)
    hours = c[0].slider("Maintenance duration (hours)", 1, 8, 4)
    labour = c[1].number_input(money_label("Labour cost per window"), 0.0, 100.0, 5.0)
    night = c[2].slider("Night premium", 0.0, 2.0, 0.5, 0.1, help="Extra labour cost between 22:00 and 06:00.")
    max_dc = c[3].slider("Max servers in maintenance per data center", 1, 3, 1)
    safety = c[4].slider("Capacity safety factor", 1.0, 1.5, 1.1, 0.05,
                         help="Available capacity must be at least this factor times the demand.")

m5_key = (id(result), hours, labour, night, max_dc, safety)
if solve_when_changed("m5", m5_key, st.button("Solve M5")):
    try:
        with st.spinner("Solving M5..."):
            st.session_state.m5 = solve_m5(st.session_state.data, result, st.session_state.params,
                                           maint_hours=float(hours), labour_cost=labour, night_premium=night,
                                           safety=safety, max_down_per_dc=max_dc)
            st.session_state.m5_for = m5_key
    except InfeasibleError as e:
        st.session_state.m5 = None
        st.error(f"{e} Try a shorter maintenance, a lower safety factor or more servers per data center.")

r5 = st.session_state.get("m5")
if r5 is None or st.session_state.get("m5_for") != m5_key:
    st.info("Click **Solve M5** to compute the maintenance calendar.")
    daily = st.session_state.data["demand"].groupby("period").demand.sum().rename("Demand").to_frame()
    line(daily, "Demand before maintenance", "Period", "vCPU", description="Lower-demand periods are candidate maintenance windows.")
    st.stop()

k = r5["kpis"]
c = st.columns(5)
c[0].metric("Servers maintained", k["servers_maintained"])
c[1].metric("Window (hours)", k["window_hours"])
c[2].metric("Labour cost", money(k["labour_cost"]))
c[3].metric("Max servers down together", k["max_servers_down"])
c[4].metric("Smallest capacity margin (%)", k["min_margin_pct"])

cal, margin = r5["calendar"], r5["margin"]
st.subheader("Maintenance calendar")
st.caption("A coloured cell = the server is in maintenance during that period.")
periods = list(margin.period)
grid = pd.DataFrame(0, index=list(cal.server_id), columns=periods)
for _, row in cal.iterrows():
    grid.loc[row.server_id, row.start_period:row.end_period] = 1
try:
    import plotly.express as px
    fig = px.imshow(grid.values, x=periods, y=list(grid.index), aspect="auto",
                    color_continuous_scale=[[0, theme_colors()["panel"]], [1, "#d62728"]], zmin=0, zmax=1)
    fig.update_layout(coloraxis_showscale=False, xaxis_title="period", yaxis_title="server",
                      margin=dict(l=0, r=0, t=10, b=0))
    show_chart(fig, 'Red means the server is undergoing maintenance in that period.')
except ImportError:
    st.dataframe(grid)

st.subheader("Demand and available capacity")
line(margin.set_index("period")[["demand", "capacity_available"]].rename(
    columns={"demand": "Demand", "capacity_available": "Available capacity"}),
    None, "Period", "vCPU", colors={"Demand": "#d6336c", "Available capacity": "#1f6feb"}, description="Remaining capacity must cover the demand and the chosen safety margin.")

left, right = st.columns(2)
with left:
    st.subheader("Calendar table")
    st.dataframe(cal, hide_index=True)
with right:
    st.subheader("Capacity margin per period")
    st.dataframe(margin, hide_index=True)
st.subheader("Effect on activation and routing (M2 and M3)")
st.caption("Solves the day again with these servers unavailable and compares it with the same day without "
           "maintenance.")
if st.button("Check the effect"):
    try:
        with st.spinner("Solving M2 and M3 twice..."):
            st.session_state.m5_check = (id(r5), check_maintenance(st.session_state.data,
                                                                   st.session_state.params, result, cal))
    except InfeasibleError as e:
        st.error(str(e))
checked = st.session_state.get("m5_check")
if checked and checked[0] == id(r5):
    out = checked[1]
    st.write(f"{len(out['clashes'])} server-period(s) where M2 wanted a server ON that is in maintenance.")
    st.dataframe(pd.DataFrame([out["normal"], out["maintenance"]],
                              index=["Without maintenance", "With maintenance"]))
    if out["maintenance"]["unserved_pct"] > out["normal"]["unserved_pct"] + 1e-3:
        st.warning("This calendar leaves more demand unserved. Try another safety factor or duration.")
    else:
        st.success("The calendar does not increase the unserved demand.")
download_table(cal, "maintenance_calendar.csv")
st.caption(f"Solver: {r5['n_vars']} variables, {r5['n_constrs']} constraints.")
