"""Shared look of the application: style, friendly labels, colors, chart and download helpers. Owner: Person 5.

Cyberpunk edition (soft): dark slate background with muted teal / magenta / amber accents, no glow.

Every helper is safe: if Plotly is missing or a figure cannot be built, the built-in Streamlit chart is used instead,
so a page never crashes because of its decoration.
"""
import io

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------- colors
NEON_CYAN, NEON_PINK, NEON_YELLOW, NEON_GREEN = "#4fb0bd", "#b8527f", "#c9a54a", "#5fa56f"
BG_DARK, BG_PANEL, GRID, TEXT = "#0f1117", "#181b25", "#2a2f3d", "#c9d1e0"

PALETTE = [NEON_CYAN, NEON_PINK, NEON_YELLOW, NEON_GREEN, "#8573c4", "#c27c4e", "#7c859c"]
DC_COLORS = {"TUN": NEON_CYAN, "SOU": NEON_PINK, "SFX": NEON_YELLOW, "GAB": NEON_GREEN}   # one color per data center
SOURCE_COLORS = {"grid": "#7c859c", "solar": NEON_YELLOW, "green": NEON_GREEN, "diesel": "#c27c4e"}
COST_COLORS = {"Purchase (capex)": NEON_CYAN, "Energy": NEON_GREEN, "Start-ups": NEON_YELLOW,
               "Unserved penalty": NEON_PINK}

# ---------------------------------------------------------------------------------- friendly labels
# key used in the code -> (label shown to the user, short help)
LABELS = {
    "total_cost": ("Total cost", "Purchase of servers + start-ups + energy + penalties for unserved demand."),
    "capex": ("Purchase cost (capex)", "Cost of the servers selected by M1."),
    "startup_cost": ("Start-up cost", "Cost of switching servers on (M2)."),
    "energy_cost": ("Energy cost", "Cost of the electricity and fuel used (M3)."),
    "unserved_penalty": ("Penalty for unserved demand", "Penalty paid for the demand that could not be served."),
    "servers_used": ("Servers bought", "Number of servers selected by M1."),
    "avg_servers_on": ("Servers ON (average)", "Average number of servers switched on per period."),
    "avg_utilisation_pct": ("Server utilisation (%)", "Load divided by the capacity of the servers that are ON."),
    "unserved_pct": ("Unserved demand (%)", "Share of the demand that is not served."),
    "avg_latency_ms": ("Average latency (ms)", "Demand-weighted average latency between regions and data centers."),
    "p95_latency_ms": ("Latency, 95th percentile (ms)", "95 % of the traffic has a latency below this value."),
    "sla_violations": ("SLA violations", "Number of services/periods above their maximum latency."),
    "energy_kwh": ("Energy used (kWh)", "Total electrical energy consumed."),
    "co2_kg": ("CO2 emitted (kg)", "CO2 from the grid and diesel."),
    "renewable_pct": ("Renewable energy (%)", "Share of solar and green-contract energy."),
    "feedback_margin": ("Capacity margin (x)", "Factor applied by the feedback loop between M3 and M2."),
    "solve_s": ("Solve time (s)", "Total time spent by the solver."),
    "cost_vs_base_pct": ("Cost vs Base (%)", "Difference of the total cost with the Base case."),
    "scenario": ("Scenario", ""), "status": ("Status", ""),
    "dc_id": ("Data center", ""), "server_id": ("Server", ""), "service_id": ("Service", ""),
    "region_id": ("Region", ""), "period": ("Period", ""), "kw": ("Power (kW)", ""), "source": ("Source", ""),
}


def label(key):
    return LABELS[key][0] if key in LABELS else str(key).replace("_", " ").capitalize()


def help_for(key):
    return LABELS[key][1] if key in LABELS and LABELS[key][1] else None


def fmt(v):
    """Readable number: 1 234, 12.35, Yes / No."""
    if isinstance(v, (bool, np.bool_)):
        return "Yes" if v else "No"
    if isinstance(v, (int, np.integer)):
        return f"{int(v):,}".replace(",", " ")
    if isinstance(v, (float, np.floating)):
        return (f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}").replace(",", " ")
    return str(v)


