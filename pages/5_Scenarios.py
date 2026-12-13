"""Scenarios page: run predefined and custom what-if scenarios and compare them. Owner: Person 5."""
from pathlib import Path

import streamlit as st

from core.scenarios import load_scenarios, run_scenarios
from models.common import InfeasibleError
from ui_common import setup_page, solve_when_changed
from ui_style import bar, download_table, friendly_columns, money_label, currency_unit

setup_page("Scenarios")
st.caption("What happens to the cost and the service if something changes? Pick scenarios, run them, "
           "and compare them with the Base case.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

data = st.session_state.data
n_periods = int(data["meta"].periods.iloc[0])
dc_ids = list(data["datacenters"].dc_id)

# data/scenarios.json sits at the project root, one level above pages/
SCENARIO_FILE = Path(__file__).resolve().parent.parent / "data" / "scenarios.json"
base_scenarios = load_scenarios(SCENARIO_FILE)

# --- memory of this page -------------------------------------------------------------
if "custom_scenarios" not in st.session_state:
    st.session_state.custom_scenarios = []
# Streamlit deletes the state of a widget (key="chosen") when you leave the page.
# So we keep a copy in "chosen_saved", which is a normal variable and survives.
if "chosen" not in st.session_state:
    st.session_state.chosen = st.session_state.get(
        "chosen_saved", [s["name"] for s in base_scenarios])

# --- 1. create your own scenario -----------------------------------------------------
with st.expander("Create your own scenario"):
    with st.form("custom_scenario"):
        name = st.text_input("Name", value="My scenario")
        col1, col2 = st.columns(2)
        demand_mult = col1.slider("Demand multiplier", 0.5, 2.0, 1.0, 0.05)
        window = col1.slider("Periods affected by the demand change", 0, n_periods - 1, (0, n_periods - 1))
        grid_mult = col2.slider("Grid electricity price multiplier", 0.5, 2.0, 1.0, 0.05)
        renewable = col2.slider("Minimum renewable share", 0.0, 1.0, 0.0, 0.05)
        down = st.multiselect("Data centers that are down", dc_ids)
        failures = st.slider("Share of servers that fail", 0.0, 0.3, 0.0, 0.05)
        replan = st.checkbox("Re-plan the placement (otherwise keep the base placement)", value=True)
        submitted = st.form_submit_button("Add scenario")

    if submitted:
        sc = {"name": name.strip() or "My scenario"}
        if demand_mult != 1.0:
            sc["demand_mult"] = demand_mult
            if tuple(window) != (0, n_periods - 1):
                sc["demand_window"] = list(window)
        if grid_mult != 1.0:
            sc["grid_price_mult"] = grid_mult
        if renewable > 0:
            sc["renewable_share"] = renewable
        if down:
            sc["disable_dcs"] = down
        if failures > 0:
            sc["failure_rate"] = failures
            sc["seed"] = 1
        sc["replan"] = replan
        taken = {s["name"] for s in base_scenarios + st.session_state.custom_scenarios}
        if sc["name"] in taken:
            st.error("A scenario with this name already exists. Choose another name.")
        elif len(sc) == 2:                      # only the name and "replan": nothing was changed
            st.warning("Change at least one parameter.")
        else:
            st.session_state.custom_scenarios.append(sc)
            st.session_state.chosen = st.session_state.chosen + [sc["name"]]
            st.success(f"Scenario '{sc['name']}' added to the list below.")

    if st.session_state.custom_scenarios:
        st.write("Your scenarios:", ", ".join(s["name"] for s in st.session_state.custom_scenarios))
        if st.button("Remove my scenarios"):
            st.session_state.custom_scenarios = []
            st.session_state.chosen = [n for n in st.session_state.chosen
                                       if n in {s["name"] for s in base_scenarios}]
            st.rerun()

# --- 2. choose and run ---------------------------------------------------------------
all_scenarios = base_scenarios + st.session_state.custom_scenarios
names = [s["name"] for s in all_scenarios]
chosen = st.multiselect("Scenarios to run (the Base case is always included)", names, key="chosen")
st.session_state.chosen_saved = chosen   # remember the choice for when you come back

with st.expander("What each scenario changes"):
    st.json([s for s in all_scenarios if s["name"] in chosen])

selected = [s for s in all_scenarios if s["name"] in chosen]
scenario_key = (id(data), repr(st.session_state.params), repr(selected))
if solve_when_changed("scenario", scenario_key, st.button("Run scenarios", type="primary")):
    st.session_state.scenario_kpis = None
    st.session_state.scenario_results = None
    try:
        with st.spinner("Solving the base case and each scenario..."):
            kpis, results = run_scenarios(data, selected, st.session_state.params, verbose=False)
        st.session_state.scenario_kpis = kpis
        st.session_state.scenario_results = results
    except InfeasibleError as e:
        st.error(str(e))

# --- 3. compare ----------------------------------------------------------------------
kpis = st.session_state.get("scenario_kpis")
if kpis is not None:
    kpis = kpis.copy()
    base_cost = kpis.loc[kpis["scenario"] == "Base", "total_cost"].iloc[0]
    kpis.insert(3, "cost_vs_base_pct", ((kpis["total_cost"] / base_cost - 1) * 100).round(1))
    solved = kpis[kpis["status"] == "optimal"]

    st.subheader("Comparison with the Base case")
    st.caption(f"Monetary amounts in {currency_unit()}.")
    main_cols = ["scenario", "status", "total_cost", "cost_vs_base_pct", "capex", "energy_cost", "servers_used",
                 "unserved_pct", "avg_latency_ms", "renewable_pct", "co2_kg"]
    main_cols = [c for c in main_cols if c in kpis.columns]
    st.dataframe(friendly_columns(kpis[main_cols]), hide_index=True)
    with st.expander("All the indicators"):
        st.dataframe(friendly_columns(kpis), hide_index=True)
    download_table(kpis, "scenarios_comparison.csv")

    if len(solved):
        left, right = st.columns(2)
        with left:
            bar(solved.set_index("scenario")[["total_cost"]].rename(columns={"total_cost": "Total cost"}),
                "Total cost by scenario", "", money_label("Cost"), description="Compares the total cost of the base case and each simulated disruption.")
        with right:
            parts = solved.set_index("scenario")[["capex", "energy_cost", "startup_cost", "unserved_penalty"]]
            parts = parts.rename(columns={"capex": "Purchase (capex)", "energy_cost": "Energy",
                                          "startup_cost": "Start-ups", "unserved_penalty": "Unserved penalty"})
            bar(parts, "What the cost is made of", "", money_label("Cost"), stacked=True, description="Shows which components explain each scenario’s total cost.")

    for _, row in kpis[kpis["status"] != "optimal"].iterrows():
        st.error(f"{row['scenario']}: {row['status']}")
