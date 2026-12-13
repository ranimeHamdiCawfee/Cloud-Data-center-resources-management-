"""Module 6 - migration plan after a change (PLNE).

Situation: M1 has produced a placement. Then something changes (demand grows, a data center goes down,
servers fail). We need a NEW placement, but moving a replica has a cost (state transfer, short downtime).
Servers already bought are free to use; servers not yet bought must be paid.
The model finds the cheapest mix of "move replicas" and "buy more servers".

Sets      A services, S servers, D data centers, U0 servers used by the old placement
Data      x0_as old placement, cpu_a reserved CPU per replica (as in M1), ram_a, r_a, F_s capex,
          mig_a = mig_fixed + mig_per_gb * ram_a  cost of moving one replica of a
Variables x_as in {0,1} new placement      z_s in {0,1} server used      w_ad in {0,1} service a present in d
          y_as in {0,1} replica of a newly installed on s (only where x0_as = 0)

min   sum_{s not in U0} F_s z_s  +  sum_{a,s} mig_a y_as
s.t.  (1) sum_s x_as = r_a                                  replication
      (2) sum_a cpu_a x_as <= rho K_s z_s                   CPU
      (3) sum_a ram_a x_as <= RAM_s z_s                     RAM
      (4) w_ad <= sum_{s in d} x_as ;  (5) sum_d w_ad >= min(2, r_a, n_a) for critical a      geo-redundancy
      (6) x_as only if the zone of s is allowed for a                                       data residency
      (7) x_as + x_bs <= 1 for conflicts (a, b)                                              anti-affinity
      (8) y_as >= x_as - x0_as ;  x_as = 0 for failed or disabled servers                    migration count

M6 reads the placement of M1 (result["m1"]["placement"]) and works on the modified data of a scenario.
It does not change M1, M2 or M3.
"""
import gurobipy as gp
from gurobipy import GRB
from core.investment import investment_of, purchase_prices
from core.zones import zone_allowed
from .common import new_model, optimize, InfeasibleError


