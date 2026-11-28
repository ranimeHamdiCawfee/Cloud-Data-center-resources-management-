# File owners
Only the owner edits a file. Need a change in someone else's file? Ask the owner (or open a pull request they review).

| Person | Owns |
|---|---|
| 1 (M1 placement) | models/m1_placement.py, tests/test_m1.py, pages/2_Placement.py |
| 2 (M2 autoscaling) | models/m2_autoscaling.py, tests/test_m2.py, pages/3_Autoscaling.py |
| 3 (M3 routing and energy) | models/m3_routing_energy.py, models/common.py, pages/4_Routing_Energy.py, and ONLY the feedback loop in core/pipeline.py (tell the group first) |
| 4 (Data) | core/generator.py, core/data_loader.py, data/sample/, pages/1_Data.py, viz/export.py |
| 5 (Application) | app.py, pages/5_Scenarios.py, pages/6_Dashboard.py |
| 6 (Charts and maps) | viz/maps.py, viz/charts.py |
| 7 (Scenarios and report) | core/scenarios.py, data/scenarios.json, run_demo.py, the report, and the shared files: README.md, requirements.txt, .gitignore, OWNERS.md, tests/test_smoke.py |

Shared and sensitive: core/pipeline.py (the run_chain contract). Only Person 3 edits the feedback loop; nobody changes what run_chain returns without telling the whole group.

Shared files (README.md, requirements.txt, .gitignore, OWNERS.md, tests/test_smoke.py) belong to Person 7. Everybody else adds their own small section by pull request.
