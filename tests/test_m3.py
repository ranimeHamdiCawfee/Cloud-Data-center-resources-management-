"""Tests of M3 (routing and energy) and of the M3 -> M2 feedback loop. Owner: Person 3.
Run:  python -m pytest -q tests/test_m3.py      (or python tests/test_m3.py)

Part 1: tiny instances (1 data center, 1 server, 1 service, 1 region) whose optimum is computed by hand.
Part 2: checks of every rule on the generated dataset, after the full chain M1 -> M2 -> M3.
"""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

import core.pipeline as pipeline                       # noqa: E402
from core.generator import generate                     # noqa: E402
from core.pipeline import Params, run_chain             # noqa: E402
from models.m3_routing_energy import RENEWABLE, solve_m3   # noqa: E402

DT = 2.0


def tiny(demand=4.0, on=1, solar_cap=0.0, solar_profile=0.0, theta=0.0, bw=1.0, pcap=10.0,
         max_lat=50.0, penalty=10.0, link=True):
    """1 DC (PUE 1.5), 1 server (10 vCPU, idle 1 kW, 0.1 kW per vCPU), 1 service, 1 region (10 ms)."""
    servers = pd.DataFrame([dict(server_id="S1", dc_id="D1", cpu=10, p_idle_kw=1.0, p_dyn_kw=0.1)]
                           ).set_index("server_id")
    services = pd.DataFrame([dict(service_id="A", penalty=penalty, max_latency_ms=max_lat,
                                  bw_gbps_per_vcpu=0.01)]).set_index("service_id")
    dcs = pd.DataFrame([dict(dc_id="D1", pue=1.5, solar_cap_kw=solar_cap, power_cap_kw=pcap)])
    regions = pd.DataFrame([dict(region_id="R1")])
    links = pd.DataFrame([dict(region_id="R1", dc_id="D1", latency_ms=10.0, bandwidth_gbps=bw)][:int(link)],
                         columns=["region_id", "dc_id", "latency_ms", "bandwidth_gbps"])
    energy = pd.DataFrame([dict(period=0, grid_price=0.2, green_price=0.25, diesel_price=0.9,
                                solar_profile=solar_profile, co2_grid=0.45)])
    params = Params(rho=1.0, renewable_share=theta)
    return solve_m3(servers, services, dcs, regions, links, {"A": ["S1"]}, {("S1", 0): on},
                    {("A", "R1"): demand}, energy, 0, DT, params)


def kw(res, source):
    return sum(x[3] for x in res["energy"] if x[2] == source)


def causes(res):
    return {x[4] for x in res["unserved_detail"]}


# ---------------------------------------------------------------- Part 1: hand-checked optimum
def test_hand_example_grid_only():
    # flow 4 vCPU -> IT power 1 + 0.1*4 = 1.4 kW -> facility 1.5*1.4 = 2.1 kW, all from the grid (cheapest)
    r = tiny()
    assert r["flows"] == [(0, "A", "R1", "D1", pytest.approx(4.0))]
    assert kw(r, "grid") == pytest.approx(2.1) and kw(r, "diesel") == 0 and kw(r, "green") == 0
    assert r["unserved"] == [] and r["sla_slack"] == []
    # objective = alpha*10*4 + dt*0.2*2.1
    assert r["objective"] == pytest.approx(Params().alpha * 40 + DT * 0.2 * 2.1)


def test_solar_is_used_first():
    r = tiny(solar_cap=1.0, solar_profile=1.0)          # 1 kW of solar available
    assert kw(r, "solar") == pytest.approx(1.0) and kw(r, "grid") == pytest.approx(1.1)


def test_renewable_quota():
    # theta = 50 %, no sun: the cheapest mix is exactly half green contract, half grid
    r = tiny(theta=0.5)
    assert kw(r, "green") == pytest.approx(1.05) and kw(r, "grid") == pytest.approx(1.05)
    assert r["quota_slack"] == pytest.approx(0) and r["renewable_share"] == pytest.approx(0.5)


def test_unserved_capacity():
    r = tiny(demand=15.0)                                # server gives only 10 vCPU
    assert r["unserved"] == [(0, "A", "R1", pytest.approx(5.0))] and causes(r) == {"capacity"}


def test_unserved_bandwidth():
    r = tiny(bw=0.02)                                    # 0.02 Gbps / 0.01 Gbps per vCPU = 2 vCPU max
    assert r["unserved"][0][3] == pytest.approx(2.0) and causes(r) == {"bandwidth"}


