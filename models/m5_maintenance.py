"""Module 5 - maintenance planning of the servers selected by M1 (PLM).

Every selected server must be taken out of service ONCE during the horizon for a maintenance
window of L consecutive periods. We choose the start period of each window.
A maintenance at night costs more labour but is less risky; a maintenance at the demand peak
is cheaper in labour but risky. The model finds the best compromise and keeps enough capacity.

Sets      S selected servers, T periods, D data centers
Data      K_s CPU, rho, d_t total demand, L window length (periods), c_t labour cost of a window starting in t,
          m_a' minimum number of active servers of service a during a maintenance
Variables g_st in {0,1}  maintenance of s starts in t            (t <= T - L)
          y_st = sum_{tau = t-L+1..t} g_s,tau                    s is in maintenance in t   (expression)
          Delta >= 0     largest CPU capacity in maintenance at the same time (continuous)

min   sum_{s,t} c_t g_st  +  kr * sum_{s,t} K_s y_st d_t / mean(d)  +  lam * Delta
s.t.  (1) sum_t g_st = 1                                          one window per server
      (2) sum_s rho K_s (1 - y_st) >= safety * d_t                capacity covers the demand
      (3) sum_{s in P_a} (1 - y_st) >= m_a'          for each a   the service stays available
      (4) sum_{s in d} y_st <= Nmax                  for each d   limited simultaneous work per data center
      (5) Delta >= sum_s K_s y_st                                 definition of the peak of capacity in maintenance

Inputs: the M1 placement (which servers, which services) and the data tables. M1, M2, M3 are not modified.
"""
import math
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize


def solve_m5(data, result, params, maint_hours=4.0, labour_cost=5.0, night_premium=0.5,
             risk_weight=0.05, spread_weight=0.5, safety=1.1, max_down_per_dc=1, forbidden=()):
    """Returns dict(calendar=DataFrame, margin=DataFrame, kpis=dict, objective, n_vars, n_constrs)."""
    import pandas as pd
    servers = data["servers"].set_index("server_id")
    services = data["services"].set_index("service_id")
    dt = float(data["meta"].hours_per_period.iloc[0])
    n_per = int(data["meta"].periods.iloc[0])
    L = max(1, min(n_per, int(round(maint_hours / dt))))
    T = range(n_per)
    starts = range(n_per - L + 1)

    forb = set(forbidden)
    P = {a: [s for s in ss if s not in forb] for a, ss in result["m1"]["placement"].items()}
    S = sorted({s for ss in P.values() for s in ss})
    dc_of = servers.dc_id.to_dict()
    demand_t = data["demand"].groupby("period").demand.sum().reindex(T).to_dict()
    mean_d = sum(demand_t.values()) / n_per
    hour = data["energy"].set_index("period").hour.to_dict() if "hour" in data["energy"].columns \
        else {t: (t * dt + dt / 2) % 24 for t in T}
    c_t = {t: labour_cost * (1 + (night_premium if (hour[t] < 6 or hour[t] >= 22) else 0.0)) for t in T}
    m_min = {a: max(1, min(int(services.at[a, "min_active"]), len(P[a]) - 1)) for a in P if P[a]}

    m = new_model("M5_maintenance", params)
    g = {(s, t): m.addVar(vtype=GRB.BINARY, name=f"g_{s}_{t}") for s in S for t in starts}
    delta = m.addVar(lb=0.0, name="delta")

    def y(s, t):   # s is in maintenance in period t
        return gp.quicksum(g[s, k] for k in range(max(0, t - L + 1), min(t, n_per - L) + 1))

    m.setObjective(
        gp.quicksum(c_t[t] * g[s, t] for s in S for t in starts)
        + risk_weight * gp.quicksum(servers.at[s, "cpu"] * demand_t[t] / mean_d * y(s, t) for s in S for t in T)
        + spread_weight * delta, GRB.MINIMIZE)

    for s in S:
        m.addConstr(gp.quicksum(g[s, t] for t in starts) == 1)                                   # (1)
    for t in T:
        m.addConstr(gp.quicksum(params.rho * servers.at[s, "cpu"] * (1 - y(s, t)) for s in S)
                    >= safety * demand_t[t])                                                      # (2)
        for a, k in m_min.items():
            m.addConstr(gp.quicksum(1 - y(s, t) for s in P[a]) >= k)                              # (3)
        for d in sorted({dc_of[s] for s in S}):
            m.addConstr(gp.quicksum(y(s, t) for s in S if dc_of[s] == d) <= max_down_per_dc)      # (4)
        m.addConstr(delta >= gp.quicksum(servers.at[s, "cpu"] * y(s, t) for s in S))             # (5)
    optimize(m, "M5 maintenance")

    start = {s: next(t for t in starts if g[s, t].X > 0.5) for s in S}
    cal = pd.DataFrame([dict(server_id=s, dc_id=dc_of[s], start_period=start[s], end_period=start[s] + L - 1,
                             start_hour=round(float(hour[start[s]]) - dt / 2, 1),
                             duration_h=round(L * dt, 1), labour_cost=round(c_t[start[s]], 2))
                        for s in S]).sort_values(["start_period", "server_id"]).reset_index(drop=True)
    rows = []
    for t in T:
        down = [s for s in S if start[s] <= t <= start[s] + L - 1]
        cap = sum(params.rho * servers.at[s, "cpu"] for s in S if s not in down)
        rows.append(dict(period=t, demand=round(demand_t[t], 2), capacity_available=round(cap, 2),
                         margin_pct=round(100 * (cap / demand_t[t] - 1), 1) if demand_t[t] > 0 else 0.0,
                         servers_down=len(down)))
    margin = pd.DataFrame(rows)
    kpis = dict(servers_maintained=len(S), window_periods=L, window_hours=round(L * dt, 1),
                labour_cost=round(float(cal.labour_cost.sum()), 2),
                max_servers_down=int(margin.servers_down.max()),
                min_margin_pct=float(margin.margin_pct.min()),
                night_windows=int(sum(1 for t in start.values() if c_t[t] > labour_cost)))
    return dict(calendar=cal, margin=margin, kpis=kpis, objective=m.ObjVal,
                n_vars=len(g) + 1,
                n_constrs=len(S) + len(T) * (1 + len(m_min) + len({dc_of[s] for s in S}) + 1))