def friendly_columns(df):
    """Same table with readable column names (use only for display)."""
    return df.rename(columns={c: label(c) for c in df.columns})


# --------------------------------------------------------------------------------------- page style
CSS = """
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1350px;}
h1 {font-weight: 700; letter-spacing: -0.5px; color: #4fb0bd;}
h2, h3 {font-weight: 650;}
[data-testid="stMetric"] {background: #181b25; border: 1px solid #2a2f3d; border-left: 3px solid #4fb0bd; border-radius: 8px; padding: 12px 16px;}
[data-testid="stMetricLabel"] p {font-size: 0.82rem; color: #8b93a7;}
[data-testid="stMetricValue"] {font-size: 1.55rem; font-weight: 650; color: #c9d1e0;}
.stButton > button, .stDownloadButton > button {border-radius: 8px; font-weight: 600; border: 1px solid #3b4254;}
.stButton > button:hover, .stDownloadButton > button:hover {border-color: #4fb0bd; color: #4fb0bd;}
/* anything filled with the accent color gets dark text, so it stays readable */
.stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {background: #4fb0bd; border-color: #4fb0bd;}
.stButton > button[kind="primary"] *, .stDownloadButton > button[kind="primary"] * {color: #0f1117 !important;}
span[data-baseweb="tag"] {background: #4fb0bd !important;}
span[data-baseweb="tag"], span[data-baseweb="tag"] * {color: #0f1117 !important;}
[data-testid="stSidebar"] {border-right: 1px solid #2a2f3d;}
[data-testid="stExpander"] {border-radius: 10px;}
.small-note {color: #8b93a7; font-size: 0.85rem;}
</style>
"""


def apply_style():
    """Call once per page, right after st.set_page_config (ui_common.setup_page does it)."""
    import streamlit as st
    st.markdown(CSS, unsafe_allow_html=True)
    with st.sidebar:
        st.markdown("### ⚡ Cloud//RO")
        st.caption("Decision support for data center resources. "
                   "1. Load the data  2. Run the models  3. Explore the pages.")


def card():
    """A bordered box (falls back to a plain container on old Streamlit versions)."""
    import streamlit as st
    try:
        return st.container(border=True)
    except TypeError:
        return st.container()


def kpi_row(kpis, keys, deltas=None, inverse=("total_cost", "capex", "energy_cost", "unserved_pct",
                                                 "avg_latency_ms", "co2_kg", "startup_cost", "unserved_penalty")):
    """One row of metric cards with friendly labels and tooltips. deltas: {key: number} shown under the value."""
    import streamlit as st
    cols = st.columns(len(keys))
    for col, k in zip(cols, keys):
        d = None if not deltas or k not in deltas else deltas[k]
        col.metric(label(k), fmt(kpis[k]), delta=None if d is None else fmt(d), help=help_for(k),
                   delta_color="inverse" if k in inverse else "normal")


def page_links(items):
    """items: [(file, label, icon)]. Shows links to the other pages (ignored if the Streamlit version has none)."""
    import streamlit as st
    if not hasattr(st, "page_link"):
        return
    cols = st.columns(len(items))
    for col, (path, text, icon) in zip(cols, items):
        try:
            col.page_link(path, label=text, icon=icon)
        except Exception:
            pass


# ------------------------------------------------------------------------------------------- charts
def _colors(columns, extra=None):
    known = {**DC_COLORS, **SOURCE_COLORS, **COST_COLORS, **(extra or {})}
    return {c: known[c] for c in columns if c in known}


