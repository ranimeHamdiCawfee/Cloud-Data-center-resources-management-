"""Module 2 - multi-period autoscaling / server on-off scheduling (PLM: binaries + continuous loads).
Owner: Khadija Ben Taleb.

Sets      T periods (length dt hours), S servers chosen by M1, A services, D data centers,
          P_a = servers hosting a replica of service a (output of M1), H_s = services hosted on s.
Variables u_st in {0,1} server s ON in period t        v_st in {0,1} s is started at t
          w_st in {0,1} s is shut down at t           l_ast >= 0 vCPU of service a served by s at t
          h_at >= 0  vCPU of service a left unserved at t

min  sum_t dt*pi_t*PUE_d(s) [ sum_s Pidle_s u_st + sum_{a,s} Pdyn_s l_ast ]       energy (grid price)
     + sum_{s,t} kappa_s v_st + sum_{s,t} sigma_s w_st                            start-up / shut-down
     + sum_{a,t} gamma_a h_at                                                     unserved penalty
s.t. (1) sum_{s in P_a} l_ast + h_at = d_at                     demand coverage
     (2) sum_{a in H_s} l_ast <= rho K_s u_st                    capacity only if ON
     (3) sum_{s in P_a} u_st >= min(m_a, |P_a|)                  availability (live replicas)
     (4) u_st - u_s,t-1 = v_st - w_st                            on/off logic (u_s,-1 = initial state,
                                                                 or u_s,T-1 if the day is cyclic)
     (5) sum_{tau=t-L_s+1}^{t} v_s,tau <= u_st                   minimum up time  L_s
     (6) sum_{tau=t-l_s+1}^{t} w_s,tau <= 1 - u_st               minimum down time l_s
     (7) sum_{s in S_d} (Pidle_s u_st + Pdyn_s sum_a l_ast) <= Pcap_d   IT power cap of each DC

(5)-(6) are the "tight" (Rajan-Takriti) form: same integer solutions as the textbook form
sum_{k=t}^{t+L-1} u_sk >= L v_st, but a stronger LP relaxation. The textbook ("aggregated") form is
kept behind formulation="aggregated" so both can be compared (see tests/test_m2.py --bench).

What M2 needs from M1 (the ONLY coupling): placement = {service_id: [server_id, ...]}.
Any M1 version that returns this dict works unchanged; check_placement() reports bad input clearly.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize, InfeasibleError


class PlacementError(InfeasibleError):
    """The placement given to M2 (normally the output of M1) is not usable."""


# ---------------------------------------------------------------- helpers (input from M1 / files)
def check_placement(placement, servers, services):
    """Raise PlacementError with a readable message if the M1 placement cannot be used by M2."""
    if not isinstance(placement, dict):
        raise PlacementError("M2 input: placement must be a dict {service_id: [server_id, ...]}.")
    unknown_srv = sorted({s for ss in placement.values() for s in ss} - set(servers.index))
    if unknown_srv:
        raise PlacementError(f"M2 input: placement uses unknown servers {unknown_srv}.")
    unknown_svc = sorted(set(placement) - set(services.index))
    if unknown_svc:
        raise PlacementError(f"M2 input: placement uses unknown services {unknown_svc}.")
    dup = sorted(a for a, ss in placement.items() if len(set(ss)) != len(ss))
    if dup:
        raise PlacementError(f"M2 input: services {dup} have the same server listed twice.")


def placement_from_table(df):
    """Placement table (columns service_id, server_id), e.g. result['tables']['placement'] or a CSV
    exported by M1, -> the dict M2 expects."""
    missing = {"service_id", "server_id"} - set(df.columns)
    if missing:
        raise PlacementError(f"M2 input: placement table is missing the column(s) {sorted(missing)}.")
    return {a: list(g.server_id) for a, g in df.groupby("service_id", sort=True)}


def _col(servers, s, name, default):
    """Optional server column (e.g. min_down_periods, shutdown_cost): default when absent / empty."""
    if name not in servers.columns:
        return default
    val = servers.at[s, name]
    return default if val != val else val          # NaN -> default


# ---------------------------------------------------------------- the model
def solve_m2(servers, services, dcs, placement, demand_at, energy, n_periods, dt, params,
             forbidden=(), demand_mult=1.0, cyclic=None, formulation=None, relax=False, unavailable=()):
    """demand_at[(a, t)]: total demand (vCPU) of service a in period t (missing key = 0).
    placement: {a: [servers]} from M1. servers / services: DataFrames indexed by id.
    cyclic: the day repeats (state before t=0 = state at T-1) instead of starting from `initial_on`.
    formulation: "tight" (default) or "aggregated" (textbook min-up/down constraints).
    relax: solve the LP relaxation (binaries become 0 <= x <= 1); only used to compare formulations.
    Defaults of cyclic / formulation come from params.m2_cyclic / params.m2_formulation if present.

    Returns dict with u, load, unserved, startups (cost), servers, objective (keys used by the
    pipeline) plus v, w, power, capacity_on, cost breakdown and solver stats."""
    if cyclic is None:
        cyclic = bool(getattr(params, "m2_cyclic", False))
    if formulation is None:
        formulation = getattr(params, "m2_formulation", "tight")
    if formulation not in ("tight", "aggregated"):
        raise ValueError(f"unknown M2 formulation {formulation!r}")
    check_placement(placement, servers, services)

    forb = set(forbidden)
    P = {a: [s for s in placement[a] if s not in forb] for a in placement}
    S = sorted({s for a in P for s in P[a]})
    T = list(range(n_periods))
    dc_of = servers.dc_id.to_dict()
    pue = dcs.set_index("dc_id").pue.to_dict()
    cap_kw = dcs.set_index("dc_id").power_cap_kw.to_dict()
    price = energy.set_index("period").grid_price.to_dict()
    A = list(P)
    hosted = {s: [a for a in A if s in P[a]] for s in S}
    d_at = {(a, t): demand_mult * float(demand_at.get((a, t), 0.0)) for a in A for t in T}

    L_up = {s: max(1, min(int(servers.at[s, "min_up_periods"]), n_periods)) for s in S}
    L_dn = {s: max(1, min(int(_col(servers, s, "min_down_periods", 1)), n_periods)) for s in S}
    sd_cost = {s: float(_col(servers, s, "shutdown_cost", 0.0)) for s in S}

    m = new_model("M2_autoscaling", params)
    def binary(name):
        return m.addVar(lb=0.0, ub=1.0, name=name) if relax else m.addVar(vtype=GRB.BINARY, name=name)

    u = {(s, t): binary(f"u_{s}_{t}") for s in S for t in T}
    v = {(s, t): binary(f"v_{s}_{t}") for s in S for t in T}
    w = {(s, t): binary(f"w_{s}_{t}") for s in S for t in T}
    l = {(a, s, t): m.addVar(lb=0.0, name=f"l_{a}_{s}_{t}") for a in A for s in P[a] for t in T}
    h = {(a, t): m.addVar(lb=0.0, name=f"h_{a}_{t}") for a in A for t in T}

    def energy_coef(s, t):
        return dt * price[t] * pue[dc_of[s]]

    e_idle = gp.quicksum(energy_coef(s, t) * servers.at[s, "p_idle_kw"] * u[s, t] for s in S for t in T)
    e_dyn = gp.quicksum(energy_coef(s, t) * servers.at[s, "p_dyn_kw"] * l[a, s, t] for (a, s, t) in l)
    c_start = gp.quicksum(servers.at[s, "startup_cost"] * v[s, t] for s in S for t in T)
    c_stop = gp.quicksum(sd_cost[s] * w[s, t] for s in S for t in T if sd_cost[s])
    c_pen = gp.quicksum(services.at[a, "penalty"] * h[a, t] for a in A for t in T)
    m.setObjective(e_idle + e_dyn + c_start + c_stop + c_pen, GRB.MINIMIZE)

    # (1) demand coverage and (3) availability
    for a in A:
        m_a = min(int(services.at[a, "min_active"]), len(P[a]))
        for t in T:
            m.addConstr(gp.quicksum(l[a, s, t] for s in P[a]) + h[a, t] == d_at[(a, t)], name=f"dem_{a}_{t}")
            free = sum(1 for s in P[a] if (s, t) not in unavailable)     # maintenance lowers what can be ON
            if min(m_a, free) > 0:
                m.addConstr(gp.quicksum(u[s, t] for s in P[a]) >= min(m_a, free), name=f"avail_{a}_{t}")

    for (s, t) in unavailable:
        if (s, t) in u:
            m.addConstr(u[s, t] == 0, name=f"maint_{s}_{t}")

    for s in S:
        u0 = int(servers.at[s, "initial_on"])

        def prev(t):
            if t > 0:
                return u[s, t - 1]
            return u[s, n_periods - 1] if cyclic else u0

        def window(t, length):
            """periods t-length+1 .. t (wrapping around the day if cyclic)."""
            if cyclic:
                return sorted({(t - k) % n_periods for k in range(length)})
            return [k for k in range(t - length + 1, t + 1) if k >= 0]

        def forward(t, length):
            """periods t .. t+length-1 (wrapping around the day if cyclic)."""
            if cyclic:
                return sorted({(t + k) % n_periods for k in range(length)})
            return [k for k in range(t, min(t + length, n_periods))]

        for t in T:
            # (2) capacity only if ON
            m.addConstr(gp.quicksum(l[a, s, t] for a in hosted[s]) <= params.rho * servers.at[s, "cpu"] * u[s, t],
                        name=f"cap_{s}_{t}")
            if formulation == "tight":
                # (4) exact on/off logic, (5) min up, (6) min down
                m.addConstr(u[s, t] - prev(t) == v[s, t] - w[s, t], name=f"logic_{s}_{t}")
                m.addConstr(gp.quicksum(v[s, k] for k in window(t, L_up[s])) <= u[s, t], name=f"minup_{s}_{t}")
                m.addConstr(gp.quicksum(w[s, k] for k in window(t, L_dn[s])) <= 1 - u[s, t],
                            name=f"mindn_{s}_{t}")
            else:
                # textbook version (the first draft of this file, plus the symmetric min-down rule)
                m.addConstr(v[s, t] >= u[s, t] - prev(t), name=f"start_{s}_{t}")
                m.addConstr(w[s, t] >= prev(t) - u[s, t], name=f"stop_{s}_{t}")
                up = forward(t, L_up[s])
                m.addConstr(gp.quicksum(u[s, k] for k in up) >= len(up) * v[s, t], name=f"minup_{s}_{t}")
                dn = forward(t, L_dn[s])
                m.addConstr(gp.quicksum(1 - u[s, k] for k in dn) >= len(dn) * w[s, t], name=f"mindn_{s}_{t}")

    # (7) IT power cap of each data center
    for d in dcs.dc_id:
        Sd = [s for s in S if dc_of[s] == d]
        if not Sd:
            continue
        for t in T:
            m.addConstr(gp.quicksum(servers.at[s, "p_idle_kw"] * u[s, t] for s in Sd)
                        + gp.quicksum(servers.at[s, "p_dyn_kw"] * l[a, s, t] for s in Sd for a in hosted[s])
                        <= cap_kw[d], name=f"pcap_{d}_{t}")

    optimize(m, "M2 autoscaling")
    if relax:
        return dict(objective=m.ObjVal, u={(s, t): u[s, t].X for s in S for t in T})

    U = {(s, t): int(round(u[s, t].X)) for s in S for t in T}
    # start-ups / shut-downs recomputed from u (robust to solver tolerances and to the aggregated form)
    V, W = {}, {}
    for s in S:
        for t in T:
            p = U[s, t - 1] if t > 0 else (U[s, n_periods - 1] if cyclic else int(servers.at[s, "initial_on"]))
            V[s, t], W[s, t] = int(U[s, t] > p), int(U[s, t] < p)
    load = {k: l[k].X for k in l}
    power = {}
    for d in dcs.dc_id:
        for t in T:
            power[(d, t)] = sum(servers.at[s, "p_idle_kw"] * U[s, t]
                                + servers.at[s, "p_dyn_kw"] * sum(load[a, s, t] for a in hosted[s])
                                for s in S if dc_of[s] == d)
    startups = sum(servers.at[s, "startup_cost"] * V[s, t] for s in S for t in T)
    energy_cost = sum(energy_coef(s, t) * (servers.at[s, "p_idle_kw"] * U[s, t]
                                           + servers.at[s, "p_dyn_kw"] * sum(load[a, s, t] for a in hosted[s]))
                      for s in S for t in T)
    def attr(name, default=None):      # the scipy test shim does not have every Gurobi attribute
        try:
            return getattr(m, name)
        except (AttributeError, gp.GurobiError):
            return default

    stats = dict(status=int(m.Status), formulation=formulation, cyclic=cyclic,
                 runtime_s=attr("Runtime", 0.0),
                 n_vars=len(u) + len(v) + len(w) + len(l) + len(h), n_binary=len(u) + len(v) + len(w),
                 n_constrs=attr("NumConstrs", len(getattr(m, "cons", []))),
                 mip_gap=attr("MIPGap", 0.0), nodes=attr("NodeCount", 0))
    return dict(
        u=U, load=load, unserved={k: h[k].X for k in h},
        startups=startups, servers=S, objective=m.ObjVal,
        v=V, w=W, power=power,
        capacity_on={t: sum(params.rho * servers.at[s, "cpu"] * U[s, t] for s in S) for t in T},
        cost=dict(energy=energy_cost, startup=startups,
                  shutdown=sum(sd_cost[s] * W[s, t] for s in S for t in T),
                  unserved=sum(services.at[a, "penalty"] * h[a, t].X for a in A for t in T)),
        n_startups=sum(V.values()), stats=stats)


def solve_m2_from_data(data, placement, params, forbidden=(), demand=None, **kw):
    """Run M2 alone from a dataset dict (same tables as run_chain) and a placement, which can be the
    M1 dict, a placement DataFrame (service_id, server_id) or a CSV path. Used by tests and by the
    Autoscaling page, so M2 can be checked before / without the final M1."""
    import pandas as pd
    if isinstance(placement, str):
        placement = pd.read_csv(placement)
    if isinstance(placement, pd.DataFrame):
        placement = placement_from_table(placement)
    dem = data["demand"] if demand is None else demand
    demand_at = dem.groupby(["service_id", "period"]).demand.sum().to_dict()
    n_per = int(data["meta"].periods.iloc[0])
    dt = float(data["meta"].hours_per_period.iloc[0])
    return solve_m2(data["servers"].set_index("server_id"), data["services"].set_index("service_id"),
                    data["datacenters"], placement, demand_at, data["energy"], n_per, dt, params,
                    forbidden, **kw)
