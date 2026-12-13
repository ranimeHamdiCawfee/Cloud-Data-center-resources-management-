"""Folium maps. Owner: Person 6.
Agree these function names with Persons 1-5 before changing them.
`result` = the dict returned by core.pipeline.run_chain; `data` = the dataset dict.
Both functions return a folium.Map (show it in Streamlit with streamlit_folium.st_folium).
"""
import html

import folium
from folium.plugins import PolyLineTextPath

BLUE, RED, GREY, REGION = "#2E6DB4", "#C0392B", "#9AA3AF", "#5B6C8F"


# colors that depend on the theme (the same names as in ui_style.THEMES, kept here so this module needs no Streamlit)
MAP_THEMES = {
    "dark": dict(tiles="OpenStreetMap", text="#e6e9f0", panel="#181b25", border="#3b4254", flow="#9db0d4",
                 off="#6b7385", region_fill="#3b4254", region_line="#aab2c5", marker_line="#e6e9f0"),
    "light": dict(tiles="OpenStreetMap", text="#222222", panel="#ffffff", border="#cccccc", flow=REGION,
                  off=GREY, region_fill="#DDDDDD", region_line="#555555", marker_line="#222222"),
}


def _base_map(points, theme="light"):
    """Empty map that fits all (lat, lon) points (a single point, or points all over the world, work too)."""
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    m = folium.Map(location=[sum(lats) / len(lats), sum(lons) / len(lons)], zoom_start=7,
                   tiles=MAP_THEMES[theme]["tiles"], control_scale=True)
    if theme == "dark":       # no extra tile provider (and no API key): darken the OpenStreetMap tiles
        m.get_root().header.add_child(folium.Element(
            "<style>.leaflet-tile-pane {filter: invert(1) hue-rotate(180deg) brightness(0.9) contrast(0.85);}"
            ".leaflet-container {background: #1b1f2a;}</style>"))
    pad = 0.3 if max(lats) - min(lats) < 8 else 1.0
    m.fit_bounds([[max(-90, min(lats) - pad), max(-180, min(lons) - pad)], [min(90, max(lats) + pad), min(180, max(lons) + pad)]])
    return m


def dataset_map(data, theme="light"):
    """Map all active locations, including sites that have no server or assigned replica."""
    dcs, regs = data["datacenters"], data["regions"]
    T = MAP_THEMES[theme]
    m = _base_map(list(zip(dcs.lat, dcs.lon)) + list(zip(regs.lat, regs.lon)), theme)
    for r in regs.itertuples():
        folium.CircleMarker([r.lat, r.lon], radius=5, color=T["region_line"], fill=True,
                            fill_color=T["region_fill"], fill_opacity=0.8,
                            tooltip=f"Demand region: {html.escape(str(r.region_name))}").add_to(m)
    counts = data["servers"].groupby("dc_id").server_id.count()
    for d in dcs.itertuples():
        name = html.escape(str(d.city))
        n = int(counts.get(d.dc_id, 0))
        folium.CircleMarker([d.lat, d.lon], radius=10, color=BLUE, weight=2, fill=True,
                            fill_opacity=0.75,
                            tooltip=f"Data center: {name} ({html.escape(str(d.zone))}) — {n} servers").add_to(m)
        folium.Marker([d.lat, d.lon], icon=folium.DivIcon(icon_size=(130, 20), icon_anchor=(-12, 10),
                      html=f"<div style='color:{T['text']};font-weight:bold;font-size:12px'>{name}</div>")).add_to(m)
    _legend(m, "Active locations", [(BLUE, "Data center"), (T["region_line"], "Demand region")], T)
    return m


def placement_map(result, data, theme="light"):
    """Map of the data centers, with the services hosted in each one. Returns a folium.Map."""
    dcs = data["datacenters"].set_index("dc_id")
    services = data["services"].set_index("service_id")
    all_servers = data["servers"].groupby("dc_id").server_id.count()
    pl = result["tables"]["placement"]
    T = MAP_THEMES[theme]
    regs = data["regions"]
    m = _base_map(list(zip(dcs.lat, dcs.lon)) + list(zip(regs.lat, regs.lon)), theme)
    for r in regs.itertuples():
        folium.CircleMarker([r.lat, r.lon], radius=4, color=T["region_line"], fill=True,
                            fill_color=T["region_fill"], tooltip=f"Demand region: {html.escape(str(r.region_name))}").add_to(m)
    for d, dc in dcs.iterrows():
        here = pl[pl.dc_id == d]
        n_rep, n_srv = len(here), here.server_id.nunique()
        svc = sorted(set(here.service_id))
        lines = "".join(f"<li>{html.escape(a)} {html.escape(str(services.at[a, 'name']))}"
                        f"{' (critical)' if services.at[a, 'critical'] else ''}"
                        f" on {', '.join(sorted(here[here.service_id == a].server_id))}</li>" for a in svc)
        popup = (f"<b>{html.escape(str(dc.city))}</b> ({d}, zone {dc.zone})<br>"
                 f"{n_srv} / {int(all_servers.get(d, 0))} servers used, {n_rep} replicas<br>"
                 f"PUE {dc.pue}, solar {dc.solar_cap_kw} kW"
                 + (f"<ul style='padding-left:16px;margin:4px 0'>{lines}</ul>" if lines else "<br><i>no service</i>"))
        folium.CircleMarker(
            location=[dc.lat, dc.lon], radius=8 + 3 * n_rep, color=BLUE if n_rep else T["off"], weight=2,
            fill=True, fill_opacity=0.55 if n_rep else 0.2,
            tooltip=f"{dc.city}: {n_rep} replicas, {len(svc)} services",
            popup=folium.Popup(popup, max_width=320)).add_to(m)
        folium.Marker(
            location=[dc.lat, dc.lon],
            icon=folium.DivIcon(icon_size=(150, 20), icon_anchor=(-14 - 3 * n_rep, 8),
                                html=f"<div style='font-size:12px;font-weight:600;color:{T['text']}'>"
                                     f"{html.escape(str(dc.city))} ({n_rep})</div>")).add_to(m)
    _legend(m, "Data centers", [(BLUE, "hosts replicas (size = number)"), (T["off"], "not used"), (T["region_line"], "demand region")], T)
    return m


