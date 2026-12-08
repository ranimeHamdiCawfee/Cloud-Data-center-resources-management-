# Cloud / Data Center Resource Management (RO project, Python + Gurobi)

Seven optimisation modules sharing one dataset (M1–M3 form the main chain):

| Module | Class | File | Role |
|---|---|---|---|
| M1 Placement | PLNE (binary) | `models/m1_placement.py` | choose servers and place replicas (geo-redundancy, data residency, anti-affinity, budget) |
| M2 Autoscaling | PLM (binary + continuous) | `models/m2_autoscaling.py` | per-period ON/OFF schedule, start-up costs, minimum up time, DC power cap, load split |
| M3 Routing & energy | PL (continuous) | `models/m3_routing_energy.py` | route region demand to DCs (latency SLA, bandwidth), energy mix (grid / solar / green contract / diesel), renewable quota |
| M4 Resilience | PLM | `models/m4_resilience.py` | primary/backup assignment and capacity after a single DC failure |
| M5 Maintenance | PLM | `models/m5_maintenance.py` | schedule maintenance windows while preserving capacity |
| M6 Migration | PLNE | `models/m6_migration.py` | adapt M1 placement to changed data, minimise new servers and migration costs |
| M7 Storage | PLM | `models/m7_storage.py` | size batteries and schedule charging using M3 power profiles |


Chain (`core/pipeline.py`): M1 -> M2 -> M3. M1 reserves `headroom x peak` capacity per service, M2 switches the
selected servers on/off per period, M3 routes traffic on the servers that are ON. Feedback loop: if M3 leaves demand
unserved, M2 is re-solved with targeted extra demand for service/period pairs whose capacity can be improved
(at least 10 % of their original demand). The best run is retained, with at most two retries by default.
A data center can serve a service only if it hosts a replica of it on a server that is ON.

M4 and M5 read M1, M6 reads M1 and scenario overrides, and M7 reads M3. The extensions run independently from the main chain. See [M4–M6](docs/NEW_MODULES.md) and [M7](docs/MODULE_M7.md).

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
python run_demo.py                  # generate small dataset in memory, run base + 7 scenarios
python run_demo.py --data data/sample --no-scenarios
python tests/test_smoke.py          # smoke and scenario tests
python -m pytest -q                # all model, data and visualisation tests
python validation_extensions.py    # M4–M7 sample experiments
python -m streamlit run app.py      # graphical application
```
Results: KPI table printed, all successful scenario tables exported to `outputs/results.xlsx` (numbered sheets
avoid name collisions). The smoke test announces its backend; the SciPy shim is for testing only, not a substitute
for the required Gurobi demonstration. The demo does not overwrite the team-owned sample CSV files.

## Data (dynamic loading, nothing hard-coded)
`core/data_loader.py` loads a folder of CSV files, an Excel workbook (one sheet per table) or a JSON file, and
`validate()` returns readable error messages (use them in the UI). Tables: datacenters, servers, services,
conflicts, regions, demand, links, energy, meta. `core/generator.py` creates seeded sample data
(`size="small"`: 12 periods of 2 h; `"medium"`: 24 hourly periods). Demand is in vCPU-equivalents.

## Scenarios (`data/scenarios.json`)
Seven predefined experiments use the same base data:

| Scenario | Change | Placement |
|---|---|---|
| Evening peak | demand ×1.5, 16:00–24:00 | Replanned |
| Sfax outage (fixed) | SFX unavailable | Fixed |
| Sfax outage (replanned) | SFX unavailable | Replanned |
| Energy price shock | grid price ×1.4; adjust green tariff floor | Replanned |
| Demand growth | demand ×1.6 | Fixed |
| Green policy | minimum renewable share 50% (soft target) | Replanned |
| Server failures | 10% of all servers, seed 3 | Fixed |

Keys: `demand_mult`, `demand_window` (inclusive period indices) or `demand_hours` (half-open interval
of hours, selects period midpoints, e.g. [16, 24]), `grid_price_mult`, `disable_dcs`, `failure_rate` + `seed`,
`capex_budget_mult` (relative to base capex, requires replan=true), `renewable_share`, `replan`
(false = keep the base placement). A budget below the true minimum feasible budget B* is infeasible;
the base placement optimises capex plus latency and licence terms, so its capex need not equal B*.

Each scenario copies the data and parameters independently. Invalid overrides appear as an invalid status;
infeasible scenarios have no computed KPIs and do not block the next scenario.
The existing UI contract labels a returned solution "optimal"; this is not a certificate of global optimality
for the entire sequential pipeline, especially under time limits.

## Model sizes (measured, base instance)
small: M1 250 vars, M2 756 vars / 792 constraints, M3 about 770 vars per period.
medium: M2 1224 vars / 1152 constraints. Bigger datasets (more servers or services) can exceed the restricted
license: get the academic license.

## Known limitations / ideas
- M3 aggregates capacity per (service, DC), not per server.
- With fixed placement, capex of servers in a disabled DC still counts (sunk cost).
- M1 → M2 → M3 is a sequential decomposition, not a joint global optimum.
- The total_cost KPI sums capex, startup, M3 energy and unserved demand penalties; it is not the sum of all objective terms.
- The renewable quota and latency SLA are soft constraints with penalties.
- "Sfax" outage scenarios require the sample dataset's SFX ID; for other datasets, select relevant custom scenarios.
- Costs and power values are stylised; replace them with realistic data.
- Streamlit UI, Folium maps and Plotly charts are implemented in `pages/` and `viz/`; M4 uses aggregate peak demand and does not simulate service-specific routing during outages. M5 uses aggregate capacity and availability, independent of the M2 schedule. M7 uses fixed M3 load and a separate three-source energy model.

## Interface demonstration
Open the application, click Load sample dataset, then Run the models. See Placement, Autoscaling and Routing Energy for M1–M3 and pages Resilience, Maintenance, Migration and Storage for M4–M7. In Data, the equivalent input is the small sample (seed 7), or upload all CSVs from data/sample together. Re-run after loading different data.
