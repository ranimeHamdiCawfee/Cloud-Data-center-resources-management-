"""Module 1 - service placement and server selection (PLNE). Owner: Person 1.

Sets      A services, C subset of A critical services, D data centers, S servers (minus failed / disabled ones),
          S_d servers of DC d, E conflicting service pairs, X = {(a,s): zone(dc(s)) allowed for a; a service with no zone restriction ("*") is allowed everywhere}.
Params    q_a  reserved vCPU of one replica of a  (= max(cpu_a, headroom * peak_a / r_a), computed in the pipeline)
          m_a  RAM of one replica;  K_s^cpu, K_s^ram server capacities;  rho max utilisation
          F_s  amortised fixed cost of server s;  c_{a,s} = licence_a + lat_weight * avglat(a, dc(s))
          r_a  replicas;  B optional capex budget
Variables x_{a,s} in {0,1} replica of a on s ((a,s) in X only);  z_s in {0,1} server used;
          w_{a,d} in {0,1} service a present in DC d

min  sum_s F_s z_s + sum_{(a,s) in X} c_{a,s} x_{a,s}
s.t. (1) sum_s x_{a,s} = r_a                              for all a        replication
     (2) sum_a q_a x_{a,s} <= rho K_s^cpu z_s             for all s        CPU (reserved peak capacity)
     (3) sum_a m_a x_{a,s} <= K_s^ram z_s                 for all s        RAM
     (4) w_{a,d} <= sum_{s in S_d} x_{a,s}                for all a, d     DC presence (upper link)
     (4b) x_{a,s} <= w_{a,dc(s)}                          for all (a,s)    DC presence (lower link: w is exact)
     (5) sum_d w_{a,d} >= min(2, r_a, n_a)                for all a in C   geo-redundancy
                                                          n_a = number of DCs with an eligible server
     (6) x_{a,s} not created if (a,s) not in X                             data residency
     (7) x_{a,s} + x_{b,s} <= 1                           for (a,b) in E, s  anti-affinity
     (8) sum_s F_s z_s <= B                               (if B given)     capex budget
     (9) x_{a,s} <= z_s                                   for all (a,s)    a replica only on a used server
     (10) sum_s P_s z_s <= I (if I given)                  purchase budget (P_s = 0 for owned servers)
                                                          (also tightens the LP relaxation)

min_feasible_budget() solves the same constraints (1)-(7),(9) with objective min sum_s F_s z_s: its optimum B* is
the smallest capex budget for which M1 is feasible (any B < B* makes the model infeasible).
"""
from dataclasses import replace

import numpy as np
import gurobipy as gp
from gurobipy import GRB

from core.investment import investment_of, purchase_prices
from core.latency import average_latency
from core.zones import zone_allowed
from .common import new_model, optimize, InfeasibleError


