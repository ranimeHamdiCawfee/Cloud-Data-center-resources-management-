"""Tests of the charts and maps (viz/charts.py, viz/maps.py). Owner: Person 6.
Run:  python -m pytest -q tests/test_viz.py      (or python tests/test_viz.py)
Checks that every function works on a real run_chain result, shows the right numbers,
and does not crash on edge cases (empty tables, infeasible scenarios).
"""
import os
import sys

import folium
import pandas as pd
import plotly.graph_objects as go

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

from core.generator import generate                     # noqa: E402
from core.pipeline import Params, run_chain             # noqa: E402
from viz import charts, maps                            # noqa: E402

_CACHE = {}


def _run():
    if not _CACHE:
        data = generate(7, "small")
        _CACHE["data"], _CACHE["result"] = data, run_chain(data, Params(time_limit=60))
    return _CACHE["data"], _CACHE["result"]


def test_schedule_heatmap_matches_schedule():
    _, r = _run()
    fig = charts.schedule_heatmap(r)
    assert isinstance(fig, go.Figure)
    z = fig.data[0].z
    sched = r["tables"]["schedule"]
    assert len(z) == sched.server_id.nunique() and len(z[0]) == sched.period.nunique()
    assert sum(map(sum, z)) == sched.on.sum()


def test_demand_vs_capacity_totals():
    data, r = _run()
    fig = charts.demand_vs_capacity(r, data)
    by_name = {t.name: t for t in fig.data}
    demand = by_name["demand (vCPU)"].y
    assert abs(sum(demand) - data["demand"].demand.sum()) < 1e-6
    cap = by_name["capacity of servers ON (vCPU)"].y
    assert all(c + 1e-6 >= d for c, d in zip(cap, by_name["served (vCPU)"].y))   # served <= capacity ON


def test_latency_histogram_weights_by_flow():
    data, r = _run()
    fig = charts.latency_histogram(r, data)
    assert abs(sum(fig.data[0].y) - r["tables"]["flows"].flow.sum()) < 1e-3


def test_energy_mix_sums_to_energy_table():
    _, r = _run()
    fig = charts.energy_mix_chart(r)
    assert abs(sum(sum(t.y) for t in fig.data) - r["tables"]["energy"].kw.sum()) < 1e-6
    names = [t.name for t in fig.data]
    assert names == sorted(names, key=charts.SOURCE_ORDER.index)


def test_scenario_comparison_skips_infeasible():
    kpis = pd.DataFrame([dict(scenario="Base", status="optimal", total_cost=10, energy_cost=3, unserved_pct=0,
                              avg_latency_ms=7, co2_kg=5, renewable_pct=40),
                         dict(scenario="Tight budget", status="infeasible: budget")])
    fig = charts.scenario_comparison(kpis)
    assert len(fig.data) == 6 and all(list(t.x) == ["Base"] for t in fig.data)


def test_charts_on_empty_tables():
    empty = dict(tables=dict(schedule=pd.DataFrame(columns=["server_id", "period", "on"]),
                             energy=pd.DataFrame(columns=["period", "dc_id", "source", "kw", "co2_kg", "cost"]),
                             flows=pd.DataFrame(columns=["period", "service_id", "region_id", "dc_id", "flow"])),
                 m3=[], kpis={})
    for fig in (charts.schedule_heatmap(empty), charts.energy_mix_chart(empty),
                charts.scenario_comparison(pd.DataFrame(columns=["scenario", "status"]))):
        assert isinstance(fig, go.Figure)


def test_placement_map_shows_every_dc():
    data, r = _run()
    m = maps.placement_map(r, data)
    assert isinstance(m, folium.Map)
    page = m.get_root().render()
    for city in data["datacenters"].city:
        assert city in page


def test_flows_map_every_period():
    data, r = _run()
    for t in range(int(data["meta"].periods.iloc[0])):
        m = maps.flows_map(r, data, t)
        assert isinstance(m, folium.Map)
    m.get_root().render()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("OK")
