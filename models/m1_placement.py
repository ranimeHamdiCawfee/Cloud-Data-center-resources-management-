"""Module 1 - service placement and server selection (PLNE).

min  sum_s F_s z_s + sum_{a,s} c_{a,s} x_{a,s}
s.t. (1) sum_s x_{a,s} = r_a                          replication
     (2) sum_a cpu_a x_{a,s} <= rho K_s^cpu z_s       CPU (reserved peak capacity)
     (3) sum_a ram_a x_{a,s} <= K_s^ram z_s           RAM
     (4) w_{a,d} <= sum_{s in S_d} x_{a,s}            DC presence
     (5) sum_d w_{a,d} >= min(2, r_a)  (critical a)   geo-redundancy
     (6) x_{a,s} not created if zone(s) not allowed   data residency
     (7) x_{a,s} + x_{b,s} <= 1  for (a,b) conflicts  anti-affinity
     (8) sum_s F_s z_s <= B                           capex budget (optional)
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize, InfeasibleError


def solve_m1(servers, services, dcs, conflicts, avg_lat, params, forbidden=()):
    """servers / services: DataFrames indexed by id (services must contain `cpu_reserve`).
    avg_lat[(a, d)]: demand-weighted latency of service a towards DC d.
    Returns dict(placement={a: [s,...]}, used=[s,...], capex, objective)."""
    zone = dcs.set_index("dc_id").zone.to_dict()
    S = [s for s in servers.index if s not in set(forbidden)]
    dc_of = servers.dc_id.to_dict()
    A = list(services.index)

    def allowed(a, s):
        return zone[dc_of[s]] in str(services.at[a, "allowed_zones"]).split("|")

    m = new_model("M1_placement", params)
    x = {(a, s): m.addVar(vtype=GRB.BINARY, name=f"x_{a}_{s}") for a in A for s in S if allowed(a, s)}
    z = {s: m.addVar(vtype=GRB.BINARY, name=f"z_{s}") for s in S}
    w = {(a, d): m.addVar(vtype=GRB.BINARY, name=f"w_{a}_{d}") for a in A for d in dcs.dc_id}

    cost_x = {(a, s): services.at[a, "licence_cost"] + params.lat_weight * avg_lat[(a, dc_of[s])]
              for (a, s) in x}
    m.setObjective(gp.quicksum(servers.at[s, "fixed_cost"] * z[s] for s in S)
                   + gp.quicksum(cost_x[k] * x[k] for k in x), GRB.MINIMIZE)

    for a in A:
        cand = [s for s in S if (a, s) in x]
        r = int(services.at[a, "replicas"])
        if len(cand) < r:
            raise InfeasibleError(f"M1: service {a} needs {r} replicas but only {len(cand)} eligible servers exist.")
        m.addConstr(gp.quicksum(x[a, s] for s in cand) == r, name=f"repl_{a}")
        for d in dcs.dc_id:
            m.addConstr(w[a, d] <= gp.quicksum(x[a, s] for s in cand if dc_of[s] == d))
        n_dc = len({dc_of[s] for s in cand})
        if services.at[a, "critical"] == 1:
            m.addConstr(gp.quicksum(w[a, d] for d in dcs.dc_id) >= min(2, r, n_dc), name=f"geo_{a}")

    for s in S:
        here = [a for a in A if (a, s) in x]
        m.addConstr(gp.quicksum(services.at[a, "cpu_reserve"] * x[a, s] for a in here)
                    <= params.rho * servers.at[s, "cpu"] * z[s], name=f"cpu_{s}")
        m.addConstr(gp.quicksum(services.at[a, "ram_gb"] * x[a, s] for a in here)
                    <= servers.at[s, "ram_gb"] * z[s], name=f"ram_{s}")
        for _, c in conflicts.iterrows():
            if (c.service_a, s) in x and (c.service_b, s) in x:
                m.addConstr(x[c.service_a, s] + x[c.service_b, s] <= 1)

    if params.capex_budget is not None:
        m.addConstr(gp.quicksum(servers.at[s, "fixed_cost"] * z[s] for s in S) <= params.capex_budget,
                    name="budget")

    optimize(m, "M1 placement")
    placement = {a: [s for s in S if (a, s) in x and x[a, s].X > 0.5] for a in A}
    used = [s for s in S if z[s].X > 0.5]
    return dict(placement=placement, used=used,
                capex=sum(servers.at[s, "fixed_cost"] for s in used), objective=m.ObjVal)
