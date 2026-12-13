"""Migration page (M6): move replicas or buy servers after a change. Owner: Person 5 (new module)."""
from pathlib import Path

import streamlit as st

from core.scenarios import apply, load_scenarios
from models.common import InfeasibleError
from models.m6_migration import migration_tradeoff, solve_m6
from ui_style import bar, download_table, money, money_label
from ui_common import run_models, setup_page, solve_when_changed

setup_page("Migration")
st.caption("A change happens (more demand, a data center down, failing servers). Moving a replica costs "
           "something, so the model looks for the cheapest mix of moving replicas and buying servers, "
           "starting from the placement of M1. Model type: PLNE (all variables are binary).")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()
if st.session_state.result is None:
    st.info("M6 starts from the placement of M1. Run the models first.")
    if st.button("Run the models"):
        if run_models():
            st.rerun()
    st.stop()

data, params, result = st.session_state.data, st.session_state.params, st.session_state.result
old_placement = result["m1"]["placement"]
path = Path(__file__).resolve().parent.parent / "data" / "scenarios.json"
scenarios = load_scenarios(path) + list(st.session_state.get("custom_scenarios", []))
by_name = {s["name"]: s for s in scenarios}

st.subheader("1. The change")
mode = st.radio("Choose the change", ["A scenario from the list", "My own values"], horizontal=True)
if mode == "A scenario from the list":
    name = st.selectbox("Scenario", list(by_name))
    sc = by_name[name]
else:
    c = st.columns(2)
    mult = c[0].slider("Demand multiplier", 1.0, 2.0, 1.2, 0.05)
    down = c[1].multiselect("Data centers that are down", list(data["datacenters"].dc_id))
    sc = {k: v for k, v in (("demand_mult", mult if mult != 1.0 else None), ("disable_dcs", down or None)) if v}
    name = "My change"
with st.expander("What this change does"):
    st.json(sc)

st.subheader("2. Prices")
c = st.columns(2)
fixed = c[0].number_input(money_label("Fixed cost of one migration"), 0.0, 50.0, 0.5)
per_gb = c[1].number_input(money_label("Cost per GB of memory moved"), 0.0, 10.0, 0.1, 0.05)

changed, p = apply(data, params, sc, result["m1"]["capex"], result["m1"]["used"])
m6_key = (id(result), name, repr(sc), fixed, per_gb)
if solve_when_changed("m6", m6_key, st.button("Solve M6")):
    try:
        with st.spinner("Solving M6..."):
            st.session_state.m6 = dict(name=name, **solve_m6(changed, old_placement, p, fixed, per_gb))
            st.session_state.m6_for = m6_key
            st.session_state.m6_context = (id(result), changed, p, m6_key)
    except InfeasibleError as e:
        st.session_state.m6 = None
        st.session_state.pop("m6_context", None)
        st.error(f"{e} The fleet cannot host the services after this change: "
                 "try a smaller change, or add servers to the dataset.")

r6 = st.session_state.get("m6")
if r6 is None or st.session_state.get("m6_for") != m6_key:
    st.info("Click **Solve M6** to compute the migration plan.")
    st.stop()

k = r6["kpis"]
st.subheader(f"Migration plan: {r6['name']}")
c = st.columns(6)
c[0].metric("Replicas moved", f"{k['replicas_moved']} / {k['replicas_total']}")
c[1].metric("Replicas unchanged (%)", k["stability_pct"])
c[2].metric("Migration cost", money(k["migration_cost"]))
c[3].metric("Servers to buy", k["servers_bought"])
c[4].metric("Cost of new servers", money(k["capex_new"]))
c[5].metric("Total extra cost", money(k["total_cost"]))
base_spent = result["m1"].get("investment", 0.0)
st.info(f"New server purchases: {money(k['investment_new'])}. "
        f"Total server investment (M1 + M6): {money(base_spent + k['investment_new'])}. "
        "This migration plan is used automatically by Battery storage (M7).")
if st.button("Use base plan instead (clear M6)"):
    for key in ("m6", "m6_for", "m6_context", "m6_attempt"):
        st.session_state.pop(key, None)
    st.rerun()
if k["replicas_moved"] == 0 and k["servers_bought"] == 0:
    st.success("The current placement already handles this change: nothing to move or buy.")

left, right = st.columns(2)
with left:
    st.markdown("**Replicas to move**")
    st.dataframe(r6["moves"], hide_index=True)
    download_table(r6["moves"], "migration_plan.csv")
with right:
    st.markdown("**New servers to buy**")
    st.write(", ".join(r6["bought"]) if r6["bought"] else "None")

st.subheader("Moving or buying?")
st.caption("The more expensive a migration, the more the model prefers to buy servers instead.")
if st.button("Compare several migration prices"):
    st.session_state.m6_tradeoff = migration_tradeoff(changed, old_placement, p, mig_fixed=fixed)
    st.session_state.m6_tradeoff_for = m6_key
t = st.session_state.get("m6_tradeoff")
if t is not None and st.session_state.get("m6_tradeoff_for") == m6_key:
    st.dataframe(t, hide_index=True)
    if "replicas_moved" in t.columns:
        bar(t.set_index("mig_per_gb")[["replicas_moved", "servers_bought"]].rename(
        columns={"replicas_moved": "Replicas moved", "servers_bought": "Servers bought"}),
        None, money_label("Migration price per GB"), "Number", description="Shows how migration prices change the choice of moving replicas or buying new servers.")
