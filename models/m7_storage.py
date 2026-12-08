"""Module 7 - battery storage: sizing and daily schedule in each data center (PLM).

Idea: solar power is free but only available at midday, and the grid is expensive in the evening
(0.45 against 0.20 at night). A battery stores the surplus solar power and the cheap night power
and gives it back in the evening. Is it worth buying one, and how big, in which data centers?

Sets      D data centers (those that consume power in the M3 result), T periods of dt hours
Data      L_dt   power consumed by d in period t (kW, taken from the M3 energy table)
          Sa_dt  solar power available = solar_cap_d x profile_t,   G_d = PUE_d x power_cap_d grid limit,
          pi_t grid price,  pi_s solar price,  pi_z diesel price,  eta efficiency,  rate = max charge power / capacity
Variables u_d in {0,1}  a battery is installed in d              E_d >= 0  capacity (kWh)
          c_dt, q_dt >= 0  charge and discharge power (kW)       soc_dt  stored energy (kWh)
          s_dt, g_dt, z_dt >= 0  power taken from solar, grid, diesel (kW)

min   sum_{d,t} dt ( pi_t g_dt + pi_s s_dt + pi_z z_dt )  +  sum_d ( cost_kwh E_d + fixed u_d )  +  wear sum dt q_dt
s.t.  (1) L_dt + c_dt = s_dt + g_dt + z_dt + q_dt                         power balance
      (2) s_dt <= Sa_dt ;  g_dt <= G_d ;  z_dt <= 0.3 G_d                 source limits
      (3) soc_dt = soc_d,t-1 + dt ( eta c_dt - q_dt / eta )   ;  soc_d,-1 = soc0 E_d      battery energy
      (4) (1 - DoD) E_d <= soc_dt <= E_d   ;   soc_d,T-1 >= soc0 E_d                      limits, same state at the end
      (5) c_dt <= rate E_d ;  q_dt <= rate E_d                                            charge / discharge power
      (6) Emin u_d <= E_d <= Emax u_d                                                      installation
      (7) sum_d E_d <= B                                                                   total storage budget (optional)

M7 reads the power consumption computed by M3 (result["tables"]["energy"]). It does not change M1, M2 or M3.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize, InfeasibleError


def power_profile(result):
    """Power consumed per data center and period (kW): {(dc, t): kW}, all sources of the M3 result added."""
    en = result["tables"]["energy"]
    return en.groupby(["dc_id", "period"]).kw.sum().to_dict() if len(en) else {}


def _baseline(load, solar, gmax, zmax, grid_p, solar_p, diesel_p, co2_g, dt):
    """Cost and CO2 without battery: solar first, then grid, then diesel."""
    s = min(load, solar)
    g = min(load - s, gmax)
    z = max(0.0, load - s - g)
    return dict(cost=dt * (solar_p * s + grid_p * g + diesel_p * z), co2=dt * (co2_g * g + 0.75 * z),
                solar=dt * s, solar_lost=dt * max(0.0, solar - s), unmet=max(0.0, z - zmax))


def solve_m7(data, result, params, eta=0.92, c_rate=0.5, dod=0.9, soc_init=0.5, e_max=30.0, e_min=0.0,
             budget_kwh=None, cost_per_kwh_day=0.07, fixed_cost_day=0.5, wear_cost=0.02, solar_price=0.02):
    """Returns dict(sizing=DataFrame, schedule=DataFrame, kpis=dict, objective, n_vars, n_constrs)."""
    import pandas as pd
    dcs = data["datacenters"].set_index("dc_id")
    en = data["energy"].set_index("period")
    dt = float(data["meta"].hours_per_period.iloc[0])
    n_per = int(data["meta"].periods.iloc[0])
    T = range(n_per)
    load = power_profile(result)
    D = sorted({d for (d, t) in load})
    if not D:
        raise InfeasibleError("M7 storage: the M3 result contains no power consumption.")
    scale = n_per * dt / 24.0                                   # battery prices are given per day
    gmax = {d: dcs.at[d, "pue"] * dcs.at[d, "power_cap_kw"] for d in D}
    sol = {(d, t): dcs.at[d, "solar_cap_kw"] * en.at[t, "solar_profile"] for d in D for t in T}

    m = new_model("M7_storage", params)
    u = {d: m.addVar(vtype=GRB.BINARY, name=f"u_{d}") for d in D}
    E = {d: m.addVar(lb=0.0, name=f"E_{d}") for d in D}
    c = {(d, t): m.addVar(lb=0.0, name=f"c_{d}_{t}") for d in D for t in T}
    q = {(d, t): m.addVar(lb=0.0, name=f"q_{d}_{t}") for d in D for t in T}
    soc = {(d, t): m.addVar(lb=0.0, name=f"soc_{d}_{t}") for d in D for t in T}
    s = {(d, t): m.addVar(lb=0.0, ub=sol[d, t], name=f"s_{d}_{t}") for d in D for t in T}
    g = {(d, t): m.addVar(lb=0.0, ub=gmax[d], name=f"g_{d}_{t}") for d in D for t in T}
    z = {(d, t): m.addVar(lb=0.0, ub=0.3 * gmax[d], name=f"z_{d}_{t}") for d in D for t in T}

    m.setObjective(
        gp.quicksum(dt * (en.at[t, "grid_price"] * g[d, t] + solar_price * s[d, t]
                          + en.at[t, "diesel_price"] * z[d, t] + wear_cost * q[d, t]) for d in D for t in T)
        + gp.quicksum(cost_per_kwh_day * scale * E[d] + fixed_cost_day * scale * u[d] for d in D), GRB.MINIMIZE)

    for d in D:
        m.addConstr(E[d] <= e_max * u[d])                                                          # (6)
        m.addConstr(E[d] >= e_min * u[d])
        for t in T:
            m.addConstr(load.get((d, t), 0.0) + c[d, t] == s[d, t] + g[d, t] + z[d, t] + q[d, t])   # (1)
            prev = soc[d, t - 1] if t > 0 else soc_init * E[d]
            m.addConstr(soc[d, t] == prev + dt * eta * c[d, t] - dt / eta * q[d, t])               # (3)
            m.addConstr(soc[d, t] <= E[d])                                                         # (4)
            m.addConstr(soc[d, t] >= (1 - dod) * E[d])
            m.addConstr(c[d, t] <= c_rate * E[d])                                                  # (5)
            m.addConstr(q[d, t] <= c_rate * E[d])
        m.addConstr(soc[d, n_per - 1] >= soc_init * E[d])                                          # (4)
    if budget_kwh is not None:
        m.addConstr(gp.quicksum(E.values()) <= budget_kwh)                                         # (7)
    optimize(m, "M7 storage")

    base = {d: [_baseline(load.get((d, t), 0.0), sol[d, t], gmax[d], 0.3 * gmax[d], en.at[t, "grid_price"],
                          solar_price, en.at[t, "diesel_price"], en.at[t, "co2_grid"], dt) for t in T] for d in D}
    cost_before = sum(b["cost"] for d in D for b in base[d])
    co2_before = sum(b["co2"] for d in D for b in base[d])
    solar_before = sum(b["solar"] for d in D for b in base[d])
    energy_after = sum(dt * (en.at[t, "grid_price"] * g[d, t].X + solar_price * s[d, t].X
                             + en.at[t, "diesel_price"] * z[d, t].X) for d in D for t in T)
    wear_after = sum(dt * wear_cost * q[d, t].X for d in D for t in T)
    battery_cost = sum(scale * (cost_per_kwh_day * E[d].X + fixed_cost_day * u[d].X) for d in D)
    co2_after = sum(dt * (en.at[t, "co2_grid"] * g[d, t].X + 0.75 * z[d, t].X) for d in D for t in T)
    solar_after = sum(dt * s[d, t].X for d in D for t in T)
    total_after = energy_after + wear_after + battery_cost

    sizing = pd.DataFrame([dict(dc_id=d, installed=int(E[d].X > 1e-6), capacity_kwh=round(E[d].X, 2),
                                max_power_kw=round(c_rate * E[d].X, 2),
                                energy_shifted_kwh=round(sum(dt * q[d, t].X for t in T), 2),
                                cost_before=round(sum(b["cost"] for b in base[d]), 2),
                                cost_after=round(sum(dt * (en.at[t, "grid_price"] * g[d, t].X + solar_price * s[d, t].X
                                                           + en.at[t, "diesel_price"] * z[d, t].X
                                                           + wear_cost * q[d, t].X) for t in T)
                                                 + scale * (cost_per_kwh_day * E[d].X + fixed_cost_day * u[d].X), 2))
                           for d in D])
    def r3(v):
        return round(float(v), 3) + 0.0

    sched = pd.DataFrame([dict(dc_id=d, period=t, load_kw=r3(load.get((d, t), 0.0)),
                               solar_kw=r3(s[d, t].X), grid_kw=r3(g[d, t].X),
                               diesel_kw=r3(z[d, t].X), charge_kw=r3(c[d, t].X),
                               discharge_kw=r3(q[d, t].X), stored_kwh=r3(soc[d, t].X),
                               grid_price=float(en.at[t, "grid_price"])) for d in D for t in T])
    kpis = dict(cost_before=round(cost_before, 2), cost_after=round(total_after, 2),
                saving=round(cost_before - total_after, 2),
                saving_pct=round(100 * (cost_before - total_after) / cost_before, 1) if cost_before > 0 else 0.0,
                battery_cost=round(battery_cost, 2), total_capacity_kwh=round(sum(E[d].X for d in D), 2),
                installed_dcs=int(sum(E[d].X > 1e-6 for d in D)),
                co2_before_kg=round(co2_before, 1), co2_after_kg=round(co2_after, 1),
                solar_used_before_kwh=round(solar_before, 1), solar_used_after_kwh=round(solar_after, 1))
    kpis = {k: float(v) if not isinstance(v, int) else v for k, v in kpis.items()}
    return dict(sizing=sizing, schedule=sched, kpis=kpis, objective=m.ObjVal,
                n_vars=len(u) + len(E) + 6 * len(c), n_constrs=len(D) * (2 + 5 * n_per + 1) + (budget_kwh is not None))


def storage_tradeoff(data, result, params, budgets=(0.0, 10.0, 20.0, 40.0, 80.0), **kw):
    """Saving as a function of the total storage budget (kWh): shows the diminishing returns."""
    import pandas as pd
    rows = []
    for b in budgets:
        r = solve_m7(data, result, params, budget_kwh=b, **kw)["kpis"]
        rows.append(dict(budget_kwh=b, capacity_kwh=r["total_capacity_kwh"], saving=r["saving"],
                         saving_pct=r["saving_pct"], co2_after_kg=r["co2_after_kg"]))
    return pd.DataFrame(rows)
