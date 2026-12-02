"""Module 3 - request routing and energy mix (PL), one LP per period t, with u*_st fixed by M2.
Owner: Person 3.

Sets: A services, R regions, D data centers, G = {grid, solar, green, diesel}, S_t servers ON in t (from M2).
Variables (all continuous >= 0):
    f_ard  traffic of service a from region r served by DC d (vCPU)
    un_ar  unserved demand (slack)          y_gd  power drawn from source g by DC d (kW)
    sla_a  SLA slack (ms x vCPU)            q     renewable-quota shortfall (kW)

min  alpha sum lat_rd f_ard + sum_{g,d} dt c_gt y_gd + sum gamma_a un_ar + beta sum sla_a + dt mu q
s.t. (1) sum_{d in D_a} f_ard + un_ar = lambda_ar               demand (un = unserved slack)
     (2) sum_{a,r} f_ard <= Cap_d ;  sum_r f_ard <= Cap_ad      capacity of the servers that are ON
     (3) sum_a b_a f_ard <= BW_rd                              link bandwidth (no link -> no flow)
     (4) sum_{r,d} lat_rd f_ard <= Lmax_a sum_{r,d} f_ard + sla_a   average-latency SLA (soft)
     (5) Pidle_d + Pdyn_d sum_{a,r} f_ard <= Pcap_d             IT power cap (same rule as M2)
     (6) sum_g y_gd >= PUE_d (Pidle_d + Pdyn_d sum_{a,r} f_ard) energy need of the facility
     (7) y_solar,d <= SolarCap_d * profile_t ; y_grid,d + y_green,d <= PUE_d Pcap_d ;
         y_diesel,d <= 0.3 PUE_d Pcap_d                         source capacities
     (8) sum_{g renewable, d} y_gd + q >= theta sum_{g,d} y_gd   renewable quota (soft)
Renewable sources: solar and green (renewable electricity contract delivered over the grid connection).
Pdyn_d is the capacity-weighted average dynamic power (kW per vCPU) of the servers ON in d.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize

SOURCES = ["grid", "solar", "green", "diesel"]
RENEWABLE = ("solar", "green")
DEFAULT_PRICE = dict(solar=0.02)            # EUR/kWh, used if energy.csv has no solar_price column
DEFAULT_CO2 = dict(solar=0.0, green=0.0, diesel=0.75)   # kg CO2/kWh (used if no co2_<source> column)
DIESEL_SHARE = 0.3                          # backup generator size, as a share of the facility power
SLA_PENALTY = 1.0                           # cost per ms x vCPU above the SLA
QUOTA_PENALTY = 2.5                         # cost per missing renewable kWh
TOL = 1e-6


def _col(e, name, default):
    v = e.get(name, default) if hasattr(e, "get") else default
    return default if v is None or v != v else float(v)     # v != v -> NaN


def solve_m3(servers, services, dcs, regions, links, placement, u, demand, energy, t, dt, params,
             forbidden=()):
    """u[(s,t)] from M2; demand[(a,r)] = lambda for period t. Returns dict of results for period t.

    Result keys (lists of tuples, used by core.pipeline):
      flows     (t, a, r, d, vCPU)            energy    (t, d, source, kW, kg CO2, cost)
      unserved  (t, a, r, vCPU)               sla_slack (t, a, slack)
      quota_slack (kW), objective
    Extra keys (for the Routing page and tests):
      unserved_detail (t, a, r, vCPU, cause)
                cause in {no_replica_on, no_link, capacity, bandwidth, power, cost}
      latency   (t, a, avg_ms, max_ms, served_vcpu, violated)
      dc_usage  (t, d, flow, capacity, it_kw, power_cap_kw)
      renewable_share  achieved share of renewable power in this period
    """
    forb = set(forbidden)
    dc_of = servers.dc_id.to_dict()
    A = list(services.index)
    R = list(regions.region_id)
    D = list(dcs.dc_id)
    dci = dcs.set_index("dc_id")
    pue, solar_cap, pcap = dci.pue.to_dict(), dci.solar_cap_kw.to_dict(), dci.power_cap_kw.to_dict()
    lat = {(r.region_id, r.dc_id): r.latency_ms for r in links.itertuples()}
    bw = {(r.region_id, r.dc_id): r.bandwidth_gbps for r in links.itertuples()}
    e = energy.set_index("period").loc[t]
    price = dict(grid=float(e.grid_price), green=float(e.green_price), diesel=float(e.diesel_price),
                 solar=_col(e, "solar_price", DEFAULT_PRICE["solar"]))
    co2 = dict(grid=float(e.co2_grid), solar=_col(e, "co2_solar", DEFAULT_CO2["solar"]),
               green=_col(e, "co2_green", DEFAULT_CO2["green"]),
               diesel=_col(e, "co2_diesel", DEFAULT_CO2["diesel"]))
    solar_profile = float(e.solar_profile)
    theta = float(params.renewable_share or 0.0)

    # ---- capacity of the servers that are ON in period t ------------------------------------
    on = {s for (s, k), val in u.items() if k == t and val == 1 and s not in forb}
    cap_d = {d: 0.0 for d in D}
    cap_ad = {}
    idle_d = {d: 0.0 for d in D}
    dyn_w = {d: 0.0 for d in D}
    for s in on:
        d = dc_of[s]
        k = params.rho * servers.at[s, "cpu"]
        cap_d[d] += k
        idle_d[d] += servers.at[s, "p_idle_kw"]
        dyn_w[d] += servers.at[s, "p_dyn_kw"] * k
        for a in A:
            if s in placement.get(a, ()):
                cap_ad[a, d] = cap_ad.get((a, d), 0.0) + k
    dyn = {d: (dyn_w[d] / cap_d[d] if cap_d[d] else 0.0) for d in D}
    Da = {a: [d for d in D if cap_ad.get((a, d), 0) > 0] for a in A}
    Dact = [d for d in D if cap_d[d] > 0]

    # ---- model --------------------------------------------------------------------------------
    m = new_model(f"M3_t{t}", params)
    f = {(a, r, d): m.addVar(lb=0.0) for a in A for r in R for d in Da[a] if (r, d) in lat}
    un = {(a, r): m.addVar(lb=0.0) for a in A for r in R}
    sla = {a: m.addVar(lb=0.0) for a in A}
    q = m.addVar(lb=0.0)
    y = {}
    for d in Dact:
        y["solar", d] = m.addVar(lb=0.0, ub=solar_cap[d] * solar_profile)
        y["grid", d] = m.addVar(lb=0.0)
        y["green", d] = m.addVar(lb=0.0)
        y["diesel", d] = m.addVar(lb=0.0, ub=DIESEL_SHARE * pue[d] * pcap[d])

    flow_in = {d: gp.quicksum(f[k] for k in f if k[2] == d) for d in D}
    m.setObjective(
        params.alpha * gp.quicksum(lat[r, d] * f[a, r, d] for (a, r, d) in f)
        + gp.quicksum(dt * price[g] * y[g, d] for (g, d) in y)
        + gp.quicksum(services.at[a, "penalty"] * un[a, r] for (a, r) in un)
        + SLA_PENALTY * gp.quicksum(sla.values()) + dt * QUOTA_PENALTY * q, GRB.MINIMIZE)

    for a in A:
        fa = [k for k in f if k[0] == a]
        for r in R:
            m.addConstr(gp.quicksum(f[k] for k in fa if k[1] == r) + un[a, r] == demand.get((a, r), 0.0))
        for d in Da[a]:
            m.addConstr(gp.quicksum(f[k] for k in fa if k[2] == d) <= cap_ad[a, d])
        m.addConstr(gp.quicksum(lat[r, d] * f[a, r, d] for (_, r, d) in fa)
                    <= services.at[a, "max_latency_ms"] * gp.quicksum(f[k] for k in fa) + sla[a])
    for d in D:
        m.addConstr(flow_in[d] <= cap_d[d])
        for r in R:
            ks = [k for k in f if k[1] == r and k[2] == d]
            if ks:
                m.addConstr(gp.quicksum(services.at[k[0], "bw_gbps_per_vcpu"] * f[k] for k in ks)
                                         <= bw[r, d])
    for d in Dact:
        it_kw = idle_d[d] + dyn[d] * flow_in[d]
        # idle power of the servers M2 switched on is fixed; only the dynamic part is capped here
        m.addConstr(dyn[d] * flow_in[d] <= max(pcap[d] - idle_d[d], 0.0))
        m.addConstr(gp.quicksum(y[g, d] for g in SOURCES) >= pue[d] * it_kw)
        m.addConstr(y["grid", d] + y["green", d] <= pue[d] * max(pcap[d], idle_d[d]))
    tot = gp.quicksum(y.values())
    m.addConstr(gp.quicksum(y[g, d] for (g, d) in y if g in RENEWABLE) + q >= theta * tot)

    optimize(m, f"M3 routing (period {t})")

    # ---- results ------------------------------------------------------------------------------
    fx = {k: v.X for k, v in f.items()}
    load_ad, load_d, bw_rd = {}, {d: 0.0 for d in D}, {}
    for (a, r, d), v in fx.items():
        load_ad[a, d] = load_ad.get((a, d), 0.0) + v
        load_d[d] += v
        bw_rd[r, d] = bw_rd.get((r, d), 0.0) + services.at[a, "bw_gbps_per_vcpu"] * v

    def full(used, limit):              # a limit is "full" when the solution uses all of it
        return used >= limit - 1e-5

    flows = [(t, a, r, d, v) for (a, r, d), v in fx.items() if v > TOL]
    energy_rows = [(t, d, g, y[g, d].X, dt * y[g, d].X * co2[g], dt * y[g, d].X * price[g])
                   for (g, d) in y if y[g, d].X > TOL]      # (period, dc, source, kW, kg CO2, cost)

    unserved, detail = [], []
    for (a, r), var in un.items():
        x = var.X
        if x <= TOL:
            continue
        cands = [d for d in Da[a] if (r, d) in lat]
        if not Da[a]:
            cause = "no_replica_on"
        elif not cands:
            cause = "no_link"
        else:
            def blocked(d, kind):
                if kind == "capacity":
                    return full(load_ad.get((a, d), 0.0), cap_ad[a, d]) or full(load_d[d], cap_d[d])
                if kind == "bandwidth":
                    return full(bw_rd.get((r, d), 0.0), bw[r, d])
                return full(dyn[d] * load_d[d], pcap[d] - idle_d[d])
            if all(blocked(d, "capacity") for d in cands):
                cause = "capacity"
            elif all(blocked(d, "capacity") or blocked(d, "bandwidth") for d in cands):
                cause = "bandwidth"
            elif all(any(blocked(d, k) for k in ("capacity", "bandwidth", "power")) for d in cands):
                cause = "power"
            else:
                cause = "cost"          # serving would cost more than the unserved penalty
        unserved.append((t, a, r, x))
        detail.append((t, a, r, x, cause))

    latency = []
    for a in A:
        fa = [(r, d, v) for (b, r, d), v in fx.items() if b == a]
        served = sum(v for _, _, v in fa)
        if served > TOL:
            avg = sum(lat[r, d] * v for r, d, v in fa) / served
            lmax = float(services.at[a, "max_latency_ms"])
            latency.append((t, a, avg, lmax, served, bool(avg > lmax + 1e-6)))

    dc_usage = []
    for d in D:
        fl = sum(v[4] for v in flows if v[3] == d)
        dc_usage.append((t, d, fl, cap_d[d], idle_d[d] + dyn[d] * fl, pcap[d]))

    tot_kw = sum(v.X for v in y.values())
    ren_kw = sum(v.X for (g, _), v in y.items() if g in RENEWABLE)
    return dict(flows=flows, energy=energy_rows, unserved=unserved,
                sla_slack=[(t, a, sla[a].X) for a in A if sla[a].X > TOL],
                quota_slack=q.X, objective=m.ObjVal,
                unserved_detail=detail, latency=latency, dc_usage=dc_usage,
                renewable_share=(ren_kw / tot_kw if tot_kw > TOL else 0.0))
