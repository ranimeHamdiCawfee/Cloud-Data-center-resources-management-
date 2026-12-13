"""Tests of M2 (autoscaling: hourly on/off schedule). Owner: Khadija Ben Taleb.
Run:  python -m pytest -q tests/test_m2.py          (or python tests/test_m2.py)
      python tests/test_m2.py --bench                 solve times + LP bounds (needs real Gurobi)

Part 1: tiny instances, one rule at a time, whose optimum is computed by hand (comment above each test).
        Every tiny test runs with BOTH formulations ("tight" and "aggregated"): they must agree.
Part 2: the rules checked on the generated datasets, after M1 -> M2 (-> M3).
        Also run with a simple stand-in placement, so M2 is tested independently of M1: when Person 1
        changes M1, only the placement changes, and these checks still apply to the new one.
Part 3: is the schedule sensible? (fewer servers at night, more in the evening)
"""
import os
import sys
import time

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
    REAL_GUROBI = True
except ImportError:
    from tests import gp_shim
    gp_shim.install()
    REAL_GUROBI = False

from core.generator import generate
from core.zones import zone_allowed                                            # noqa: E402
from core.pipeline import Params, run_chain                                    # noqa: E402
from models.m2_autoscaling import (PlacementError, placement_from_table,      # noqa: E402
                                   solve_m2, solve_m2_from_data)

FORMS = ["tight", "aggregated"]


# ================================================================= Part 1: hand-checked tiny instances
def tiny(demand, n_servers=1, cpu=10.0, p_idle=1.0, p_dyn=0.0, startup=0.0, min_up=1, min_down=None,
         initial_on=0, min_active=0, penalty=100.0, power_cap=1000.0, rho=1.0, cyclic=False, form="tight"):
    """1 data center (PUE 1), price 1 per kWh, periods of 1 h -> a server ON for one period costs p_idle.
    1 service A with a replica on every server. demand = list of vCPU per period."""
    n = len(demand)
    rows = []
    for i in range(n_servers):
        r = dict(server_id=f"S{i+1}", dc_id="D1", cpu=cpu, p_idle_kw=p_idle, p_dyn_kw=p_dyn,
                 startup_cost=startup, min_up_periods=min_up, initial_on=initial_on)
        if min_down is not None:
            r["min_down_periods"] = min_down
        rows.append(r)
    servers = pd.DataFrame(rows).set_index("server_id")
    services = pd.DataFrame([dict(service_id="A", min_active=min_active, penalty=penalty)]).set_index("service_id")
    dcs = pd.DataFrame([dict(dc_id="D1", pue=1.0, power_cap_kw=power_cap)])
    energy = pd.DataFrame(dict(period=range(n), grid_price=[1.0] * n))
    return solve_m2(servers, services, dcs, {"A": list(servers.index)}, {("A", t): d for t, d in enumerate(demand)},
                    energy, n, 1.0, Params(rho=rho), cyclic=cyclic, formulation=form)


def on(res, s="S1"):
    return [res["u"][s, t] for t in range(len({k[1] for k in res["u"]}))]


def unserved(res):
    return sum(res["unserved"].values())


@pytest.mark.parametrize("form", FORMS)
def test_startup_cost_keeps_server_on_through_a_gap(form):
    # demand 5,0,5 ; idle 1 per period ; server starts OFF.
    #  stay ON all day : 1 start-up + 3 idle = K + 3      switch OFF at t=1 : 2 start-ups + 2 idle = 2K + 2
    #  -> stay ON when K > 1, switch OFF when K < 1
    r = tiny([5, 0, 5], startup=2.0, form=form)
    assert on(r) == [1, 1, 1] and r["objective"] == pytest.approx(2 + 3) and r["n_startups"] == 1
    r = tiny([5, 0, 5], startup=0.5, form=form)
    assert on(r) == [1, 0, 1] and r["objective"] == pytest.approx(2 * 0.5 + 2) and r["n_startups"] == 2
    assert r["startups"] == pytest.approx(1.0)


