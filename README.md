# Cloud / Data Center Resource Management (RO project, Python + Gurobi)

Decision-support suite for a cloud provider with several data centers, anywhere in the world.
It ships with six region profiles (Tunisia, France, Germany, Morocco, United States, multi-country Europe) and lets you
describe your own area; the default sample is the Tunisian one (Tunis, Sousse, Sfax, Gabes).
Seven optimisation modules share one dataset and are used from one Streamlit application.

| Module | Type | File | Question |
|---|---|---|---|
| M1 Placement | PLNE (binary) | `models/m1_placement.py` | Which servers do we buy and on which servers does each service replica run? (geo-redundancy, data residency, anti-affinity, capex budget) |
| M2 Autoscaling | PLM (binary + continuous) | `models/m2_autoscaling.py` | Which servers are ON in each period? (start-up costs, minimum up time, power cap, load split) |
| M3 Routing and energy | PL (continuous) | `models/m3_routing_energy.py` | Where does each region send its traffic, and which energy sources feed each data center? (latency SLA, bandwidth, renewable quota) |
| M4 Resilience | PLM | `models/m4_resilience.py` | Which backup data center for each region, so that no data center is overloaded after one failure (N-1)? |
| M5 Maintenance | PLM | `models/m5_maintenance.py` | When is each server taken out of service, keeping enough capacity? |
| M6 Migration | PLNE (binary) | `models/m6_migration.py` | After a change (more demand, a data center down), which replicas do we move and which servers do we buy? |
| M7 Battery storage | PLM | `models/m7_storage.py` | Is a battery worth installing in each data center, how big, and when does it charge and discharge? |

Full documentation: [M1–M7](docs/MODULES.md), [project report (PDF)](docs/Rapport_Cloud_Data_Center_RT3.pdf) and [editable report](docs/Rapport_Cloud_Data_Center_RT3.docx).

## How the modules are connected
```
data (CSV / Excel / JSON)
   |
   v
M1 placement --> M2 autoscaling --> M3 routing and energy
   |                  ^                    |
   |                  |  feedback loop     |  if demand stays unserved,
   |                  +--------------------+  M2 is re-solved with a 10 % larger margin
   |                                       |
   +--> M4 resilience   (servers chosen by M1, peak demand per region)
   +--> M5 maintenance  (servers and services of M1, demand per period)
   +--> M6 migration    (placement of M1 and a changed dataset from a scenario)
                                           +--> M7 battery storage (power consumed, from M3)
```
- The chain M1 -> M2 -> M3 is in `core/pipeline.py` (`run_chain`). M1 reserves `headroom x peak` capacity per service,
  M2 switches the selected servers on or off in each period, M3 routes the traffic on the servers that are ON.
  A data center can serve a service only if it hosts a replica of it on a server that is ON.
- M4 and M5 analyse the base chain. M6 proposes a scenario placement; M7 can use it by recomputing M2–M3 on that placement, with M1 and M6 purchases deducted from the shared budget. This is sequential, not joint optimization.
- Scenarios (`core/scenarios.py`) change the data or the parameters and re-run the chain. M6 turns any scenario
  into a migration plan.

## Investment, energy and operational checks
- **Investment budget** (Placement page): money to buy servers (M1, M6), then batteries (M7). Server price = optional
  `servers.purchase_price`, else `fixed_cost x 1825 days` (assumption); `owned = 1` means already paid.
- **M7** uses purchase prices and the same sources and renewable quota as M3; the no-battery reference is optimised.
- **M5 check**: the Maintenance page re-runs M2 and M3 with the maintained servers unavailable.
- The network may be incomplete; the data tables can be edited on the Data page.
- Tests of these features: `tests/test_improvements.py`.

