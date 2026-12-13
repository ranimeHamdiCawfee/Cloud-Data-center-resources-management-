"""Shared look of the application: style, friendly labels, colors, chart and download helpers.

Cyberpunk edition (soft): dark slate background with muted teal / magenta / amber accents, no glow.

Every helper is safe: if Plotly is missing or a figure cannot be built, the built-in Streamlit chart is used instead,
so a page never crashes because of its decoration.
"""
import io
import re

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------- colors
NEON_CYAN, NEON_PINK, NEON_YELLOW, NEON_GREEN = "#4fb0bd", "#b8527f", "#c9a54a", "#5fa56f"
BG_DARK, BG_PANEL, GRID, TEXT = "#0f1117", "#181b25", "#2a2f3d", "#c9d1e0"      # dark theme (kept for compatibility)

# Two themes. "dark" is the default look; "light" is switched on with the toggle button in the sidebar.
THEMES = {
    "dark": dict(bg=BG_DARK, panel=BG_PANEL, grid=GRID, text=TEXT, muted="#8b93a7", accent=NEON_CYAN,
                 on_accent="#0f1117", border="#3b4254", heading=NEON_CYAN,
                 plotly="plotly_dark", map_text="#e6e9f0", map_panel="#181b25",
                 map_border="#3b4254", flow="#9db0d4"),
    "light": dict(bg="#f4f6fa", panel="#ffffff", grid="#dde2eb", text="#1d2433", muted="#5b6579", accent="#1f7f8c",
                  on_accent="#ffffff", border="#c3cad8", heading="#176a76",
                  plotly="plotly_white", map_text="#222222", map_panel="#ffffff",
                  map_border="#cccccc", flow="#5B6C8F"),
}


def current_theme():
    """'dark' or 'light' (the theme chosen with the toggle). Falls back to 'dark' outside a Streamlit run."""
    try:
        import streamlit as st
        t = st.session_state.get("theme")
    except Exception:
        t = None
    return t if t in THEMES else "dark"


def theme_colors(theme=None):
    return THEMES[theme or current_theme()]


PALETTE = [NEON_CYAN, NEON_PINK, NEON_YELLOW, NEON_GREEN, "#8573c4", "#c27c4e", "#7c859c"]
DC_COLORS = {"TUN": NEON_CYAN, "SOU": NEON_PINK, "SFX": NEON_YELLOW, "GAB": NEON_GREEN}   # one color per data center


def register_dcs(data):
    """Give every data center of the loaded dataset its own color (any region profile, any number of sites).
    The mapping is rebuilt for each dataset, in table order, so two sites never share a color."""
    if not data or "datacenters" not in data:
        return
    DC_COLORS.clear()
    for i, d in enumerate(data["datacenters"].dc_id):
        DC_COLORS[str(d)] = PALETTE[i % len(PALETTE)]


SOURCE_COLORS = {"grid": "#7c859c", "solar": NEON_YELLOW, "green": NEON_GREEN, "diesel": "#c27c4e"}
COST_COLORS = {"Purchase (capex)": NEON_CYAN, "Energy": NEON_GREEN, "Start-ups": NEON_YELLOW,
               "Unserved penalty": NEON_PINK}

