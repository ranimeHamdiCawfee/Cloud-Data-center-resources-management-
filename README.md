# Cloud / Data Center Resource Management (RO project, Python + Gurobi)

Three interconnected optimisation modules sharing one dataset:

| Module | Class | File | Role |
|---|---|---|---|
| M1 Placement | PLNE (binary) | `models/m1_placement.py` | choose servers and place replicas (geo-redundancy, data residency, anti-affinity, budget) |
| M2 Autoscaling | PLM (binary + continuous) | `models/m2_autoscaling.py` | hourly ON/OFF schedule, start-up costs, minimum up time, DC power cap, load split |
| M3 Routing & energy | PL (continuous) | `models/m3_routing_energy.py` | route region demand to DCs (latency SLA, bandwidth), energy mix (grid / solar / green contract / diesel), renewable quota |

Chain (`core/pipeline.py`): M1 -> M2 -> M3. M1 reserves `headroom x peak` capacity per service, M2 switches the
selected servers on/off per period, M3 routes traffic on the servers that are ON. Feedback loop: if M3 leaves demand
unserved, M2 is re-solved with a 10 % larger demand margin (stops as soon as it no longer helps).
A data center can serve a service only if it hosts a replica of it on a server that is ON.

## Team
| # | Name | Role |
|---|---|---|
| 1 | Baha Zouabi | M1 placement model and page |
| 2 | Khadija Ben Taleb | M2 autoscaling model and page |
| 3 | Lina Cherif| M3 routing and energy model and page |
| 4 | Ons Najjar | Data, loader, export |
| 5 | Ranim Hamdi| Application (layout, Scenarios, Dashboard) |
| 6 | Yosr Dhouibi | Charts and maps |
| 7 | Feriel Ferah | Scenarios, report, shared files |

Project for the RO course, deadline 12 December 2026.

## Team workflow
- Owners of each file: see `OWNERS.md`. Only the owner edits a file.
- Work on your own branch (`git checkout -b person3-m3`), open a pull request into `main`, one other member reviews.
- `main` must always run: `python run_demo.py` and `python tests/test_smoke.py` before every merge.
- NEVER commit `gurobi.lic` or `outputs/`.

## Install and run
```
pip install -r requirements.txt
# Gurobi: pip install gurobipy gives a RESTRICTED license (2000 vars / 2000 constraints).
# Each member should request the free academic license (university e-mail) and run `grbgetkey`.
python run_demo.py                  # generate small dataset -> data/sample, run base + 7 scenarios
python run_demo.py --data data/sample --no-scenarios
python tests/test_smoke.py          # smoke tests
```
Results: KPI table printed, all tables exported to `outputs/results.xlsx`.

## Data (dynamic loading, nothing hard-coded)
`core/data_loader.py` loads a folder of CSV files, an Excel workbook (one sheet per table) or a JSON file, and
`validate()` returns readable error messages (use them in the UI). Tables: datacenters, servers, services,
conflicts, regions, demand, links, energy, meta. `core/generator.py` creates seeded sample data
(`size="small"`: 12 periods of 2 h; `"medium"`: 24 hourly periods). Demand is in vCPU-equivalents.

## Scenarios (`data/scenarios.json`)
Keys: `demand_mult`, `demand_window`, `grid_price_mult`, `disable_dcs`, `failure_rate` + `seed`,
`capex_budget_mult` (relative to base capex; note that M1 already minimises capex, so any budget below the base
cost is infeasible by construction), `renewable_share`, `replan` (false = keep the base placement).

## Model sizes (measured, base instance)
small: M1 250 vars, M2 756 vars / 792 constraints, M3 about 770 vars per period.
medium: M2 1224 vars / 1152 constraints. Bigger datasets (more servers or services) can exceed the restricted
license: get the academic license.

## Known limitations / ideas
- M3 aggregates capacity per (service, DC), not per server.
- Capex of servers in a disabled DC still counts (sunk cost).
- Costs and power values are stylised; replace them with realistic data.
- Not yet implemented: Streamlit UI, Folium maps, Plotly charts (planned in `viz/` and `pages/`), optional M4 failover paths.
