"""Tests for the data layer. Owner: Person 4. Run: python tests/test_data.py (or pytest)."""
import os
import sys
import tempfile

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import data_loader as dl            # noqa: E402
from core.generator import generate           # noqa: E402
from viz import export                        # noqa: E402


def _same(a, b):
    assert set(a) == set(b)
    for k in a:
        pd.testing.assert_frame_equal(a[k].reset_index(drop=True), b[k].reset_index(drop=True),
                                      check_dtype=False)


def _copy(d):
    return {k: v.copy() for k, v in d.items()}


def test_same_seed_same_data():
    _same(generate(seed=3, size="small"), generate(seed=3, size="small"))


def test_different_seed_differs():
    assert not generate(seed=1)["demand"].equals(generate(seed=2)["demand"])


def test_generated_data_is_valid():
    for size in ("small", "medium"):
        errs, _ = dl.diagnose(generate(seed=7, size=size))
        assert errs == [], errs


def test_roundtrips():
    d = generate(seed=5)
    with tempfile.TemporaryDirectory() as tmp:
        dl.save_dir(d, os.path.join(tmp, "csv"))
        _same(d, dl.load_any(os.path.join(tmp, "csv")))
        dl.save_excel(d, os.path.join(tmp, "d.xlsx"))
        _same(d, dl.load_any(os.path.join(tmp, "d.xlsx")))
        dl.save_json(d, os.path.join(tmp, "d.json"))
        _same(d, dl.load_any(os.path.join(tmp, "d.json")))


def test_load_errors_are_clear():
    with tempfile.TemporaryDirectory() as tmp:
        bad = os.path.join(tmp, "x.txt")
        open(bad, "w").write("hello")
        for p in (bad, os.path.join(tmp, "missing.xlsx"), tmp):
            try:
                dl.load_any(p)
            except (ValueError, FileNotFoundError):
                continue
            raise AssertionError(f"expected an error for {p}")


def test_missing_table_and_column():
    d = generate()
    del d["links"]
    assert any("Missing table: links" in e for e in dl.validate(d))
    d = generate()
    d["servers"] = d["servers"].drop(columns=["cpu"])
    assert any("missing columns" in e for e in dl.validate(d))


def test_orphan_dc_negative_demand_and_nulls():
    d = _copy(generate())
    d["servers"].loc[0, "dc_id"] = "XXX"
    assert any("unknown data center" in e for e in dl.validate(d))
    d = _copy(generate())
    d["demand"].loc[0, "demand"] = -1
    assert any("must be >= 0" in e for e in dl.validate(d))
    d = _copy(generate())
    d["servers"].loc[0, "cpu"] = None
    assert any("empty value" in e for e in dl.validate(d))
    d = _copy(generate())
    d["demand"]["demand"] = d["demand"]["demand"].astype(object)
    d["demand"].loc[0, "demand"] = "abc"
    assert any("non-numeric" in e for e in dl.validate(d))


def test_ranges_duplicates_and_coverage():
    d = _copy(generate())
    d["datacenters"].loc[0, "pue"] = 0.9
    assert any("pue" in e for e in dl.validate(d))
    d = _copy(generate())
    d["servers"].loc[1, "server_id"] = d["servers"].loc[0, "server_id"]
    assert any("duplicate key" in e for e in dl.validate(d))
    d = _copy(generate())
    d["links"] = d["links"][d["links"].region_id != d["links"].region_id.iloc[0]]     # a region cut off
    assert any("no link to any data center" in e for e in dl.validate(d))
    d = _copy(generate())
    d["energy"] = d["energy"].iloc[1:]
    assert any("periods must be" in e for e in dl.validate(d))


def test_placement_feasibility_errors():
    d = _copy(generate())
    d["services"].loc[0, "replicas"] = 99
    assert any("replicas but only" in e for e in dl.validate(d))
    d = _copy(generate())
    d["services"].loc[d["services"].service_id == "S04", "allowed_zones"] = "Z"
    assert any("match no data center zone" in e for e in dl.validate(d))


def test_validate_does_not_mutate_input():
    d = generate()
    before = _copy(d)
    dl.validate(d)
    _same(before, d)


def test_export_nested_result():
    res = {"m1": {"placement": pd.DataFrame({"a": [1]}), "obj": 3.5},
           "m2": [{"t": 0, "on": 4}, {"t": 1, "on": 5}], "status": "ok"}
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "o", "r.xlsx")
        export.to_excel(res, pd.DataFrame({"kpi": ["cost"], "v": [1.0]}), p)
        sheets = pd.read_excel(p, sheet_name=None)
        assert "KPIs" in sheets and "m1_placement" in sheets and "m2" in sheets
        assert len(export.to_csv_folder(res, None, os.path.join(tmp, "csv"))) >= 3
    assert len(export.to_excel_bytes(res)) > 0


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")