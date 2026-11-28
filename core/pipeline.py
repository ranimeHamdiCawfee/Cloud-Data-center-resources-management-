"""M1 -> M2 -> M3 chain with a feedback loop, plus KPI computation."""
import time
from dataclasses import dataclass
import numpy as np
import pandas as pd

from models.m1_placement import solve_m1
from models.m2_autoscaling import solve_m2
from models.m3_routing_energy import solve_m3, RENEWABLE


@dataclass
class Params:
    rho: float = 0.85               # max server utilisation
    headroom: float = 1.2           # M1 reserves headroom x peak demand
    lat_weight: float = 0.5         # M1: latency penalty weight in placement cost
    alpha: float = 0.002            # M3: weight of latency in the objective
    renewable_share: float = 0.0    # M3: minimum renewable share theta
    capex_budget: float = None      # M1: optional budget B
    time_limit: float = 60.0        # seconds per solve
    mip_gap: float = 0.01
    max_retries: int = 2            # feedback loop iterations (M3 unserved -> bigger M2 margin)
    disabled_dcs: tuple = ()
    failed_servers: tuple = ()


def _index(data):
    return (data["datacenters"], data["servers"].set_index("server_id"),
            data["services"].set_index("service_id"), data["regions"], data["links"], data["energy"])


def run_chain(data, params, placement=None, verbose=False):
    """placement: optional M1 result to reuse (skips M1, e.g. stress-testing a fixed plan)."""
    dcs, servers, services, regions, links, energy = _index(data)
    n_per = int(data["meta"].periods.iloc[0])
    dt = float(data["meta"].hours_per_period.iloc[0])
    forbidden = set(servers.index[servers.dc_id.isin(params.disabled_dcs)]) | set(params.failed_servers)

    dem = data["demand"]
    demand_at = dem.groupby(["service_id", "period"]).demand.sum().to_dict()
    lam = {t: g.set_index(["service_id", "region_id"]).demand.to_dict()
           for t, g in dem.groupby("period")}
    peak = dem.groupby(["service_id", "period"]).demand.sum().groupby("service_id").max()
    services = services.copy()
    services["cpu_reserve"] = np.maximum(services.cpu, params.headroom * peak.reindex(services.index).fillna(0)
                                         / services.replicas)

    # demand-weighted latency of each service towards each DC (placement cost in M1)
    lat = links.set_index(["region_id", "dc_id"]).latency_ms
    avg_lat = {}
    for a, g in dem.groupby("service_id"):
        w = g.groupby("region_id").demand.sum()
        for d in dcs.dc_id:
            avg_lat[(a, d)] = float((w * lat.xs(d, level="dc_id").reindex(w.index)).sum() / max(w.sum(), 1e-9))

    timing = {}
    t0 = time.time()
    if placement is None:
        m1 = solve_m1(servers, services, dcs, data["conflicts"], avg_lat, params, forbidden)
    else:
        m1 = placement
    timing["M1"] = time.time() - t0

    margin, attempts, prev_unserved = 1.0, 0, float("inf")
    while True:
        t0 = time.time()
        m2 = solve_m2(servers, services, dcs, m1["placement"], demand_at, energy, n_per, dt, params,
                      forbidden, demand_mult=margin)
        timing["M2"] = time.time() - t0
        t0 = time.time()
        res = [solve_m3(servers, services, dcs, regions, links, m1["placement"], m2["u"], lam[t], energy,
                        t, dt, params, forbidden) for t in range(n_per)]
        timing["M3"] = time.time() - t0
        unserved = sum(x[3] for r in res for x in r["unserved"])
        if unserved < 1e-4 or attempts >= params.max_retries or unserved >= prev_unserved - 1e-6:
            if unserved >= prev_unserved - 1e-6 and attempts:
                margin /= 1.1           # last retry did not help: keep the previous margin
            break
        prev_unserved = unserved
        margin *= 1.1                   # feedback: ask M2 for more capacity and re-solve
        attempts += 1
        if verbose:
            print(f"  feedback loop: M3 unserved={unserved:.2f}, M2 margin -> {margin:.2f}")

    out = dict(m1=m1, m2=m2, m3=res, margin=margin, timing=timing)
    out["tables"] = _tables(out, servers, services, dcs)
    out["kpis"] = compute_kpis(out, data, servers, services, dcs, params, dt, n_per)
    return out