def test_unserved_power_cap():
    r = tiny(pcap=1.2)                                   # (1.2 - 1.0 idle) / 0.1 = 2 vCPU max
    assert r["unserved"][0][3] == pytest.approx(2.0) and causes(r) == {"power"}


def test_server_off_and_missing_link():
    assert causes(tiny(on=0)) == {"no_replica_on"} and tiny(on=0)["energy"] == []
    assert causes(tiny(link=False)) == {"no_link"}


def test_sla_violation_reported():
    r = tiny(max_lat=5.0)                                # link is 10 ms > 5 ms limit
    assert r["sla_slack"][0][2] == pytest.approx((10 - 5) * 4)
    assert r["latency"] == [(0, "A", pytest.approx(10.0), 5.0, pytest.approx(4.0), True)]


# ---------------------------------------------------------------- Part 2: full chain checks
@pytest.fixture(scope="module")
def chain():
    data = generate(7, "small")
    return data, run_chain(data, Params(renewable_share=0.5))


def test_energy_balance_and_sources(chain):
    data, r = chain
    dcs = data["datacenters"].set_index("dc_id")
    for res in r["m3"]:
        for (t, d, fl, cap, it_kw, pcap) in res["dc_usage"]:
            got = sum(x[3] for x in res["energy"] if x[1] == d)
            assert got == pytest.approx(dcs.pue[d] * it_kw, abs=1e-4)      # need met, nothing wasted
            assert fl <= cap + 1e-6 and it_kw <= pcap + 1e-6
            assert sum(x[3] for x in res["energy"] if x[1] == d and x[2] in ("grid", "green")) \
                <= dcs.pue[d] * pcap + 1e-6
        assert res["renewable_share"] >= 0.5 - 1e-6 or res["quota_slack"] > 0


def test_flows_only_to_dcs_with_a_replica_on(chain):
    data, r = chain
    pl, sched = r["tables"]["placement"], r["tables"]["schedule"]
    on = sched[sched.on == 1].merge(pl, on="server_id")
    ok = set(zip(on.period, on.service_id, on.dc_id))
    assert set(zip(r["tables"]["flows"].period, r["tables"]["flows"].service_id,
                   r["tables"]["flows"].dc_id)) <= ok


def test_demand_is_conserved(chain):
    data, r = chain
    served = r["tables"]["flows"].flow.sum()
    unserved = sum(x[3] for res in r["m3"] for x in res["unserved"])
    assert served + unserved == pytest.approx(data["demand"].demand.sum(), rel=1e-6)
    assert 100 * sum(e[3] for res in r["m3"] for e in res["energy"] if e[2] in RENEWABLE) > 0


def test_feedback_loop_recovers_capacity(monkeypatch):
    """Simulate an M2 that under-provisions on its first call (all servers of one DC OFF while M2 thinks
    the demand is served). M3 then finds capacity shortfalls, the loop asks M2 again, and the second run
    (real M2) serves everything. The kept run must be the best one."""
    real, calls = pipeline.solve_m2, []

    def flaky_m2(servers, *args, **kw):
        out = real(servers, *args, **kw)
        calls.append(1)
        if len(calls) == 1:
            out["u"] = {(s, t): (0 if servers.at[s, "dc_id"] in ("TUN", "SOU") else v)
                        for (s, t), v in out["u"].items()}
        return out

    monkeypatch.setattr(pipeline, "solve_m2", flaky_m2)
    r = run_chain(generate(7, "small"), Params())
    hist = r["feedback"]
    assert len(hist) >= 2 and hist[0]["unserved"] > 0 and hist[0]["fixable"] > 0
    kept = [h for h in hist if h["kept"]]
    assert len(kept) == 1 and kept[0]["unserved"] == min(h["unserved"] for h in hist)
    assert r["kpis"]["unserved_pct"] < 0.01


def test_feedback_stops_when_capacity_is_exhausted():
    """+60 % demand on a fixed placement: every server is already ON, so retrying cannot help."""
    data = generate(7, "small")
    base = run_chain(data, Params())
    data["demand"]["demand"] *= 1.6
    r = run_chain(data, Params(), placement=base["m1"])
    assert r["feedback"][-1]["stop"].startswith("capacity exhausted")
    assert len(r["feedback"]) <= Params().max_retries + 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