@pytest.mark.parametrize("form", FORMS)
def test_minimum_up_time(form):
    # demand only at t=0. Without the rule: ON only at t=0 (cost 1). With L=3: ON t=0,1,2 (cost 3).
    assert on(tiny([5, 0, 0, 0], min_up=1, form=form)) == [1, 0, 0, 0]
    r = tiny([5, 0, 0, 0], min_up=3, form=form)
    assert on(r) == [1, 1, 1, 0] and r["objective"] == pytest.approx(3)
    # started in the last period: the rule is cut at the end of the horizon (no infeasibility)
    assert on(tiny([0, 0, 0, 5], min_up=3, form=form)) == [0, 0, 0, 1]


@pytest.mark.parametrize("form", FORMS)
def test_minimum_down_time(form):
    # demand 5,0,5 with free start-ups: best is OFF at t=1 (cost 2). With min down 2 the server may not
    # be OFF for a single period, so it stays ON (cost 3).
    assert on(tiny([5, 0, 5], min_down=1, form=form)) == [1, 0, 1]
    r = tiny([5, 0, 5], min_down=2, form=form)
    assert on(r) == [1, 1, 1] and r["objective"] == pytest.approx(3)


@pytest.mark.parametrize("form", FORMS)
def test_power_cap_of_the_data_center(form):
    # 2 servers (idle 1 kW, 0.1 kW per vCPU), demand 10 vCPU.
    # cap 100 kW: one server serves all -> 1 + 0.1*10 = 2.  cap 1.5 kW: only one server can be ON
    # (two would already need 2 kW idle), and it can serve (1.5-1)/0.1 = 5 vCPU -> 5 unserved.
    r = tiny([10], n_servers=2, p_dyn=0.1, form=form)
    assert sum(r["u"].values()) == 1 and unserved(r) == pytest.approx(0) and r["objective"] == pytest.approx(2)
    r = tiny([10], n_servers=2, p_dyn=0.1, power_cap=1.5, form=form)
    assert sum(r["u"].values()) == 1 and unserved(r) == pytest.approx(5)
    assert r["power"]["D1", 0] == pytest.approx(1.5) and r["objective"] == pytest.approx(1.5 + 100 * 5)


@pytest.mark.parametrize("form", FORMS)
def test_capacity_only_when_on_and_rho(form):
    # rho 0.85: a 10 vCPU server gives 8.5 vCPU. Demand 9 -> both servers ON (penalty 100 >> idle 1).
    r = tiny([9], n_servers=2, rho=0.85, form=form)
    assert sum(r["u"].values()) == 2 and unserved(r) == pytest.approx(0)
    assert all(sum(x for (a, s, t), x in r["load"].items() if s == srv) <= 8.5 + 1e-6 for srv in ("S1", "S2"))
    r = tiny([9], n_servers=1, rho=0.85, form=form)
    assert unserved(r) == pytest.approx(0.5)
    r = tiny([0], n_servers=1, form=form)                  # no demand, no availability rule -> OFF
    assert on(r) == [0] and r["objective"] == pytest.approx(0)


@pytest.mark.parametrize("form", FORMS)
def test_availability_keeps_replicas_on(form):
    # min_active = 2: both replicas ON even with zero demand (cost 2 per period)
    r = tiny([0, 0], n_servers=2, min_active=2, form=form)
    assert sum(r["u"].values()) == 4 and r["objective"] == pytest.approx(4)
    # min_active larger than the number of replicas is capped at the number of replicas (no infeasibility)
    r = tiny([0], n_servers=1, min_active=3, form=form)
    assert on(r) == [1]


