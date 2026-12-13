"""Tests for the extra modules M4 (resilience), M5 (maintenance) and M6 (migration).
Run with:  python -m pytest -q tests/test_m4_m5_m6.py   (or python tests/test_m4_m5_m6.py)
Real gurobipy is used when installed, otherwise the scipy test shim.
Each module has a tiny example that can be solved by hand, plus checks on the generated dataset."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
    BACKEND = "gurobipy"
except ImportError:
    from tests import gp_shim
    gp_shim.install()
    BACKEND = "scipy shim (NOT Gurobi)"

import pandas as pd
import pytest

from core.generator import generate
from core.zones import zone_allowed
from core.pipeline import Params, run_chain
from core.scenarios import apply
from models.common import InfeasibleError
from models.m4_resilience import solve_m4
from models.m5_maintenance import solve_m5
from models.m6_migration import solve_m6, migration_tradeoff

_cache = {}


def sample():
    if "s" not in _cache:
        data, params = generate(7, "small"), Params()
        _cache["s"] = (data, params, run_chain(data, params))
    return _cache["s"]


# ----------------------------------------------------------------------------------------- M4
def tiny_m4(cpu):
    """2 data centers A, B (one server each), 2 regions: R1 close to A, R2 close to B."""
    data = dict(
        datacenters=pd.DataFrame(dict(dc_id=["A", "B"])),
        servers=pd.DataFrame(dict(server_id=["A1", "B1"], dc_id=["A", "B"], cpu=[cpu, cpu])),
        demand=pd.DataFrame(dict(service_id=["S", "S"], region_id=["R1", "R2"], period=[0, 0], demand=[4.0, 4.0])),
        links=pd.DataFrame(dict(region_id=["R1", "R1", "R2", "R2"], dc_id=["A", "B", "A", "B"],
                                latency_ms=[1.0, 5.0, 5.0, 1.0])))
    return data, dict(m1=dict(placement={"S": ["A1", "B1"]})), Params(rho=1.0, mip_gap=0.0)


def test_m4_hand_example_resilient():
    data, res, p = tiny_m4(10)
    r = solve_m4(data, res, p)
    # primary = closest DC, backup = the other one: 8*1 + 0.2 * 8*5 = 16, and 4 + 4 = 8 <= 10 after a failure
    assert abs(r["objective"] - 16.0) < 1e-6
    a = r["assignment"].set_index("region_id")
    assert (a.loc["R1", "primary"], a.loc["R1", "backup"]) == ("A", "B")
    assert (a.loc["R2", "primary"], a.loc["R2", "backup"]) == ("B", "A")
    assert r["kpis"]["resilient"]


def test_m4_hand_example_not_enough_capacity():
    data, res, p = tiny_m4(7)       # 8 vCPU of demand cannot fit in one DC of 7 vCPU: overload 1 in each failure case
    r = solve_m4(data, res, p)
    assert abs(r["kpis"]["total_overload"] - 2.0) < 1e-6 and not r["kpis"]["resilient"]
    assert abs(r["objective"] - (16.0 + 50.0 * 2)) < 1e-6


def test_m4_latency_limit_can_be_infeasible():
    data, res, p = tiny_m4(10)
    with pytest.raises(InfeasibleError):
        solve_m4(data, res, p, max_backup_latency=0.5)


def test_m4_sample_data():
    data, params, res = sample()
    r = solve_m4(data, res, params)
    a, loads = r["assignment"], r["loads"]
    assert len(a) == len(data["regions"]) and (a.primary != a.backup).all()
    # the reported loads are consistent: in every failure case the traffic of all regions is served
    tot = a.peak_demand.sum()
    for f, g in loads[loads.failed_dc != "none"].groupby("failed_dc"):
        assert abs(g.load.sum() - tot) < 0.1
    assert (loads.overload >= 0).all()
    # counting the spare servers can only improve resilience
    r2 = solve_m4(data, res, params, use_spare=True)
    assert r2["kpis"]["total_overload"] <= r["kpis"]["total_overload"] + 1e-6


# ----------------------------------------------------------------------------------------- M5
def tiny_m5():
    """2 servers in 2 data centers, 4 periods of 2 h, one service on both: the 2 windows (4 h) cannot overlap."""
    n = 4
    data = dict(
        servers=pd.DataFrame(dict(server_id=["A1", "B1"], dc_id=["A", "B"], cpu=[10, 10])),
        services=pd.DataFrame(dict(service_id=["S"], min_active=[2])),
        demand=pd.DataFrame(dict(service_id=["S"] * n, region_id=["R"] * n, period=range(n), demand=[5.0] * n)),
        energy=pd.DataFrame(dict(period=range(n), hour=[1.0, 3.0, 5.0, 7.0])),
        meta=pd.DataFrame(dict(periods=[n], hours_per_period=[2.0])))
    return data, dict(m1=dict(placement={"S": ["A1", "B1"]})), Params(rho=1.0, mip_gap=0.0)


def test_m5_hand_example():
    data, res, p = tiny_m5()
    r = solve_m5(data, res, p, maint_hours=4.0)
    cal = r["calendar"].set_index("server_id")
    assert sorted(cal.start_period) == [0, 2]                 # the only way not to overlap in 4 periods
    assert r["kpis"]["max_servers_down"] == 1 and r["kpis"]["window_periods"] == 2


def test_m5_infeasible_when_capacity_too_small():
    data, res, p = tiny_m5()
    with pytest.raises(InfeasibleError):
        solve_m5(data, res, p, maint_hours=4.0, safety=2.5)    # 10 vCPU left < 2.5 * 5


def test_m5_sample_data():
    data, params, res = sample()
    r = solve_m5(data, res, params, max_down_per_dc=1)
    cal, mg = r["calendar"], r["margin"]
    used = {s for ss in res["m1"]["placement"].values() for s in ss}
    assert set(cal.server_id) == used and cal.server_id.is_unique          # one window per selected server
    assert (cal.end_period - cal.start_period + 1 == r["kpis"]["window_periods"]).all()
    assert (mg.margin_pct >= 10 - 1e-6).all()                              # safety factor 1.1
    for t in range(len(mg)):                                               # at most 1 server down per DC
        down = cal[(cal.start_period <= t) & (t <= cal.end_period)]
        assert down.groupby("dc_id").size().max() <= 1 if len(down) else True


# ----------------------------------------------------------------------------------------- M6
def tiny_m6():
    """1 service (1 replica, 4 GB) on A1. Two servers of 10 vCPU, price 10 each."""
    data = dict(
        datacenters=pd.DataFrame(dict(dc_id=["A", "B"], zone=["N", "N"])),
        servers=pd.DataFrame(dict(server_id=["A1", "B1"], dc_id=["A", "B"], cpu=[10, 10], ram_gb=[64, 64],
                                  fixed_cost=[10.0, 10.0])),
        services=pd.DataFrame(dict(service_id=["S"], name=["Svc"], cpu=[2.0], ram_gb=[4], replicas=[1],
                                   critical=[0], allowed_zones=["N"])),
        demand=pd.DataFrame(dict(service_id=["S"], region_id=["R"], period=[0], demand=[1.0])),
        conflicts=pd.DataFrame(columns=["service_a", "service_b"]))
    return data, {"S": ["A1"]}


def test_m6_hand_example():
    data, old = tiny_m6()
    r = solve_m6(data, old, Params(mip_gap=0.0))
    assert r["kpis"]["replicas_moved"] == 0 and r["objective"] == 0          # nothing changes: nothing to pay
    r = solve_m6(data, old, Params(disabled_dcs=("A",), mip_gap=0.0))
    assert r["kpis"]["replicas_moved"] == 1 and r["bought"] == ["B1"]
    assert abs(r["objective"] - (10.0 + 0.5 + 0.1 * 4)) < 1e-6              # new server + fixed + 0.1/GB * 4 GB
    assert r["moves"].iloc[0].to_server == "B1" and r["moves"].iloc[0].from_server == "A1"


def test_m6_infeasible_when_nothing_remains():
    data, old = tiny_m6()
    with pytest.raises(InfeasibleError):
        solve_m6(data, old, Params(disabled_dcs=("A", "B")))


def test_m6_sample_no_change_and_dc_down():
    data, params, res = sample()
    old = res["m1"]["placement"]
    r0 = solve_m6(data, old, params)
    assert r0["kpis"]["replicas_moved"] == 0 and r0["objective"] < 1e-6      # M6 agrees with M1 on the base case
    d, p = apply(data, params, {"disable_dcs": ["SFX"]})
    r = solve_m6(d, old, p)
    dc_of = data["servers"].set_index("server_id").dc_id
    assert all(dc_of[s] != "SFX" for ss in r["placement"].values() for s in ss)
    assert (r["moves"].from_dc.isin(["SFX"]).sum() == sum(dc_of[s] == "SFX" for ss in old.values() for s in ss))
    for a, ss in r["placement"].items():                                      # replication and residency kept
        assert len(ss) == int(data["services"].set_index("service_id").replicas[a])
    zone = data["datacenters"].set_index("dc_id").zone
    allowed = data["services"].set_index("service_id").allowed_zones["S04"]
    assert all(zone_allowed(allowed, zone[dc_of[s]]) for s in r["placement"]["S04"])   # residency kept


def test_m6_tradeoff_more_expensive_moves_means_fewer_moves():
    """Exchange argument: when the price per GB rises, the optimum never moves MORE gigabytes (the number of
    replicas can go either way: two small replicas may be cheaper to move than one big one) and never costs less.
    Solved to the true optimum (mip_gap = 0): with a 1 % gap, ties are broken at random."""
    data, params, res = sample()
    d, p = apply(data, params, {"demand_mult": 1.2})
    p.mip_gap = 0.0
    ram = data["services"].set_index("service_id").ram_gb
    cheap, dear = (solve_m6(d, res["m1"]["placement"], p, mig_per_gb=v) for v in (0.0, 50.0))
    gb = lambda r: float(r["moves"].service_id.map(ram).sum())
    assert gb(dear) <= gb(cheap) + 1e-9
    assert dear["kpis"]["total_cost"] >= cheap["kpis"]["total_cost"] - 1e-6


if __name__ == "__main__":
    print("backend:", BACKEND)
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