def _build(servers, services, dcs, conflicts, avg_lat, params, forbidden=(), capex_only=False, budget="params"):
    """Builds the M1 model. Returns (model, x, z, w, S, A, dc_of)."""
    zone = dcs.set_index("dc_id").zone.to_dict()
    bad = set(forbidden)
    S = [s for s in servers.index if s not in bad]
    dc_of = servers.dc_id.to_dict()
    A = list(services.index)
    D = list(dcs.dc_id)

    def allowed(a, s):
        return zone_allowed(services.at[a, "allowed_zones"], zone[dc_of[s]])

    m = new_model("M1_placement", params)
    x = {(a, s): m.addVar(vtype=GRB.BINARY, name=f"x_{a}_{s}") for a in A for s in S if allowed(a, s)}   # (6)
    z = {s: m.addVar(vtype=GRB.BINARY, name=f"z_{s}") for s in S}
    w = {(a, d): m.addVar(vtype=GRB.BINARY, name=f"w_{a}_{d}") for a in A for d in D}

    capex = gp.quicksum(servers.at[s, "fixed_cost"] * z[s] for s in S)
    if capex_only:
        m.setObjective(capex, GRB.MINIMIZE)
    else:
        cost_x = {(a, s): services.at[a, "licence_cost"] + params.lat_weight * avg_lat[(a, dc_of[s])]
                  for (a, s) in x}
        m.setObjective(capex + gp.quicksum(cost_x[k] * x[k] for k in x), GRB.MINIMIZE)

    for a in A:
        cand = [s for s in S if (a, s) in x]
        r = int(services.at[a, "replicas"])
        if len(cand) < r:
            raise InfeasibleError(f"M1: service {a} needs {r} replicas but only {len(cand)} eligible servers exist.")
        m.addConstr(gp.quicksum(x[a, s] for s in cand) == r, name=f"repl_{a}")                       # (1)
        for d in D:
            m.addConstr(w[a, d] <= gp.quicksum(x[a, s] for s in cand if dc_of[s] == d),
                        name=f"pres_{a}_{d}")                                                         # (4)
        for s in cand:
            m.addConstr(x[a, s] <= w[a, dc_of[s]], name=f"presx_{a}_{s}")                            # (4b)
            m.addConstr(x[a, s] <= z[s], name=f"use_{a}_{s}")                                        # (9)
        if int(services.at[a, "critical"]) == 1:
            n_dc = len({dc_of[s] for s in cand})
            m.addConstr(gp.quicksum(w[a, d] for d in D) >= min(2, r, n_dc), name=f"geo_{a}")         # (5)

    pairs = {(c.service_a, c.service_b) for c in conflicts.itertuples()} if len(conflicts) else set()
    for s in S:
        here = [a for a in A if (a, s) in x]
        m.addConstr(gp.quicksum(services.at[a, "cpu_reserve"] * x[a, s] for a in here)
                    <= params.rho * servers.at[s, "cpu"] * z[s], name=f"cpu_{s}")                     # (2)
        m.addConstr(gp.quicksum(services.at[a, "ram_gb"] * x[a, s] for a in here)
                    <= servers.at[s, "ram_gb"] * z[s], name=f"ram_{s}")                               # (3)
        for (a, b) in sorted(pairs):          # sorted: same model, same plan, at every launch
            if a != b and (a, s) in x and (b, s) in x:
                m.addConstr(x[a, s] + x[b, s] <= 1, name=f"anti_{a}_{b}_{s}")                         # (7)

    B = params.capex_budget if budget == "params" else budget
    if B is not None:
        m.addConstr(capex <= B, name="budget")                                                        # (8)
    if budget == "params" and params.invest_budget is not None:                                       # (10)
        price = purchase_prices(servers, params.server_lifetime_days)
        m.addConstr(gp.quicksum(price[s] * z[s] for s in S) <= params.invest_budget, name="investment")
    return m, x, z, w, S, A, dc_of


def solve_m1(servers, services, dcs, conflicts, avg_lat, params, forbidden=()):
    """servers / services: DataFrames indexed by id (services must contain `cpu_reserve`).
    avg_lat[(a, d)]: demand-weighted latency of service a towards DC d.
    Returns dict(placement={a: [s,...]}, used=[s,...], capex, objective,
                 dcs={a: [d,...]}, placement_cost, status, mip_gap, n_vars, n_constrs)."""
    m, x, z, w, S, A, dc_of = _build(servers, services, dcs, conflicts, avg_lat, params, forbidden)
    try:
        optimize(m, "M1 placement")
    except InfeasibleError as e:
        if params.invest_budget is None:
            raise
        need = min_investment(servers, services, dcs, conflicts, params, forbidden)
        if need <= params.invest_budget:
            raise
        raise InfeasibleError(f"M1 placement: the investment budget {params.invest_budget:,.0f} is too small. "
                              f"At least {need:,.0f} is needed to buy servers for all replicas.") from e
    placement = {a: [s for s in S if (a, s) in x and x[a, s].X > 0.5] for a in A}
    used = [s for s in S if z[s].X > 0.5]
    capex = float(sum(servers.at[s, "fixed_cost"] for s in used))
    return dict(placement=placement, used=used, capex=capex, objective=m.ObjVal,
                investment=investment_of(servers, used, params.server_lifetime_days),
                dcs={a: sorted({dc_of[s] for s in placement[a]}) for a in A},
                placement_cost=m.ObjVal - capex,
                status="optimal" if m.Status == GRB.OPTIMAL else f"status {m.Status}",
                mip_gap=float(getattr(m, "MIPGap", 0.0)), n_vars=getattr(m, "NumVars", len(x) + len(z) + len(w)),
                n_constrs=getattr(m, "NumConstrs", None))


