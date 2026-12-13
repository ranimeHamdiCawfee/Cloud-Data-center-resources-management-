"""Plotly charts. Owner: Person 6.
Agree these function names with Persons 1-5 before changing them.
`result` = the dict returned by core.pipeline.run_chain; `data` = the dataset dict.
Every function returns a plotly Figure. They only read the result: no model is built here.
"""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Same colors as the Routing and energy page (Person 3), so every page looks the same.
SOURCE_COLORS = {"solar": "#E8A317", "green": "#2E8B57", "grid": "#5B6C8F", "diesel": "#8B3A3A"}
SOURCE_ORDER = ["solar", "green", "grid", "diesel"]
BLUE, RED, GREY = "#2E6DB4", "#C0392B", "#B0B7C3"


def _layout(fig, height=360, **kw):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation="h", y=1.08, x=0), **kw)
    return fig


def _empty(text):
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False, font=dict(size=14, color="#666"))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _layout(fig, height=240)


def schedule_heatmap(result, off_color="#EEF1F5"):
    """Servers ON by hour (server x period)."""
    sched = result["tables"]["schedule"]
    if len(sched) == 0:
        return _empty("No server schedule in this result.")
    mat = sched.pivot_table(index="server_id", columns="period", values="on", aggfunc="max").fillna(0)
    mat = mat.sort_index()                         # server ids start with the DC id, so DCs stay together
    fig = go.Figure(go.Heatmap(
        z=mat.values, x=[str(t) for t in mat.columns], y=list(mat.index),
        zmin=0, zmax=1, colorscale=[[0, off_color], [0.5, off_color], [0.5, BLUE], [1, BLUE]],
        showscale=False, xgap=2, ygap=2,
        customdata=[["ON" if v else "OFF" for v in row] for row in mat.values],
        hovertemplate="%{y}, period %{x}: %{customdata}<extra></extra>"))
    on_per_t = mat.sum(axis=0)
    fig.update_layout(title=dict(text=f"Servers ON per period (min {int(on_per_t.min())}, "
                                      f"max {int(on_per_t.max())} of {len(mat)})", font=dict(size=13)))
    fig.update_xaxes(title="period", type="category")
    fig.update_yaxes(autorange="reversed")
    return _layout(fig, height=max(260, 28 * len(mat) + 80))


def demand_vs_capacity(result, data):
    """Demand versus capacity of the servers that are ON, per period."""
    sched = result["tables"]["schedule"]
    cpu = data["servers"].set_index("server_id").cpu
    n_per = int(data["meta"].periods.iloc[0])
    periods = range(n_per)
    cap_on = (sched.assign(cpu=sched.server_id.map(cpu) * sched.on).groupby("period").cpu.sum()
              .reindex(periods, fill_value=0))
    flows = result["tables"]["flows"]
    served = flows.groupby("period").flow.sum().reindex(periods, fill_value=0) if len(flows) \
        else pd.Series(0.0, index=periods)
    if result.get("m3"):
        # demand = served + unserved of this result (right even when a scenario changed the demand)
        uns = pd.Series([x[3] for r in result["m3"] for x in r["unserved"]],
                        index=[x[0] for r in result["m3"] for x in r["unserved"]], dtype=float)
        unserved = uns.groupby(level=0).sum().reindex(periods, fill_value=0)
        demand = served + unserved
    else:
        demand = data["demand"].groupby("period").demand.sum().reindex(periods, fill_value=0)
        unserved = (demand - served).clip(lower=0)

    x = list(periods)
    fig = go.Figure()
    fig.add_bar(x=x, y=cap_on.values, name="capacity of servers ON (vCPU)", marker_color="#D6DEEB",
                hovertemplate="period %{x}: %{y:.0f} vCPU ON<extra></extra>")
    fig.add_scatter(x=x, y=demand.values, name="demand (vCPU)", mode="lines+markers",
                    line=dict(color=RED, width=2.5), hovertemplate="period %{x}: demand %{y:.1f}<extra></extra>")
    fig.add_scatter(x=x, y=served.values, name="served (vCPU)", mode="lines",
                    line=dict(color=BLUE, width=2, dash="dot"),
                    hovertemplate="period %{x}: served %{y:.1f}<extra></extra>")
    if unserved.sum() > 1e-4:
        fig.add_bar(x=x, y=unserved.values, name="unserved (vCPU)", marker_color=RED, opacity=0.6,
                    hovertemplate="period %{x}: unserved %{y:.2f}<extra></extra>")
    fig.update_layout(barmode="overlay", bargap=0.25)
    fig.update_xaxes(title="period", dtick=1)
    fig.update_yaxes(title="vCPU", rangemode="tozero")
    return _layout(fig)