def _style(fig, title, xlabel, ylabel, height):
    layout = dict(template="plotly_dark", height=height, margin=dict(l=10, r=10, t=55 if title else 20, b=10),
                  legend=dict(orientation="h", y=-0.22, title=dict(text="")), colorway=PALETTE,
                  font=dict(size=13, color=TEXT), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    if title:
        layout["title"] = dict(text=title, x=0)
    fig.update_layout(**layout)
    fig.update_xaxes(gridcolor=GRID)
    fig.update_yaxes(gridcolor=GRID)
    if xlabel is not None:
        fig.update_xaxes(title_text=xlabel)
    if ylabel is not None:
        fig.update_yaxes(title_text=ylabel)
    return fig


def _show(fig, fallback):
    import streamlit as st
    try:
        st.plotly_chart(fig)
    except Exception:
        fallback()


def bar(df, title=None, xlabel=None, ylabel=None, stacked=False, colors=None, hline=None, hline_label=None,
        height=360):
    """df: wide table (index = categories on the x axis, one column per series)."""
    import streamlit as st
    df = df.copy()
    try:
        import plotly.express as px
        col_map = _colors(df.columns, colors)
        if df.shape[1] == 1:                                  # one series: one color per bar
            fig = px.bar(x=[str(i) for i in df.index], y=list(df.iloc[:, 0]))
            cmap = {**DC_COLORS, **(colors or {})}
            fig.update_traces(marker_color=[cmap.get(i, PALETTE[0]) for i in df.index])
        else:
            fig = px.bar(df, x=df.index, y=list(df.columns), barmode="stack" if stacked else "group",
                         color_discrete_map=col_map)
        if hline is not None:
            fig.add_hline(y=hline, line_dash="dash", line_color=NEON_PINK, annotation_text=hline_label or "")
        _show(_style(fig, title, xlabel, ylabel, height), lambda: st.bar_chart(df))
    except Exception:
        if title:
            st.markdown(f"**{title}**")
        st.bar_chart(df)


def line(df, title=None, xlabel=None, ylabel=None, colors=None, step=False, area=False, height=340):
    """df: wide table (index on the x axis, one column per series)."""
    import streamlit as st
    try:
        import plotly.express as px
        col_map = _colors(df.columns, colors)
        if area:
            fig = px.area(df, x=df.index, y=list(df.columns), color_discrete_map=col_map)
        else:
            fig = px.line(df, x=df.index, y=list(df.columns), markers=True, color_discrete_map=col_map,
                          line_shape="hv" if step else "linear")
        _show(_style(fig, title, xlabel, ylabel, height), lambda: (st.area_chart if area else st.line_chart)(df))
    except Exception:
        if title:
            st.markdown(f"**{title}**")
        (st.area_chart if area else st.line_chart)(df)


def donut(series, title=None, height=340):
    """series: pandas Series, index = names, values = amounts."""
    import streamlit as st
    try:
        import plotly.express as px
        fig = px.pie(names=[str(i) for i in series.index], values=list(series.values), hole=0.55,
                     color=[str(i) for i in series.index],
                     color_discrete_map={**COST_COLORS, **DC_COLORS, **SOURCE_COLORS})
        fig.update_traces(textinfo="percent+label", sort=False)
        _show(_style(fig, title, None, None, height), lambda: st.bar_chart(series))
    except Exception:
        if title:
            st.markdown(f"**{title}**")
        st.bar_chart(series)


# ----------------------------------------------------------------------------------------- downloads
def results_excel_bytes(result):
    """KPIs and all result tables of a run, one sheet each."""
    buf = io.BytesIO()
    kp = result["kpis"]
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        pd.DataFrame({"KPI": [label(k) for k in kp], "Value": list(kp.values())}).to_excel(xl, sheet_name="KPIs",
                                                                                          index=False)
        for name, t in result["tables"].items():
            t.to_excel(xl, sheet_name=str(name)[:31], index=False)
    return buf.getvalue()


def download_results(result, key="dl_results"):
    import streamlit as st
    st.download_button("⬇ Download the results (Excel)", results_excel_bytes(result), file_name="results.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=key)


def download_table(df, filename, text="⬇ Download this table (CSV)", key=None):
    import streamlit as st
    st.download_button(text, df.to_csv(index=False).encode("utf-8"), file_name=filename, mime="text/csv",
                       key=key or f"dl_{filename}")