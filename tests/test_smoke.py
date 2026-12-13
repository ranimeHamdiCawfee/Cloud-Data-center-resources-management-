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
from core.zones import zone_allowed
from core.pipeline import Params, run_chain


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
    # data residency: every replica sits in a zone its service allows (Tunisia sample: no restriction)
    zone = data["datacenters"].set_index("dc_id").zone
    svc = data["services"].set_index("service_id")
    assert all(zone_allowed(svc.at[r.service_id, "allowed_zones"], zone[r.dc_id]) for r in pl.itertuples())
    # min availability respected at every period
    sched = tb["schedule"].merge(pl, on="server_id")
    mins = data["services"].set_index("service_id").min_active
    for (a, t), g in sched.groupby(["service_id", "period"]):
        assert g.on.sum() >= min(mins[a], len(g))


if __name__ == "__main__":
    print("backend:", BACKEND)
    test_generated_data_is_valid(); test_chain_base_case(); print("OK")
