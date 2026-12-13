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
    st.subheader("Edit the values")
    st.caption("Change any cell, add a row at the bottom of a table, or select a row and delete it. "
               "Nothing is changed until you click **Apply changes**.")
    names = [t for t in TABLES if t in data]
    tabs = st.tabs(names)
    edited = {}
    for tab, t in zip(tabs, names):
        with tab:
            edited[t] = st.data_editor(
                data[t], key=f"editor_{t}_{ver}", hide_index=True,
                num_rows="fixed" if t in FIXED_ROWS else "dynamic",
                column_config=_column_config(st, t, data[t], data))
    c = st.columns(3)
    if c[0].button("Apply changes", type="primary"):
        new, errors = apply_edits(data, edited)
        if errors:
            for e in errors:
                st.error(e)
        else:
            st.session_state.data = new
            st.session_state.data_raw = new            # the Data page previews this copy
            st.session_state.result = None
            st.success("Data updated. Run the models again to see the effect of your changes.")
    if c[1].button("Discard my edits"):
        st.session_state.edit_version = ver + 1
        st.rerun()
    c[2].download_button("Download the data (Excel)", to_excel_bytes(data), file_name="data_edited.xlsx",
                         mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
