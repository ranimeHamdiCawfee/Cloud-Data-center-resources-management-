"""Module 7 - battery storage: sizing and daily schedule in each data center (PLM).

Idea: solar power is free but only available at midday, and the grid is expensive in the evening
(0.45 against 0.20 at night). A battery stores the surplus solar power and the cheap night power
and gives it back in the evening. Is it worth buying one, and how big, in which data centers?

Sets      D data centers (those that consume power in the M3 result), T periods of dt hours,
          G = sources {solar, grid, green, diesel} (the same as M3)
Data      L_dt power consumed (kW, from M3), source prices p_gt, P = purchase price per kWh, I = installation price,
          N = lifetime (days), theta = renewable quota, B_left = investment budget not spent on servers
Variables u_d in {0,1} battery installed, E_d capacity (kWh), c_dt, q_dt charge / discharge (kW),
          soc_dt stored energy, y_gdt power from source g (kW), short_t renewable quota shortfall (kW)

min   sum dt p_gt y_gdt + sum (P E_d + I u_d) H/(24 N) + wear sum dt q_dt + mu sum dt short_t      (H = hours)
s.t.  (1) L_dt + c_dt = sum_g y_gdt + q_dt
      (2) source limits; grid + green share the grid connection
      (3) soc_dt = soc_d,t-1 + dt (eta c_dt - q_dt / eta),  soc_d,-1 = soc0 E_d
      (4) (1 - DoD) E_d <= soc_dt <= E_d,  soc_d,T-1 >= soc0 E_d
      (5) c_dt, q_dt <= rate E_d
      (6) Emin u_d <= E_d <= Emax u_d
      (7) sum_d E_d <= B_kWh                                  (optional capacity limit)
      (8) sum_d (P E_d + I u_d) <= B_left                     (optional global investment budget)
      (9) solar_t + green_t + short_t >= theta * sum_g y_gt   (same soft quota as M3)

The reference "without battery" is this same model with E_d = 0, so both sides are optimised with the
same prices, sources and quota. The quota penalty is artificial and is not reported as a money cost.
M7 reads the consumption computed by M3 and the total server purchase investment provided in result["m1"]["investment"]. The UI includes additional M6 purchases when using a migrated placement.
"""
import gurobipy as gp
from gurobipy import GRB
from .common import new_model, optimize, InfeasibleError
from .m3_routing_energy import DEFAULT_CO2, DEFAULT_PRICE, DIESEL_SHARE, QUOTA_PENALTY, RENEWABLE, _col


def power_profile(result):
    """Power consumed per data center and period (kW): {(dc, t): kW}, all sources of the M3 result added."""
    en = result["tables"]["energy"]
    return en.groupby(["dc_id", "period"]).kw.sum().to_dict() if len(en) else {}


def _source_data(data, solar_price):
    """Price and CO2 factor of each source per period, read exactly like M3."""
    en = data["energy"].set_index("period")
    price, co2 = {}, {}
    for t, e in en.iterrows():
        sp = solar_price if solar_price is not None else _col(e, "solar_price", DEFAULT_PRICE["solar"])
        price[t] = dict(grid=float(e.grid_price), solar=sp, diesel=float(e.diesel_price))
        co2[t] = dict(grid=float(e.co2_grid), solar=_col(e, "co2_solar", DEFAULT_CO2["solar"]),
                      diesel=_col(e, "co2_diesel", DEFAULT_CO2["diesel"]))
        if "green_price" in en.columns:                    # renewable contract, same as M3
            price[t]["green"] = float(e.green_price)
            co2[t]["green"] = _col(e, "co2_green", DEFAULT_CO2["green"])
    return en, price, co2