def _tables(out, servers, services, dcs):
    m1, m2 = out["m1"], out["m2"]
    placement = pd.DataFrame([(a, s, servers.at[s, "dc_id"]) for a, ss in m1["placement"].items() for s in ss],
                             columns=["service_id", "server_id", "dc_id"])
    sched = pd.DataFrame([(s, t, v) for (s, t), v in m2["u"].items()], columns=["server_id", "period", "on"])
    flows = pd.DataFrame([x for r in out["m3"] for x in r["flows"]],
                         columns=["period", "service_id", "region_id", "dc_id", "flow"])
    en = pd.DataFrame([x for r in out["m3"] for x in r["energy"]],
                      columns=["period", "dc_id", "source", "kw", "co2_kg", "cost"])
    return dict(placement=placement, schedule=sched, flows=flows, energy=en)


def _wquantile(values, weights, q):
    if len(values) == 0:
        return 0.0
    i = np.argsort(values)
    v, w = np.asarray(values)[i], np.asarray(weights)[i]
    c = np.cumsum(w) / w.sum()
    return float(v[np.searchsorted(c, q)])


def compute_kpis(out, data, servers, services, dcs, params, dt, n_per):
    m1, m2, tb = out["m1"], out["m2"], out["tables"]
    total_dem = data["demand"].demand.sum()
    unserved = sum(x[3] for r in out["m3"] for x in r["unserved"])
    penalty = sum(services.at[x[1], "penalty"] * x[3] for r in out["m3"] for x in r["unserved"])
    en = tb["energy"]
    energy_cost = float(en.cost.sum()) if len(en) else 0.0
    kwh = float((en.kw * dt).sum()) if len(en) else 0.0
    ren = float((en[en.source.isin(RENEWABLE)].kw * dt).sum()) if len(en) else 0.0
    fl = tb["flows"].merge(data["links"], on=["region_id", "dc_id"]) if len(tb["flows"]) else tb["flows"]
    cap_on = sum(servers.at[s, "cpu"] * v for (s, t), v in m2["u"].items())
    load = sum(m2["load"].values())
    sla = sum(1 for r in out["m3"] for _ in r["sla_slack"])
    kp = dict(
        total_cost=round(m1["capex"] + m2["startups"] + energy_cost + penalty, 2),
        capex=round(m1["capex"], 2), startup_cost=round(m2["startups"], 2),
        energy_cost=round(energy_cost, 2), unserved_penalty=round(penalty, 2),
        servers_used=len(m1["used"]), avg_servers_on=round(sum(m2["u"].values()) / n_per, 2),
        avg_utilisation_pct=round(100 * load / cap_on, 1) if cap_on else 0.0,
        unserved_pct=round(100 * unserved / total_dem, 3),
        avg_latency_ms=round(float((fl.flow * fl.latency_ms).sum() / fl.flow.sum()), 2) if len(fl) else 0.0,
        p95_latency_ms=round(_wquantile(fl.latency_ms.values, fl.flow.values, 0.95), 2) if len(fl) else 0.0,
        sla_violations=sla, energy_kwh=round(kwh, 1), co2_kg=round(float(en.co2_kg.sum()), 1) if len(en) else 0.0,
        renewable_pct=round(100 * ren / kwh, 1) if kwh else 0.0,
        feedback_margin=round(out["margin"], 2),
        solve_s=round(sum(out["timing"].values()), 1))
    return {k: (int(v) if isinstance(v, (int, np.integer)) else float(v)) for k, v in kp.items()}
