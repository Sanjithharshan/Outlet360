"""Outlet360 Streamlit application entry point."""

from __future__ import annotations

import streamlit as st

from components.ui import (
    apply_mobile_friendly_styles,
    render_bdm_selector,
    render_priority_config_sidebar,
)
from database.db import init_db
from pages.dashboard import render_dashboard
from pages.followups import render_followups_page
from pages.outlet_details import render_outlet_details_page
from pages.visits import render_visits_page
from services.data_loader import LoadedData, load_all_data

st.set_page_config(
    page_title="Outlet360 | BDM Field Operations",
    page_icon="📱",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource
def get_loaded_data() -> LoadedData:
    """Load and clean the four source CSVs once per app session."""
    return load_all_data()


def main() -> None:
    apply_mobile_friendly_styles()
    try:
        init_db()
        with st.spinner("Loading Outlet360 data..."):
            data = get_loaded_data()
    except Exception as exc:
        st.error(f"Failed to initialize Outlet360: {exc}")
        st.stop()

    st.sidebar.title("Outlet360")
    bdm_code = render_bdm_selector(data.bdms)
    priority_cfg = render_priority_config_sidebar()

    def _visits_page() -> None:
        render_visits_page(data=data, bdm_code=bdm_code)

    visits_page_obj = st.Page(_visits_page, title="Field Visits", icon="📍")

    def _outlet_details_page() -> None:
        render_outlet_details_page(
            data=data,
            bdm_code=bdm_code,
            priority_cfg=priority_cfg,
            visits_page=visits_page_obj,
        )

    outlet_details_page_obj = st.Page(
        _outlet_details_page, title="Outlet Brief", icon="🏪"
    )

    def _dashboard_page() -> None:
        render_dashboard(
            data=data,
            bdm_code=bdm_code,
            priority_cfg=priority_cfg,
            outlet_details_page=outlet_details_page_obj,
        )

    def _followups_page() -> None:
        render_followups_page(data=data, bdm_code=bdm_code, visits_page=visits_page_obj)

    nav = st.navigation(
        [
            st.Page(_dashboard_page, title="Dashboard", icon="📊", default=True),
            outlet_details_page_obj,
            visits_page_obj,
            st.Page(_followups_page, title="Follow-ups", icon="✅"),
        ]
    )
    nav.run()


if __name__ == "__main__":
    main()
