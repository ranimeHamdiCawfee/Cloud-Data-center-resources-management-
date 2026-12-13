"""Load, generate, locate, edit and solve the active dataset."""
import streamlit as st
from core import data_loader as dl
from ui_common import publish_dataset, region_label, run_models, setup_page
from ui_edit import render_data_editor, to_excel_bytes
from ui_geography import render_location_editor
from ui_region import region_picker
from ui_style import show_dataset_map, currency_unit

setup_page("Data")
data = st.session_state.data
with st.expander("Load or generate data" if data is None else "Change dataset — upload or generate",
                 expanded=data is None):
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Upload files")
        st.caption("Named CSV tables, an Excel workbook, or one JSON file.")
        files = st.file_uploader("Choose file(s)", type=["csv", "xlsx", "xls", "json"], accept_multiple_files=True)
        a, b = st.columns(2)
        load = a.button("Load files", disabled=not files)
        load_run = b.button("Load & run", disabled=not files, type="primary")
        if load or load_run:
            try:
                new, ignored = dl.load_files(files)
                if ignored:
                    st.warning("Ignored: " + ", ".join(ignored))
                if publish_dataset(new, "uploaded: " + ", ".join(f.name for f in files)):
                    st.session_state.pop("region_key", None)
                    if load_run:
                        run_models()
                    st.rerun()
            except ValueError as e:
                st.error(str(e))
    with right:
        st.subheader("Generate a sample")
        picked = region_picker(key="data_region")
        if picked and publish_dataset(picked[0], picked[1]):
            if picked[2]:
                run_models()
            st.rerun()

if data is None:
    st.info("Upload files or generate a sample to get started.")
    st.stop()
st.subheader("Active dataset")
st.caption(st.session_state.get("data_source", region_label(data) or "Uploaded dataset"))
_, warns = dl.diagnose(data, st.session_state.params.rho)
for w in warns:
    st.warning(w)
c = st.columns(5)
for col, label, value in zip(c, ["Data centers", "Servers", "Services", "Regions", "Periods"],
                             [len(data["datacenters"]), len(data["servers"]), len(data["services"]),
                              len(data["regions"]), int(data["meta"].periods.iloc[0])]):
    col.metric(label, value)
show_dataset_map(data, "data_map", height=400)

with st.expander("Currency and cost units"):
    st.caption("Generated prices are illustrative cost units (CU). Select a currency only if all amounts in your input use that currency. No exchange-rate conversion is made.")
    value = st.text_input("Monetary unit (CU, EUR, TND, USD, ...)", value=currency_unit(data),
                          max_chars=3, key=f"currency_editor_{st.session_state.get('dataset_revision',0)}").strip().upper()
    if st.button("Save currency label"):
        if len(value) not in (2, 3) or not value.isalpha() or (len(value) == 2 and value != "CU"):
            st.error("Use CU or a three-letter currency code.")
        else:
            # Presentation metadata only: no change in numerical results.
            data["meta"] = data["meta"].assign(currency=value)
            st.session_state.data_raw = data
            st.rerun()

render_location_editor()
with st.expander("Edit tables / delete rows", expanded=False):
    if st.checkbox("Enable editing (loads all tables)", key="enable_dataset_editor",
                   help="Keep enabled until your changes are applied or discarded."):
        render_data_editor()
with st.expander("Preview active data & export", expanded=False):
    names = [t for t in dl.TABLES if t in data]
    name = st.selectbox("Table", names, key="data_preview_table")
    st.caption(f"{len(data[name])} rows")
    st.dataframe(data[name], use_container_width=True, hide_index=True)
    if st.checkbox("Prepare Excel workbook", key="prepare_dataset_excel"):
        st.download_button("Excel workbook", to_excel_bytes(data), file_name="dataset.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
