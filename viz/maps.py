"""Folium maps. Owner: Person 6.
Agree these function names with Persons 1-5 before changing them.
`result` = the dict returned by core.pipeline.run_chain; `data` = the dataset dict.
Both functions return a folium.Map (show it in Streamlit with streamlit_folium.st_folium).
"""
import html

import folium
from folium.plugins import PolyLineTextPath

BLUE, RED, GREY, REGION = "#2E6DB4", "#C0392B", "#9AA3AF", "#5B6C8F"


def _base_map(points):
    """Empty map that fits all (lat, lon) points."""
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    m = folium.Map(location=[sum(lats) / len(lats), sum(lons) / len(lons)], zoom_start=7,
                   tiles="OpenStreetMap", control_scale=True)
    m.fit_bounds([[min(lats) - 0.3, min(lons) - 0.3], [max(lats) + 0.3, max(lons) + 0.3]])
    return m


def placement_map(result, data):
    """Map of the data centers, with the services hosted in each one. Returns a folium.Map."""
    dcs = data["datacenters"].set_index("dc_id")
    services = data["services"].set_index("service_id")
    all_servers = data["servers"].groupby("dc_id").server_id.count()
    pl = result["tables"]["placement"]
    m = _base_map(list(zip(dcs.lat, dcs.lon)))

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
            location=[dc.lat, dc.lon], radius=8 + 3 * n_rep, color=BLUE if n_rep else GREY, weight=2,
            fill=True, fill_opacity=0.55 if n_rep else 0.2,
            tooltip=f"{dc.city}: {n_rep} replicas, {len(svc)} services",
            popup=folium.Popup(popup, max_width=320)).add_to(m)
        folium.Marker(
            location=[dc.lat, dc.lon],
            icon=folium.DivIcon(icon_size=(150, 20), icon_anchor=(-14 - 3 * n_rep, 8),
                                html=f"<div style='font-size:12px;font-weight:600;color:#222'>"
                                     f"{html.escape(str(dc.city))} ({n_rep})</div>")).add_to(m)
    _legend(m, "Data centers", [(BLUE, "hosts replicas (size = number)"), (GREY, "not used")])
    return m


def flows_map(result, data, period):
    """Arrows from regions to data centers for one period. Returns a folium.Map."""
    dcs = data["datacenters"].set_index("dc_id")
    reg = data["regions"].set_index("region_id")
    fl = result["tables"]["flows"]
    fp = (fl[(fl.period == period) & (fl.flow > 1e-6)].groupby(["region_id", "dc_id"]).flow.sum().reset_index()
          if len(fl) else fl)
    usage = {u[1]: u for r in result.get("m3", []) for u in r.get("dc_usage", []) if u[0] == period}
    m = _base_map(list(zip(dcs.lat, dcs.lon)) + list(zip(reg.lat, reg.lon)))

    top = float(fp.flow.max()) if len(fp) else 1.0
    lines = folium.FeatureGroup(name="Traffic").add_to(m)
    for x in fp.sort_values("flow").itertuples():      # big flows drawn last, on top
        r, d = reg.loc[x.region_id], dcs.loc[x.dc_id]
        share = x.flow / top
        line = folium.PolyLine([[r.lat, r.lon], [d.lat, d.lon]], color=REGION, opacity=0.2 + 0.6 * share,
                               weight=1 + 8 * share,
                               tooltip=f"{r.governorate} -> {d.city}: {x.flow:.2f} vCPU").add_to(lines)
        if share >= 0.15:                   # arrow head only on the main flows, to keep the map readable
            PolyLineTextPath(line, "►", center=True, offset=5,
                             attributes={"fill": REGION, "font-size": "14"}).add_to(lines)

    sent = fp.groupby("region_id").flow.sum() if len(fp) else {}
    for rid, r in reg.iterrows():
        folium.CircleMarker(location=[r.lat, r.lon], radius=3 + 2 * float(r.weight), color="#555", weight=1,
                            fill=True, fill_color="#DDD", fill_opacity=0.9,
                            tooltip=f"{r.governorate} ({rid}): {float(sent.get(rid, 0)):.2f} vCPU").add_to(m)

    for d, dc in dcs.iterrows():
        u = usage.get(d)
        active = u is not None and u[3] > 1e-9
        if active:
            load = 100 * u[2] / u[3]
            tip = f"{dc.city}: {u[2]:.1f} / {u[3]:.1f} vCPU ({load:.0f} %), {u[4]:.2f} / {u[5]:.2f} kW"
            color = RED if load >= 90 else ("#E67E22" if load >= 70 else BLUE)
        else:
            tip, color = f"{dc.city}: no server ON in this period", GREY
        folium.RegularPolygonMarker(location=[dc.lat, dc.lon], number_of_sides=4, radius=11, rotation=45,
                                    color="#222", weight=1, fill=True, fill_color=color,
                                    fill_opacity=0.9, tooltip=tip).add_to(m)
        folium.Marker(location=[dc.lat, dc.lon],
                      icon=folium.DivIcon(icon_size=(150, 20), icon_anchor=(-14, 8),
                                          html=f"<div style='font-size:12px;font-weight:600;color:#222'>"
                                               f"{html.escape(str(dc.city))}</div>")).add_to(m)
    _legend(m, f"Period {period}", [(REGION, "traffic (width = vCPU)"), (BLUE, "DC load < 70 %"),
                                     ("#E67E22", "DC load 70-90 %"), (RED, "DC load >= 90 %"),
                                     (GREY, "no server ON")])
    return m


def _legend(m, title, items):
    rows = "".join(f"<div><span style='display:inline-block;width:12px;height:12px;background:{c};"
                   f"margin-right:6px;border-radius:2px'></span>{html.escape(t)}</div>" for c, t in items)
    box = (f"<div style='position:absolute;bottom:24px;left:12px;z-index:9999;background:white;"
           f"padding:6px 10px;border:1px solid #ccc;border-radius:4px;font-size:12px'>"
           f"<b>{html.escape(title)}</b>{rows}</div>")
    m.get_root().html.add_child(folium.Element(box))
