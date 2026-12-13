"""UI for explicit country/city selection; results are never guessed from a name."""
import streamlit as st
from core import geography as geo
from core.location_edits import add_or_correct_dc, add_or_correct_region


def location_picker(key):
    countries = geo.country_names()
    if not geo.catalogue_available():
        st.caption("Install geonamescache for the complete offline country/city list. Online search and coordinates also work.")
    options = list(countries) + ["OTHER"]
    code = st.selectbox("Country", options, index=options.index("GR") if "GR" in options else 0,
                        format_func=lambda c: countries.get(c, "Other country / ISO code"), key=key+"_country")
    if code == "OTHER":
        code = st.text_input("Two-letter country code", key=key+"_iso").upper().strip()
        if len(code) != 2 or not code.isalpha():
            st.info("Enter a country code, e.g. JP.")
            return None
    mode = st.radio("Find a city", ["Catalogue", "Online search", "Coordinates"], horizontal=True, key=key+"_mode",
                    help="Catalogue is offline. Online search uses Open-Meteo and only sends the city name and country code.")
    if mode == "Coordinates":
        name = st.text_input("City or site name", key=key+"_manual_name")
        a, b = st.columns(2)
        lat = a.number_input("Latitude", -90.0, 90.0, 0.0, format="%.6f", key=key+"_lat")
        lon = b.number_input("Longitude", -180.0, 180.0, 0.0, format="%.6f", key=key+"_lon")
        return dict(name=name.strip(), country=code, lat=lat, lon=lon) if name.strip() else None
    query = st.text_input("City name", placeholder="e.g. Athens", key=key+"_query")
    if mode == "Catalogue":
        if not query.strip():
            st.caption("Enter a city name to search the catalogue.")
            return None
        candidates = geo.city_matches(code, query)
    else:
        sig = (code, query.strip())
        if st.button("Search online", key=key+"_lookup"):
            try:
                st.session_state[key+"_matches"] = (sig, geo.online_city_search(query, code))
            except ValueError as exc:
                st.error(str(exc))
                st.session_state[key+"_matches"] = (sig, [])
        saved = st.session_state.get(key+"_matches", (None, []))
        candidates = saved[1] if saved[0] == sig else []
    if not candidates:
        st.caption("No matching city yet. Try another spelling, Online search or Coordinates.")
        return None
    choices = {f"{i} · {c['name']} ({c['country']}) — {c['lat']:.4f}, {c['lon']:.4f}": c
               for i, c in enumerate(candidates, 1)}
    chosen = st.selectbox("Select the correct location", list(choices), key=key+"_pick_"+str(code)+"_"+mode,
                          index=0)
    return choices[chosen]


def render_location_editor():
    from ui_common import publish_dataset, run_models
    data = st.session_state.data
    if data is None:
        return
    with st.expander("Add or correct a city / data center", expanded=False):
        st.caption("Geocoding locates the city. It does not discover real servers. New equipment and links are estimated using your selected template.")
        mode = st.radio("Action", ["Add data center", "Correct data center", "Add demand region", "Correct demand region"],
                        horizontal=True, key="geo_action")
        is_dc = "data center" in mode
        correcting = mode.startswith("Correct")
        table, ident, label = ("datacenters", "dc_id", "city") if is_dc else ("regions", "region_id", "region_name")
        rows = data[table].set_index(ident)
        selected = st.selectbox("Location to correct", list(rows.index),
                                format_func=lambda x: f"{rows.at[x, label]} ({x})",
                                key="geo_existing_"+table) if correcting else None
        loc = location_picker("data_geo")
        template = None
        if is_dc:
            templates = [x for x in rows.index if x in set(data["servers"].dc_id)]
            if not templates:
                st.warning("No data center with servers available to copy.")
                return
            template = st.selectbox("Equipment template (copy existing server types)", templates,
                                    format_func=lambda x: f"{rows.at[x, label]} ({x})", key="geo_dc_template")
            add_servers = st.checkbox("Create candidate servers if site has none", value=True,
                                      key="geo_copy_servers")
        else:
            template = st.selectbox("Demand template (copy hourly profile)", list(rows.index),
                                    format_func=lambda x: f"{rows.at[x, label]} ({x})", key="geo_region_template")
            scale = st.number_input("Demand multiplier for a new region", min_value=0.01, value=1.0,
                                    step=0.1, key="geo_demand_factor") if not correcting else 1.0
        update = st.checkbox("Re-estimate latency of existing links incident to this location", value=True,
                             key="geo_update_links", help="Distance-based latency is simulated; leave unchecked to preserve measured latency.")
        st.caption("Missing links are created using distance-based latency and the median bandwidth in the current data.")
        left, right = st.columns(2)
        apply = left.button("Apply location", disabled=loc is None, key="geo_apply")
        run = right.button("Apply location & run", type="primary", disabled=loc is None, key="geo_apply_run")
        if apply or run:
            try:
                new = (add_or_correct_dc(data, loc, template, selected, add_servers, update) if is_dc else
                       add_or_correct_region(data, loc, template, selected, scale, update))
                if publish_dataset(new, st.session_state.get("data_source", "Dataset")+" · edited locations"):
                    if run:
                        run_models()
                    else:
                        st.session_state["data_notice"] = "Location updated. Click Run M1–M3 at the top right for new results."
                    st.rerun()
            except ValueError as exc:
                st.error(str(exc))
