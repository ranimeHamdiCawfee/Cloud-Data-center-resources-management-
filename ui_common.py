"""Shared helpers for all pages of the app. Owner: Person 5.

Streamlit re-runs a page from top to bottom at every click. Variables are lost
between runs, so everything we want to keep (dataset, parameters, last result)
is stored in st.session_state.
"""
from dataclasses import replace

import streamlit as st
from ui_style import apply_style, register_dcs, theme_toggle, currency_unit
from core.data_loader import validate, diagnose
from core.generator import generate
from core.pipeline import Params, run_chain
from models.common import InfeasibleError


def clear_extensions():
    """Discard calculations depending on the previous base run."""
    for key in list(st.session_state):
        if key.startswith(("m1_budget", "m4_", "m5_", "m6_", "m7_", "scenario_")) or key in ("m4", "m5", "m6", "m7"):
            del st.session_state[key]


def solve_when_changed(name, signature, clicked):
    """First solve is explicit; later input changes automatically re-solve once."""
    key = name + "_attempt"
    if clicked or (key in st.session_state and st.session_state[key] != signature):
        st.session_state[key] = signature
        return True
    return False


def publish_dataset(data, source):
    """One source of truth for Home/Data, including validation and result invalidation."""
    errs, warns = diagnose(data, st.session_state.params.rho)
    if errs:
        st.error("Changes not applied. The previous active dataset is unchanged.")
        for e in errs:
            st.write(f"• {e}")
        return False
    clear_extensions()
    st.session_state.data = data
    st.session_state.data_raw = data
    st.session_state.data_source = source
    st.session_state.data_errors = []
    st.session_state.data_warnings = warns
    st.session_state.result = None
    st.session_state._dataset_ref = data
    st.session_state.dataset_revision = st.session_state.get("dataset_revision", 0) + 1
    st.session_state.edit_version = st.session_state.get("edit_version", 0) + 1
    st.session_state.chain_attempted = False
    st.session_state.pop("last_solve_error", None)
    return True


def setup_page(title):
    st.set_page_config(page_title="Cloud resource management", page_icon="🌐", layout="wide")
    apply_style()
    if "data" not in st.session_state:
        st.session_state.data = None
        st.session_state.params = Params()
        st.session_state.result = None
    if st.session_state.get("_dataset_ref") is not st.session_state.data:
        clear_extensions()
        st.session_state._dataset_ref = st.session_state.data
        st.session_state.chain_attempted = False
        st.session_state.dataset_revision = st.session_state.get("dataset_revision", 0) + 1
    register_dcs(st.session_state.data)
    left, middle, right = st.columns([5, 1.8, 1.2], vertical_alignment="center")
    left.title(title)
    with middle:
        if st.button("Run M1–M3" if st.session_state.result is None else "Re-run M1–M3",
                     type="primary", key="_global_run", disabled=st.session_state.data is None,
                     help="Recalculate the base models using the active dataset. Dependent results are cleared.",
                     use_container_width=True):
            run_models()
            st.rerun()
    with right:
        theme_toggle()
    if st.session_state.get("data_notice"):
        st.info(st.session_state.pop("data_notice"))
    if st.session_state.get("last_solve_error"):
        st.error(st.session_state.last_solve_error)
    data = st.session_state.data
    if data is not None:
        zones = ", ".join(sorted(map(str, data["datacenters"].zone.unique())))
        status = "Results ready" if st.session_state.result is not None else "Ready to run M1–M3"
        st.caption(f"Active dataset: {st.session_state.get('data_source', region_label(data) or 'Uploaded dataset')} · Zones: {zones} · {currency_unit(data)} · {status}")
    with st.sidebar:
        st.caption("No dataset loaded" if data is None else
                   f"Active: {region_label(data) or 'Uploaded dataset'}")
        if data is not None:
            st.caption(f"{len(data['datacenters'])} sites · {len(data['regions'])} regions")
            st.page_link("pages/1_Data.py", label="Manage active data", icon="📁")
            st.page_link("pages/6_Dashboard.py", label="View results", icon="📊")


def region_label(data):
    """Name of the region profile a dataset was generated for ('' if it came from the user's own files)."""
    try:
        meta = data["meta"].iloc[0]
        return str(meta["region_label"]) if "region_label" in meta.index else ""
    except Exception:
        return ""


def load_sample_data(size="small", seed=7, region=None, residency="preset", profile=None):
    """Generate and keep a dataset for a region profile (default: the Tunisian sample)."""
    st.session_state.data = generate(seed, size, region=region, residency=residency, profile=profile)
    st.session_state.data_source = f"generated: {region or 'custom'}"
    st.session_state.result = None          # old results no longer match the data


def run_models():
    """Run M1 -> M2 -> M3 on the loaded dataset and keep the result. Returns True if it worked."""
    data = st.session_state.data
    if data is None:
        st.warning("Load a dataset first.")
        return False
    clear_extensions()
    st.session_state.result = None
    st.session_state.chain_attempted = True
    st.session_state.pop("last_solve_error", None)
    errors = validate(data)
    if errors:
        st.session_state.last_solve_error = "; ".join(errors)
        st.error(st.session_state.last_solve_error)
        return False
    try:
        with st.spinner("Solving M1, M2 and M3..."):
            st.session_state.result = run_chain(data, st.session_state.params)
            st.session_state.result_params = replace(st.session_state.params)
    except InfeasibleError as e:
        st.session_state.last_solve_error = str(e)
        st.error(str(e))
        return False
    return True
