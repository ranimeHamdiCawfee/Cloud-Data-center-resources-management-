"""Edit the loaded data directly in the application (no need to go back to a CSV file).

Use in pages/1_Data.py (owner: Person 4), after the data is loaded:

    from ui_edit import render_data_editor
    render_data_editor()

The tables are shown in tabs, every cell can be changed, rows can be added or deleted.
Nothing changes until the user clicks "Apply changes": the new tables are checked with
core.data_loader.validate() and, if they are valid, replace st.session_state.data.
The results of the last run are cleared (they no longer match the data).
The pure functions (apply_edits, restore_types, to_excel_bytes) do not need Streamlit and are tested
in tests/test_ui_edit.py.
"""
import io

import pandas as pd

from core.data_loader import TABLES, REQUIRED, validate
from core.location_edits import cascade_deleted

# tables whose number of rows is fixed (adding a row would break the structure of the data)
FIXED_ROWS = {"meta", "energy"}
# columns that must be chosen among the ids of another table: (table, column) -> (source table, source column)
REFERENCES = {
    ("servers", "dc_id"): ("datacenters", "dc_id"),
    ("links", "dc_id"): ("datacenters", "dc_id"),
    ("links", "region_id"): ("regions", "region_id"),
    ("demand", "service_id"): ("services", "service_id"),
    ("demand", "region_id"): ("regions", "region_id"),
    ("conflicts", "service_a"): ("services", "service_id"),
    ("conflicts", "service_b"): ("services", "service_id"),
}
NO_NEGATIVE_EXCEPTIONS = {"lat", "lon"}          # every other number is >= 0
HELP = {
    "pue": "Power usage effectiveness: total power / IT power (>= 1).",
    "cpu": "CPU capacity in vCPU.", "ram_gb": "Memory in GB.",
    "critical": "1 = critical service (needs replicas in 2 data centers), 0 = not critical.",
    "initial_on": "1 = the server is ON at the start of the day.",
    "allowed_zones": "Residency zones where the service may run, separated by | (example: FR|DE). Use * for no restriction.",
    "replicas": "Number of copies of the service.", "demand": "Demand in vCPU-equivalents.",
    "solar_profile": "Share of the solar capacity available (0 to 1).",
}


def restore_types(new, old):
    """Give back to the edited table the column types of the original (3.0 -> 3 for integer columns)."""
    new = new.copy()
    for col in new.columns:
        if col in old.columns and pd.api.types.is_integer_dtype(old[col]):
            try:
                if (new[col].dropna() % 1 == 0).all() and not new[col].isna().any():
                    new[col] = new[col].astype(old[col].dtype)
            except TypeError:
                pass
    return new


def apply_edits(data, edited):
    """edited: {table: DataFrame}. Returns (new_data, errors). new_data is None when there are errors."""
    new = dict(data)
    errors = []
    for t, df in edited.items():
        if "Delete?" in df.columns:
            df = df.loc[~df["Delete?"].fillna(False).astype(bool)].drop(columns="Delete?")
        df = df.dropna(how="all").reset_index(drop=True)
        required = [c for c in REQUIRED.get(t, df.columns) if c in df.columns]
        for c in required:
            blank = df[c].isna() | (df[c].astype(str).str.strip() == "")
            if blank.any():
                rows = ", ".join(str(i + 1) for i in df.index[blank][:5])
                errors.append(f"Table {t}: column {c} is empty in row(s) {rows}.")
        new[t] = restore_types(df, data[t]) if t in data else df
    if errors:
        return None, errors
    new = cascade_deleted(data, new)
    errors = validate(new)
    return (None, errors) if errors else (new, [])


def to_excel_bytes(data):
    """One sheet per table (the format read by core.data_loader.load_excel)."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        for t in TABLES:
            if t in data:
                data[t].to_excel(xl, sheet_name=t, index=False)
    return buf.getvalue()


def _column_config(st, t, df, data):
    cfg = {}
    for col in df.columns:
        if (t, col) in REFERENCES:
            src_t, src_c = REFERENCES[(t, col)]
            if src_t in data:
                cfg[col] = st.column_config.SelectboxColumn(col, options=list(data[src_t][src_c]), required=True,
                                                            help=f"Id from the table {src_t}")
        elif pd.api.types.is_numeric_dtype(df[col]):
            kw = {} if col in NO_NEGATIVE_EXCEPTIONS else {"min_value": 0}
            cfg[col] = st.column_config.NumberColumn(col, help=HELP.get(col), **kw)
        elif col in HELP:
            cfg[col] = st.column_config.TextColumn(col, help=HELP[col])
    return cfg


def render_data_editor():
    import streamlit as st
    data = st.session_state.get("data")
    if data is None:
        return
    ver = st.session_state.get("edit_version", 0)
    from ui_common import publish_dataset, run_models
    st.caption("Tick Delete? on the rows to remove. Deleting a site, region or service also removes dependent servers, demand, links or conflicts. Residency constraints are checked, never relaxed.")
    names = [t for t in TABLES if t in data]
    edited = {}
    for tab, t in zip(st.tabs(names), names):
        with tab:
            frame = data[t].copy()
            cfg = _column_config(st, t, frame, data)
            if t not in FIXED_ROWS:
                frame.insert(0, "Delete?", False)
                cfg["Delete?"] = st.column_config.CheckboxColumn("Delete?", default=False, help="Mark row for deletion when applying changes.")
            edited[t] = st.data_editor(frame, key=f"editor_{t}_{ver}", hide_index=True,
                                       num_rows="fixed" if t in FIXED_ROWS else "dynamic",
                                       column_config=cfg)
    c = st.columns(3)
    apply = c[0].button("Apply changes")
    run = c[1].button("Apply & run M1–M3", type="primary")
    if apply or run:
        new, errors = apply_edits(data, edited)
        if errors:
            st.error("Changes not applied. Fix the following before replacing the active dataset.")
            for e in errors:
                st.write(f"• {e}")
        elif publish_dataset(new, st.session_state.get("data_source", "Dataset") + " · edited"):
            if run:
                run_models()
            else:
                st.session_state["data_notice"] = "Data updated. Click Run M1–M3 at the top right to calculate new results."
            st.rerun()
    if c[2].button("Discard unsaved edits"):
        st.session_state.edit_version = ver + 1
        st.rerun()