def latency_histogram(result, data):
    """Latency seen by the traffic: each bar = vCPU served with that latency (weighted by the flow)."""
    flows = result["tables"]["flows"]
    if len(flows) == 0:
        return _empty("No traffic was routed.")
    fl = flows.merge(data["links"][["region_id", "dc_id", "latency_ms"]], on=["region_id", "dc_id"])
    fl = fl[fl.flow > 1e-6]
    fig = px.histogram(fl, x="latency_ms", y="flow", histfunc="sum", nbins=25,
                       color_discrete_sequence=[BLUE])
    fig.update_traces(hovertemplate="%{x} ms: %{y:.1f} vCPU<extra></extra>", marker_line_width=1,
                      marker_line_color="white")
    k = result.get("kpis", {})
    for value, name, dash in ((k.get("avg_latency_ms"), "average", "dash"), (k.get("p95_latency_ms"), "p95", "dot")):
        if value:
            fig.add_vline(x=value, line=dict(color=RED, dash=dash, width=2),
                          annotation_text=f"{name} {value:.1f} ms", annotation_position="top right")
    tightest = float(data["services"].max_latency_ms.min())
    if tightest <= fl.latency_ms.max() * 1.5:
        fig.add_vline(x=tightest, line=dict(color="#555", width=1),
                      annotation_text=f"tightest SLA {tightest:g} ms", annotation_position="bottom right")
    fig.update_xaxes(title="latency (ms)")
    fig.update_yaxes(title="vCPU served (sum over periods)")
    return _layout(fig, showlegend=False)


def energy_mix_chart(result):
    """Stacked area: kW from grid, solar, green contract, diesel per period."""
    en = result["tables"]["energy"]
    if len(en) == 0:
        return _empty("No energy data in this result.")
    mix = en.pivot_table(index="period", columns="source", values="kw", aggfunc="sum").fillna(0)
    n_per = len(result["m3"]) if result.get("m3") else int(mix.index.max()) + 1
    mix = mix.reindex(range(n_per), fill_value=0)
    sources = [s for s in SOURCE_ORDER if s in mix.columns] + [s for s in mix.columns if s not in SOURCE_ORDER]
    fig = go.Figure()
    for s in sources:
        fig.add_scatter(x=mix.index, y=mix[s], name=s, mode="lines", stackgroup="one",
                        line=dict(width=0.5, color=SOURCE_COLORS.get(s)),
                        hovertemplate=f"{s}: " + "%{y:.2f} kW<extra></extra>")
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(title="period", dtick=1)
    fig.update_yaxes(title="kW", rangemode="tozero")
    return _layout(fig, height=340)


# KPI -> (title, lower is better?)
SCENARIO_KPIS = {
    "total_cost": ("Total cost", True),
    "energy_cost": ("Energy cost", True),
    "unserved_pct": ("Unserved demand (%)", True),
    "avg_latency_ms": ("Average latency (ms)", True),
    "co2_kg": ("CO2 (kg)", True),
    "renewable_pct": ("Renewable share (%)", False),
}


def scenario_comparison(kpis_df):
    """Bar charts comparing the KPI table of several scenarios."""
    df = kpis_df.copy()
    if "status" in df.columns:
        df = df[df.status.astype(str) == "optimal"]
    kpis = [k for k in SCENARIO_KPIS if k in df.columns]
    if len(df) == 0 or not kpis:
        return _empty("No solved scenario to compare.")
    names = df.scenario.astype(str).tolist() if "scenario" in df.columns else [str(i) for i in df.index]
    palette = px.colors.qualitative.Safe + px.colors.qualitative.Pastel
    others = iter(palette)
    color = {n: ("#444444" if n == "Base" else next(others, GREY)) for n in names}
    cols = 3 if len(kpis) > 4 else 2
    rows = -(-len(kpis) // cols)
    fig = make_subplots(rows=rows, cols=cols, subplot_titles=[SCENARIO_KPIS[k][0] for k in kpis],
                        vertical_spacing=0.14, horizontal_spacing=0.07)
    for i, k in enumerate(kpis):
        r, c = i // cols + 1, i % cols + 1
        for n, v in zip(names, df[k].values):   # one trace per scenario -> one legend entry per scenario
            fig.add_bar(x=[n], y=[v], name=n, legendgroup=n, showlegend=(i == 0), marker_color=color[n],
                        row=r, col=c, hovertemplate=f"{n}<br>{SCENARIO_KPIS[k][0]}: " + "%{y:,.2f}<extra></extra>")
        if "Base" in names:
            fig.add_hline(y=float(df[k].values[names.index("Base")]), line=dict(color="#444", dash="dot", width=1),
                          row=r, col=c)
    fig.update_xaxes(showticklabels=False)
    fig.update_layout(bargap=0.15, legend=dict(orientation="h", y=-0.04, x=0, yanchor="top"))
    fig.update_layout(height=280 * rows + 40 + 22 * -(-len(names) // 2), margin=dict(l=10, r=10, t=30, b=10))
    return fig