@pytest.mark.parametrize("form", FORMS)
def test_unserved_penalty_trade_off(form):
    # serving 1 vCPU needs a server (idle 1). Penalty 0.5 < 1 -> cheaper to leave it unserved.
    r = tiny([1], penalty=0.5, form=form)
    assert on(r) == [0] and unserved(r) == pytest.approx(1) and r["objective"] == pytest.approx(0.5)


@pytest.mark.parametrize("form", FORMS)
def test_cyclic_day(form):
    # demand 5,0,0 ; start-up 5 ; server OFF before the day.
    #  normal : ON at t=0 only -> 5 + 1 = 6   (ON all day would be 5 + 3 = 8)
    #  cyclic : the state before t=0 is the state at t=2. ON all day -> no start-up at all -> 3
    assert on(tiny([5, 0, 0], startup=5, form=form)) == [1, 0, 0]
    r = tiny([5, 0, 0], startup=5, cyclic=True, form=form)
    assert on(r) == [1, 1, 1] and r["objective"] == pytest.approx(3) and r["n_startups"] == 0


def test_initial_state_counts_as_on():
    # server already ON before the day: no start-up cost at t=0
    r = tiny([5], startup=10, initial_on=1)
    assert on(r) == [1] and r["startups"] == 0 and r["objective"] == pytest.approx(1)


# ----------------------------------------------------------------- input coming from M1
def test_bad_placement_gives_clear_error():
    data = generate(7, "small")
    with pytest.raises(PlacementError, match="unknown servers"):
        solve_m2_from_data(data, {"S01": ["NOPE-01"]}, Params())
    with pytest.raises(PlacementError, match="missing the column"):
        solve_m2_from_data(data, pd.DataFrame(dict(service=["S01"], server=["TUN-01"])), Params())


def test_placement_table_roundtrip_and_failed_server():
    data = generate(7, "small")
    pl = simple_placement(data)
    df = pd.DataFrame([(a, s) for a, ss in pl.items() for s in ss], columns=["service_id", "server_id"])
    assert {a: sorted(ss) for a, ss in placement_from_table(df).items()} == {a: sorted(ss) for a, ss in pl.items()}
    r = solve_m2_from_data(data, df, Params(), forbidden={"TUN-01"})
    assert "TUN-01" not in r["servers"]