def flows_map(result, data, period, theme="light"):
    """Arrows from regions to data centers for one period. Returns a folium.Map."""
    dcs = data["datacenters"].set_index("dc_id")
    reg = data["regions"].set_index("region_id")
    fl = result["tables"]["flows"]
    fp = (fl[(fl.period == period) & (fl.flow > 1e-6)].groupby(["region_id", "dc_id"]).flow.sum().reset_index()
          if len(fl) else fl)
    usage = {u[1]: u for r in result.get("m3", []) for u in r.get("dc_usage", []) if u[0] == period}
    T = MAP_THEMES[theme]
    m = _base_map(list(zip(dcs.lat, dcs.lon)) + list(zip(reg.lat, reg.lon)), theme)

    top = float(fp.flow.max()) if len(fp) else 1.0
    lines = folium.FeatureGroup(name="Traffic").add_to(m)
    for x in fp.sort_values("flow").itertuples():      # big flows drawn last, on top
        r, d = reg.loc[x.region_id], dcs.loc[x.dc_id]
        share = x.flow / top
        line = folium.PolyLine([[r.lat, r.lon], [d.lat, d.lon]], color=T["flow"], opacity=0.2 + 0.6 * share,
                               weight=1 + 8 * share,
                               tooltip=f"{r.region_name} -> {d.city}: {x.flow:.2f} vCPU").add_to(lines)
        if share >= 0.15:                   # arrow head only on the main flows, to keep the map readable
            PolyLineTextPath(line, "►", center=True, offset=5,
                             attributes={"fill": T["flow"], "font-size": "14"}).add_to(lines)

    sent = fp.groupby("region_id").flow.sum() if len(fp) else {}
    for rid, r in reg.iterrows():
        folium.CircleMarker(location=[r.lat, r.lon], radius=3 + 2 * float(r.get("weight", 1.0)), color=T["region_line"], weight=1,
                            fill=True, fill_color=T["region_fill"], fill_opacity=0.9,
                            tooltip=f"{r.region_name} ({rid}): {float(sent.get(rid, 0)):.2f} vCPU").add_to(m)

    for d, dc in dcs.iterrows():
        u = usage.get(d)
        active = u is not None and u[3] > 1e-9
        if active:
            load = 100 * u[2] / u[3]
            tip = f"{dc.city}: {u[2]:.1f} / {u[3]:.1f} vCPU ({load:.0f} %), {u[4]:.2f} / {u[5]:.2f} kW"
            color = RED if load >= 90 else ("#E67E22" if load >= 70 else BLUE)
        else:
            tip, color = f"{dc.city}: no server ON in this period", T["off"]
        folium.RegularPolygonMarker(location=[dc.lat, dc.lon], number_of_sides=4, radius=11, rotation=45,
                                    color=T["marker_line"], weight=1, fill=True, fill_color=color,
                                    fill_opacity=0.9, tooltip=tip).add_to(m)
        folium.Marker(location=[dc.lat, dc.lon],
                      icon=folium.DivIcon(icon_size=(150, 20), icon_anchor=(-14, 8),
                                          html=f"<div style='font-size:12px;font-weight:600;color:{T['text']}'>"
                                               f"{html.escape(str(dc.city))}</div>")).add_to(m)
    _legend(m, f"Period {period}", [(T["flow"], "traffic (width = vCPU)"), (BLUE, "DC load < 70 %"),
                                     ("#E67E22", "DC load 70-90 %"), (RED, "DC load >= 90 %"),
                                     (T["off"], "no server ON")], T)
    return m


def _legend(m, title, items, T=None):
    T = T or MAP_THEMES["light"]
    rows = "".join(f"<div><span style='display:inline-block;width:12px;height:12px;background:{c};"
                   f"margin-right:6px;border-radius:2px'></span>{html.escape(t)}</div>" for c, t in items)
    box = (f"<div style='position:absolute;bottom:24px;left:12px;z-index:9999;background:{T['panel']};"
           f"color:{T['text']};padding:6px 10px;border:1px solid {T['border']};border-radius:4px;font-size:12px'>"
           f"<b>{html.escape(title)}</b>{rows}</div>")
    m.get_root().html.add_child(folium.Element(box))