def solve_m7(data, result, params, eta=0.92, c_rate=0.5, dod=0.9, soc_init=0.5, e_max=30.0, e_min=0.0,
             budget_kwh=None, cost_per_kwh_day=None, fixed_cost_day=None, wear_cost=0.02, solar_price=None,
             price_per_kwh=255.5, install_price=1825.0, lifetime_days=3650.0):
    """price_per_kwh / install_price are PURCHASE prices; their daily share (price / lifetime_days) is the
    cost in the objective, unless cost_per_kwh_day / fixed_cost_day are given directly.
    If params.invest_budget is set, batteries may only use the budget not spent on server purchases (M1 plus any M6 purchases included in the input result).
    Returns dict(sizing=DataFrame, schedule=DataFrame, kpis=dict, objective, n_vars, n_constrs)."""
    import pandas as pd
    if lifetime_days <= 0:
        raise ValueError("lifetime_days must be > 0")
    cost_per_kwh_day = price_per_kwh / lifetime_days if cost_per_kwh_day is None else cost_per_kwh_day
    fixed_cost_day = install_price / lifetime_days if fixed_cost_day is None else fixed_cost_day
    dcs = data["datacenters"].set_index("dc_id")
    en, price, co2 = _source_data(data, solar_price)
    dt = float(data["meta"].hours_per_period.iloc[0])
    n_per = int(data["meta"].periods.iloc[0])
    T = range(n_per)
    load = power_profile(result)
    D = sorted({d for (d, t) in load})
    if not D:
        raise InfeasibleError("M7 storage: the M3 result contains no power consumption.")
    scale = n_per * dt / 24.0                                   # daily costs, scaled to the horizon
    theta = float(params.renewable_share or 0.0)
    gmax = {d: dcs.at[d, "pue"] * dcs.at[d, "power_cap_kw"] for d in D}
    sol = {(d, t): dcs.at[d, "solar_cap_kw"] * en.at[t, "solar_profile"] for d in D for t in T}
    sources = list(price[0])

    remaining = None                                            # money left for batteries
    spent_on_servers = 0.0
    if params.invest_budget is not None:
        if result.get("m1"):
            spent_on_servers = float(result["m1"].get("investment", 0.0))
        remaining = max(params.invest_budget - spent_on_servers, 0.0)

    def build(storage):
        m = new_model("M7_storage" if storage else "M7_reference", params)
        m.Params.MIPGap = 1e-6                            # tiny model: solve it exactly
        u = {d: m.addVar(vtype=GRB.BINARY, name=f"u_{d}") for d in D}
        E = {d: m.addVar(lb=0.0, name=f"E_{d}") for d in D}
        c = {(d, t): m.addVar(lb=0.0, name=f"c_{d}_{t}") for d in D for t in T}
        q = {(d, t): m.addVar(lb=0.0, name=f"q_{d}_{t}") for d in D for t in T}
        soc = {(d, t): m.addVar(lb=0.0, name=f"soc_{d}_{t}") for d in D for t in T}
        y = {}
        for d in D:
            for t in T:
                ub = dict(solar=sol[d, t], grid=gmax[d], green=gmax[d], diesel=DIESEL_SHARE * gmax[d])
                for g in sources:
                    y[g, d, t] = m.addVar(lb=0.0, ub=ub[g], name=f"{g}_{d}_{t}")
        short = {t: m.addVar(lb=0.0, name=f"short_{t}") for t in T}      # renewable quota shortfall

        m.setObjective(
            gp.quicksum(dt * price[t][g] * y[g, d, t] for (g, d, t) in y)
            + gp.quicksum(dt * wear_cost * q[d, t] for d in D for t in T)
            + gp.quicksum(cost_per_kwh_day * scale * E[d] + fixed_cost_day * scale * u[d] for d in D)
            + gp.quicksum(dt * QUOTA_PENALTY * short[t] for t in T), GRB.MINIMIZE)

        for d in D:
            m.addConstr(E[d] <= (e_max if storage else 0.0) * u[d])                                # (6)
            m.addConstr(E[d] >= e_min * u[d])
            for t in T:
                m.addConstr(load.get((d, t), 0.0) + c[d, t]
                            == gp.quicksum(y[g, d, t] for g in sources) + q[d, t])                 # (1)
                if "green" in sources:
                    m.addConstr(y["grid", d, t] + y["green", d, t] <= gmax[d])                     # (2)
                prev = soc[d, t - 1] if t > 0 else soc_init * E[d]
                m.addConstr(soc[d, t] == prev + dt * eta * c[d, t] - dt / eta * q[d, t])           # (3)
                m.addConstr(soc[d, t] <= E[d])                                                     # (4)
                m.addConstr(soc[d, t] >= (1 - dod) * E[d])
                m.addConstr(c[d, t] <= c_rate * E[d])                                              # (5)
                m.addConstr(q[d, t] <= c_rate * E[d])
            m.addConstr(soc[d, n_per - 1] >= soc_init * E[d])                                      # (4)
        if budget_kwh is not None:
            m.addConstr(gp.quicksum(E.values()) <= budget_kwh)                                     # (7)
        if remaining is not None:                                                                  # (8)
            m.addConstr(gp.quicksum(price_per_kwh * E[d] + install_price * u[d] for d in D) <= remaining)
        for t in T:                                                                                # (9)
            green = gp.quicksum(y[g, d, t] for g in sources if g in RENEWABLE for d in D)
            total = gp.quicksum(y[g, d, t] for g in sources for d in D)
            m.addConstr(green + short[t] >= theta * total)
        optimize(m, "M7 storage")
        return m, u, E, c, q, soc, y, short

    def totals(y, q, short, d=None):
        keys = [k for k in y if d is None or k[1] == d]
        return dict(
            energy=sum(dt * price[t][g] * y[g, dd, t].X for (g, dd, t) in keys),
            wear=sum(dt * wear_cost * q[dd, t].X for (dd, t) in q if d is None or dd == d),
            co2=sum(dt * co2[t][g] * y[g, dd, t].X for (g, dd, t) in keys),
            solar=sum(dt * y[g, dd, t].X for (g, dd, t) in keys if g == "solar"),
            short=sum(dt * v.X for v in short.values()))

    ref, _, _, _, q0, _, y0, short0 = build(False)     # reference (keep `ref` alive to read its values)
    m, u, E, c, q, soc, y, short = build(True)
    before, after = totals(y0, q0, short0), totals(y, q, short)
    battery_cost = sum(scale * (cost_per_kwh_day * E[d].X + fixed_cost_day * (E[d].X > 1e-6)) for d in D)
    cost_before = before["energy"]
    cost_after = after["energy"] + after["wear"] + battery_cost

    rows = []
    for d in D:
        cap = E[d].X
        installed = int(cap > 1e-6)
        b0, b1 = totals(y0, q0, short0, d), totals(y, q, short, d)
        rows.append(dict(dc_id=d, installed=installed, capacity_kwh=round(cap, 2),
                         max_power_kw=round(c_rate * cap, 2),
                         energy_shifted_kwh=round(sum(dt * q[d, t].X for t in T), 2),
                         investment=round(price_per_kwh * cap + install_price * installed, 2),
                         cost_before=round(b0["energy"], 2),
                         cost_after=round(b1["energy"] + b1["wear"]
                                          + scale * (cost_per_kwh_day * cap + fixed_cost_day * installed), 2)))
    sizing = pd.DataFrame(rows)

    def r3(v):
        return round(float(v), 3) + 0.0

    sched = pd.DataFrame([dict(dc_id=d, period=t, load_kw=r3(load.get((d, t), 0.0)),
                               solar_kw=r3(y["solar", d, t].X), grid_kw=r3(y["grid", d, t].X),
                               green_kw=r3(y["green", d, t].X) if "green" in sources else 0.0,
                               diesel_kw=r3(y["diesel", d, t].X), charge_kw=r3(c[d, t].X),
                               discharge_kw=r3(q[d, t].X), stored_kwh=r3(soc[d, t].X),
                               grid_price=price[t]["grid"]) for d in D for t in T])

    investment = float(sum(price_per_kwh * E[d].X + install_price * (E[d].X > 1e-6) for d in D))
    # money saved per day on energy and wear, before paying for the battery itself
    operating_saving = (before["energy"] - after["energy"] - after["wear"]) / scale
    kpis = dict(cost_before=round(cost_before, 2), cost_after=round(cost_after, 2),
                saving=round(cost_before - cost_after, 2),
                saving_pct=round(100 * (cost_before - cost_after) / cost_before, 1) if cost_before > 0 else 0.0,
                battery_cost=round(battery_cost, 2), total_capacity_kwh=round(sum(E[d].X for d in D), 2),
                installed_dcs=int(sizing.installed.sum()),
                co2_before_kg=round(before["co2"], 1), co2_after_kg=round(after["co2"], 1),
                solar_used_before_kwh=round(before["solar"], 1), solar_used_after_kwh=round(after["solar"], 1),
                investment=round(investment, 2), server_investment=round(spent_on_servers, 2),
                budget_left=None if remaining is None else round(max(remaining - investment, 0.0), 2),
                payback_days=(round(investment / operating_saving, 0)
                              if investment > 0 and operating_saving > 1e-9 else None),
                quota_shortfall_before_kwh=round(before["short"], 2),
                quota_shortfall_after_kwh=round(after["short"], 2))
    kpis = {k: v if v is None or isinstance(v, int) else float(v) for k, v in kpis.items()}
    n_cons = len(D) * (2 + (5 + ("green" in sources)) * n_per + 1) + n_per \
        + (budget_kwh is not None) + (remaining is not None)
    return dict(sizing=sizing, schedule=sched, kpis=kpis, objective=m.ObjVal,
                n_vars=len(u) + len(E) + len(c) + len(q) + len(soc) + len(y) + len(short), n_constrs=n_cons)


def storage_tradeoff(data, result, params, budgets=(0.0, 10.0, 20.0, 40.0, 80.0), **kw):
    """Saving as a function of the total storage budget (kWh): shows the diminishing returns."""
    import pandas as pd
    rows = []
    for b in budgets:
        r = solve_m7(data, result, params, budget_kwh=b, **kw)["kpis"]
        rows.append(dict(budget_kwh=b, capacity_kwh=r["total_capacity_kwh"], saving=r["saving"],
                         saving_pct=r["saving_pct"], co2_after_kg=r["co2_after_kg"]))
    return pd.DataFrame(rows)
