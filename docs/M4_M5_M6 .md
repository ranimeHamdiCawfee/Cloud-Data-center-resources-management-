# Extra modules M4, M5, M6

The project now has 6 optimisation modules. M1, M2, M3 are unchanged. The new ones only READ the results
of the chain (`run_chain`), so nothing existing is modified.

| Module | Question | Type | File | Page |
|---|---|---|---|---|
| M4 Resilience | If one data center fails, where does each region go? | PLM (binary + continuous) | `models/m4_resilience.py` | `pages/7_Resilience.py` |
| M5 Maintenance | When is each server taken out of service? | PLM (binary + continuous) | `models/m5_maintenance.py` | `pages/8_Maintenance.py` |
| M6 Migration | After a change, which replicas move and which servers do we buy? | PLNE (all binary) | `models/m6_migration.py` | `pages/9_Migration.py` |

All three together with M1 (PLNE), M2 (PLM) and M3 (PL) cover the three classes asked in the brief.

## How they connect to the chain
```
data -> M1 placement -> M2 autoscaling -> M3 routing & energy
          |  \                \
          |   \-> M4 resilience  (uses the servers chosen by M1 and the peak demand per region)
          |   \-> M5 maintenance (uses the servers and services of M1, demand per period, energy hours)
          \----> M6 migration    (uses the placement of M1 and a changed dataset from a scenario)
```
- M6 reuses `core/scenarios.apply`, so every scenario of `data/scenarios.json` (and the custom scenarios
  created on the Scenarios page) can be turned into a migration plan.
- Each page starts from `st.session_state.result` (the last run of M1-M3). If there is no result, the page
  offers a "Run the models" button.

## M4 Resilience (what to put in the report)
- Sets: R regions, D active data centers. Data: peak demand per region, latency, capacity of a data center
  = rho x CPU of its servers selected by M1.
- Variables: `p[r,d]` primary, `b[r,d]` backup (binary), `w[r,f,d]` region r is redirected from f to d
  (continuous, linearises `p[r,f] * b[r,d]`), `o[f,d]` overload (continuous).
- Objective: latency to the primary + beta x latency to the backup + penalty x overload.
- Constraints (numbered (1) to (7) in the file header): one primary, one backup, backup different from primary,
  latency limit to the backup, redirection, capacity in normal operation, capacity after each single failure.
- Sample data: 496 variables, 448 constraints. With only the M1 servers the plan does NOT survive the loss of
  Tunis (Sousse reaches 120 % utilisation). Counting the spare servers it does (worst case 99.8 %).

## M5 Maintenance (what to put in the report)
- Every server selected by M1 is maintained once, for L consecutive periods (4 hours by default).
- Variables: `g[s,t]` start of the window (binary), `y[s,t]` = sum of `g` over the window (expression),
  `Delta` largest CPU capacity in maintenance at the same time (continuous).
- Objective: labour cost (more expensive at night, 22:00-06:00) + risk (CPU in maintenance x relative demand)
  + spread x Delta.
- Constraints (1) to (5): one window per server, capacity >= safety x demand, each service keeps its servers
  available, at most N servers per data center in maintenance, definition of Delta.
- Sample data: 89 variables, 200 constraints, 8 servers, capacity margin never below 29 %.

## M6 Migration (what to put in the report)
- Same constraints as M1 (replication, CPU, RAM, geo-redundancy, residency, anti-affinity) on a changed dataset.
- Servers already used by the old placement are free. New servers cost their fixed cost.
  A replica installed on a server where it was not before costs `mig_fixed + mig_per_gb x RAM`.
- Variables: `x`, `z`, `w`, `y` all binary (`y[a,s] >= x[a,s] - x0[a,s]` counts the new installations).
- Sample data, Sfax down: 8 of 25 replicas move, 3 servers are bought (82), total extra cost 94.8.
  Demand x1.2: 9 moves, 2 servers (60), total 71.7.
- `migration_tradeoff()` solves the model for several migration prices: when moving is expensive, the model
  buys servers instead. A good graph for the analysis section.
- Limit: demand x1.3 or more over the whole day is infeasible, exactly like M1 (the large replicas of Video-Streaming,
  Web-Frontend, ML-Inference and Analytics-Batch only fit on the 8 big servers). Add big servers to
  `data/sample/servers.csv` to study larger changes.

The numbers above were measured with the scipy test solver. Run again with Gurobi before copying them
into the report: the value of the objective is the same, but the chosen solution can differ when several are equally good.

## Tests
```
python -m pytest -q tests/test_m4_m5_m6.py
```
11 tests: for each module a small example solved by hand (M4: optimum 16, or 116 when capacity is too small;
M5: the two windows must be periods 0 and 2; M6: new server 10 + migration 0.9 = 10.9), the infeasible cases,
and checks on the generated dataset (M6 gives 0 moves on the unchanged dataset, as M1 does).
