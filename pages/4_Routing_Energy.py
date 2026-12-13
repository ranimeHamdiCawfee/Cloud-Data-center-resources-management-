"""Routing and energy (M3) page. Owner: Person 3.

Shows where each region's traffic is served, the latency against the SLA, unserved demand and its cause,
the energy mix per data center, and what the M3 -> M2 feedback loop did.
Never builds a model here: it only reads the result of core.pipeline.run_chain (via ui_common.run_models).
Uses Person 6's functions (viz.maps.flows_map, viz.charts.energy_mix_chart) when they exist, and a
simple Plotly fallback until then.
"""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from ui_common import run_models, setup_page
from ui_style import current_theme, show_chart, money

setup_page("Routing and energy")

SOURCE_COLORS = {"solar": "#E8A317", "green": "#2E8B57", "grid": "#5B6C8F", "diesel": "#8B3A3A"}
CAUSE_TEXT = {
    "capacity": "the servers that are ON are full (M2 could switch on more)",
    "power": "the data center power cap is reached",
    "bandwidth": "the network links from this region are full",
    "no_replica_on": "no server hosting this service is ON",
    "no_link": "no network link from this region to a data center hosting the service",
    "cost": "serving would cost more than the unserved penalty",
}

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

# ---------------------------------------------------------------- M3 parameters
params = st.session_state.params
with st.expander("M3 parameters", expanded=st.session_state.result is None):
    c1, c2 = st.columns(2)
    share = c1.slider("Minimum renewable share (theta)", 0.0, 1.0, float(params.renewable_share or 0.0), 0.05,
                      help="Share of the power that must come from solar or the green contract, every period.")
    alpha = c2.number_input("Latency weight (alpha)", 0.0, 1.0, float(params.alpha), 0.001, format="%.3f",
                            help="Cost of 1 ms x 1 vCPU of latency in the M3 objective.")
    changed = (share, alpha) != (params.renewable_share, params.alpha)
    if changed:
        params.renewable_share, params.alpha = share, alpha
    if st.button("Run the models with these parameters", type="primary") or (changed and st.session_state.get("chain_attempted", False)):
        if run_models():
            st.rerun()

result = st.session_state.result
if result is None:
    st.info("No results yet. Set the parameters above and run the models.")
    st.stop()

data = st.session_state.data
m3 = result["m3"]
k = result["kpis"]
tables = result["tables"]
flows, energy = tables["flows"], tables["energy"]


def rows(key, cols):
    return pd.DataFrame([x for r in m3 for x in r.get(key, [])], columns=cols)


latency = rows("latency", ["period", "service_id", "avg_ms", "max_ms", "served", "violated"])
unserved = rows("unserved_detail", ["period", "service_id", "region_id", "vcpu", "cause"])
usage = rows("dc_usage", ["period", "dc_id", "flow", "capacity", "it_kw", "power_cap_kw"])

# ---------------------------------------------------------------- KPIs
st.subheader("Service quality")
c = st.columns(4)
c[0].metric("Average latency (ms)", k["avg_latency_ms"])
c[1].metric("p95 latency (ms)", k["p95_latency_ms"])
c[2].metric("Unserved demand (%)", k["unserved_pct"])
c[3].metric("SLA violations (service x period)", k["sla_violations"])
st.subheader("Energy")
c = st.columns(4)
c[0].metric("Energy (kWh)", k["energy_kwh"])
c[1].metric("Energy cost", money(k["energy_cost"]))
c[2].metric("CO2 (kg)", k["co2_kg"])
c[3].metric("Renewable share (%)", k["renewable_pct"],
            delta=f"target {100 * (params.renewable_share or 0):.0f} %", delta_color="off")
quota_short = sum(r.get("quota_slack", 0.0) for r in m3)
if quota_short > 1e-6:
    st.warning(f"The renewable target could not be met in every period (shortfall {quota_short:.2f} kW in total).")

