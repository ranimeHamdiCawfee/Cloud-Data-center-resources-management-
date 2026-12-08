"""Scenario engine: JSON overrides -> modified data/params -> full chain -> comparison table."""
import json
import math
from dataclasses import replace
import numpy as np
import pandas as pd

from core.pipeline import run_chain
from models.common import InfeasibleError


def load_scenarios(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_scenario(data, sc, base_capex=None):
    """Fail early for invalid overrides rather than silently running the wrong experiment."""
    allowed = {"name", "demand_mult", "demand_window", "demand_hours",
               "grid_price_mult", "disable_dcs", "failure_rate", "seed",
               "capex_budget_mult", "renewable_share", "replan"}
    unknown = set(sc) - allowed
    if unknown:
        raise ValueError(f"Unknown scenario keys: {sorted(unknown)}")
    for key in ("demand_mult", "grid_price_mult", "capex_budget_mult",
                "renewable_share", "failure_rate"):
        if key not in sc:
            continue
        value = sc[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key} must be a finite non-negative number.")
        if key in ("renewable_share", "failure_rate") and value > 1:
            raise ValueError(f"{key} must be between 0 and 1.")
    if "replan" in sc and not isinstance(sc["replan"], bool):
        raise ValueError("replan must be true or false.")
    if "seed" in sc and (type(sc["seed"]) is not int or sc["seed"] < 0):
        raise ValueError("seed must be a non-negative integer.")
    if "disable_dcs" in sc:
        ids = sc["disable_dcs"]
        if not isinstance(ids, (list, tuple)) or any(not isinstance(x, str) for x in ids):
            raise ValueError("disable_dcs must be a list of data center IDs.")
        missing = set(ids) - set(data["datacenters"].dc_id)
        if missing:
            raise ValueError(f"Unknown data centers: {sorted(missing)}")
    n = int(data["meta"].periods.iloc[0])
    dt = float(data["meta"].hours_per_period.iloc[0])
    if "demand_window" in sc and "demand_hours" in sc:
        raise ValueError("Use either demand_window or demand_hours, not both.")
    if "demand_window" in sc:
        w = sc["demand_window"]
        if "demand_mult" not in sc or not isinstance(w, (list, tuple)) or len(w) != 2 or any(type(x) is not int for x in w) or not 0 <= w[0] <= w[1] < n:
            raise ValueError("demand_window must contain two valid inclusive period indices.")
    if "demand_hours" in sc:
        w = sc["demand_hours"]
        if "demand_mult" not in sc or not isinstance(w, (list, tuple)) or len(w) != 2 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in w) or not 0 <= w[0] < w[1] <= n * dt:
            raise ValueError("demand_hours must be a valid half-open hour interval.")
        if not any(w[0] <= (t + 0.5) * dt < w[1] for t in range(n)):
            raise ValueError("demand_hours does not contain any period midpoint.")
    if "capex_budget_mult" in sc:
        if base_capex is None:
            raise ValueError("A base capex is required to set a relative budget.")
        if not sc.get("replan", True):
            raise ValueError("A budget change requires replan=true (M1 must run).")


def apply(data, params, sc, base_capex=None):
    """Supported keys: demand_mult, demand_window [t0,t1], demand_hours [start,end), grid_price_mult, disable_dcs [ids],
    failure_rate + seed, capex_budget_mult (relative to base capex), renewable_share, replan (bool)."""
    validate_scenario(data, sc, base_capex)
    d = {k: v.copy() for k, v in data.items()}
    p = replace(params)
    if "demand_mult" in sc:
        t0, t1 = sc.get("demand_window", [0, int(d["meta"].periods.iloc[0]) - 1])
        mask = d["demand"].period.between(t0, t1)
        if "demand_hours" in sc:
            start, end = sc["demand_hours"]
            mid = (d["demand"].period + 0.5) * float(d["meta"].hours_per_period.iloc[0])
            mask = (mid >= start) & (mid < end)
        d["demand"]["demand"] = d["demand"]["demand"].astype(float)
        d["demand"].loc[mask, "demand"] *= sc["demand_mult"]
    if "grid_price_mult" in sc:
        d["energy"]["grid_price"] = d["energy"]["grid_price"].astype(float) * sc["grid_price_mult"]
        d["energy"]["green_price"] = np.maximum(d["energy"]["green_price"], d["energy"]["grid_price"] + 0.05)
    if "disable_dcs" in sc:
        p.disabled_dcs = tuple(sc["disable_dcs"])
    if sc.get("failure_rate"):
        rng = np.random.default_rng(sc.get("seed", 1))
        ids = d["servers"].server_id.values
        p.failed_servers = tuple(rng.choice(ids, int(round(sc["failure_rate"] * len(ids))), replace=False))
    if "capex_budget_mult" in sc:
        p.capex_budget = base_capex * sc["capex_budget_mult"]
    if "renewable_share" in sc:
        p.renewable_share = sc["renewable_share"]
    return d, p


def run_scenarios(data, scenarios, params, verbose=True):
    """First runs the base case, then each scenario. Scenarios with "replan": false reuse the base
    placement (stress test of a fixed plan). Returns (KPI DataFrame, {name: result})."""
    scenarios = list(scenarios)
    names = [sc.get("name") for sc in scenarios]
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("Each scenario needs a non-empty name.")
    if "Base" in names or len(set(names)) != len(names):
        raise ValueError("Scenario names must be unique and cannot be Base.")
    results, rows = {}, []
    base = run_chain(data, params, verbose=verbose)
    results["Base"] = base
    rows.append(dict(scenario="Base", status="optimal", **base["kpis"]))
    for sc in scenarios:
        name = sc["name"]
        if verbose:
            print(f"Scenario: {name}")
        try:
            d, p = apply(data, params, sc, base["m1"]["capex"])
        except ValueError as e:
            rows.append(dict(scenario=name, status=f"invalid: {e}"))
            continue
        try:
            res = run_chain(d, p, placement=None if sc.get("replan", True) else base["m1"], verbose=verbose)
            results[name] = res
            rows.append(dict(scenario=name, status="optimal", **res["kpis"]))
        except InfeasibleError as e:
            rows.append(dict(scenario=name, status=f"infeasible: {e}"))
    return pd.DataFrame(rows), results
