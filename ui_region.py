"""Region selector: pick the country / area the data center fleet and its users are in.

region_picker() returns (dataset, source_text) on the run where the user clicks the generate button, else None.
The same widget is used on the home page (compact) and on the Data page (full, with the custom-area builder).
Nothing here assumes a country: the profiles come from core/regions.py, and "Custom area" lets the user
type any sites and demand regions in the world.
"""
import pandas as pd
import streamlit as st

from core import regions as rg
from core.generator import generate
from core.geography import country_names, country_profile, catalogue_available
from core.zones import describe

CUSTOM_KEY = rg.CUSTOM


def _summary(p):
    cities = ", ".join(d[1] for d in p.dcs)
    return (f"**{len(p.dcs)} data centers** ({cities}) · **{len(p.regions)} demand regions** · "
            f"residency zones: {', '.join(p.zones)} · grid {p.co2_grid} kg CO2/kWh")


def _template_tables(profile):
    sites = pd.DataFrame([dict(city=d[1], lat=d[2], lon=d[3], zone=d[4], pue=d[5], solar_cap_kw=d[6])
                          for d in profile.dcs])
    regs = pd.DataFrame([dict(name=r[1], lat=r[2], lon=r[3], weight=r[4]) for r in profile.regions])
    return sites, regs


def _residency_choice(profile, key):
    rules = {"preset": f"Regulated services (Banking-API) stay in: {describe(profile.regulated_zones or '*')}",
             "none": "No restriction: every service may run in every data center"}
    return st.radio("Data residency rule", list(rules), format_func=rules.get, key=key,
                    help="Replaces the old arbitrary North / South split. A zone is just a label (a country, a legal "
                         "area...). Edit each service's allowed_zones on the Data page for finer rules.")


def _custom_builder(key):
    st.caption("Describe your own area: where the data centers are and where the users are. "
               "Coordinates are in decimal degrees (e.g. 48.85, 2.35). Weight = expected share of the traffic.")
    start = st.selectbox("Start from", list(rg.labels()), format_func=rg.labels().get, key=f"{key}_tpl",
                         help="Pre-fills the tables below with a profile you can then change completely.")
    sites0, regs0 = _template_tables(rg.get_profile(start))
    left, right = st.columns(2)
    with left:
        st.markdown("**Data center sites**")
        sites = st.data_editor(sites0, num_rows="dynamic", hide_index=True, key=f"{key}_sites_{start}",
                               column_config={"zone": st.column_config.TextColumn(
                                   "zone", help="Residency zone: a country code or any label")})
    with right:
        st.markdown("**Demand regions**")
        regs = st.data_editor(regs0, num_rows="dynamic", hide_index=True, key=f"{key}_regions_{start}")
    c1, c2 = st.columns(2)
    name = c1.text_input("Name of the area", value="My area", key=f"{key}_name")
    co2 = c2.number_input("Grid carbon intensity (kg CO2 / kWh)", min_value=0.0, value=0.4, step=0.05,
                          key=f"{key}_co2", help="Look up your country's grid factor; 0 means a fully green grid.")
    reg_zones = st.text_input("Zones allowed for regulated services (separated by |, empty = none)", value="",
                              key=f"{key}_regz", help="Example: DE|FR. Used by the 'preset' residency rule.")
    return sites, regs, name, co2, reg_zones


def region_picker(compact=False, key="region"):
    """Show the selector. Returns (data, source_text) when the user generates a dataset, else None."""
    labels = rg.labels()
    labels.update({f"world:{code}": name for code, name in country_names().items()})
    options = list(labels) if compact else list(labels) + [CUSTOM_KEY]
    if not catalogue_available():
        st.caption("Install geonamescache for all countries. Greece and the example profiles work offline.")
    default = st.session_state.get("region_key", rg.DEFAULT)
    revision = st.session_state.get("dataset_revision", 0)
    if st.session_state.get(f"{key}_revision") != revision:
        st.session_state.pop(f"{key}_choice", None)
        st.session_state[f"{key}_revision"] = revision
    if default not in options:
        default = rg.DEFAULT
    choice = st.selectbox("Country / area", options, index=options.index(default),
                          format_func=lambda k: "Custom area (type your own sites)…" if k == CUSTOM_KEY else labels[k],
                          key=f"{key}_choice")
    profile, custom = None, None
    if choice == CUSTOM_KEY:
        custom = _custom_builder(key)
    else:
        try:
            profile = country_profile(choice.split(":", 1)[1]) if choice.startswith("world:") else rg.get_profile(choice)
        except ValueError as e:
            st.warning(str(e))
            return None
        st.caption(_summary(profile))
        if profile.note and not compact:
            st.caption(profile.note)
    base_profile = profile or rg.get_profile(rg.DEFAULT)
    residency = _residency_choice(base_profile if custom is None else
                                  rg.RegionProfile("c", "c", [], [], regulated_zones=custom[4] or ""), f"{key}_res")
    size, seed = "small", 7
    if not compact:
        c1, c2 = st.columns(2)
        size = c1.selectbox("Size", ["small", "medium"], key=f"{key}_size",
                            help="small: 12 periods of 2 h (fits the restricted Gurobi license). "
                                 "medium: 24 hourly periods (academic license).")
        seed = int(c2.number_input("Seed", min_value=0, value=7, step=1, key=f"{key}_seed",
                                   help="Same seed = same synthetic demand."))
    left, right = st.columns(2)
    generate_only = left.button("Generate data", key=f"{key}_go", use_container_width=True)
    generate_run = right.button("Generate & run", type="primary", key=f"{key}_go_run", use_container_width=True)
    if generate_only or generate_run:
        try:
            if custom is not None:
                sites, regs, name, co2, reg_zones = custom
                profile = rg.custom_profile(sites, regs, name=name, co2_grid=float(co2), regulated_zones=reg_zones)
                if residency == "preset" and not profile.regulated_zones:
                    residency = "none"
            data = generate(seed=seed, size=size, residency=residency, profile=profile)
        except ValueError as e:
            st.error(str(e))
            return None
        st.session_state.region_key = choice
        return data, f"generated: {profile.label}, size={size}, seed={seed}, residency={residency}", generate_run
    return None
