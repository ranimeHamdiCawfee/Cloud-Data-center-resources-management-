"""CLI demo: generate (or load) data, run the chain and the scenarios, export an Excel report.

    python run_demo.py                      # small synthetic dataset, base + scenarios
    python run_demo.py --data data/sample   # load CSV files from a folder
"""
import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.data_loader import load_dir, validate
from core.generator import generate
from core.pipeline import Params, run_chain
from core.scenarios import load_scenarios, run_scenarios

ap = argparse.ArgumentParser()
ap.add_argument("--data", help="folder with CSV tables (default: generate)")
ap.add_argument("--size", default="small", choices=["small", "medium"])
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--out", default="outputs")
ap.add_argument("--no-scenarios", action="store_true")
args = ap.parse_args()

if args.data:
    data = load_dir(args.data)
else:
    data = generate(args.seed, args.size)
    # Keep the team-owned sample dataset unchanged; generated data stays in memory.
errs = validate(data)
if errs:
    sys.exit("Data problems:\n - " + "\n - ".join(errs))

params = Params()
os.makedirs(args.out, exist_ok=True)
if args.no_scenarios:
    r = run_chain(data, params, verbose=True)
    kpis, results = pd.DataFrame([dict(scenario="Base", **r["kpis"])]), {"Base": r}
else:
    kpis, results = run_scenarios(data, load_scenarios(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "scenarios.json")), params)

pd.set_option("display.width", 250, "display.max_columns", 30)
print(kpis.T.to_string())
with pd.ExcelWriter(os.path.join(args.out, "results.xlsx")) as xw:
    kpis.to_excel(xw, sheet_name="kpis", index=False)
    scenario_indices = {name: i for i, name in enumerate(kpis.scenario)}
    for name, r in results.items():
        short = f"{scenario_indices[name]:02d}_" + "".join(c if c not in '[]:*?/\\' else "_" for c in name)[:17]
        for tname, df in r["tables"].items():
            df.to_excel(xw, sheet_name=f"{short}_{tname}"[:31], index=False)
print("Saved", os.path.join(args.out, "results.xlsx"))