def solve_m6(data, old_placement, params, mig_fixed=0.5, mig_per_gb=0.1):
    """data: tables (possibly modified by a scenario); old_placement: {service: [servers]};
    params.disabled_dcs / params.failed_servers say which servers are no longer usable.
    Returns dict(placement, moves=DataFrame, bought, kpis=dict, objective, n_vars)."""
    import numpy as np
    import pandas as pd
    dcs = data["datacenters"]
    servers = data["servers"].set_index("server_id")
    services = data["services"].set_index("service_id").copy()
    forb = set(servers.index[servers.dc_id.isin(params.disabled_dcs)]) | set(params.failed_servers)
    zone = dcs.set_index("dc_id").zone.to_dict()
    dc_of = servers.dc_id.to_dict()
    S = [s for s in servers.index if s not in forb]
    A = list(services.index)

    peak = data["demand"].groupby(["service_id", "period"]).demand.sum().groupby("service_id").max()
    services["cpu_reserve"] = np.maximum(services.cpu, params.headroom * peak.reindex(services.index).fillna(0)
                                         / services.replicas)
    U0 = {s for ss in old_placement.values() for s in ss}
    x0 = {(a, s) for a, ss in old_placement.items() for s in ss}

    def allowed(a, s):
        return zone_allowed(services.at[a, "allowed_zones"], zone[dc_of[s]])

    m = new_model("M6_migration", params)
    x = {(a, s): m.addVar(vtype=GRB.BINARY, name=f"x_{a}_{s}") for a in A for s in S if allowed(a, s)}
    z = {s: m.addVar(vtype=GRB.BINARY, name=f"z_{s}") for s in S}
    w = {(a, d): m.addVar(vtype=GRB.BINARY, name=f"w_{a}_{d}") for a in A for d in dcs.dc_id}
    y = {(a, s): m.addVar(vtype=GRB.BINARY, name=f"y_{a}_{s}") for (a, s) in x if (a, s) not in x0}
    mig = {a: mig_fixed + mig_per_gb * float(services.at[a, "ram_gb"]) for a in A}

    m.setObjective(gp.quicksum(servers.at[s, "fixed_cost"] * z[s] for s in S if s not in U0)
                   + gp.quicksum(mig[a] * y[a, s] for (a, s) in y), GRB.MINIMIZE)

    for a in A:
        cand = [s for s in S if (a, s) in x]
        r = int(services.at[a, "replicas"])
        if len(cand) < r:
            raise InfeasibleError(f"M6 migration: service {a} needs {r} replicas but only {len(cand)} eligible servers remain.")
        m.addConstr(gp.quicksum(x[a, s] for s in cand) == r)                                   # (1)
        for d in dcs.dc_id:
            m.addConstr(w[a, d] <= gp.quicksum(x[a, s] for s in cand if dc_of[s] == d))        # (4)
        if services.at[a, "critical"] == 1:
            n_dc = len({dc_of[s] for s in cand})
            m.addConstr(gp.quicksum(w[a, d] for d in dcs.dc_id) >= min(2, r, n_dc))            # (5)
    for s in S:
        here = [a for a in A if (a, s) in x]
        m.addConstr(gp.quicksum(services.at[a, "cpu_reserve"] * x[a, s] for a in here)
                    <= params.rho * servers.at[s, "cpu"] * z[s])                               # (2)
        m.addConstr(gp.quicksum(services.at[a, "ram_gb"] * x[a, s] for a in here)
                    <= servers.at[s, "ram_gb"] * z[s])                                         # (3)
        if "conflicts" in data:
            for _, c in data["conflicts"].iterrows():
                if (c.service_a, s) in x and (c.service_b, s) in x:
                    m.addConstr(x[c.service_a, s] + x[c.service_b, s] <= 1)                    # (7)
    for (a, s) in y:
        m.addConstr(y[a, s] >= x[a, s])                                                        # (8)
    if params.invest_budget is not None:           # (9) what M1 spent is committed; only the rest is free
        price = purchase_prices(servers, params.server_lifetime_days)
        left = params.invest_budget - investment_of(servers, U0, params.server_lifetime_days)
        m.addConstr(gp.quicksum(price[s] * z[s] for s in S if s not in U0) <= max(left, 0.0))
    optimize(m, "M6 migration")

    new = {a: [s for s in S if (a, s) in x and x[a, s].X > 0.5] for a in A}
    rows = []
    for a in A:
        old_s, new_s = set(old_placement.get(a, [])), set(new[a])
        gone, came = sorted(old_s - new_s), sorted(new_s - old_s)
        for i, to in enumerate(came):
            frm = gone[i] if i < len(gone) else "-"
            rows.append(dict(service_id=a, service=services.at[a, "name"], from_server=frm,
                             from_dc=dc_of.get(frm, "-"), to_server=to, to_dc=dc_of[to], cost=round(mig[a], 2)))
    moves = pd.DataFrame(rows, columns=["service_id", "service", "from_server", "from_dc",
                                        "to_server", "to_dc", "cost"])
    used = {s for ss in new.values() for s in ss}
    bought = sorted(s for s in used if s not in U0)
    n_rep = int(services.replicas.sum())
    investment_new = investment_of(servers, bought, params.server_lifetime_days)
    kpis = dict(investment_new=investment_new, replicas_total=n_rep, replicas_moved=len(moves),
                stability_pct=round(100 * (1 - len(moves) / n_rep), 1),
                migration_cost=round(float(moves.cost.sum()), 2) if len(moves) else 0.0,
                servers_bought=len(bought), capex_new=round(float(sum(servers.at[s, "fixed_cost"] for s in bought)), 2),
                total_cost=round(float(m.ObjVal), 2), servers_used=len(used))
    return dict(placement=new, moves=moves, bought=bought, kpis=kpis, objective=m.ObjVal,
                n_vars=len(x) + len(z) + len(w) + len(y))


def migration_tradeoff(data, old_placement, params, per_gb_values=(0.1, 1.0, 5.0, 20.0), mig_fixed=0.5):
    """Solve M6 for several migration prices: the more expensive a move, the more servers are bought instead."""
    import pandas as pd
    rows = []
    for v in per_gb_values:
        try:
            r = solve_m6(data, old_placement, params, mig_fixed=mig_fixed, mig_per_gb=v)
            rows.append(dict(mig_per_gb=v, **{k: r["kpis"][k] for k in
                                              ("replicas_moved", "servers_bought", "migration_cost",
                                               "capex_new", "total_cost")}))
        except InfeasibleError as e:
            rows.append(dict(mig_per_gb=v, error=str(e)))
    return pd.DataFrame(rows)
