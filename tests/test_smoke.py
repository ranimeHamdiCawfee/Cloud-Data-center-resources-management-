"""Smoke tests. Run with:  python -m pytest -q   (or python tests/test_smoke.py)
Uses real gurobipy when installed; otherwise falls back to the scipy-based test shim."""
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

from core.data_loader import validate
from core.generator import generate
from core.pipeline import Params, run_chain
from core.scenarios import apply, load_scenarios, run_scenarios
from models.common import InfeasibleError
from unittest.mock import patch
from pathlib import Path
import numpy as np
import pandas as pd


def test_generated_data_is_valid():
    assert validate(generate(1, "small")) == []


def test_chain_base_case():
    data = generate(7, "small")
    r = run_chain(data, Params(time_limit=60))
    k, tb = r["kpis"], r["tables"]
    pl = tb["placement"]
    assert (pl.groupby("service_id").size() == data["services"].set_index("service_id").replicas).all()
    assert k["unserved_pct"] < 0.01 and k["avg_utilisation_pct"] > 0
    # geo-redundancy of critical services
    crit = set(data["services"][data["services"].critical == 1].service_id)
    assert all(g.dc_id.nunique() >= 2 for a, g in pl.groupby("service_id") if a in crit)
    # banking data residency: zone N only
    assert set(pl[pl.service_id == "S04"].dc_id) <= {"TUN", "SOU"}
    # min availability respected at every period
    sched = tb["schedule"].merge(pl, on="server_id")
    mins = data["services"].set_index("service_id").min_active
    for (a, t), g in sched.groupby(["service_id", "period"]):
        assert g.on.sum() >= min(mins[a], len(g))


def test_scenario_overrides():
    for size in ("small", "medium"):
        data = generate(7, size)
        params = Params()
        original = {k: df.copy(deep=True) for k, df in data.items()}
        sc = dict(demand_mult=1.5, demand_hours=[16, 24], grid_price_mult=1.4,
                  renewable_share=0.5, disable_dcs=["SFX"], failure_rate=0.1, seed=3)
        changed, p = apply(data, params, sc)
        dt = float(data["meta"].hours_per_period.iloc[0])
        mask = (data["demand"].period + 0.5) * dt >= 16
        assert mask.any() and (~mask).any()
        np.testing.assert_allclose(changed["demand"].demand,
                                   data["demand"].demand * np.where(mask, 1.5, 1.0))
        np.testing.assert_allclose(changed["energy"].grid_price, data["energy"].grid_price * 1.4)
        assert (changed["energy"].green_price >= changed["energy"].grid_price + 0.05 - 1e-9).all()
        assert p.renewable_share == 0.5 and p.disabled_dcs == ("SFX",)
        assert len(p.failed_servers) == round(0.1 * len(data["servers"]))
        assert p.failed_servers == apply(data, params, sc)[1].failed_servers
        assert params == Params()
        for key in data:
            pd.testing.assert_frame_equal(data[key], original[key])
    data = generate(7, "small")
    changed, _ = apply(data, Params(), {"demand_mult": 2, "demand_window": [1, 2]})
    np.testing.assert_allclose(changed["demand"].demand,
                               data["demand"].demand * np.where(data["demand"].period.between(1, 2), 2, 1))
    assert apply(data, Params(), {"capex_budget_mult": 0}, 288)[1].capex_budget == 0
    assert apply(data, Params(), {"capex_budget_mult": 0.8}, 0)[1].capex_budget == 0


def test_invalid_scenario_overrides():
    data = generate(7, "small")
    for sc in (
        {"demand_mult": -1}, {"failure_rate": 1.1}, {"renewable_share": float("nan")},
        {"disable_dcs": ["UNKNOWN"]}, {"demand_mult": 2, "demand_window": [8, 12]},
        {"demand_mult": 2, "demand_hours": [24, 25]}, {"replan": "false"},
        {"capex_budget_mult": 0.5, "replan": False}, {"typo": 2},
    ):
        try:
            apply(data, Params(), sc, 288)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Invalid scenario accepted: {sc}")


def test_scenario_orchestration():
    data = generate(7, "small")
    base = {"m1": {"capex": 100}, "kpis": {"total_cost": 100}}
    result = {"m1": {"capex": 110}, "kpis": {"total_cost": 110}}
    scenarios = [
        {"name": "Fixed", "demand_mult": 1.2, "replan": False},
        {"name": "Replan", "demand_mult": 1.2},
        {"name": "Invalid", "failure_rate": 2},
        {"name": "Infeasible", "capex_budget_mult": 0},
        {"name": "After error", "renewable_share": 0.5},
    ]
    with patch("core.scenarios.run_chain", side_effect=[base, result, result,
            InfeasibleError("test"), result]) as solver:
        kpis, results = run_scenarios(data, scenarios, Params(), verbose=False)
        assert solver.call_count == 5
        assert solver.call_args_list[1].kwargs["placement"] is base["m1"]
        assert solver.call_args_list[2].kwargs["placement"] is None
    assert list(kpis.scenario) == ["Base", "Fixed", "Replan", "Invalid", "Infeasible", "After error"]
    assert kpis.loc[3, "status"].startswith("invalid:")
    assert kpis.loc[4, "status"].startswith("infeasible:")
    assert pd.isna(kpis.loc[4, "total_cost"])
    assert set(results) == {"Base", "Fixed", "Replan", "After error"}
    for name in ("Base", ""):
        try:
            run_scenarios(data, [{"name": name}], Params(), verbose=False)
        except ValueError:
            pass
        else:
            raise AssertionError("Reserved or empty name accepted")


def test_predefined_scenarios():
    path = Path(__file__).resolve().parents[1] / "data" / "scenarios.json"
    scenarios = load_scenarios(path)
    assert len(scenarios) == 7
    assert len({s["name"] for s in scenarios}) == len(scenarios)
    for size in ("small", "medium"):
        data = generate(7, size)
        for sc in scenarios:
            apply(data, Params(), sc, 288)


if __name__ == "__main__":
    print("backend:", BACKEND)
    test_generated_data_is_valid()
    test_chain_base_case()
    test_scenario_overrides()
    test_invalid_scenario_overrides()
    test_scenario_orchestration()
    test_predefined_scenarios()
    print("OK")
