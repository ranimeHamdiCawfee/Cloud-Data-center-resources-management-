"""Storage page (M7): battery sizing and daily schedule. Owner: Person 5 (new module)."""
import streamlit as st

from models.common import InfeasibleError
from models.m7_storage import solve_m7, storage_tradeoff
from ui_style import download_table, line
from ui_common import run_models, setup_page

BATTERY_COLORS = {"Consumption": "#1b2430", "Solar": "#f59f00", "Grid": "#868e96", "Charge": "#1f6feb",
                  "Discharge": "#2f9e44"}

setup_page("Battery storage")
st.caption("Solar power is free at midday and the grid is expensive in the evening. A battery stores the "
           "cheap energy and gives it back when it is expensive. The model decides in which data centers to "
           "install a battery, how big, and when to charge and discharge it. Model type: PLM.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()
if st.session_state.result is None:
    st.info("M7 starts from the power consumption computed by M3. Run the models first.")
    if st.button("Run the models"):
        if run_models():
            st.rerun()
    st.stop()

data, params, result = st.session_state.data, st.session_state.params, st.session_state.result

with st.expander("M7 parameters", expanded=True):
    c = st.columns(4)
    eta = c[0].slider("Efficiency of one charge or discharge", 0.80, 1.00, 0.92, 0.01)
    price = c[1].number_input("Battery price per kWh and per day", 0.0, 1.0, 0.07, 0.01,
                              help="Purchase price divided by the lifetime in days.")
    e_max = c[2].number_input("Largest battery per data center (kWh)", 1.0, 200.0, 30.0)
    budget = c[3].number_input("Total storage budget (kWh, 0 = no limit)", 0.0, 1000.0, 0.0)
kw = dict(eta=eta, cost_per_kwh_day=price, e_max=e_max)
budget = budget if budget > 0 else None

if st.button("Solve M7"):
    try:
        with st.spinner("Solving M7..."):
            st.session_state.m7 = solve_m7(data, result, params, budget_kwh=budget, **kw)
            st.session_state.m7_for = id(result)
    except InfeasibleError as e:
        st.session_state.m7 = None
        st.error(str(e))

r7 = st.session_state.get("m7")
if r7 is None or st.session_state.get("m7_for") != id(result):
    st.info("Click **Solve M7** to compute the storage plan.")
    st.stop()

k = r7["kpis"]
c = st.columns(5)
c[0].metric("Energy cost without battery", k["cost_before"])
c[1].metric("Cost with battery (incl. battery)", k["cost_after"], delta=-k["saving"], delta_color="inverse")
c[2].metric("Saving (%)", k["saving_pct"])
c[3].metric("Total capacity (kWh)", k["total_capacity_kwh"])
c[4].metric("Data centers equipped", k["installed_dcs"])
c = st.columns(3)
c[0].metric("CO2 without battery (kg)", k["co2_before_kg"])
c[1].metric("CO2 with battery (kg)", k["co2_after_kg"])
c[2].metric("Solar energy used (kWh)", k["solar_used_after_kwh"], delta=k["solar_used_after_kwh"] - k["solar_used_before_kwh"])
if k["installed_dcs"] == 0:
    st.info("With these prices no battery pays off. Try a lower battery price.")

sizing, sched = r7["sizing"], r7["schedule"]
st.subheader("Battery of each data center")
st.dataframe(sizing, hide_index=True)

st.subheader("Daily schedule")
dc = st.selectbox("Data center", list(sizing.dc_id))
one = sched[sched.dc_id == dc].set_index("period")
left, right = st.columns(2)
with left:
    st.markdown("**Power (kW)**: consumption, solar, grid, battery")
    line(one[["load_kw", "solar_kw", "grid_kw", "charge_kw", "discharge_kw"]].rename(columns={
        "load_kw": "Consumption", "solar_kw": "Solar", "grid_kw": "Grid", "charge_kw": "Charge",
        "discharge_kw": "Discharge"}), None, "Period", "kW", colors=BATTERY_COLORS)
with right:
    st.markdown("**Energy stored (kWh) and grid price**")
    line(one[["stored_kwh"]].rename(columns={"stored_kwh": "Stored energy (kWh)"}), None, "Period", "kWh")
    line(one[["grid_price"]].rename(columns={"grid_price": "Grid price"}), None, "Period", "Price per kWh", step=True)

st.subheader("How much storage is worth buying?")
st.caption("Saving for several total storage budgets: the first kWh save the most.")
if st.button("Compare several budgets"):
    st.session_state.m7_tradeoff = storage_tradeoff(data, result, params, **kw)
    st.session_state.m7_tradeoff_for = id(result)
t = st.session_state.get("m7_tradeoff")
if t is not None and st.session_state.get("m7_tradeoff_for") == id(result):
    st.dataframe(t, hide_index=True)
    line(t.set_index("budget_kwh")[["saving"]].rename(columns={"saving": "Saving"}), None, "Total storage budget (kWh)", "Saving")
download_table(sched, "storage_schedule.csv")
st.caption(f"Solver: {r7['n_vars']} variables, {r7['n_constrs']} constraints.")