# ---------------------------------------------------------------------------------- friendly labels
# key used in the code -> (label shown to the user, short help)
LABELS = {
    "total_cost": ("Total cost", "Amortised server cost + start-ups + energy + penalties over the model horizon; not the full purchase investment."),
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


MONEY_KEYS = {"total_cost", "capex", "startup_cost", "energy_cost", "unserved_penalty",
              "migration_cost", "capex_new", "investment_new", "investment", "budget_left",
              "total_cost_after", "cost_before", "cost_after", "saving", "labour_cost"}


def currency_unit(data=None):
    try:
        if data is None:
            import streamlit as st
            data = st.session_state.get("data")
        if data is not None:
            unit = str(data["meta"].iloc[0].get("currency", "CU")).strip().upper()
            if unit == "CU" or re.fullmatch(r"[A-Z]{3}", unit) and unit != "NAN":
                return unit
    except Exception:
        pass
    return "CU"


def money(value, data=None):
    return f"{value:,.2f} {currency_unit(data)}" if isinstance(value, (int, float, np.number)) else str(value)


def money_label(label_text):
    return f"{label_text} ({currency_unit()})"


def friendly_columns(df):
    """Same table with readable column names (use only for display)."""
    return df.rename(columns={c: label(c) for c in df.columns})


# --------------------------------------------------------------------------------------- page style
_CSS_TEMPLATE = """
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1350px;}
h1 {font-weight: 700; letter-spacing: -0.5px; color: %(heading)s;}
h2, h3 {font-weight: 650;}
[data-testid="stMetric"] {background: %(panel)s; border: 1px solid %(grid)s; border-left: 3px solid %(accent)s; border-radius: 8px; padding: 12px 16px;}
[data-testid="stMetricLabel"] p {font-size: 0.82rem; color: %(muted)s;}
[data-testid="stMetricValue"] {font-size: 1.55rem; font-weight: 650; color: %(text)s;}
.stButton > button, .stDownloadButton > button {border-radius: 8px; font-weight: 600; border: 1px solid %(border)s;}
.stButton > button:hover, .stDownloadButton > button:hover {border-color: %(accent)s; color: %(accent)s;}
/* anything filled with the accent color gets a contrasting text color, so it stays readable */
.stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {background: %(accent)s; border-color: %(accent)s;}
.stButton > button[kind="primary"] *, .stDownloadButton > button[kind="primary"] * {color: %(on_accent)s !important;}
span[data-baseweb="tag"] {background: %(accent)s !important;}
span[data-baseweb="tag"], span[data-baseweb="tag"] * {color: %(on_accent)s !important;}
[data-testid="stSidebar"] {border-right: 1px solid %(grid)s;}
[data-testid="stExpander"] {border-radius: 10px;}
.small-note {color: %(muted)s; font-size: 0.85rem;}
.region-chip {display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
              border: 1px solid %(accent)s; color: %(accent)s;}
</style>
"""

# Streamlit itself is configured as a dark app (.streamlit/config.toml). Repainting every Streamlit widget one by one
# for a second theme is fragile, so the light theme re-uses the dark one and inverts the whole page (the classic
# "smart invert": invert the lightness, rotate the hue back so teal stays teal). Everything Streamlit draws
# (inputs, menus, alerts, tables, tooltips...) follows automatically. Content that must keep its own colors is
# inverted a second time, which cancels out: charts (already drawn with the light plotly template), maps, images.
_LIGHT_EXTRA = """
<style>
html {filter: invert(1) hue-rotate(180deg) contrast(0.96); background: %(bg_dark)s;}
[data-testid="stPlotlyChart"], [data-testid="stDeckGlJsonChart"], [data-testid="stImage"], iframe, img, video {
    filter: invert(1) hue-rotate(180deg);}
[data-testid="stIconEmoji"] {filter: invert(1) hue-rotate(180deg);}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] *, .small-note {color: #aeb4c0 !important; opacity: 1 !important;}
.region-chip {color: %(accent)s;}
</style>
"""


def build_css(theme="dark"):
    """The CSS block for a theme ('dark' or 'light')."""
    if theme == "light":
        # the page is inverted, so its colors are the DARK palette; only charts and maps get the light one
        return (_CSS_TEMPLATE % THEMES["dark"]) + (_LIGHT_EXTRA % dict(THEMES["light"], bg_dark=BG_DARK))
    return _CSS_TEMPLATE % THEMES["dark"]


CSS = build_css("dark")        # default look (kept for compatibility)


def _init_theme():
    """First run of a session: take the theme from ?theme=light|dark in the URL, else dark."""
    import streamlit as st
    if st.session_state.get("theme") not in THEMES:
        try:
            q = st.query_params.get("theme")
        except Exception:
            q = None
        st.session_state["theme"] = q if q in THEMES else "dark"


def _flip_theme():
    import streamlit as st
    new = "light" if current_theme() == "dark" else "dark"
    st.session_state["theme"] = new
    try:
        st.query_params["theme"] = new          # survives a browser refresh
    except Exception:
        pass


def theme_toggle():
    """The dark / light button (top right). Click = switch, the whole app is repainted at once."""
    import streamlit as st
    dark = current_theme() == "dark"
    kw = dict(key="theme_toggle_btn", on_click=_flip_theme,
              help="Switch between the dark and the light look. Your choice is kept while you use the app.")
    label_ = "☀️  Light mode" if dark else "🌙  Dark mode"
    try:
        st.button(label_, width="stretch", **kw)
    except TypeError:                              # older Streamlit
        st.button(label_, use_container_width=True, **kw)


_PLOTLY_PATCHED = False


def _patch_plotly():
    """Every st.plotly_chart (also those written directly in the pages) follows the current theme."""
    global _PLOTLY_PATCHED
    if _PLOTLY_PATCHED:
        return
    try:
        from streamlit.delta_generator import DeltaGenerator
        original = DeltaGenerator.plotly_chart

        def themed(self, figure_or_data, *args, **kwargs):
            try:
                c = theme_colors()
                kwargs.setdefault("theme", None)
                if hasattr(figure_or_data, "update_layout"):
                    figure_or_data.update_layout(template=c["plotly"], font=dict(color=c["text"]),
                                                 paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                                 colorway=PALETTE)
                    figure_or_data.update_xaxes(gridcolor=c["grid"])
                    figure_or_data.update_yaxes(gridcolor=c["grid"])
                    if any(t.type == "scattergeo" for t in figure_or_data.data):
                        figure_or_data.update_geos(landcolor=c["panel"], bgcolor=c["bg"], oceancolor=c["bg"], showocean=True, countrycolor=c["border"])
            except Exception:
                kwargs.pop("theme", None)           # never break a page because of its decoration
            return original(self, figure_or_data, *args, **kwargs)

        import functools
        import streamlit as st
        DeltaGenerator.plotly_chart = themed                      # col.plotly_chart(...), tab.plotly_chart(...)
        st.plotly_chart = functools.partial(themed, st._main)     # st.plotly_chart(...) was bound at import time
        _PLOTLY_PATCHED = True
    except Exception:
        pass


def apply_style():
    """Call once per page, right after st.set_page_config (ui_common.setup_page does it)."""
    import streamlit as st
    _init_theme()
    st.markdown(build_css(current_theme()), unsafe_allow_html=True)
    _patch_plotly()
    with st.sidebar:
        st.markdown("### ⚡ Cloud//RO")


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
        col.metric(label(k), money(kpis[k]) if k in MONEY_KEYS else fmt(kpis[k]),
                   delta=None if d is None else money(d) if k in MONEY_KEYS else fmt(d), help=help_for(k),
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
    c = theme_colors()
    layout = dict(template=c["plotly"], height=height, margin=dict(l=10, r=10, t=55 if title else 20, b=10),
                  legend=dict(orientation="h", y=-0.22, title=dict(text="")), colorway=PALETTE,
                  font=dict(size=13, color=c["text"]), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    if title:
        layout["title"] = dict(text=title, x=0)
    fig.update_layout(**layout)
    fig.update_xaxes(gridcolor=c["grid"])
    fig.update_yaxes(gridcolor=c["grid"])
    if xlabel is not None:
        fig.update_xaxes(title_text=xlabel)
    if ylabel is not None:
        fig.update_yaxes(title_text=ylabel)
    return fig


def add_chart_help(fig, description):
    """Keep exact values and append one concise model explanation to every trace."""
    for tr in fig.data:
        if not hasattr(tr, "hovertemplate"):
            continue
        template = tr.hovertemplate
        if not isinstance(template, str) or not template:
            kind = tr.type
            if kind == "pie":
                template = "%{label}: %{value:.2f} (%{percent})<extra></extra>"
            elif kind == "heatmap":
                template = "%{y} · %{x}: %{z}<extra></extra>"
            elif kind in ("scattergeo", "scattermap", "scattermapbox"):
                template = "%{hovertext}" if getattr(tr, "hovertext", None) is not None else "%{text}"
                template += "<extra></extra>"
            else:
                series = str(tr.name or "")
                template = "%{x}: %{y:.2f}" + ("<extra>"+series+"</extra>" if series else "<extra></extra>")
        note = "<br>" + description
        if description not in template:
            tr.hovertemplate = template.replace("<extra>", note+"<extra>", 1) if "<extra>" in template else template+note
    return fig


def show_chart(fig, description, container=None, **kwargs):
    import streamlit as st
    add_chart_help(fig, description)
    target = container if container is not None else st
    target.plotly_chart(fig, **kwargs)


def show_dataset_map(data, key, height=360):
    import streamlit as st
    try:
        from streamlit_folium import st_folium
        from viz.maps import dataset_map
        st_folium(dataset_map(data, current_theme()), height=height, use_container_width=True,
                  key=f"{key}_{current_theme()}_{st.session_state.get('dataset_revision', 0)}",
                  returned_objects=[])
    except ImportError:
        import plotly.graph_objects as go
        d, r = data["datacenters"], data["regions"]
        fig = go.Figure()
        fig.add_scattergeo(lat=r.lat, lon=r.lon, text=r.region_name, mode="markers", name="Demand regions")
        fig.add_scattergeo(lat=d.lat, lon=d.lon, text=d.city, mode="markers+text", name="Data centers")
        c = theme_colors()
        fig.update_geos(fitbounds="locations", showcountries=True, showland=True, landcolor=c["panel"], bgcolor=c["bg"])
        fig.update_layout(height=height, margin=dict(l=0, r=0, b=0, t=0))
        show_chart(fig, "Candidate data centers and locations generating demand.")
    st.caption("Data centers and demand regions. Hover a marker to identify the location.")


def _show(fig, fallback, description):
    import streamlit as st
    try:
        show_chart(fig, description)
    except Exception:
        fallback()


def bar(df, title=None, xlabel=None, ylabel=None, stacked=False, colors=None, hline=None, hline_label=None,
        height=360, description=None):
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
        _show(_style(fig, title, xlabel, ylabel, height), lambda: st.bar_chart(df), description or title or f"Comparison of {ylabel or 'values'} by {xlabel or 'category'}.")
    except Exception:
        if title:
            st.markdown(f"**{title}**")
        st.bar_chart(df)


def line(df, title=None, xlabel=None, ylabel=None, colors=None, step=False, area=False, height=340, description=None):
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
        _show(_style(fig, title, xlabel, ylabel, height), lambda: (st.area_chart if area else st.line_chart)(df), description or title or f"Evolution of {ylabel or 'values'} by {xlabel or 'period'}.")
    except Exception:
        if title:
            st.markdown(f"**{title}**")
        (st.area_chart if area else st.line_chart)(df)


def donut(series, title=None, height=340, description=None):
    """series: pandas Series, index = names, values = amounts."""
    import streamlit as st
    try:
        import plotly.express as px
        fig = px.pie(names=[str(i) for i in series.index], values=list(series.values), hole=0.55,
                     color=[str(i) for i in series.index],
                     color_discrete_map={**COST_COLORS, **DC_COLORS, **SOURCE_COLORS})
        fig.update_traces(textinfo="percent+label", sort=False)
        _show(_style(fig, title, None, None, height), lambda: st.bar_chart(series), description or title or "Share of the total for each category.")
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
        pd.DataFrame({"KPI": [label(k) for k in kp], "Value": list(kp.values()),
                      "Unit": [currency_unit() if k in MONEY_KEYS else "" for k in kp]}).to_excel(xl, sheet_name="KPIs",
                                                                                          index=False)
        for name, t in result["tables"].items():
            t.to_excel(xl, sheet_name=str(name)[:31], index=False)
    return buf.getvalue()


def download_results(result, key="dl_results"):
    import streamlit as st
    # Streamlit builds widgets even inside closed expanders. Defer workbook creation
    # until requested and reuse it only for the exact result object and currency.
    cache_key = "_prepared_result_excel"
    unit = currency_unit()
    cached = st.session_state.get(cache_key)
    if cached is not None and (cached[0] is not result or cached[1] != unit):
        st.session_state.pop(cache_key, None)
        cached = None
    if st.checkbox("Prepare results for Excel download", key=f"{key}_prepare"):
        if cached is None:
            cached = (result, unit, results_excel_bytes(result))
            st.session_state[cache_key] = cached
        st.download_button("⬇ Download the results (Excel)", cached[2], file_name="results.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=key)


def download_table(df, filename, text="⬇ Download this table (CSV)", key=None):
    import streamlit as st
    st.download_button(text, df.to_csv(index=False).encode("utf-8"), file_name=filename, mime="text/csv",
                       key=key or f"dl_{filename}")