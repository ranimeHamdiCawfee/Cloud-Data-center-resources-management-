"""Storage page (M7): battery sizing and daily schedule. Owner: Person 5 (new module)."""
import streamlit as st

from models.common import InfeasibleError
from models.m7_storage import solve_m7, storage_tradeoff
from ui_style import download_table, line, money, money_label
from ui_common import run_models, setup_page, solve_when_changed
from core.pipeline import run_chain

BATTERY_COLORS = {"Consumption": "#1b2430", "Solar": "#f59f00", "Grid": "#868e96", "Green contract": "#12b886", "Charge": "#1f6feb",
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

data, params, base = st.session_state.data, st.session_state.params, st.session_state.result
result = base
context = st.session_state.get("m6_context")
migration = st.session_state.get("m6")
base_spent = float(base["m1"].get("investment", 0.0))
extra = 0.0
plan_key = (id(base), "base")
if migration is not None and context is not None and context[0] == id(base):
    _, data, params, migration_key = context
    extra = migration["kpis"]["investment_new"]
    plan_key = (id(base), migration_key, id(migration))
    st.info(f"Using migration scenario: {migration['name']}. M2 and M3 are recalculated on the migrated placement.")
    if st.session_state.get("m7_migrated_for") != plan_key:
        try:
            with st.spinner("Updating M2 and M3 after migration..."):
                used = sorted({s for ss in migration["placement"].values() for s in ss})
                servers = data["servers"].set_index("server_id")
                placement = dict(placement=migration["placement"], used=used,
                                 capex=float(servers.loc[used, "fixed_cost"].sum()),
                                 investment=base_spent + extra)
                st.session_state.m7_migrated = run_chain(data, params, placement=placement)
                st.session_state.m7_migrated_for = plan_key
        except InfeasibleError as e:
            st.error(str(e))
            st.stop()
    result = st.session_state.m7_migrated
else:
    st.caption("Base scenario: no migration plan selected. Solve M6 first to include its purchases and changed load.")
st.caption(f"Server purchases: M1 {money(base_spent)} + M6 {money(extra)} = {money(base_spent + extra)}.")

with st.expander("M7 parameters", expanded=True):
    c = st.columns(4)
    price = c[0].number_input(money_label("Purchase price per kWh"), 0.0, 100000.0, 255.5, 10.0)
    install = c[1].number_input(money_label("Installation price per data center"), 0.0, 1e7, 1825.0, 100.0)
    years = c[2].number_input("Battery lifetime (years)", 1.0, 30.0, 10.0, 1.0)
    eta = c[3].slider("Efficiency of one charge or discharge", 0.80, 1.00, 0.92, 0.01)
    c = st.columns(3)
    e_max = c[0].number_input("Largest battery per data center (kWh)", 1.0, 100000.0, 30.0)
    budget = c[1].number_input("Capacity limit (kWh, 0 = none)", 0.0, 1e6, 0.0)
    c_rate = c[2].slider("Max power / capacity", 0.1, 2.0, 0.5, 0.1)
    st.caption("Daily cost = purchase price / lifetime in days. The money limit is the global investment "
               "budget set on the Placement page: batteries get what M1 and M6 did not spend.")
kw = dict(eta=eta, c_rate=c_rate, price_per_kwh=price, install_price=install, lifetime_days=365.0 * years,
          e_max=e_max)
budget = budget if budget > 0 else None
m7_key = (plan_key, tuple(kw.values()), budget, params.invest_budget)     # hide outdated results

if solve_when_changed("m7", m7_key, st.button("Solve M7")):
    try:
        with st.spinner("Solving M7..."):
            st.session_state.m7 = solve_m7(data, result, params, budget_kwh=budget, **kw)
            st.session_state.m7_for = m7_key
    except InfeasibleError as e:
        st.session_state.m7 = None
        st.error(str(e))

r7 = st.session_state.get("m7")
if r7 is None or st.session_state.get("m7_for") != m7_key:
    st.info("Click **Solve M7** to compute the storage plan.")
    st.stop()

k = r7["kpis"]
c = st.columns(5)
c[0].metric("Energy cost without battery", money(k["cost_before"]))
c[1].metric("Cost with battery (incl. battery)", money(k["cost_after"]), delta=money(-k["saving"]), delta_color="inverse")
c[2].metric("Saving (%)", k["saving_pct"])
c[3].metric("Total capacity (kWh)", k["total_capacity_kwh"])
c[4].metric("Data centers equipped", k["installed_dcs"])
c = st.columns(3)
c[0].metric("CO2 without battery (kg)", k["co2_before_kg"])
c[1].metric("CO2 with battery (kg)", k["co2_after_kg"])
c[2].metric("Solar energy used (kWh)", k["solar_used_after_kwh"], delta=k["solar_used_after_kwh"] - k["solar_used_before_kwh"])
c = st.columns(3)
c[0].metric("Investment (purchase)", money(k["investment"]))
c[1].metric("Payback (years)", "-" if k["payback_days"] is None else f"{k['payback_days'] / 365:.1f}")
c[2].metric("Budget left", "no limit" if k["budget_left"] is None else money(k["budget_left"]))
st.info(f"Total investment (M1 + M6 + M7): {money(base_spent + extra + k['investment'])}. "
        f"Budget remaining: {'no limit' if k['budget_left'] is None else money(k['budget_left'])}.")
if k["quota_shortfall_after_kwh"] > 0:
    st.warning(f"Renewable quota missed by {k['quota_shortfall_after_kwh']} kWh.")
if k["installed_dcs"] == 0:
    st.info("No battery is recommended: it does not pay off at these prices, or the budget left is too small.")

sizing, sched = r7["sizing"], r7["schedule"]
st.subheader("Battery of each data center")
st.dataframe(sizing, hide_index=True)

st.subheader("Daily schedule")
dc = st.selectbox("Data center", list(sizing.dc_id))
one = sched[sched.dc_id == dc].set_index("period")
left, right = st.columns(2)
with left:
    st.markdown("**Power (kW)**: consumption, solar, grid, battery")
    line(one[["load_kw", "solar_kw", "grid_kw", "green_kw", "charge_kw", "discharge_kw"]].rename(columns={
        "load_kw": "Consumption", "solar_kw": "Solar", "grid_kw": "Grid", "green_kw": "Green contract", "charge_kw": "Charge",
        "discharge_kw": "Discharge"}), None, "Period", "kW", colors=BATTERY_COLORS, description="Battery charging and discharging shift electricity use between periods.")
with right:
    st.markdown("**Energy stored (kWh) and grid price**")
    line(one[["stored_kwh"]].rename(columns={"stored_kwh": "Stored energy (kWh)"}), None, "Period", "kWh", description="Energy stored in the battery over the day.")
    line(one[["grid_price"]].rename(columns={"grid_price": "Grid price"}), None, "Period", money_label("Price per kWh"), step=True, description="Electricity tariff; charging at lower prices can reduce cost.")

st.subheader("How much storage is worth buying?")
st.caption("Saving for several total storage budgets: the first kWh save the most.")
if st.button("Compare several budgets"):
    st.session_state.m7_tradeoff = storage_tradeoff(data, result, params, **kw)
    st.session_state.m7_tradeoff_for = m7_key
t = st.session_state.get("m7_tradeoff")
if t is not None and st.session_state.get("m7_tradeoff_for") == m7_key:
    st.dataframe(t, hide_index=True)
    line(t.set_index("budget_kwh")[["saving"]].rename(columns={"saving": "Saving"}), None, "Total storage budget (kWh)", money_label("Saving"), description="Savings from increasing the permitted battery storage capacity.")
download_table(sched, "storage_schedule.csv")
st.caption(f"Solver: {r7['n_vars']} variables, {r7['n_constrs']} constraints.")
