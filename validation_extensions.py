"""Depuis la racine du projet, lancer python validation_extensions.py."""
from pathlib import Path
import pandas as pd
import gurobipy as gp
from core.data_loader import load_dir
from core.pipeline import Params, run_chain
from core.scenarios import apply
from models.m4_resilience import solve_m4
from models.m5_maintenance import solve_m5
from models.m6_migration import solve_m6
from models.m7_storage import solve_m7

def main():
    root = Path(__file__).resolve().parent
    data = load_dir(root / "data/sample")
    params = Params()
    base = run_chain(data, params)
    changed, changed_params = apply(data, params, {"disable_dcs": ["SFX"]}, base["m1"]["capex"])
    cases = {
        "M4_parc_actif": solve_m4(data, base, params),
        "M4_avec_reserve": solve_m4(data, base, params, use_spare=True),
        "M5_maintenance": solve_m5(data, base, params),
        "M6_panne_Sfax": solve_m6(changed, base["m1"]["placement"], changed_params),
        "M7_batteries": solve_m7(data, base, params),
    }
    solver = f"Gurobi {gp.gurobi.version()}" if hasattr(gp, "gurobi") else "SciPy (solveur de test)"
    print(solver)
    path = root / "outputs" / "validation_extensions.xlsx"
    path.parent.mkdir(exist_ok=True)
    with pd.ExcelWriter(path) as writer:
        for case, result in cases.items():
            print(case, result["kpis"])
            pd.Series(result["kpis"], name="valeur").rename_axis("indicateur").to_excel(writer, sheet_name=case)
            for key, table in result.items():
                if isinstance(table, pd.DataFrame):
                    table.to_excel(writer, sheet_name=f"{case}_{key}", index=False)
        pd.DataFrame({"solveur": [solver], "donnees": ["data/sample"]}).to_excel(writer, sheet_name="Execution", index=False)
    print(path)

if __name__ == "__main__":
    main()
