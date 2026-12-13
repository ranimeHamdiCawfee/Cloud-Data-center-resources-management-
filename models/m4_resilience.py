"""Module 4 - resilience planning: primary and backup data center of every region (PLM).

Idea: each region sends its traffic to a primary data center. If one data center fails, the
traffic of the regions that used it goes to their backup data center. We choose primary and
backup so that latency is low AND no surviving data center is overloaded after any single failure
(N-1 rule).

Sets      R regions, D active data centers (those with servers selected by M1), F = D + {no failure}
Data      dem_r  peak demand of region r (vCPU),  lat_rd  latency (ms),  cap_d = rho * (CPU of the servers of d)
Variables p_rd in {0,1}  d is the primary of r          b_rd in {0,1}  d is the backup of r
          w_rfd in [0,1] region r is redirected from f to d (linearisation of p_rf * b_rd)
          o_fd  >= 0      overload of d when f fails (vCPU)   (f = "none": normal operation)

min   sum_{r,d} dem_r lat_rd ( p_rd + beta b_rd )  +  Mo * sum_{f,d} o_fd
s.t.  (1) sum_d p_rd = 1                                   one primary per region
      (2) sum_d b_rd = 1                                   one backup per region
      (3) p_rd + b_rd <= 1                                 backup differs from primary
      (4) b_rd = 0 if lat_rd > Lmax                        latency limit towards the backup
      (5) w_rfd >= b_rd + p_rf - 1          (f != d)       redirection when f fails
      (6) sum_r dem_r p_rd                  <= cap_d + o_none,d          normal operation
      (7) sum_r dem_r (p_rd + w_rfd)        <= cap_d + o_fd   (f != d)   after the failure of f

Inputs come from the chain: the data tables and the M1 placement (which servers exist).
M4 does not change M1, M2 or M3; it only reads their results.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize, InfeasibleError


def region_peaks(data):
    """Peak total demand of each region over the horizon (vCPU)."""
    dem = data["demand"].groupby(["region_id", "period"]).demand.sum()
    return dem.groupby("region_id").max().to_dict()


def dc_capacity(data, result, rho, use_spare=False, forbidden=()):
    """Capacity of each data center = rho x CPU of its servers.
    By default only the servers selected by M1 count (use_spare=True: every server of the data center)."""
    servers = data["servers"].set_index("server_id")
    if use_spare:
        pool = list(servers.index)
    else:
        pool = sorted({s for ss in result["m1"]["placement"].values() for s in ss})
    forb = set(forbidden)
    cap = {d: 0.0 for d in data["datacenters"].dc_id}
    for s in pool:
        if s not in forb:
            cap[servers.at[s, "dc_id"]] += rho * float(servers.at[s, "cpu"])
    return cap


def solve_m4(data, result, params, max_backup_latency=40.0, failover_weight=0.2,
             overload_penalty=50.0, use_spare=False, forbidden=()):
    """Returns dict(assignment=DataFrame, loads=DataFrame, kpis=dict, objective, n_vars, n_constrs)."""
    import pandas as pd
    cap_all = dc_capacity(data, result, params.rho, use_spare, forbidden)
    D = [d for d, c in cap_all.items() if c > 0]
    if len(D) < 2:
        raise InfeasibleError("M4 resilience: at least 2 data centers with servers are needed.")
    dem = region_peaks(data)
    R = list(dem)
    lat = data["links"].set_index(["region_id", "dc_id"]).latency_ms.to_dict()

    linked = {r: [d for d in D if (r, d) in lat] for r in R}            # the network may be incomplete
    ok_backup = {r: [d for d in linked[r] if lat[(r, d)] <= max_backup_latency] for r in R}
    for r in R:
        if len(linked[r]) < 2:
            raise InfeasibleError(f"M4 resilience: region {r} has fewer than 2 links, so it has no backup path.")
        if not ok_backup[r]:
            raise InfeasibleError(f"M4 resilience: no data center is within {max_backup_latency} ms of region {r}.")

    m = new_model("M4_resilience", params)
    p = {(r, d): m.addVar(vtype=GRB.BINARY, name=f"p_{r}_{d}") for r in R for d in linked[r]}
    b = {(r, d): m.addVar(vtype=GRB.BINARY, name=f"b_{r}_{d}") for r in R for d in ok_backup[r]}
    w = {(r, f, d): m.addVar(lb=0.0, ub=1.0, name=f"w_{r}_{f}_{d}")
         for r in R for f in linked[r] for d in ok_backup[r] if d != f}
    F = [None] + D
    o = {(f, d): m.addVar(lb=0.0, name=f"o_{f}_{d}") for f in F for d in D if d != f}

    m.setObjective(
        gp.quicksum(dem[r] * lat[(r, d)] * p[r, d] for (r, d) in p)
        + failover_weight * gp.quicksum(dem[r] * lat[(r, d)] * b[r, d] for (r, d) in b)
        + overload_penalty * gp.quicksum(o.values()), GRB.MINIMIZE)

    for r in R:
        m.addConstr(gp.quicksum(p[r, d] for d in linked[r]) == 1)                          # (1)
        m.addConstr(gp.quicksum(b[r, d] for d in ok_backup[r]) == 1)               # (2)
        for d in ok_backup[r]:
            m.addConstr(p[r, d] + b[r, d] <= 1)                                    # (3)
        for f in linked[r]:
            for d in ok_backup[r]:
                if d != f:
                    m.addConstr(w[r, f, d] >= b[r, d] + p[r, f] - 1)               # (5)
    for d in D:
        m.addConstr(gp.quicksum(dem[r] * p[r, d] for r in R if (r, d) in p) <= cap_all[d] + o[None, d])      # (6)
    for f in D:
        for d in D:
            if d != f:
                m.addConstr(gp.quicksum(dem[r] * p[r, d] for r in R if (r, d) in p)
                            + gp.quicksum(dem[r] * w[r, f, d] for r in R if (r, f, d) in w)
                            <= cap_all[d] + o[f, d])                               # (7)
    optimize(m, "M4 resilience")

    prim = {r: next(d for d in linked[r] if p[r, d].X > 0.5) for r in R}
    back = {r: next(d for d in ok_backup[r] if b[r, d].X > 0.5) for r in R}
    assign = pd.DataFrame([dict(region_id=r, primary=prim[r], backup=back[r], peak_demand=round(dem[r], 3),
                                latency_primary_ms=lat[(r, prim[r])], latency_backup_ms=lat[(r, back[r])])
                           for r in R])
    rows = []
    for f in F:
        for d in D:
            if d == f:
                continue
            load = sum(dem[r] for r in R if prim[r] == d) \
                + (sum(dem[r] for r in R if prim[r] == f and back[r] == d) if f is not None else 0.0)
            rows.append(dict(failed_dc=f or "none", dc_id=d, load=round(load, 2), capacity=round(cap_all[d], 2),
                             utilisation_pct=round(100 * load / cap_all[d], 1),
                             overload=round(max(0.0, load - cap_all[d]), 2)))
    loads = pd.DataFrame(rows)
    tot = sum(dem.values())
    kpis = dict(
        avg_latency_primary_ms=round(sum(dem[r] * lat[(r, prim[r])] for r in R) / tot, 2),
        avg_latency_backup_ms=round(sum(dem[r] * lat[(r, back[r])] for r in R) / tot, 2),
        worst_utilisation_pct=float(loads.utilisation_pct.max()),
        total_overload=float(loads.overload.sum()),
        resilient=bool(loads.overload.sum() < 1e-6),
        active_dcs=len(D))
    return dict(assignment=assign, loads=loads, kpis=kpis, objective=m.ObjVal,
                n_vars=len(p) + len(b) + len(w) + len(o),
                n_constrs=len(R) * 2 + len(b) + len(w) + len(D) + len(D) * (len(D) - 1))