# ================================================================= Part 2: rules on generated data
def simple_placement(data):
    """Stand-in for M1 (NOT optimal): each service gets `replicas` allowed servers, spread round-robin
    over the first 2 servers of each data center (8 servers, like M1, so it fits the restricted license).
    Lets us test M2 without depending on the current M1."""
    srv, dcs = data["servers"], data["datacenters"].set_index("dc_id")
    by_dc = {d: list(g.server_id)[:2] for d, g in srv.groupby("dc_id")}
    pl, k = {}, 0
    for _, a in data["services"].iterrows():
        ok = [d for d in by_dc if zone_allowed(a.allowed_zones, dcs.zone[d])]
        pl[a.service_id] = []
        while len(pl[a.service_id]) < a.replicas:
            d = ok[k % len(ok)]
            s = by_dc[d][(k // len(ok)) % len(by_dc[d])]
            if s not in pl[a.service_id]:
                pl[a.service_id].append(s)
            k += 1
    return pl


def check_schedule(data, placement, r, params, cyclic=False):
    """Every rule of M2, checked on a solution (independent re-computation from the tables)."""
    srv = data["servers"].set_index("server_id")
    svc = data["services"].set_index("service_id")
    cap = data["datacenters"].set_index("dc_id").power_cap_kw
    T = sorted({t for (_, t) in r["u"]})
    dem = data["demand"].groupby(["service_id", "period"]).demand.sum()
    for a, ss in placement.items():
        live = [s for s in ss if s in r["servers"]]
        for t in T:
            served = sum(r["load"][a, s, t] for s in live)
            assert served + r["unserved"][a, t] == pytest.approx(dem.get((a, t), 0.0), abs=1e-5)   # (1)
            assert sum(r["u"][s, t] for s in live) >= min(svc.min_active[a], len(live))             # (3)
    for s in r["servers"]:
        x = [r["u"][s, t] for t in T]
        for t in T:
            load = sum(v for (a, s2, t2), v in r["load"].items() if s2 == s and t2 == t)
            assert load <= params.rho * srv.cpu[s] * x[t] + 1e-5                                    # (2)
        prev = [x[-1] if cyclic else int(srv.initial_on[s])] + x[:-1]
        assert [r["v"][s, t] for t in T] == [int(a > b) for a, b in zip(x, prev)]                  # (4)
        L = int(srv.min_up_periods[s])
        for t in T:                                                                                  # (5)
            if r["v"][s, t]:
                span = [(t + k) % len(T) for k in range(L)] if cyclic else range(t, min(t + L, len(T)))
                assert all(x[k] for k in span), f"{s} started at {t} but not ON for {L} periods"
    for (d, t), kw in r["power"].items():
        assert kw <= cap[d] + 1e-5                                                                  # (7)


@pytest.fixture(scope="module")
def chain_small():
    data = generate(7, "small")
    return data, run_chain(data, Params())


@pytest.fixture(scope="module")
def chain_medium():
    data = generate(7, "medium")
    return data, run_chain(data, Params())


def test_pipeline_contract(chain_small):
    """The keys core/pipeline.py reads from M2 must still be there."""
    _, r = chain_small
    assert {"u", "load", "unserved", "startups", "servers", "objective"} <= set(r["m2"])


def test_rules_after_real_m1_small(chain_small):
    data, r = chain_small
    check_schedule(data, r["m1"]["placement"], r["m2"], Params())


def test_rules_after_real_m1_medium(chain_medium):
    # medium: min_up_periods = 2, so rule (5) is really active here
    data, r = chain_medium
    assert data["servers"].min_up_periods.max() == 2
    check_schedule(data, r["m1"]["placement"], r["m2"], Params())


@pytest.mark.parametrize("size", ["small", "medium"])
@pytest.mark.parametrize("cyclic", [False, True])
def test_rules_with_stand_in_placement(size, cyclic):
    data = generate(7, size)
    pl = simple_placement(data)
    r = solve_m2_from_data(data, pl, Params(), cyclic=cyclic)
    check_schedule(data, pl, r, Params(), cyclic=cyclic)


@pytest.mark.parametrize("size", ["small", "medium"])
def test_both_formulations_same_optimum(size):
    data = generate(7, size)
    pl = simple_placement(data)
    p = Params(mip_gap=1e-6)
    a = solve_m2_from_data(data, pl, p, formulation="tight")
    b = solve_m2_from_data(data, pl, p, formulation="aggregated")
    assert a["objective"] == pytest.approx(b["objective"], rel=1e-4)


def test_tight_lp_bound_is_not_weaker():
    data = generate(7, "medium")
    data["servers"]["startup_cost"] *= 20          # make start-ups matter, so min-up / start-up bind
    pl = simple_placement(data)
    lp_t = solve_m2_from_data(data, pl, Params(), formulation="tight", relax=True)["objective"]
    lp_a = solve_m2_from_data(data, pl, Params(), formulation="aggregated", relax=True)["objective"]
    assert lp_t >= lp_a - 1e-6


# ================================================================= Part 3: is the schedule sensible?
def hours(data):
    dt = float(data["meta"].hours_per_period.iloc[0])
    return {t: t * dt + dt / 2 for t in range(int(data["meta"].periods.iloc[0]))}


def on_count(r):
    out = {}
    for (s, t), x in r["u"].items():
        out[t] = out.get(t, 0) + x
    return out


@pytest.mark.parametrize("which", ["chain_small", "chain_medium"])
def test_schedule_never_below_the_availability_floor(which, request):
    """The availability rule alone (same placement, zero demand) forces a minimum number of servers ON.
    The real schedule is never below it, and it is above it only when demand needs more capacity
    (e.g. the night batch jobs Backup / Analytics-Batch, or the evening video peak)."""
    data, r = request.getfixturevalue(which)
    zero = data["demand"].assign(demand=0.0)
    floor = on_count(solve_m2_from_data(data, r["m1"]["placement"], Params(), demand=zero))
    n = on_count(r["m2"])
    assert all(n[t] >= floor[t] for t in n)


def test_capacity_follows_demand(chain_medium):
    """Medium (hourly) base case: evening peak never has fewer servers ON than the night, and the
    capacity ON always covers the demand. (Whether the evening has strictly MORE depends on M1's
    placement: with some placements the availability floor already covers the peak.)"""
    data, r = chain_medium
    n, h = on_count(r["m2"]), hours(data)
    night = [t for t in n if 1 <= h[t] <= 6]
    evening = [t for t in n if 19 <= h[t] <= 22]
    assert min(n[t] for t in evening) >= max(n[t] for t in night)
    dem = data["demand"].groupby("period").demand.sum()
    assert all(r["m2"]["capacity_on"][t] >= dem[t] - 1e-6 for t in n)


def test_without_availability_floor_night_is_lighter():
    """With min_active = 1 for every service, demand alone drives the schedule: clearly fewer servers
    at night than at the evening peak."""
    data = generate(7, "medium")
    data["services"]["min_active"] = 1
    r = run_chain(data, Params())
    n, h = on_count(r["m2"]), hours(data)
    night = [n[t] for t in n if 2 <= h[t] <= 6]
    evening = [n[t] for t in n if 19 <= h[t] <= 22]
    assert max(night) < max(evening)


# ================================================================= benchmark (not a test)
def bench():
    if not REAL_GUROBI:
        sys.exit("--bench needs real gurobipy")
    rows = []
    for size in ["small", "medium"]:
        data = generate(7, size)
        m1 = run_chain(data, Params())["m1"]["placement"]
        for label, mult, su in [("base", 1.0, 1), ("demand x1.3", 1.3, 1), ("start-up x20", 1.0, 20)]:
            d = {k: v.copy() for k, v in data.items()}
            d["demand"]["demand"] *= mult
            d["servers"]["startup_cost"] *= su
            for form in FORMS:
                for cyc in (False, True):
                    p = Params(mip_gap=1e-4)
                    t0 = time.time()
                    try:
                        r = solve_m2_from_data(d, m1, p, formulation=form, cyclic=cyc)
                    except Exception as e:                   # noqa: BLE001
                        rows.append(dict(size=size, case=label, form=form, cyclic=cyc, error=str(e)[:60]))
                        continue
                    wall = time.time() - t0
                    lp = solve_m2_from_data(d, m1, p, formulation=form, cyclic=cyc, relax=True)["objective"]
                    st = r["stats"]
                    rows.append(dict(size=size, case=label, form=form, cyclic=cyc, vars=st["n_vars"],
                                     bins=st["n_binary"], constrs=st["n_constrs"],
                                     gurobi_s=round(st["runtime_s"], 3), wall_s=round(wall, 3),
                                     nodes=int(st["nodes"]), obj=round(r["objective"], 3),
                                     lp=round(lp, 3), root_gap_pct=round(100 * (r["objective"] - lp)
                                                                         / max(abs(r["objective"]), 1e-9), 2),
                                     avg_on=round(sum(r["u"].values()) / len(on_count(r)), 2),
                                     startups=r["n_startups"]))
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 250, "display.max_columns", 30)
    print(df.to_string(index=False))
    os.makedirs("outputs", exist_ok=True)
    df.to_csv("outputs/m2_benchmark.csv", index=False)
    print("Saved outputs/m2_benchmark.csv")


if __name__ == "__main__":
    if "--bench" in sys.argv:
        bench()
    else:
        sys.exit(pytest.main([__file__, "-q"]))
