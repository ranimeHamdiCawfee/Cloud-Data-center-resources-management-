"""Autoscaling (M2) page. Owner: Khadija Ben Taleb.

Shows the hourly on/off schedule chosen by M2: servers ON per period, capacity ON against demand,
the power of each data center against its cap, start-ups, and the solver statistics.
Lets the user re-solve ONLY the schedule (same placement), and test a placement loaded from a CSV
(e.g. exported by M1), so M2 can be checked independently of M1.
Never builds a model here: it calls core.pipeline.run_chain. Uses Person 6's charts
(viz.charts.schedule_heatmap / demand_vs_capacity) when they exist, and a Plotly fallback until then.
"""
import os
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.pipeline import run_chain                          # noqa: E402
from models.common import InfeasibleError                    # noqa: E402
from models.m2_autoscaling import placement_from_table       # noqa: E402
from ui_common import clear_extensions, run_models, setup_page
from ui_style import show_chart, theme_colors, money

setup_page("Autoscaling")
st.caption("Which servers are switched ON in each period, so demand is served at the lowest energy + start-up cost.")

if st.session_state.data is None:
    st.warning("Load a dataset first (Data page).")
    st.stop()

data = st.session_state.data
params = st.session_state.params
n_per = int(data["meta"].periods.iloc[0])
dt = float(data["meta"].hours_per_period.iloc[0])
servers = data["servers"].set_index("server_id")
BLUE, ORANGE, GREY = "#257de0", "#f47230", "#666666"


def hour_label(t):
    return f"{t * dt:02.0f}h"


# ---------------------------------------------------------------- parameters and runs
with st.expander("M2 parameters", expanded=st.session_state.result is None):
    c1, c2, c3 = st.columns(3)
    rho = c1.slider("Max server utilisation (rho)", 0.5, 1.0, float(params.rho), 0.05,
                    help="A server that is ON can use at most rho x its vCPU.")
    cyclic = c2.toggle("Cyclic day", value=bool(getattr(params, "m2_cyclic", False)),
                       help="The day repeats: the state before the first period is the state of the last "
                            "period. Otherwise the day starts from the 'initial_on' column of servers.")
    form = c3.radio("Formulation", ["tight", "aggregated"],
                    index=["tight", "aggregated"].index(getattr(params, "m2_formulation", "tight")),
                    help="Same optimum; 'tight' has a stronger LP relaxation (see report 3.2).")
    b1, b2 = st.columns(2)
    full = b1.button("Run all models (M1 -> M2 -> M3)", type="primary")
    only = b2.button("Re-solve only the schedule (keep the placement)",
                     disabled=st.session_state.result is None)
    changed = (rho, cyclic, form) != (params.rho, params.m2_cyclic, params.m2_formulation)
    full = full or (changed and st.session_state.get("chain_attempted", False) and not only)
    if changed:
        params.rho, params.m2_cyclic, params.m2_formulation = rho, cyclic, form
    if full or only:
        if full:
            if run_models():
                st.rerun()
        else:
            try:
                placement = st.session_state.result["m1"]
                clear_extensions()
                st.session_state.result = None
                with st.spinner("Solving M2 and M3 with the current placement..."):
                    st.session_state.result = run_chain(data, params, placement=placement)
                from dataclasses import replace
                st.session_state.result_params = replace(params)
                st.rerun()
            except InfeasibleError as e:
                st.error(str(e))

with st.expander("Test the schedule with a placement from a file (independent of M1)"):
    st.write("CSV with columns `service_id, server_id` (one row per replica), for example the "
             "placement table exported by M1. M2 and M3 then run on this placement.")
    up = st.file_uploader("Placement CSV", type="csv")
    if up is not None and st.button("Run M2 -> M3 on this placement"):
        try:
            pl = placement_from_table(pd.read_csv(up))
            used = sorted({s for ss in pl.values() for s in ss})
            m1_like = dict(placement=pl, used=used, objective=None,
                           capex=float(servers.reindex(used).fixed_cost.fillna(0).sum()))
            from core.investment import investment_of
            from dataclasses import replace
            m1_like["investment"] = investment_of(servers, used, params.server_lifetime_days)
            clear_extensions()
            st.session_state.result = None
            st.session_state.chain_attempted = True
            with st.spinner("Solving..."):
                st.session_state.result = run_chain(data, params, placement=m1_like)
            st.session_state.result_params = replace(params)
            st.rerun()
        except (InfeasibleError, KeyError, ValueError) as e:
            st.error(str(e))

result = st.session_state.result
if result is None:
    st.info("No results yet. Run the models above.")
    st.stop()

m2 = result["m2"]
sched = result["tables"]["schedule"]
on = sched.groupby("period").on.sum().reindex(range(n_per), fill_value=0)
demand = data["demand"].groupby("period").demand.sum().reindex(range(n_per), fill_value=0)
cap_on = pd.Series(m2.get("capacity_on") or {t: sum(params.rho * servers.cpu[s] * m2["u"][s, t]
                                                    for s in m2["servers"]) for t in range(n_per)})
stats = m2.get("stats", {})

# ---------------------------------------------------------------- KPIs
st.subheader("Schedule in numbers")
c = st.columns(6)
c[0].metric("Servers used by M1", len(m2["servers"]))
c[1].metric("Servers ON (min / max)", f"{on.min()} / {on.max()}")
c[2].metric("Average servers ON", round(on.mean(), 2))
c[3].metric("Start-ups", m2.get("n_startups", "-"), help=f"cost {money(m2['startups'])}")
c[4].metric("Average utilisation (%)", result["kpis"]["avg_utilisation_pct"])
c[5].metric("M2 solve time (s)", round(result["timing"].get("M2", 0.0), 3))
unserved_m2 = sum(m2["unserved"].values())
if unserved_m2 > 1e-6:
    st.warning(f"M2 could not plan {unserved_m2:.1f} vCPU-periods of demand (capacity or power cap too small).")