## Application (Streamlit)
```
streamlit run app.py
```
Open the address shown in the terminal (usually http://localhost:8501). Start with the **Data** page
(choose a region or load your own files), then click **Run the models** on the home page.
The **Light mode / Dark mode** button at the top of the sidebar switches the look of the whole app.

| Page | What it shows |
|---|---|
| app (home) | Choose the region, run the operational chain M1–M3, main KPIs |
| 1 Data | Choose a region or build a custom area, load CSV / Excel / JSON, validation messages, tables, map |
| 2 Placement (M1) | Parameters, KPIs, map, service x server matrix, budget analysis |
| 3 Autoscaling (M2) | ON/OFF schedule of the servers, load and cost per period |
| 4 Routing Energy (M3) | Traffic flows, latency, energy mix, CO2 |
| 5 Scenarios | Run predefined scenarios or create your own, compare the KPIs with the Base case |
| 6 Dashboard | All KPIs and charts of the last run, result tables |
| 7 Resilience (M4) | Primary and backup data center of each region, utilisation after each failure |
| 8 Maintenance (M5) | Maintenance calendar, demand and available capacity |
| 9 Migration (M6) | Replicas to move and servers to buy for a scenario, moving or buying trade-off |
| 10 Storage (M7) | Battery size per data center, daily schedule, saving as a function of the budget |

The pages share their data through `st.session_state` (keys `data`, `params`, `result`). Common code (page setup,
loading, running the models) is in `ui_common.py`.

## Install and run
```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_demo.py                 # generate the small dataset, run Base + 7 scenarios, print the KPIs
python run_demo.py --data data/sample --no-scenarios
streamlit run app.py
```
Results are exported to `outputs/results.xlsx` (KPI table and all result tables).

**Gurobi license.** `pip install gurobipy` gives a restricted license (2000 variables and 2000 constraints). It is
enough for the small and medium sample datasets, but larger datasets need the free academic license
(university e-mail, then `grbgetkey`). Each member needs his own license file. Never commit `gurobi.lic`.

## Tests
```
python tests/test_smoke.py                   # whole chain on the generated dataset
python -m pytest -q tests/                   # all tests
python -m pytest -q tests/test_m4_m5_m6.py   # M4, M5, M6
python -m pytest -q tests/test_m7_storage.py # M7
```
Each module has examples solved by hand (known optimum), tests of the infeasible cases and checks of every
constraint on the generated dataset. Without Gurobi the tests use a scipy-based substitute (`tests/gp_shim.py`);
the official results must come from real Gurobi.

## Data (loaded dynamically, nothing hard-coded)
`core/data_loader.py` loads a folder of CSV files, an Excel workbook (one sheet per table) or a JSON file, and
`validate()` returns readable error messages (shown in the Data page).
Tables: `datacenters`, `servers`, `services`, `conflicts`, `regions`, `demand`, `links`, `energy`, `meta`.
`core/generator.py` creates seeded sample data (`size="small"`: 12 periods of 2 h, `"medium"`: 24 hourly periods).
Demand is in vCPU-equivalents. The sample dataset is in `data/sample/`.

### Regions and data residency
`core/regions.py` holds the region profiles: data center sites, demand regions (with a traffic weight), the carbon
intensity of the local grid. `generate(seed, size, region="france")` builds a complete dataset for any of them, and
`regions.custom_profile(sites, demand_regions)` builds one from two plain tables (this is what the **Custom area**
form of the Data page does). The number of regions, data centers and countries is not fixed anywhere.

Residency is a free **zone** label on each data center (a country code, a legal area...) and a list of allowed zones
on each service (`allowed_zones`, separated by `|`; `*` or empty = no restriction), see `core/zones.py`.
With `residency="preset"` the regulated service (Banking-API) stays in the profile's regulated zones (for example
`FR|DE` in the Europe profile); with `residency="none"` nothing is restricted. Older datasets using `N|S` zones or a
`governorate` column still load (the column is renamed to `region_name` on load).

## Scenarios (`data/scenarios.json`)
Keys: `demand_mult`, `demand_window` (first and last period), `grid_price_mult`, `disable_dcs`,
`failure_rate` + `seed`, `capex_budget_mult`, `renewable_share`, `replan` (false = keep the base placement).
Predefined scenarios: traffic peak, outage of the largest data center (`"@largest"`, fixed placement and re-planned;
works on any region), energy price shock,
demand growth, green policy, server failures. The Scenarios page also builds your own scenario from a form.
An infeasible scenario is shown as an error row, not as a crash.

Notes: M1 already minimises capex, so any capex budget below the base cost is infeasible by construction.
Whole-day demand multipliers of about 1.3 and more are infeasible for M1 (and M6) on the sample dataset: the large
replicas only fit on the big servers. Add servers to `data/sample/servers.csv` to study bigger changes.

## Model sizes (sample dataset, small)
| Module | Variables | Constraints |
|---|---|---|
| M1 | 250 | 525 |
| M2 | 756 | 792 |
| M3 | about 770 per period | |
| M4 | 496 | 448 |
| M5 | 89 | 200 |
| M6 | about 325 (largest DC down) | |
| M7 | 222 | 189 |

All of them are below the restricted license limit. Medium dataset: M2 has 1224 variables and 1152 constraints.

## Project layout
```
app.py, ui_common.py        Streamlit home page and shared page helpers
pages/                      one file per page (1_Data ... 10_Storage)
models/                     m1 ... m7 and common.py (model creation, solve, errors)
core/                       generator, data_loader, pipeline (run_chain, KPIs), scenarios
viz/                        charts, maps, export
data/                       sample dataset and scenarios.json
tests/                      tests of every module
docs/                       module documentation and project report
run_demo.py                 command-line demo
PROJECT_STRUCTURE.md        technical component map
```


## Team workflow
- Technical component map: see `PROJECT_STRUCTURE.md`. Coordinate changes with the team.
- Work on your own branch (`git checkout -b feature/module-name`), open a pull request into `main`, one other member reviews.
- `main` must always run: `python run_demo.py` and `python tests/test_smoke.py` before every merge.
- Never commit `gurobi.lic` or `outputs/`.

## Known limitations and ideas
- M3 aggregates capacity per (service, DC), not per server.
- Capex of servers in a disabled DC still counts (sunk cost).
- M4 works with the peak demand of each region and the total capacity of a data center (aggregated, not per service);
  residency rules are not applied to the backup choice.
- M5 uses one maintenance window per server and a stylised labour and risk cost.
- M6 prices a migration with a fixed cost plus a cost per GB of memory; the transfer time is not modelled.
- M7 uses stylised battery prices and a fixed efficiency; the battery of one data center cannot feed another one.
- Costs, power values and prices are stylised: replace them with realistic data.
- Ideas: failover paths in the network, several days in M7, demand uncertainty (stochastic or robust versions).

### Updating results
After the initial solve, changing model inputs on the same page triggers a new solve. New datasets and base-chain runs clear dependent analyses; M4–M7 analyses must be launched again when needed, so no old results are displayed as current. M6 records actual purchase prices (not daily amortisation); M7 uses the last successful migration scenario if present, and displays the cumulative investment.
