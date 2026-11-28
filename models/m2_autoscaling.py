"""Module 2 - multi-period autoscaling / server scheduling (PLM: binaries + continuous loads).

min  sum_t dt*pi_t*PUE_d [ sum_s Pidle_s u_st + sum_{a,s} Pdyn_s l_ast ] + sum_{s,t} kappa_s v_st
     + sum_{a,t} gamma_a h_at
s.t. (1) sum_{s in P_a} l_ast + h_at = d_at                 demand coverage
     (2) sum_a l_ast <= rho K_s u_st                        capacity only if ON
     (3) sum_{s in P_a} u_st >= m_a                         availability
     (4) v_st >= u_st - u_s,t-1                             start-up detection
     (5) sum_{tau=t}^{t+L-1} u_s,tau >= min(L, T-t) v_st    minimum up time
     (6) IT power of DC d <= power cap                      DC power cap
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize


def solve_m2(servers, services, dcs, placement, demand_at, energy, n_periods, dt, params,
             forbidden=(), demand_mult=1.0):
    """demand_at[(a, t)]: total demand (vCPU) of service a in period t.
    placement: {a: [servers]} from M1. Returns dict with u, load, unserved, startups, power."""
    forb = set(forbidden)
    P = {a: [s for s in placement[a] if s not in forb] for a in placement}
    S = sorted({s for a in P for s in P[a]})
    T = range(n_periods)
    dc_of = servers.dc_id.to_dict()
    pue = dcs.set_index("dc_id").pue.to_dict()
    cap_kw = dcs.set_index("dc_id").power_cap_kw.to_dict()
    price = energy.set_index("period").grid_price.to_dict()
    A = list(P)

    m = new_model("M2_autoscaling", params)
    u = {(s, t): m.addVar(vtype=GRB.BINARY, name=f"u_{s}_{t}") for s in S for t in T}
    v = {(s, t): m.addVar(vtype=GRB.BINARY, name=f"v_{s}_{t}") for s in S for t in T}
    l = {(a, s, t): m.addVar(lb=0.0, name=f"l_{a}_{s}_{t}") for a in A for s in P[a] for t in T}
    h = {(a, t): m.addVar(lb=0.0, name=f"h_{a}_{t}") for a in A for t in T}

    energy_cost = gp.quicksum(dt * price[t] * pue[dc_of[s]] * servers.at[s, "p_idle_kw"] * u[s, t]
                              for s in S for t in T) \
        + gp.quicksum(dt * price[t] * pue[dc_of[s]] * servers.at[s, "p_dyn_kw"] * l[a, s, t]
                      for (a, s, t) in l)
    m.setObjective(energy_cost
                   + gp.quicksum(servers.at[s, "startup_cost"] * v[s, t] for s in S for t in T)
                   + gp.quicksum(services.at[a, "penalty"] * h[a, t] for a in A for t in T), GRB.MINIMIZE)

    for a in A:
        m_a = min(int(services.at[a, "min_active"]), len(P[a]))
        for t in T:
            m.addConstr(gp.quicksum(l[a, s, t] for s in P[a]) + h[a, t] == demand_mult * demand_at[(a, t)])
            if m_a > 0:
                m.addConstr(gp.quicksum(u[s, t] for s in P[a]) >= m_a)
    hosted = {s: [a for a in A if s in P[a]] for s in S}
    for s in S:
        L = int(servers.at[s, "min_up_periods"])
        u0 = int(servers.at[s, "initial_on"])
        for t in T:
            m.addConstr(gp.quicksum(l[a, s, t] for a in hosted[s]) <= params.rho * servers.at[s, "cpu"] * u[s, t])
            prev = u[s, t - 1] if t > 0 else u0
            m.addConstr(v[s, t] >= u[s, t] - prev)
            span = range(t, min(t + L, n_periods))
            m.addConstr(gp.quicksum(u[s, k] for k in span) >= len(span) * v[s, t])
    for d in dcs.dc_id:
        Sd = [s for s in S if dc_of[s] == d]
        if not Sd:
            continue
        for t in T:
            m.addConstr(gp.quicksum(servers.at[s, "p_idle_kw"] * u[s, t] for s in Sd)
                        + gp.quicksum(servers.at[s, "p_dyn_kw"] * l[a, s, t] for s in Sd for a in hosted[s])
                        <= cap_kw[d])

    optimize(m, "M2 autoscaling")
    return dict(
        u={(s, t): int(round(u[s, t].X)) for s in S for t in T},
        load={k: l[k].X for k in l},
        unserved={k: h[k].X for k in h},
        startups=sum(servers.at[s, "startup_cost"] * v[s, t].X for s in S for t in T),
        servers=S, objective=m.ObjVal)