def min_feasible_budget(servers, services, dcs, conflicts, params, forbidden=()):
    """Smallest capex budget B* for which M1 is still feasible (min sum F_s z_s under constraints (1)-(7),(9)).
    Solved to proven optimality (MIPGap = 0), so any budget below B* is infeasible.
    Raises InfeasibleError if M1 is infeasible whatever the budget."""
    m, *_ = _build(servers, services, dcs, conflicts, None, params, forbidden, capex_only=True, budget=None)
    m.Params.MIPGap = 0.0
    optimize(m, "M1 minimum budget")
    return float(round(m.ObjVal, 6))


def min_investment(servers, services, dcs, conflicts, params, forbidden=()):
    """Smallest purchase budget for which M1 is feasible."""
    m, x, z, w, S, A, dc_of = _build(servers, services, dcs, conflicts, None, params, forbidden,
                                     capex_only=True, budget=None)
    price = purchase_prices(servers, params.server_lifetime_days)
    m.setObjective(gp.quicksum(price[s] * z[s] for s in S), GRB.MINIMIZE)
    m.Params.MIPGap = 0.0
    optimize(m, "M1 minimum investment")
    return float(round(m.ObjVal, 2))


def m1_inputs(data, params):
    """Prepares the M1 inputs from a dataset exactly like core.pipeline.run_chain does (cpu_reserve, avg_lat,
    forbidden servers), so M1 can be run alone (page, tests, budget analysis).
    tests/test_m1.py checks that the result is identical to the M1 result inside run_chain.
    Returns (servers, services, dcs, conflicts, avg_lat, forbidden)."""
    dcs = data["datacenters"]
    servers = data["servers"].set_index("server_id")
    services = data["services"].set_index("service_id").copy()
    links, dem = data["links"], data["demand"]
    forbidden = set(servers.index[servers.dc_id.isin(params.disabled_dcs)]) | set(params.failed_servers)
    peak = dem.groupby(["service_id", "period"]).demand.sum().groupby("service_id").max()
    services["cpu_reserve"] = np.maximum(services.cpu, params.headroom * peak.reindex(services.index).fillna(0)
                                         / services.replicas)
    avg_lat = average_latency(dem, links, dcs.dc_id)
    return servers, services, dcs, data["conflicts"], avg_lat, forbidden


def budget_curve(data, params, steps=6, max_factor=1.5):
    """Budget trade-off: B* (smallest feasible budget), one budget just below it (checked infeasible), then
    budgets from B* to max_factor * B* (solved with a 0.01 % gap so the curve is monotone). Returns a list of dicts (budget, feasible, capex, objective, servers_used)."""
    srv, svc, dcs, conf, avg_lat, forb = m1_inputs(data, params)
    b_min = min_feasible_budget(srv, svc, dcs, conf, params, forb)
    rows = []
    for b in [0.99 * b_min] + list(np.linspace(b_min, max_factor * b_min, steps)):
        try:
            r = solve_m1(srv, svc, dcs, conf, avg_lat, replace(params, capex_budget=float(b) + 1e-6, mip_gap=1e-4), forb)
            rows.append(dict(budget=round(float(b), 2), feasible=True, capex=r["capex"],
                             objective=round(r["objective"], 2), servers_used=len(r["used"])))
        except InfeasibleError:
            rows.append(dict(budget=round(float(b), 2), feasible=False, capex=None, objective=None,
                             servers_used=None))
    return rows