# ---------------------------------------------------------------- Routing map for one period
st.subheader("Where is each region served?")
n_per = int(data["meta"].periods.iloc[0])
dt = float(data["meta"].hours_per_period.iloc[0])
period = st.slider("Period", 0, n_per - 1, min(n_per - 1, int(18 // dt)),
                   format="%d", help="Each period lasts %g h." % dt)
st.caption(f"Period {period}: {period * dt:.0f}:00 - {(period + 1) * dt:.0f}:00")

drawn = False
try:
    from streamlit_folium import st_folium
    from viz.maps import flows_map
    st_folium(flows_map(result, data, period, current_theme()), height=520, use_container_width=True,
              key=f"flows_map_{current_theme()}_{st.session_state.get('dataset_revision',0)}_{period}", returned_objects=[])
    drawn = True
except (NotImplementedError, ImportError):
    pass
if not drawn:       # fallback until Person 6's flows_map is ready
    reg = data["regions"].set_index("region_id")
    dc = data["datacenters"].set_index("dc_id")
    fp = flows[flows.period == period].groupby(["region_id", "dc_id"]).flow.sum().reset_index()
    fig = go.Figure()
    top = fp.flow.max() if len(fp) else 1
    for x in fp.itertuples():
        fig.add_trace(go.Scattergeo(lat=[reg.lat[x.region_id], dc.lat[x.dc_id]],
                                    lon=[reg.lon[x.region_id], dc.lon[x.dc_id]], mode="lines",
                                    line=dict(width=1 + 6 * x.flow / top, color="#5B6C8F"), opacity=0.6,
                                    hoverinfo="text", showlegend=False,
                                    text=f"{reg.region_name[x.region_id]} -> {dc.city[x.dc_id]}: {x.flow:.1f} vCPU"))
    fig.add_trace(go.Scattergeo(lat=reg.lat, lon=reg.lon, mode="markers", name="Regions",
                                marker=dict(size=6, color="#999"), text=reg.region_name, hoverinfo="text"))
    load = usage[usage.period == period].set_index("dc_id")
    fig.add_trace(go.Scattergeo(lat=dc.lat, lon=dc.lon, mode="markers+text", name="Data centers",
                                marker=dict(size=16, color="#C0392B", symbol="square"),
                                text=dc.city, textposition="middle right", hoverinfo="text",
                                hovertext=[f"{dc.city[d]}: {load.flow.get(d, 0):.1f} / {load.capacity.get(d, 0):.1f} vCPU"
                                           for d in dc.index]))
    fig.update_geos(fitbounds="locations", showcountries=True, showland=True, landcolor="#F4F1EA")
    fig.update_layout(height=520, margin=dict(l=0, r=0, t=0, b=0), legend=dict(x=0, y=1))
    show_chart(fig, 'Lines represent routed traffic. Thicker lines carry more vCPU demand.', width="stretch")

left, right = st.columns(2)
with left:
    st.markdown("**Traffic per region and data center (vCPU)**")
    mat = flows[flows.period == period].pivot_table(index="region_id", columns="dc_id", values="flow",
                                                    aggfunc="sum").fillna(0).round(2)
    st.dataframe(mat, width="stretch", height=360)
with right:
    st.markdown("**Data center load in this period**")
    u = usage[usage.period == period].copy()
    u["load_%"] = (100 * u.flow / u.capacity.where(u.capacity > 0)).round(1)
    u["power_%"] = (100 * u.it_kw / u.power_cap_kw).round(1)
    st.dataframe(u[["dc_id", "flow", "capacity", "load_%", "it_kw", "power_cap_kw", "power_%"]].round(2),
                 hide_index=True, width="stretch")

# ---------------------------------------------------------------- Latency vs SLA
st.subheader("Latency against the SLA")
if len(latency):
    per = latency.groupby("service_id").apply(
        lambda g: pd.Series(dict(avg_ms=(g.avg_ms * g.served).sum() / g.served.sum(), max_ms=g.max_ms.iloc[0],
                                 worst_ms=g.avg_ms.max(), periods_violated=int(g.violated.sum())))).reset_index()
    fig = go.Figure()
    fig.add_bar(x=per.service_id, y=per.avg_ms, name="average latency (ms)", marker_color="#5B6C8F")
    fig.add_scatter(x=per.service_id, y=per.max_ms, mode="markers", name="SLA limit (ms)",
                    marker=dict(symbol="line-ew-open", size=28, line=dict(width=3, color="#C0392B")))
    fig.update_layout(height=340, margin=dict(t=10, b=10), yaxis_title="ms")
    show_chart(fig, 'Compares each service latency to its SLA limit.', width="stretch")
    if per.periods_violated.sum():
        st.error("SLA violated: " + ", ".join(f"{r.service_id} ({r.periods_violated} periods)"
                                              for r in per.itertuples() if r.periods_violated))
    else:
        st.success("Every service meets its average-latency SLA in every period.")

# ---------------------------------------------------------------- Unserved demand
st.subheader("Unserved demand")
if len(unserved) == 0:
    st.success("All demand is served.")
else:
    by_cause = unserved.groupby("cause").vcpu.sum().round(2).reset_index()
    by_cause["meaning"] = by_cause.cause.map(CAUSE_TEXT)
    st.dataframe(by_cause, hide_index=True, width="stretch")
    st.markdown("**By service and period (vCPU)**")
    st.dataframe(unserved.pivot_table(index="service_id", columns="period", values="vcpu", aggfunc="sum")
                 .fillna(0).round(2), width="stretch")

# ---------------------------------------------------------------- Energy mix
st.subheader("Energy mix")
left, right = st.columns(2)
with left:
    st.markdown("**Power by source per period (kW)**")
    try:
        from viz.charts import energy_mix_chart
        fig = energy_mix_chart(result)
    except (NotImplementedError, ImportError):
        mix = energy.groupby(["period", "source"]).kw.sum().reset_index()
        fig = px.area(mix, x="period", y="kw", color="source", color_discrete_map=SOURCE_COLORS,
                      category_orders=dict(source=["solar", "green", "grid", "diesel"]))
        fig.update_layout(height=340, margin=dict(t=10, b=10), yaxis_title="kW")
    show_chart(fig, 'Shows the energy sources supplying the fleet throughout the day.', width="stretch")
with right:
    st.markdown("**Energy per data center and source (kWh)**")
    per_dc = energy.assign(kwh=energy.kw * dt).groupby(["dc_id", "source"]).kwh.sum().reset_index()
    fig = px.bar(per_dc, x="dc_id", y="kwh", color="source", color_discrete_map=SOURCE_COLORS,
                 category_orders=dict(source=["solar", "green", "grid", "diesel"]))
    fig.update_layout(height=340, margin=dict(t=10, b=10), yaxis_title="kWh", xaxis_title="")
    show_chart(fig, 'Energy consumed by each data center, broken down by source.', width="stretch")
summary = energy.assign(kwh=energy.kw * dt).groupby("source")[["kwh", "cost", "co2_kg"]].sum().round(2)
st.dataframe(summary, width="stretch")

# ---------------------------------------------------------------- Feedback loop
st.subheader("Feedback loop M3 -> M2")
hist = result.get("feedback")
if hist:
    st.write("When M3 cannot serve demand that more servers ON would fix, M2 is solved again with exactly "
             "that extra demand for those services and periods. The best run is kept.")
    st.dataframe(pd.DataFrame(hist), hide_index=True, width="stretch")
else:
    st.caption(f"Feedback margin used: {result.get('margin', 1.0):.2f}")

with st.expander("Raw M3 tables"):
    st.markdown("**flows**"); st.dataframe(flows, width="stretch")
    st.markdown("**energy**"); st.dataframe(energy, width="stretch")
