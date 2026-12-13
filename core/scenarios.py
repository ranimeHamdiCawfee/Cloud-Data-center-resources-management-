"""Scenario engine: JSON overrides -> modified data/params -> full chain -> comparison table."""
import json
from dataclasses import replace
import numpy as np
import pandas as pd

from core.pipeline import run_chain
from models.common import InfeasibleError


def load_scenarios(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_dcs(data, ids, used_servers=None):
    """Turn scenario DC ids into real ids. "@largest" = the data center with the most CPU capacity, so the
    predefined scenarios work on any region profile (no hard-coded site names)."""
    servers, out = data["servers"], []
    for i in ids:
        if str(i).lower() == "@largest":
            # with a base plan: the site with the most CPU IN USE, so the outage really hits the plan
            pool = servers if not used_servers else servers[servers.server_id.isin(used_servers)]
            out.append(pool.groupby("dc_id").cpu.sum().idxmax())
        else:
            out.append(i)
    return out


def apply(data, params, sc, base_capex=None, used_servers=None):
    """Supported keys: demand_mult, demand_window [t0,t1], grid_price_mult, disable_dcs [ids],
    failure_rate + seed, capex_budget_mult (relative to base capex), renewable_share, replan (bool)."""
    d = {k: v.copy() for k, v in data.items()}
    p = replace(params)
    if "demand_mult" in sc:
        t0, t1 = sc.get("demand_window", [0, int(d["meta"].periods.iloc[0]) - 1])
        mask = d["demand"].period.between(t0, t1)
        d["demand"].loc[mask, "demand"] *= sc["demand_mult"]
    if "grid_price_mult" in sc:
        d["energy"]["grid_price"] *= sc["grid_price_mult"]
        d["energy"]["green_price"] = np.maximum(d["energy"]["green_price"], d["energy"]["grid_price"] + 0.05)
    if "disable_dcs" in sc:
        p.disabled_dcs = tuple(resolve_dcs(d, sc["disable_dcs"], used_servers))
    if sc.get("failure_rate"):
        rng = np.random.default_rng(sc.get("seed", 1))
        ids = d["servers"].server_id.values
        p.failed_servers = tuple(rng.choice(ids, int(round(sc["failure_rate"] * len(ids))), replace=False))
    if "capex_budget_mult" in sc and base_capex:
        p.capex_budget = base_capex * sc["capex_budget_mult"]
    if "renewable_share" in sc:
        p.renewable_share = sc["renewable_share"]
    return d, p


def run_scenarios(data, scenarios, params, verbose=True):
    """First runs the base case, then each scenario. Scenarios with "replan": false reuse the base
    placement (stress test of a fixed plan). Returns (KPI DataFrame, {name: result})."""
    results, rows = {}, []
    base = run_chain(data, params, verbose=verbose)
    results["Base"] = base
    rows.append(dict(scenario="Base", status="optimal", **base["kpis"]))
    for sc in scenarios:
        name = sc["name"]
        if verbose:
            print(f"Scenario: {name}")
        d, p = apply(data, params, sc, base["m1"]["capex"], base["m1"]["used"])
        try:
            res = run_chain(d, p, placement=None if sc.get("replan", True) else base["m1"], verbose=verbose)
            results[name] = res
            rows.append(dict(scenario=name, status="optimal", **res["kpis"]))
        except InfeasibleError as e:
            rows.append(dict(scenario=name, status=f"infeasible: {e}"))
    return pd.DataFrame(rows), results
