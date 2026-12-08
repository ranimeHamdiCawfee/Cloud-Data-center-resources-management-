"""Tests for M7 (battery storage). Run: python -m pytest -q tests/test_m7_storage.py
Real gurobipy if installed, otherwise the scipy test shim."""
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
from core.pipeline import Params, run_chain
from models.common import InfeasibleError
from models.m7_storage import solve_m7, storage_tradeoff

EXACT = dict(eta=1.0, c_rate=10.0, dod=1.0, soc_init=0.0, e_max=5.0, fixed_cost_day=0.0, wear_cost=0.0)


def tiny():
    """1 data center, 2 periods of 1 h, load 1 kW, no solar. Grid 0.2 then 0.6, no losses.
    Hand solution: charge 1 kW in period 0 (pay 0.2 x 2), discharge in period 1 (pay 0).
    Cost without battery = 0.2 + 0.6 = 0.8; with a 1 kWh battery = 0.4 + 0.1 x 1 = 0.5."""
    data = dict(
        datacenters=pd.DataFrame(dict(dc_id=["A"], pue=[1.0], solar_cap_kw=[0.0], power_cap_kw=[10.0])),
        energy=pd.DataFrame(dict(period=[0, 1], grid_price=[0.2, 0.6], diesel_price=[0.9, 0.9],
                                 solar_profile=[0.0, 0.0], co2_grid=[0.5, 0.5])),
        meta=pd.DataFrame(dict(periods=[2], hours_per_period=[1.0])))
    res = dict(tables=dict(energy=pd.DataFrame(dict(period=[0, 1], dc_id=["A", "A"], source=["grid", "grid"],
                                                    kw=[1.0, 1.0]))))
    return data, res, Params(mip_gap=0.0)


def test_m7_hand_example():
    data, res, p = tiny()
    r = solve_m7(data, res, p, cost_per_kwh_day=0.1 * 24 / 2, **EXACT)     # = 0.1 per kWh for these 2 hours
    k = r["kpis"]
    assert abs(k["cost_before"] - 0.8) < 1e-6 and abs(k["cost_after"] - 0.5) < 1e-6
    assert abs(k["total_capacity_kwh"] - 1.0) < 1e-6 and abs(k["saving"] - 0.3) < 1e-6


def test_m7_too_expensive_battery_is_not_installed():
    data, res, p = tiny()
    r = solve_m7(data, res, p, cost_per_kwh_day=1000.0, **EXACT)
    assert r["kpis"]["installed_dcs"] == 0 and abs(r["kpis"]["saving"]) < 1e-6


def test_m7_budget_limits_the_capacity():
    data, res, p = tiny()
    r = solve_m7(data, res, p, cost_per_kwh_day=0.1 * 24 / 2, budget_kwh=0.5, **EXACT)
    assert abs(r["kpis"]["total_capacity_kwh"] - 0.5) < 1e-6
    assert abs(r["kpis"]["cost_after"] - 0.65) < 1e-6       # 0.2 x 1.5 + 0.6 x 0.5 + 0.1 x 0.5


def test_m7_empty_result():
    data, res, p = tiny()
    res["tables"]["energy"] = res["tables"]["energy"].iloc[0:0]
    with pytest.raises(InfeasibleError):
        solve_m7(data, res, p)


def test_m7_sample_data():
    data, params = generate(7, "small"), Params()
    res = run_chain(data, params)
    r = solve_m7(data, res, params)
    k, sc = r["kpis"], r["schedule"]
    assert k["cost_after"] <= k["cost_before"] + 1e-6                        # a battery is only bought if it pays off
    # energy balance of every battery over the day: what is discharged cannot exceed what was charged
    eta = 0.92
    for d, g in sc.groupby("dc_id"):
        assert g.discharge_kw.sum() <= eta * eta * g.charge_kw.sum() + 0.05
        assert (g.grid_kw >= -1e-9).all()
    # the load is always served: solar + grid + diesel + discharge = load + charge
    bal = sc.solar_kw + sc.grid_kw + sc.diesel_kw + sc.discharge_kw - sc.load_kw - sc.charge_kw
    assert bal.abs().max() < 1e-2
    t = storage_tradeoff(data, res, params, budgets=(0.0, 30.0))
    assert abs(t.saving.iloc[0]) < 1e-6 and t.saving.iloc[1] >= t.saving.iloc[0] - 1e-6


if __name__ == "__main__":
    print("backend:", BACKEND)
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
