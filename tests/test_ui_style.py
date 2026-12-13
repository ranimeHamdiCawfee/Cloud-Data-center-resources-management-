"""Tests of the helpers in ui_style.py that do not need Streamlit. Run: python -m pytest -q tests/test_ui_style.py"""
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

from core.generator import generate
from core.pipeline import Params, run_chain
from ui_style import DC_COLORS, _colors, fmt, friendly_columns, help_for, label, results_excel_bytes


def test_labels_and_numbers():
    assert label("avg_utilisation_pct") == "Server utilisation (%)"
    assert label("some_new_key") == "Some new key"          # unknown keys are made readable
    assert help_for("total_cost") and help_for("scenario") is None
    assert fmt(1234567) == "1 234 567" and fmt(12.3456) == "12.35" and fmt(2500.4) == "2 500" and fmt(True) == "Yes"


def test_friendly_columns_changes_only_names():
    df = pd.DataFrame({"dc_id": ["TUN"], "total_cost": [3.0]})
    out = friendly_columns(df)
    assert list(out.columns) == ["Data center", "Total cost"] and out.iloc[0, 1] == 3.0
    assert list(df.columns) == ["dc_id", "total_cost"]       # the original is untouched


def test_colors_are_the_same_everywhere():
    assert _colors(["TUN", "SOU", "xxx"]) == {"TUN": DC_COLORS["TUN"], "SOU": DC_COLORS["SOU"]}


def test_results_excel_has_kpis_and_all_tables():
    data = generate(7, "small")
    res = run_chain(data, Params())
    xl = pd.read_excel(io.BytesIO(results_excel_bytes(res)), sheet_name=None)
    assert set(xl) == {"KPIs", *res["tables"]}
    assert "Total cost" in set(xl["KPIs"].KPI) and len(xl["placement"]) == len(res["tables"]["placement"])


def test_apply_polish_script(tmp_path):
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ok = tmp_path / "ui_common.py"
    ok.write_text('import streamlit as st\n\n\ndef setup_page(t):\n    st.set_page_config(page_title="x", layout="wide")\n    st.title(t)\n')
    run = lambda: subprocess.run([sys.executable, os.path.join(root, "apply_polish.py")], cwd=tmp_path,
                                 capture_output=True, text=True)
    r = run()
    txt = ok.read_text(encoding="utf-8")
    assert "from ui_style import apply_style" in txt and "    apply_style()\n    st.title(t)" in txt and "updated" in r.stdout
    assert "nothing to do" in run().stdout                     # second run changes nothing
    ok.write_text('import streamlit as st\n\ndef f():\n    st.set_page_config(\n        layout="wide")\n')
    r = run()
    assert r.returncode == 1 and "apply_style" not in ok.read_text(encoding="utf-8")    # file left untouched


if __name__ == "__main__":
    import pathlib, tempfile
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(pathlib.Path(tempfile.mkdtemp())) if name == "test_apply_polish_script" else fn()
            print("ok", name)
