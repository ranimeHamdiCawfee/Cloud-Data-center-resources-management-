"""Data page. Owner: Person 4.

Upload CSV / Excel / JSON or generate a seeded sample, validate it, preview every
table, and store the dataset for the other pages.
"""
import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import data_loader as dl            # noqa: E402
from ui_common import setup_page              # noqa: E402
from ui_edit import render_data_editor      # noqa: E402
from ui_region import region_picker           # noqa: E402
from viz import export                        # noqa: E402

# Session keys. CONFIRM with Person 5 (check ui_common.py / app.py) that "data" is
# the key the other pages read. "data_source" is only used for display.
KEY = "data"
SRC_KEY = "data_source"
RAW_KEY = "data_raw"      # last loaded dataset, even if it has errors (for preview)

setup_page("Data")
st.caption("Choose a country or area, or load your own files. Nothing is hard-coded in the models.")


def set_dataset(data, source):
    """Validate, keep for preview, and publish to the other pages only if there are no errors."""
    errs, warns = dl.diagnose(data, st.session_state.params.rho)
    st.session_state[RAW_KEY] = data
    st.session_state["data_errors"], st.session_state["data_warnings"] = errs, warns
    if not errs:
        st.session_state[KEY] = data
        st.session_state[SRC_KEY] = source
        st.session_state["result"] = None       # results of the previous dataset no longer match


left, right = st.columns(2, gap="large")

with left:
    st.subheader("Upload files")
    st.write("Several CSVs named like `servers.csv`, one Excel workbook (one sheet per table), or one JSON file.")
    files = st.file_uploader("Choose file(s)", type=["csv", "xlsx", "xls", "json"],
                             accept_multiple_files=True)
    if st.button("Load files", disabled=not files):
        try:
            data, ignored = dl.load_files(files)
            if ignored:
                st.warning(f"Ignored (not a known table): {', '.join(ignored)}")
            set_dataset(data, "uploaded: " + ", ".join(f.name for f in files))
        except ValueError as e:
            st.error(str(e))

with right:
    st.subheader("Choose a region")
    st.write("Pick a country or area (or describe your own) and generate a matching dataset.")
    picked = region_picker(key="data_region")
    if picked:
        set_dataset(*picked)

# ------------------------------------------------------------------ status
data = st.session_state.get(RAW_KEY)
if data is None and KEY in st.session_state:
    data = st.session_state[KEY]
if data is None:
    st.info("No dataset yet. Upload files or generate a sample.")
    st.stop()

errs = st.session_state.get("data_errors", [])
warns = st.session_state.get("data_warnings", [])
st.divider()
if errs:
    st.error(f"{len(errs)} problem(s) found. This dataset is NOT used by the other pages.")
    for e in errs:
        st.write(f"- {e}")
else:
    st.success(f"Dataset valid and ready ({st.session_state.get(SRC_KEY, 'loaded')}).")
for w in warns:
    st.warning(w)

# ------------------------------------------------------------------ summary
if not errs:
    c = st.columns(5)
    c[0].metric("Data centers", len(data["datacenters"]))
    c[1].metric("Servers", len(data["servers"]))
    c[2].metric("Services", len(data["services"]))
    c[3].metric("Regions", len(data["regions"]))
    c[4].metric("Periods", int(data["meta"].periods.iloc[0]))
    st.map(data["datacenters"][["lat", "lon"]], size=12000)

# ------------------------------------------------------------------ edit (only a valid dataset can be edited)
if not errs:
    render_data_editor()

# ------------------------------------------------------------------ preview
st.subheader("Preview")
names = [t for t in dl.TABLES if t in data]
for tab, name in zip(st.tabs(names), names):
    with tab:
        st.caption(f"{len(data[name])} rows x {len(data[name].columns)} columns")
        st.dataframe(data[name], use_container_width=True, hide_index=True)

# ------------------------------------------------------------------ download
st.subheader("Download this dataset")
try:
    st.download_button("Excel workbook (one sheet per table)", export.to_excel_bytes(data),
                       file_name="dataset.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
except Exception as e:  # keep the page alive if the export fails
    st.error(f"Could not build the Excel file: {e}")