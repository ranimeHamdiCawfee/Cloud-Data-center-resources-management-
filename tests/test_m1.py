"""Tests of M1 (placement and server selection). Owner: Person 1.
Run:  python -m pytest -q tests/test_m1.py      (or python tests/test_m1.py)

Part 1: a tiny instance (3 servers, 2 services) whose optimum is computed by hand.
Part 2: one test per rule (anti-affinity, data residency, budget, replica only on a used server, failures).
Part 3: every constraint checked on the solution of the generated dataset, and M1 alone == M1 inside run_chain.

Hand example (rho = 1, lat_weight = 0, licence = 0, so the objective is the capex only)
    DC D1 (zone N): s1  8 vCPU, 16 GB, F = 10      s2  4 vCPU,  8 GB, F = 6
    DC D2 (zone N): s3  4 vCPU,  8 GB, F = 7
    service A: 4 vCPU, 8 GB, 2 replicas, critical (needs 2 DCs)
    service B: 4 vCPU, 4 GB, 1 replica,  not critical
  A must use s3 (only server in D2) and one of s1 / s2.
    A = {s2, s3}: both are now full (4/4 vCPU), B needs s1  -> capex 6 + 7 + 10 = 23
    A = {s1, s3}: s1 keeps 4 vCPU / 8 GB, B fits on s1      -> capex 10 + 7      = 17   <- optimum
  Without the geo-redundancy rule, A = {s1, s2} and B on s1 -> capex 10 + 6 = 16 (cheaper by 1).
  With A and B in conflict: B cannot share s1 with A; best is A = {s1, s3} + B on s2, or A = {s2, s3} + B on s1
    -> capex 23.
  Smallest feasible budget: 17 (budget 16.9 -> infeasible).
"""
import os
import sys
from dataclasses import replace

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

from core.generator import generate
from core.zones import zone_allowed                                                      # noqa: E402
from core.pipeline import Params, run_chain                                              # noqa: E402
from models.common import InfeasibleError                                                # noqa: E402
from models.m1_placement import budget_curve, m1_inputs, min_feasible_budget, solve_m1   # noqa: E402

P = Params(rho=1.0, lat_weight=0.0, mip_gap=0.0)


def tiny(critical=1, conflict=False, zones=("N", "N"), b_zones="N|S", b_cpu=4.0, b_ram=4.0):
    servers = pd.DataFrame([
        dict(server_id="s1", dc_id="D1", cpu=8, ram_gb=16, fixed_cost=10.0),
        dict(server_id="s2", dc_id="D1", cpu=4, ram_gb=8, fixed_cost=6.0),
        dict(server_id="s3", dc_id="D2", cpu=4, ram_gb=8, fixed_cost=7.0),
    ]).set_index("server_id")
    services = pd.DataFrame([
        dict(service_id="A", cpu_reserve=4.0, ram_gb=8, replicas=2, critical=critical, allowed_zones="N|S",
             licence_cost=0.0),
        dict(service_id="B", cpu_reserve=b_cpu, ram_gb=b_ram, replicas=1, critical=0, allowed_zones=b_zones,
             licence_cost=0.0),
    ]).set_index("service_id")
    dcs = pd.DataFrame([dict(dc_id="D1", zone=zones[0]), dict(dc_id="D2", zone=zones[1])])
    conflicts = pd.DataFrame([dict(service_a="A", service_b="B")] if conflict else [],
                             columns=["service_a", "service_b"])
    avg_lat = {(a, d): 0.0 for a in "AB" for d in ("D1", "D2")}
    return servers, services, dcs, conflicts, avg_lat


def solve(params=P, forbidden=(), **kw):
    return solve_m1(*tiny(**kw), params, forbidden)


# ---------------------------------------------------------------- Part 1: hand-checked optimum
def test_hand_example_optimum():
    r = solve()
    assert r["objective"] == pytest.approx(17.0) and r["capex"] == pytest.approx(17.0)
    assert sorted(r["used"]) == ["s1", "s3"]
    assert sorted(r["placement"]["A"]) == ["s1", "s3"] and r["placement"]["B"] == ["s1"]
    assert r["dcs"] == {"A": ["D1", "D2"], "B": ["D1"]}
    assert r["status"] == "optimal"


def test_geo_redundancy_has_a_price():
    r = solve(critical=0)                       # A may stay in one DC
    assert r["objective"] == pytest.approx(16.0)
    assert sorted(r["placement"]["A"]) == ["s1", "s2"] and r["dcs"]["A"] == ["D1"]


def test_anti_affinity():
    r = solve(conflict=True)
    assert r["objective"] == pytest.approx(23.0)
    assert not set(r["placement"]["A"]) & set(r["placement"]["B"])


def test_min_feasible_budget_hand_example():
    assert min_feasible_budget(*tiny()[:4], P) == pytest.approx(17.0)
    assert min_feasible_budget(*tiny(conflict=True)[:4], P) == pytest.approx(23.0)


