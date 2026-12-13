"""Shared helpers for all pages of the app. Owner: Person 5.

Streamlit re-runs a page from top to bottom at every click. Variables are lost
between runs, so everything we want to keep (dataset, parameters, last result)
is stored in st.session_state.
"""
from dataclasses import replace

import streamlit as st
from ui_style import apply_style, register_dcs
from core.data_loader import validate
from core.generator import generate
from core.pipeline import Params, run_chain
from models.common import InfeasibleError


def setup_page(title):
    """Call this first in every page: page settings, title, shared memory, sidebar status."""
    st.set_page_config(page_title="Cloud resource management", page_icon="🌐", layout="wide")
    apply_style()
    st.title(title)
    if "data" not in st.session_state:
        st.session_state.data = None        # the loaded dataset (dict of tables)
        st.session_state.params = Params()  # model parameters
        st.session_state.result = None      # result of the last run_chain
    register_dcs(st.session_state.data)
    with st.sidebar:
        st.header("Status")
        st.write("Dataset:", "loaded" if st.session_state.data is not None else "none")
        label = region_label(st.session_state.data)
        if label:
            st.markdown(f"Region: <span class='region-chip'>{label}</span>", unsafe_allow_html=True)
        st.write("Results:", "available" if st.session_state.result is not None else "none")
        if st.session_state.result is not None and \
                st.session_state.get("result_params", st.session_state.params) != st.session_state.params:
            st.warning("Parameters changed since the last run: the results are out of date.")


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
    errors = validate(data)
    if errors:
        for e in errors:
            st.error(e)
        return False
    try:
        with st.spinner("Solving M1, M2 and M3..."):
            st.session_state.result = run_chain(data, st.session_state.params)
            st.session_state.result_params = replace(st.session_state.params)
    except InfeasibleError as e:
        st.error(str(e))
        return False
    return True
