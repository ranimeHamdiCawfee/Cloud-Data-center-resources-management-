"""Region profiles, residency zones (replacing North/South) and the dark / light theme helpers.
Run: python -m pytest -q tests/test_regions.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

import pandas as pd
import pytest

from core import data_loader as dl
from core import regions as rg
from core.generator import generate
from core.pipeline import Params, run_chain
from core.scenarios import apply
from core.zones import is_unrestricted, zone_allowed


@pytest.fixture(autouse=True)
def _keep_dc_colors():
    """The app re-colors data centers per dataset (module-level dict): give it back as found."""
    import ui_style
    saved = dict(ui_style.DC_COLORS)
    yield
    ui_style.DC_COLORS.clear()
    ui_style.DC_COLORS.update(saved)


# ------------------------------------------------------------------------------------- zones
def test_zone_rule():
    assert zone_allowed("FR|DE", "FR") and not zone_allowed("FR|DE", "ES")
    for free in ("*", "any", "ALL", "", None, float("nan")):
        assert is_unrestricted(free) and zone_allowed(free, "anywhere")
    assert zone_allowed(" FR | DE ", "DE")                       # spaces around the separator are harmless


# ------------------------------------------------------------------------------------- profiles
@pytest.mark.parametrize("key", list(rg.CATALOG))
def test_every_profile_gives_valid_data(key):
    data = generate(3, "small", region=key)
    assert dl.validate(data) == []
    p = rg.get_profile(key)
    assert len(data["datacenters"]) == len(p.dcs) and len(data["regions"]) == len(p.regions)
    assert data["meta"].region.iloc[0] == key
    assert not {"N", "S"} & set(data["datacenters"].zone)         # no more North / South


def test_region_count_is_not_imposed():
    assert {len(p.regions) for p in rg.CATALOG.values()} != {24}
    assert len({len(p.regions) for p in rg.CATALOG.values()}) > 3


@pytest.mark.parametrize("key", ["france", "usa", "europe"])
def test_chain_runs_in_other_countries(key):
    data = generate(7, "small", region=key)
    res = run_chain(data, Params())
    assert res["kpis"]["unserved_pct"] < 1.0
    assert set(res["tables"]["placement"].dc_id) <= set(data["datacenters"].dc_id)


def test_multi_country_residency_rule_is_enforced():
    data = generate(7, "small", region="europe")                  # banking: FR and DE only
    zone = data["datacenters"].set_index("dc_id").zone
    assert data["services"].set_index("service_id").allowed_zones["S04"] == "FR|DE"
    pl = run_chain(data, Params())["tables"]["placement"]
    assert set(zone[pl[pl.service_id == "S04"].dc_id]) <= {"FR", "DE"}


def test_no_restriction_option():
    data = generate(7, "small", region="europe", residency="none")
    assert set(data["services"].allowed_zones) == {"*"}
    assert dl.validate(data) == []
    with pytest.raises(ValueError):
        generate(7, "small", residency="bogus")


def test_changing_the_rule_changes_the_placement():
    data = generate(7, "small", region="europe")
    data["services"].loc[data["services"].service_id == "S04", "allowed_zones"] = "ES"
    zone = data["datacenters"].set_index("dc_id").zone
    pl = run_chain(data, Params())["tables"]["placement"] if dl.validate(data) == [] else None
    # one data center in Spain only: geo-redundancy (2 data centers) cannot be met -> the validator says so
    assert pl is None and any("geo-redundancy" in e for e in dl.validate(data))
    data["services"].loc[data["services"].service_id == "S04", "allowed_zones"] = "ES|IT"
    pl = run_chain(data, Params())["tables"]["placement"]
    assert set(zone[pl[pl.service_id == "S04"].dc_id]) <= {"ES", "IT"}


def test_validator_message_for_unknown_zone():
    data = generate(7, "small", region="france")
    data["services"].loc[0, "allowed_zones"] = "XX"
    assert any("match no data center zone" in e for e in dl.validate(data))


# ------------------------------------------------------------------------------------- custom area
def test_custom_area_two_regions_two_sites_anywhere():
    sites = pd.DataFrame([dict(city="Nairobi", lat=-1.29, lon=36.82, zone="KE"),
                          dict(city="Kigali", lat=-1.95, lon=30.06, zone="RW")])
    regs = pd.DataFrame([dict(name="Nairobi", lat=-1.29, lon=36.82, weight=2), dict(name="Mombasa", lat=-4.04, lon=39.67)])
    prof = rg.custom_profile(sites, regs, name="Kenya", co2_grid=0.1)
    data = generate(5, "small", profile=prof)
    assert dl.validate(data) == [] and list(data["datacenters"].dc_id) == ["NAI", "KIG"]
    assert len(data["regions"]) == 2 and data["meta"].region_label.iloc[0] == "Kenya"
    assert (data["energy"].co2_grid == 0.1).all()
    assert len(data["servers"]) >= 20                              # fleet size stays comparable with 2 sites
    res = run_chain(data, Params())        # solves (strict latency limits may leave some demand unserved)
    assert res["kpis"]["total_cost"] > 0 and set(res["tables"]["placement"].dc_id) <= {"NAI", "KIG"}


def test_custom_area_errors_are_readable():
    ok = pd.DataFrame([dict(name="A", lat=1.0, lon=1.0)])
    with pytest.raises(ValueError, match="at least one data center"):
        rg.custom_profile(pd.DataFrame(columns=["city", "lat", "lon"]), ok)
    with pytest.raises(ValueError, match="out of range"):
        rg.custom_profile(pd.DataFrame([dict(city="X", lat=95, lon=0), dict(city="Y", lat=1, lon=0)]), ok)
    with pytest.raises(ValueError, match="at least 2 data centers"):          # geo-redundancy of critical services
        rg.custom_profile(pd.DataFrame([dict(city="X", lat=1, lon=0)]), ok)


# ------------------------------------------------------------------------------------- compatibility
def test_legacy_dataset_with_north_south_and_governorate_still_loads():
    data = generate(7, "small", region="tunisia")
    old = {k: v.copy() for k, v in data.items()}
    old["regions"] = old["regions"].rename(columns={"region_name": "governorate"}).drop(columns="weight")
    old["datacenters"]["zone"] = ["N", "N", "S", "S"]
    old["services"]["allowed_zones"] = ["N|S"] * 3 + ["N"] + ["N|S"] * 6
    assert dl.validate(old) == []
    assert "region_name" in dl.normalize(old)["regions"].columns
    pl = run_chain(dl.normalize(old), Params())["tables"]["placement"]
    assert set(pl[pl.service_id == "S04"].dc_id) <= {"TUN", "SOU"}


def test_predefined_scenarios_work_on_any_profile():
    data = generate(7, "small", region="france")
    _, p = apply(data, Params(), {"disable_dcs": ["@largest"]})
    assert len(p.disabled_dcs) == 1 and p.disabled_dcs[0] in set(data["datacenters"].dc_id)
    import json
    names = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "scenarios.json")).read()
    assert "SFX" not in names and "Sfax" not in names


# ------------------------------------------------------------------------------------- theme
def test_theme_helpers():
    import ui_style as ui
    assert ui.current_theme() == "dark"                           # default, also outside a Streamlit run
    dark, light = ui.build_css("dark"), ui.build_css("light")
    assert dark != light and light.startswith(dark.rstrip())     # light = the dark rules + the inversion layer
    assert "invert" in light and "invert" not in dark
    assert ui.THEMES["light"]["plotly"] == "plotly_white" and ui.THEMES["dark"]["plotly"] == "plotly_dark"
    # every theme defines every color the app asks for
    assert set(ui.THEMES["dark"]) == set(ui.THEMES["light"])


def test_dc_colors_follow_the_dataset():
    import ui_style as ui
    data = generate(7, "small", region="europe")
    ui.register_dcs(data)
    assert set(ui.DC_COLORS) == set(data["datacenters"].dc_id)
    assert len(set(ui.DC_COLORS.values())) == len(ui.DC_COLORS)   # no two sites share a color
    ui.register_dcs(generate(7, "small", region="tunisia"))
    assert ui.DC_COLORS["TUN"] == ui.NEON_CYAN


def test_maps_build_in_both_themes():
    from viz.maps import flows_map, placement_map
    data = generate(7, "small", region="germany")
    res = run_chain(data, Params())
    for th in ("dark", "light"):
        assert "Frankfurt" in placement_map(res, data, th).get_root().render()
        assert flows_map(res, data, 0, th).get_root().render()
    data["regions"] = data["regions"].drop(columns="weight")      # the map must not need the optional weight
    assert flows_map(res, data, 0).get_root().render()


# ------------------------------------------------------------------------------------- the real app (Streamlit AppTest)
def _app():
    from streamlit.testing.v1 import AppTest
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return AppTest.from_file(os.path.join(root, "app.py"), default_timeout=60).run()


def _css(at):
    return " ".join(m.value for m in at.markdown if "<style>" in m.value)


def test_toggle_button_switches_theme():
    at = _app()
    assert at.session_state["theme"] == "dark" and "invert(1)" not in _css(at)
    at.button(key="theme_toggle_btn").click().run()
    assert at.session_state["theme"] == "light" and "invert(1)" in _css(at)
    assert at.button(key="theme_toggle_btn").label.strip().endswith("Dark mode")
    at.button(key="theme_toggle_btn").click().run()
    assert at.session_state["theme"] == "dark" and "invert(1)" not in _css(at)


def test_region_selector_loads_the_chosen_area():
    at = _app()
    box = at.selectbox(key="home_region_choice")
    assert all(p.label in box.options for p in rg.CATALOG.values()) and "Greece" in box.options
    box.select("Europe (multi-country)").run()
    at.button(key="home_region_go").click().run()
    data = at.session_state["data"]
    assert data["meta"].region.iloc[0] == "europe" and len(data["datacenters"]) == 4
    assert set(data["datacenters"].zone) == {"FR", "DE", "ES", "IT"}
    assert at.session_state["result"] is None                    # a new dataset clears the old results
    # "no restriction" option
    at.radio(key="home_region_res").set_value("none").run()
    at.button(key="home_region_go").click().run()
    assert set(at.session_state["data"]["services"].allowed_zones) == {"*"}