def test_budget_exactly_at_minimum_is_feasible_and_below_is_not():
    assert solve(params=replace(P, capex_budget=17.0))["capex"] == pytest.approx(17.0)
    with pytest.raises(InfeasibleError):
        solve(params=replace(P, capex_budget=16.9))


# ---------------------------------------------------------------- Part 2: one rule at a time
def test_data_residency():
    # D2 is now zone S; B is allowed only in zone N -> B can never be on s3
    r = solve(zones=("N", "S"), b_zones="N")
    assert "s3" not in r["placement"]["B"]
    r = solve(zones=("N", "S"), b_zones="S", b_cpu=0.0, b_ram=0.0)   # B only in zone S -> must be on s3
    assert r["placement"]["B"] == ["s3"]


def test_not_enough_eligible_servers():
    with pytest.raises(InfeasibleError):
        solve(zones=("S", "S"), b_zones="N")                    # no server in zone N for B


def test_replica_only_on_a_used_server():
    # B uses no resources: without x <= z it could sit on an unpaid server for free.
    # With x <= z: A = {s2, s3} (capex 13) and B shares s2 or s3, which are already paid -> 13.
    r = solve(b_cpu=0.0, b_ram=0.0)
    assert set(r["placement"]["B"]) <= set(r["used"])
    assert r["objective"] == pytest.approx(13.0) and sorted(r["used"]) == ["s2", "s3"]


def test_cpu_capacity_uses_rho():
    # with rho = 0.5, s2 and s3 offer only 2 vCPU: A (4 vCPU) cannot be placed twice -> infeasible
    with pytest.raises(InfeasibleError):
        solve(params=replace(P, rho=0.5))


def test_failed_server_is_not_used():
    # s3 failed: only D1 remains, geo-redundancy falls back to 1 DC (min(2, r, n_a)), A = {s1, s2}
    r = solve(forbidden={"s3"})
    assert "s3" not in r["used"] and sorted(r["placement"]["A"]) == ["s1", "s2"]


# ---------------------------------------------------------------- Part 3: generated dataset
@pytest.fixture(scope="module")
def gen():
    data = generate(7, "small")
    params = Params()
    inputs = m1_inputs(data, params)
    return data, params, inputs, solve_m1(*inputs[:5], params, inputs[5])


def test_every_constraint_on_generated_data(gen):
    data, params, (srv, svc, dcs, conf, _, _), r = gen
    zone = dcs.set_index("dc_id").zone.to_dict()
    used = set(r["used"])
    for a, ss in r["placement"].items():
        assert len(ss) == len(set(ss)) == svc.at[a, "replicas"]                                   # (1)
        assert set(ss) <= used                                                                     # (9)
        for s in ss:
            assert zone_allowed(svc.at[a, "allowed_zones"], zone[srv.at[s, "dc_id"]])             # (6)
        if svc.at[a, "critical"] == 1:
            assert len({srv.at[s, "dc_id"] for s in ss}) >= min(2, svc.at[a, "replicas"])          # (5)
        assert r["dcs"][a] == sorted({srv.at[s, "dc_id"] for s in ss})                           # (4)+(4b)
    for s in used:
        here = [a for a, ss in r["placement"].items() if s in ss]
        assert sum(svc.at[a, "cpu_reserve"] for a in here) <= params.rho * srv.at[s, "cpu"] + 1e-6     # (2)
        assert sum(svc.at[a, "ram_gb"] for a in here) <= srv.at[s, "ram_gb"] + 1e-6                    # (3)
    for c in conf.itertuples():
        assert not set(r["placement"][c.service_a]) & set(r["placement"][c.service_b])               # (7)
    assert r["capex"] == pytest.approx(sum(srv.at[s, "fixed_cost"] for s in used))


def test_m1_alone_matches_run_chain(gen):
    data, params, _, r = gen
    chain = run_chain(data, params)["m1"]
    assert chain["objective"] == pytest.approx(r["objective"], rel=1e-6)
    assert chain["capex"] == pytest.approx(r["capex"])


def test_budget_curve_on_generated_data(gen):
    data, params, inputs, r = gen
    b_min = min_feasible_budget(*inputs[:4], params, inputs[5])
    assert b_min <= r["capex"] + 1e-6                       # the base plan is never cheaper than B*
    rows = budget_curve(data, params, steps=3)
    assert rows[0]["feasible"] is False                     # 1 % below B* -> infeasible
    assert all(x["feasible"] for x in rows[1:])
    objs = [x["objective"] for x in rows[1:]]
    assert all(o1 >= o2 * (1 - 1e-3) for o1, o2 in zip(objs, objs[1:]))   # more budget never hurts


def test_disabled_dc_is_respected(gen):
    data, params, _, _ = gen
    p = replace(params, disabled_dcs=("SFX",))
    inputs = m1_inputs(data, p)
    r = solve_m1(*inputs[:5], p, inputs[5])
    assert all(not s.startswith("SFX") for s in r["used"])


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
