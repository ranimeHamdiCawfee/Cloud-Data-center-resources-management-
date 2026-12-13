"""Placement (M1) page. Owner: Person 1.

Shows which servers are used, where each service replica runs (map + table), how full each used server is,
the capex, and the budget analysis (smallest feasible budget B* and the budget / cost trade-off).
Never builds a model here: the full chain runs through ui_common.run_models (core.pipeline.run_chain), and the
budget analysis calls the M1 helpers in models/m1_placement.py. Uses Person 6's viz.maps.placement_map when it
exists, and a simple Plotly fallback until then.
"""
from dataclasses import replace

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from models.common import InfeasibleError
from models.m1_placement import budget_curve, m1_inputs, min_feasible_budget
from ui_common import run_models, setup_page
from ui_style import current_theme, theme_colors, show_chart, money, money_label

setup_page("Placement")
st.caption("Which servers do we pay for, and on which servers does each service replica run? "
           "Integer model (PLNE): replicas, CPU / RAM capacity, geo-redundancy, data residency, "
           "anti-affinity and capex budget.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

data = st.session_state.data
params = st.session_state.params

# ---------------------------------------------------------------- M1 parameters
with st.expander("M1 parameters", expanded=st.session_state.result is None):
    c1, c2, c3 = st.columns(3)
    rho = c1.slider("Max server utilisation (rho)", 0.5, 1.0, float(params.rho), 0.05,
                    help="Share of a server's vCPU that may be reserved for replicas.")
    headroom = c2.slider("Peak headroom", 1.0, 2.0, float(params.headroom), 0.05,
                         help="Each service reserves headroom x its peak demand, split over its replicas.")
    lat_w = c3.number_input("Latency weight", 0.0, 20.0, float(params.lat_weight), 0.5,
                            help="Cost of 1 ms of demand-weighted latency per replica in the placement cost.")
    use_budget = st.checkbox("Limit the capex budget", value=params.capex_budget is not None)
    budget = None
    if use_budget:
        budget = st.number_input(money_label("Capex budget B"), 0.0, 1e6, float(params.capex_budget if params.capex_budget is not None else 300.0), 10.0)
    st.markdown("**Global investment budget** (money to buy servers in M1, additional servers in M6, then batteries in M7)")
    use_invest = st.checkbox("Limit the investment budget", value=params.invest_budget is not None)
    invest = None
    c1, c2 = st.columns(2)
    if use_invest:
        invest = c1.number_input(money_label("Investment budget"), 0.0, 1e9, float(params.invest_budget if params.invest_budget is not None else 600000.0), 10000.0)
    life = c2.number_input("Server lifetime (years)", 1, 15, int(round(params.server_lifetime_days / 365)),
                           help="Used to estimate a purchase price (daily cost x lifetime) when the servers "
                                "table has no purchase_price column.")
    changed = (rho, headroom, lat_w, budget, invest, 365 * life) != (params.rho, params.headroom, params.lat_weight, params.capex_budget, params.invest_budget, params.server_lifetime_days)
    if changed:
        params.rho, params.headroom, params.lat_weight, params.capex_budget = rho, headroom, lat_w, budget
        params.invest_budget, params.server_lifetime_days = invest, 365 * life
    if st.button("Run the models with these parameters", type="primary") or (changed and st.session_state.get("chain_attempted", False)):
        if run_models():
            st.rerun()

result = st.session_state.result
if result is None:
    st.info("No results yet. Set the parameters above and run the models.")
    st.stop()

m1 = result["m1"]
servers = data["servers"].set_index("server_id")
dcs = data["datacenters"].set_index("dc_id")
services = data["services"].set_index("service_id")
placement = result["tables"]["placement"]

# ---------------------------------------------------------------- KPIs
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Amortised server cost", money(m1["capex"]))
k2.metric("Placement cost", money(m1.get("placement_cost", (m1.get("objective") or m1["capex"]) - m1["capex"])),
          help="Licences + latency penalty of the chosen replica locations.")
k3.metric("Servers used", f"{len(m1['used'])} / {len(servers)}")
k4.metric("Replicas placed", len(placement))
k5.metric("Data centers used", placement.dc_id.nunique())
if "investment" in m1:
    left = "" if params.invest_budget is None else \
        f" Left for M6 and M7: {money(params.invest_budget - m1['investment'])}."
    st.info(f"Money needed to buy the selected servers: {money(m1['investment'])}.{left}")
if "status" in m1:
    st.caption(f"Solver: {m1['status']}, MIP gap {100 * m1['mip_gap']:.2f} %, "
               f"{m1['n_vars']} variables, {m1['n_constrs']} constraints, "
               f"{result['timing']['M1']:.2f} s.")

# ---------------------------------------------------------------- map
st.subheader("Where the services run")
drawn = False
try:
    from streamlit_folium import st_folium
    from viz.maps import placement_map
    st_folium(placement_map(result, data, current_theme()), height=480, use_container_width=True,
              key=f"placement_map_{current_theme()}_{st.session_state.get('dataset_revision',0)}", returned_objects=[])
    drawn = True
except (NotImplementedError, ImportError):
    pass
if not drawn:       # fallback until Person 6's placement_map is ready
    per_dc = placement.groupby("dc_id").agg(services=("service_id", lambda s: ", ".join(sorted(set(s)))),
                                            replicas=("service_id", "size"),
                                            servers=("server_id", "nunique"))
    per_dc = per_dc.reindex(dcs.index).fillna({"services": "-", "replicas": 0, "servers": 0})
    fig = go.Figure(go.Scattergeo(
        lat=dcs.lat, lon=dcs.lon, mode="markers+text", text=dcs.city, textposition="middle right",
        marker=dict(size=12 + 3 * per_dc.replicas.astype(float), color="#2E6DB4", opacity=0.8),
        hoverinfo="text",
        hovertext=[f"<b>{dcs.city[d]}</b> ({dcs.zone[d]})<br>{int(per_dc.servers[d])} servers used, "
                   f"{int(per_dc.replicas[d])} replicas<br>{per_dc.services[d]}" for d in dcs.index]))
    fig.update_geos(fitbounds="locations", showcountries=True, showland=True, landcolor="#F4F1EA")   # fitbounds: any country
    fig.update_layout(height=480, margin=dict(l=0, r=0, t=0, b=0))
    show_chart(fig, 'Marker size indicates how many replicas are assigned to a site.', width="stretch")
    st.caption("Bubble size = number of replicas hosted in the data center. Hover for the services.")

# ---------------------------------------------------------------- service x server matrix
st.subheader("Replica placement (service x server)")
mat = placement.assign(v=1).pivot_table(index="service_id", columns="server_id", values="v", fill_value=0)
mat.index = [f"{a} {services.at[a, 'name']}" for a in mat.index]
fig = px.imshow(mat, color_continuous_scale=[theme_colors()["panel"], "#2E6DB4"], aspect="auto", zmin=0, zmax=1)
fig.update_layout(height=380, coloraxis_showscale=False, margin=dict(l=0, r=0, t=10, b=0))
fig.update_traces(hovertemplate="%{y} · %{x}: %{z} (1 = hosted)<extra></extra>")
show_chart(fig, 'Each cell shows whether this server hosts a replica of this service.', width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Services")
    svc = services.copy()
    svc["DCs"] = [", ".join(sorted(placement[placement.service_id == a].dc_id.unique())) for a in svc.index]
    svc["servers"] = [", ".join(placement[placement.service_id == a].server_id) for a in svc.index]
    cols = [c for c in ["name", "replicas", "critical", "allowed_zones", "DCs", "servers"] if c in svc.columns]
    st.dataframe(svc[cols], width="stretch")

# reserved capacity on each used server (same reservation as M1: cpu_reserve)
srv_in, svc_in, *_ = m1_inputs(data, params)
use = placement.merge(svc_in[["cpu_reserve", "ram_gb"]], left_on="service_id", right_index=True)
use = use.groupby("server_id")[["cpu_reserve", "ram_gb"]].sum()
used_tbl = servers.loc[m1["used"], ["dc_id", "cpu", "ram_gb", "fixed_cost"]].copy()
used_tbl["vCPU reserved %"] = (100 * use.cpu_reserve.reindex(used_tbl.index).fillna(0) / used_tbl.cpu).round(1)
used_tbl["RAM used %"] = (100 * use.ram_gb.reindex(used_tbl.index).fillna(0) / used_tbl.ram_gb).round(1)
with right:
    st.subheader("Used servers")
    st.dataframe(used_tbl, width="stretch")

fig = go.Figure()
fig.add_bar(x=used_tbl.index, y=used_tbl["vCPU reserved %"], name="vCPU reserved %", marker_color="#2E6DB4")
fig.add_bar(x=used_tbl.index, y=used_tbl["RAM used %"], name="RAM used %", marker_color="#E8A317")
fig.add_hline(y=100 * params.rho, line_dash="dash", annotation_text=f"rho = {params.rho:.2f}")
fig.update_layout(barmode="group", height=320, yaxis_title="%", margin=dict(l=0, r=0, t=10, b=0))
show_chart(fig, 'Compares reserved CPU and RAM with server capacity.', width="stretch")

# ---------------------------------------------------------------- budget analysis
st.subheader("Budget analysis")
st.write("Smallest capex budget B* for which a placement still exists (any lower budget is infeasible), and how "
         "the M1 objective changes when the budget grows.")
if st.button("Compute B* and the budget curve"):
    try:
        with st.spinner("Solving M1 for several budgets..."):
            p = replace(params, capex_budget=None)
            b_min = min_feasible_budget(*m1_inputs(data, p)[:4], p, m1_inputs(data, p)[5])
            curve = pd.DataFrame(budget_curve(data, p))
        st.session_state.m1_budget = (b_min, curve)
    except InfeasibleError as e:
        st.error(str(e))
if "m1_budget" in st.session_state:
    b_min, curve = st.session_state.m1_budget
    c1, c2 = st.columns(2)
    c1.metric("Smallest feasible budget B*", money(b_min))
    c2.metric("Capex of the current plan", money(m1["capex"]), delta=f"{money(m1['capex'] - b_min)} vs B*",
              delta_color="off")
    ok = curve[curve.feasible]
    fig = go.Figure(go.Scatter(x=ok.budget, y=ok.objective, mode="lines+markers", name="M1 objective"))
    fig.add_vline(x=b_min, line_dash="dash", annotation_text="B*")
    fig.update_layout(height=300, xaxis_title=money_label("Capex budget B"), yaxis_title=money_label("M1 objective"),
                      margin=dict(l=0, r=0, t=10, b=0))
    show_chart(fig, 'Shows how the M1 objective varies with the allowed capex budget.', width="stretch")
    st.dataframe(curve, width="stretch", hide_index=True)
