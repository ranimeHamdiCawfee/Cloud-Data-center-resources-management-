"""Tests of the data editing helpers (no Streamlit needed). Run: python -m pytest -q tests/test_ui_edit.py"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

import pandas as pd

from core.data_loader import load_excel
from core.generator import generate
from core.pipeline import Params, run_chain
from ui_edit import apply_edits, to_excel_bytes


def edited_copy(data):
    return {k: v.copy() for k, v in data.items()}


def test_valid_edit_changes_the_result():
    data = generate(7, "small")
    ed = edited_copy(data)
    ed["energy"].loc[ed["energy"].period == 10, "grid_price"] = 0.9          # expensive evening
    new, errors = apply_edits(data, ed)
    assert errors == [] and new["energy"].grid_price.max() == 0.9
    assert run_chain(new, Params())["kpis"]["energy_cost"] > run_chain(data, Params())["kpis"]["energy_cost"]


def test_added_server_row_and_integer_types_kept():
    data = generate(7, "small")
    ed = edited_copy(data)
    row = ed["servers"].iloc[0].copy()
    row["server_id"] = "TUN-99"
    ed["servers"] = pd.concat([ed["servers"], row.to_frame().T.astype(ed["servers"].dtypes.to_dict())])
    new, errors = apply_edits(data, ed)
    assert errors == [] and "TUN-99" in set(new["servers"].server_id)
    assert pd.api.types.is_integer_dtype(new["servers"].cpu)
    assert len(run_chain(new, Params())["tables"]["placement"]) > 0


def test_blank_cell_is_refused():
    data = generate(7, "small")
    ed = edited_copy(data)
    ed["servers"].loc[0, "cpu"] = None
    new, errors = apply_edits(data, ed)
    assert new is None and any("cpu" in e and "servers" in e for e in errors)


def test_unknown_reference_is_refused():
    data = generate(7, "small")
    ed = edited_copy(data)
    ed["servers"].loc[0, "dc_id"] = "XXX"
    new, errors = apply_edits(data, ed)
    assert new is None and any("unknown data center" in e for e in errors)


def test_empty_new_rows_are_ignored():
    data = generate(7, "small")
    ed = edited_copy(data)
    ed["conflicts"] = pd.concat([ed["conflicts"], pd.DataFrame([[None, None]], columns=ed["conflicts"].columns)])
    new, errors = apply_edits(data, ed)
    assert errors == [] and len(new["conflicts"]) == len(data["conflicts"])


def test_excel_round_trip(tmp_path):
    data = generate(7, "small")
    p = tmp_path / "d.xlsx"
    p.write_bytes(to_excel_bytes(data))
    back = load_excel(str(p))
    assert set(back) == set(data) and back["servers"].shape == data["servers"].shape


if __name__ == "__main__":
    import tempfile, pathlib
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(pathlib.Path(tempfile.mkdtemp())) if "tmp_path" in fn.__code__.co_varnames[:1] else fn()
            print("ok", name)
