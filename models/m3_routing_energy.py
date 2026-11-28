"""Module 3 - request routing and energy mix (PL), one LP per period t, with u*_st fixed by M2.

min  alpha sum lat_rd f_ard + sum_{g,d} dt c_gt y_gd + penalties on slacks
s.t. (1) sum_{d in D_a} f_ard + un_ar = lambda_ar            demand (un = unserved slack)
     (2) sum_{a,r} f_ard <= Cap_d ;  sum_r f_ard <= Cap_ad   capacity of active servers
     (3) sum_a b_a f_ard <= BW_rd                           link bandwidth
     (4) sum_{r,d} lat_rd f_ard <= Lmax_a sum_{r,d} f_ard + sla_a   SLA (soft)
     (5) sum_g y_gd >= PUE_d (Pidle_d + Pdyn_d sum_{a,r} f_ard)     energy need
     (6) y_gd <= Y_gd                                       source capacity
     (7) renewable(y) + q >= theta * sum y                  renewable quota (soft)
Sources g: grid, solar, green (renewable contract), diesel.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize

SOURCES = ["grid", "solar", "green", "diesel"]
RENEWABLE = ("solar", "green")


def solve_m3(servers, services, dcs, regions, links, placement, u, demand, energy, t, dt, params,
             forbidden=()):
    """u[(s,t)] from M2; demand[(a,r)] = lambda for period t. Returns dict of results for period t."""
    forb = set(forbidden)
    dc_of = servers.dc_id.to_dict()
    A = list(services.index)
    R = list(regions.region_id)
    D = list(dcs.dc_id)
    pue = dcs.set_index("dc_id").pue.to_dict()
    solar_cap = dcs.set_index("dc_id").solar_cap_kw.to_dict()
    pcap = dcs.set_index("dc_id").power_cap_kw.to_dict()
    lat = {(r.region_id, r.dc_id): r.latency_ms for r in links.itertuples()}
    bw = {(r.region_id, r.dc_id): r.bandwidth_gbps for r in links.itertuples()}
    e = energy.set_index("period").loc[t]
    price = dict(grid=e.grid_price, solar=0.02, green=e.green_price, diesel=e.diesel_price)
    co2 = dict(grid=e.co2_grid, solar=0.0, green=0.0, diesel=0.75)

    on = {s for (s, k), val in u.items() if k == t and val == 1 and s not in forb}
    cap_d = {d: 0.0 for d in D}
    cap_ad = {}
    idle_d = {d: 0.0 for d in D}
    dyn_num, dyn_cnt = {d: 0.0 for d in D}, {d: 0 for d in D}
    for s in on:
        d = dc_of[s]
        k = params.rho * servers.at[s, "cpu"]
        cap_d[d] += k
        idle_d[d] += servers.at[s, "p_idle_kw"]
        dyn_num[d] += servers.at[s, "p_dyn_kw"]; dyn_cnt[d] += 1
        for a in A:
            if s in placement[a]:
                cap_ad[a, d] = cap_ad.get((a, d), 0.0) + k
    dyn = {d: (dyn_num[d] / dyn_cnt[d] if dyn_cnt[d] else 0.0) for d in D}
    Da = {a: [d for d in D if cap_ad.get((a, d), 0) > 0] for a in A}
    Dact = [d for d in D if cap_d[d] > 0]

    m = new_model(f"M3_t{t}", params)
    f = {(a, r, d): m.addVar(lb=0.0) for a in A for r in R for d in Da[a]}
    un = {(a, r): m.addVar(lb=0.0) for a in A for r in R}
    sla = {a: m.addVar(lb=0.0) for a in A}
    q = m.addVar(lb=0.0)
    ub = dict(grid=lambda d: pue[d] * pcap[d], green=lambda d: pue[d] * pcap[d],
              diesel=lambda d: 0.3 * pue[d] * pcap[d], solar=lambda d: solar_cap[d] * e.solar_profile)
    y = {(g, d): m.addVar(lb=0.0, ub=ub[g](d)) for g in SOURCES for d in Dact}

    m.setObjective(
        params.alpha * gp.quicksum(lat[r, d] * f[a, r, d] for (a, r, d) in f)
        + gp.quicksum(dt * price[g] * y[g, d] for (g, d) in y)
        + gp.quicksum(services.at[a, "penalty"] * un[a, r] for (a, r) in un)
        + 1.0 * gp.quicksum(sla[a] for a in A) + 5.0 * q, GRB.MINIMIZE)

    for a in A:
        for r in R:
            m.addConstr(gp.quicksum(f[a, r, d] for d in Da[a]) + un[a, r] == demand[(a, r)])
        for d in Da[a]:
            m.addConstr(gp.quicksum(f[a, r, d] for r in R) <= cap_ad[a, d])
        m.addConstr(gp.quicksum(lat[r, d] * f[a, r, d] for r in R for d in Da[a])
                    <= services.at[a, "max_latency_ms"] * gp.quicksum(f[a, r, d] for r in R for d in Da[a]) + sla[a])
    for d in D:
        m.addConstr(gp.quicksum(f[a, r, d] for a in A for r in R if d in Da[a]) <= cap_d[d])
        for r in R:
            m.addConstr(gp.quicksum(services.at[a, "bw_gbps_per_vcpu"] * f[a, r, d] for a in A if d in Da[a])
                        <= bw[r, d])
    for d in Dact:
        m.addConstr(gp.quicksum(y[g, d] for g in SOURCES)
                    >= pue[d] * (idle_d[d] + dyn[d] * gp.quicksum(f[a, r, d] for a in A for r in R if d in Da[a])))
    tot = gp.quicksum(y.values())
    m.addConstr(gp.quicksum(y[g, d] for (g, d) in y if g in RENEWABLE) + q >= params.renewable_share * tot)

    optimize(m, f"M3 routing (period {t})")
    flows = [(t, a, r, d, f[a, r, d].X) for (a, r, d) in f if f[a, r, d].X > 1e-6]
    energy_rows = [(t, d, g, y[g, d].X, dt * y[g, d].X * co2[g], dt * y[g, d].X * price[g])
                   for (g, d) in y if y[g, d].X > 1e-6]      # (period, dc, source, kW, kg CO2, cost)
    return dict(flows=flows, energy=energy_rows,
                unserved=[(t, a, r, un[a, r].X) for (a, r) in un if un[a, r].X > 1e-6],
                sla_slack=[(t, a, sla[a].X) for a in A if sla[a].X > 1e-6],
                quota_slack=q.X, objective=m.ObjVal)
