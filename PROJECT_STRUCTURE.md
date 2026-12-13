# Project structure

The repository is organised by technical responsibility. This map describes the software architecture, not individual authorship.

| Component | Model | Page | Tests |
|---|---|---|---|
| M1 — Placement | `models/m1_placement.py` | `pages/2_Placement.py` | `tests/test_m1.py` |
| M2 — Autoscaling | `models/m2_autoscaling.py` | `pages/3_Autoscaling.py` | `tests/test_m2.py` |
| M3 — Routing and energy | `models/m3_routing_energy.py` | `pages/4_Routing_Energy.py` | `tests/test_m3.py` |
| M4 — Resilience | `models/m4_resilience.py` | `pages/7_Resilience.py` | `tests/test_m4_m5_m6.py` |
| M5 — Maintenance | `models/m5_maintenance.py` | `pages/8_Maintenance.py` | `tests/test_m4_m5_m6.py` |
| M6 — Migration | `models/m6_migration.py` | `pages/9_Migration.py` | `tests/test_m4_m5_m6.py` |
| M7 — Storage | `models/m7_storage.py` | `pages/10_Storage.py` | `tests/test_m7_storage.py` |

## Shared components

- Data and regional configuration: `core/`, `data/`, `pages/1_Data.py`.
- Integration and scenarios: `core/pipeline.py`, `core/scenarios.py`, `run_demo.py`.
- Interface, dashboard, visualisation and export: `app.py`, `ui_*.py`, `pages/5_Scenarios.py`, `pages/6_Dashboard.py`, `viz/`.
- Validation: `tests/`.
- Report and model documentation: `docs/`.

Maintain the interfaces between components, review changes together, and run the relevant tests before merging. Preserve contributor attribution in the Git history and coordinate changes to shared interfaces with the team.