# ---------------------------------------------------------------- charts
left, right = st.columns(2)
with left:
    st.markdown("**Capacity ON versus demand (vCPU)**")
    fig = None
    try:
        from viz.charts import demand_vs_capacity
        fig = demand_vs_capacity(result, data)
    except (ImportError, NotImplementedError):
        pass
    if fig is None:     # fallback until Person 6's chart is ready
        x = [hour_label(t) for t in range(n_per)]
        fig = go.Figure()
        fig.add_scatter(x=x, y=cap_on.values, name="capacity ON (rho x vCPU)", line=dict(color=BLUE, width=2,
                                                                                        shape="hv"))
        fig.add_scatter(x=x, y=demand.values, name="demand", line=dict(color=ORANGE, width=2))
        fig.update_layout(height=340, margin=dict(t=10, b=10), yaxis_title="vCPU", hovermode="x unified",
                          legend=dict(orientation="h", y=1.1))
    show_chart(fig, 'Shows whether active CPU capacity covers the requested demand.', width="stretch")
with right:
    st.markdown("**Number of servers ON per period**")
    fig = go.Figure(go.Bar(x=[hour_label(t) for t in range(n_per)], y=on.values, marker_color=BLUE,
                           hovertemplate="%{x}: %{y} servers ON<extra></extra>"))
    fig.update_layout(height=340, margin=dict(t=10, b=10), yaxis_title="servers ON", bargap=0.15)
    show_chart(fig, 'Number of servers kept on in each period.', width="stretch")

st.markdown("**On/off schedule (one row per server)**")
fig = None
try:
    from viz.charts import schedule_heatmap
    fig = schedule_heatmap(result, theme_colors()["panel"])
except (ImportError, NotImplementedError):
    pass
if fig is None:
    mat = sched.pivot(index="server_id", columns="period", values="on").reindex(columns=range(n_per))
    fig = go.Figure(go.Heatmap(z=mat.values, x=[hour_label(t) for t in mat.columns], y=mat.index,
                               colorscale=[[0, theme_colors()["panel"]], [1, BLUE]], zmin=0, zmax=1, showscale=False,
                               xgap=2, ygap=2, hovertemplate="%{y} at %{x}: %{z}<extra></extra>"))
    fig.update_layout(height=60 + 28 * len(mat), margin=dict(t=10, b=10), yaxis=dict(autorange="reversed"))
show_chart(fig, 'One row per server, blue means switched on.', width="stretch")

if "power" in m2:
    st.markdown("**IT power of each data center against its cap (kW)**")
    pw = pd.DataFrame([(d, t, kw) for (d, t), kw in m2["power"].items()], columns=["dc_id", "period", "kw"])
    caps = data["datacenters"].set_index("dc_id").power_cap_kw
    pw = pw[pw.groupby("dc_id").kw.transform("max") > 0]
    cols = st.columns(max(1, pw.dc_id.nunique()))
    for col, (d, g) in zip(cols, pw.groupby("dc_id")):
        f = go.Figure()
        f.add_scatter(x=[hour_label(t) for t in g.period], y=g.kw, line=dict(color=BLUE, width=2), name="IT power")
        f.add_scatter(x=[hour_label(t) for t in g.period], y=[caps[d]] * len(g), name="cap",
                      line=dict(color=GREY, width=1, dash="dash"))
        f.update_layout(title=dict(text=d, x=0.02, font=dict(size=13)), height=220, showlegend=False,
                        margin=dict(t=30, b=10, l=10, r=10), yaxis=dict(range=[0, caps[d] * 1.1]))
        show_chart(f, 'Compares IT power with the maximum allowed power.', container=col, width="stretch")

# ---------------------------------------------------------------- explanations and tables
with st.expander("Why are some servers ON even at night?"):
    st.write("Critical services must keep `min_active` replicas ON in every period (availability rule). "
             "With the placement chosen by M1 this already forces a minimum number of servers ON, even "
             "with zero demand. The schedule only goes above that floor when demand needs more capacity "
             "(evening peak). Lowering `min_active` or raising the demand (Scenarios page) makes the "
             "schedule follow the demand more closely.")
    hosted = result["tables"]["placement"].groupby("server_id").service_id.apply(lambda x: ", ".join(sorted(x)))
    per_srv = pd.DataFrame(dict(dc=servers.dc_id.reindex(hosted.index), services=hosted,
                                periods_on=sched.groupby("server_id").on.sum().reindex(hosted.index)))
    st.dataframe(per_srv, width="stretch")

with st.expander("Start-ups and shut-downs"):
    ev = [(s, hour_label(t), "start-up") for (s, t), x in m2.get("v", {}).items() if x] + \
         [(s, hour_label(t), "shut-down") for (s, t), x in m2.get("w", {}).items() if x]
    if ev:
        st.dataframe(pd.DataFrame(ev, columns=["server", "time", "event"]).sort_values(["time", "server"]),
                     hide_index=True, width="stretch")
    else:
        st.write("No start-up and no shut-down during the day.")

with st.expander("Solver statistics"):
    st.json({k: (round(v, 4) if isinstance(v, float) else v) for k, v in stats.items()})

st.download_button("Download the schedule (CSV)", sched.to_csv(index=False), "m2_schedule.csv", "text/csv")
