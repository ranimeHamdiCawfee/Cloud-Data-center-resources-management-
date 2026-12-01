"""Export results to Excel / CSV. Owner: Person 4.

`result` can be any mix of DataFrames, dicts of DataFrames, lists of dicts and
scalar dicts (the exact shape returned by core.pipeline.run_chain is not assumed).
Every DataFrame found becomes one sheet / one CSV.
"""
import io
import numbers
import os
import re

import pandas as pd


def collect_tables(result, kpis_df=None):
    """Flatten `result` into {name: DataFrame}. KPI table goes first."""
    tables = {}
    if kpis_df is not None:
        tables["KPIs"] = kpis_df

    def walk(obj, prefix):
        if isinstance(obj, pd.DataFrame):
            tables[prefix or "result"] = obj
        elif isinstance(obj, pd.Series):
            tables[prefix or "result"] = obj.to_frame()
        elif isinstance(obj, dict):
            scalars = {k: v for k, v in obj.items() if isinstance(v, (numbers.Number, str, bool))}
            for k, v in obj.items():
                if k not in scalars:
                    walk(v, f"{prefix}_{k}" if prefix else str(k))
            if scalars:
                tables[f"{prefix}_info" if prefix else "info"] = pd.DataFrame(
                    {"key": list(scalars), "value": list(scalars.values())})
        elif isinstance(obj, (list, tuple)) and obj and all(isinstance(x, dict) for x in obj):
            tables[prefix or "result"] = pd.DataFrame(list(obj))

    walk(result, "")
    return tables


def _safe_names(names):
    """Excel sheet names: max 31 chars, no []:*?/\\ and unique."""
    used, out = set(), {}
    for n in names:
        base = re.sub(r"[\[\]:*?/\\]", "_", str(n))[:31] or "sheet"
        name, i = base, 1
        while name.lower() in used:
            suffix = f"_{i}"
            name = base[:31 - len(suffix)] + suffix
            i += 1
        used.add(name.lower())
        out[n] = name
    return out


def _keep_index(df):
    return not isinstance(df.index, pd.RangeIndex)


def to_excel(result, kpis_df, path):
    """Write the KPI table and all result tables to one Excel file (path or file-like)."""
    tables = collect_tables(result, kpis_df)
    if not tables:
        raise ValueError("Nothing to export: no table found in the result.")
    if isinstance(path, (str, os.PathLike)):
        d = os.path.dirname(str(path))
        if d:
            os.makedirs(d, exist_ok=True)
    names = _safe_names(tables)
    with pd.ExcelWriter(path) as w:
        for k, df in tables.items():
            df.to_excel(w, sheet_name=names[k], index=_keep_index(df))
    return path


def to_excel_bytes(result, kpis_df=None):
    """Excel file as bytes, for st.download_button."""
    buf = io.BytesIO()
    to_excel(result, kpis_df, buf)
    return buf.getvalue()


def to_csv_folder(result, kpis_df, folder):
    """Write one CSV per table into `folder`. Returns the list of written files."""
    tables = collect_tables(result, kpis_df)
    if not tables:
        raise ValueError("Nothing to export: no table found in the result.")
    os.makedirs(folder, exist_ok=True)
    files = []
    for k, df in tables.items():
        p = os.path.join(folder, re.sub(r"[^\w\-]+", "_", str(k)) + ".csv")
        df.to_csv(p, index=_keep_index(df))
        files.append(p)
    return files