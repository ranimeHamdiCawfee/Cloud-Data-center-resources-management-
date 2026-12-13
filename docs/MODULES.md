# Optimisation modules — M1 to M7

The decision-support application combines seven models on a common dataset. Each module addresses a distinct resource-management decision. The models are connected through shared data and results, rather than solved as a single global optimisation problem.

| Module | Decision | Formulation | Interface |
|---|---|---|---|
| M1 — Placement | Select servers and assign service replicas | PLNE | Placement |
| M2 — Autoscaling | Schedule server activation | PLM | Autoscaling |
| M3 — Routing and energy | Allocate traffic and energy sources | PL | Routing Energy |
| M4 — Resilience | Assign primary and backup data centers | PLM | Resilience |
| M5 — Maintenance | Schedule maintenance windows | PLM | Maintenance |
| M6 — Migration | Reassign replicas and select purchases | PLNE | Migration |
| M7 — Battery storage | Select and size batteries, schedule charge and discharge | PLM | Storage |

## M1 — Placement

- **Inputs:** server and service specifications, CPU/RAM, demand, allowed zones, anti-affinity rules, investment budget.
- **Decisions:** binary replica assignment, server selection and service presence in a data center.
- **Objective:** minimise placement cost while respecting replication, capacities, data residency, redundancy, anti-affinity and budget.
- **Output:** selected servers and service placement, used by M2, M4, M5 and M6.
- **Implementation:** [model](../models/m1_placement.py), [interface](../pages/2_Placement.py), [tests](../tests/test_m1.py).

## M2 — Autoscaling

- **Inputs:** placement, time-dependent demand, server characteristics, energy and activation parameters.
- **Decisions:** binary activation and transitions; continuous service loads and unmet demand.
- **Objective:** optimise operating and start-up costs while maintaining available capacity, minimum activation periods and power limits.
- **Output:** activation schedule and capacity available to M3.
- **Implementation:** [model](../models/m2_autoscaling.py), [interface](../pages/3_Autoscaling.py), [tests](../tests/test_m2.py).

## M3 — Routing and energy

- **Inputs:** links, time-dependent demand, active servers, service placement, energy prices and renewable quota.
- **Decisions:** continuous routing quantities and power drawn from the available sources.
- **Objective:** minimise routing and energy costs and penalise unmet demand and renewable quota shortfall, subject to link and server capacity, latency and source limits.
- **Output:** traffic allocation, energy consumption, costs, latency, CO₂ and renewable share; consumption feeds M7.
- **Implementation:** [model](../models/m3_routing_energy.py), [interface](../pages/4_Routing_Energy.py), [tests](../tests/test_m3.py).

## M4 — Resilience

- **Inputs:** regional peak demands, active data centers, capacities, latency and backup latency limit.
- **Decisions:** binary primary and backup assignments; continuous redirection and overload quantities.
- **Objective:** minimise weighted latency and penalise overload after each single failure (N−1), respecting distinct primary/backup and available links.
- **Output:** primary and backup data centers, utilisation and overload under each failure scenario.
- **Implementation:** [model](../models/m4_resilience.py), [interface](../pages/7_Resilience.py), [tests](../tests/test_m4_m5_m6.py).

## M5 — Maintenance

- **Inputs:** selected servers, time-dependent demand, maintenance duration, service availability requirements and labour/risk parameters.
- **Decisions:** binary start periods for each maintenance window and continuous peak capacity in maintenance.
- **Objective:** minimise labour and risk cost while maintaining sufficient capacity, service availability and simultaneous maintenance limits.
- **Output:** maintenance schedule, capacity margins; feasibility can be checked with M2 and M3 under the resulting unavailability.
- **Implementation:** [model](../models/m5_maintenance.py), [interface](../pages/8_Maintenance.py), [tests](../tests/test_m4_m5_m6.py).

## M6 — Migration

- **Inputs:** reference placement, scenario dataset, migration cost per replica and per GB, available assets and remaining investment budget.
- **Decisions:** binary target placement, server selection, service presence and migration indicators.
- **Objective:** minimise server and migration costs, subject to placement feasibility and investment limits.
- **Output:** migration plan, servers to purchase and investment expenditure. M2 and M3 can be recalculated on the resulting placement for M7.
- **Implementation:** [model](../models/m6_migration.py), [interface](../pages/9_Migration.py), [tests](../tests/test_m4_m5_m6.py).

## M7 — Battery storage

- **Inputs:** energy consumption from M3, solar/grid/green/diesel prices and capacities, renewable quota, battery efficiency, purchase prices and remaining investment budget.
- **Decisions:** binary battery installation; continuous capacity, charging, discharging, state of charge and energy-source allocation.
- **Objective:** minimise energy, amortised battery and wear costs while penalising renewable quota shortfall.
- **Output:** battery capacity and operating schedule by data center, costs and emissions, compared with an optimised no-battery reference.
- **Implementation:** [model](../models/m7_storage.py), [interface](../pages/10_Storage.py), [tests](../tests/test_m7_storage.py).

## Integration and verification

M1–M3 form the operational computation chain (`core/pipeline.py`); M4–M7 use the relevant outputs and scenario data to answer their own decisions. M7 shares the investment budget with M1 and M6. Run each analysis through its own application page as needed. This is a sequential architecture and is not a claim of a joint optimum.

[Full report (PDF)](Rapport_Cloud_Data_Center_RT3.pdf) · [Editable report (Word)](Rapport_Cloud_Data_Center_RT3.docx)

Run the full tests using `python -m pytest -q tests/`. The code and report specify mathematical constraints and limitations in detail. Numerical results depend on data, parameters and solver; the test substitute does not replace Gurobi validation.
