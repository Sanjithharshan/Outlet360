"""Shared Streamlit UI components and formatting helpers for Outlet360."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.priority_service import PriorityConfig


def apply_mobile_friendly_styles() -> None:
    """Apply clean, compact, mobile-friendly CSS spacing."""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
            max-width: 1200px;
        }
        div[data-testid="stMetric"] {
            background-color: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 0.75rem 1rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def format_inr_compact(value: float) -> str:
    """Format INR currency into compact Crores/Lakhs/Rupees."""
    if pd.isna(value):
        return "—"
    if value >= 10_000_000:
        return f"₹{value / 10_000_000:.2f} Cr"
    if value >= 100_000:
        return f"₹{value / 100_000:.2f} L"
    return f"₹{value:,.0f}"


def render_bdm_selector(bdms_df: pd.DataFrame) -> str:
    """Render sidebar BDM selector and return the active bdm_code."""
    options = bdms_df.sort_values("bdm_code").to_dict("records")
    labels = {
        row["bdm_code"]: f"{row['bdm_code']} — {row['name']} ({row['territory']})"
        for row in options
    }
    codes = list(labels.keys())

    if "selected_bdm_code" not in st.session_state or st.session_state["selected_bdm_code"] not in codes:
        st.session_state["selected_bdm_code"] = codes[0]

    prev_bdm = st.session_state.get("_last_active_bdm_code")
    selected = st.sidebar.selectbox(
        "Active BDM",
        options=codes,
        format_func=lambda c: labels[c],
        key="selected_bdm_code",
    )
    if prev_bdm is not None and prev_bdm != selected:
        st.session_state.pop("selected_outlet_code", None)
        st.session_state.pop("selected_outlet_for_visit", None)
    st.session_state["_last_active_bdm_code"] = selected
    return str(selected)


def render_priority_config_sidebar() -> PriorityConfig:
    """Render configurable priority weights in a compact sidebar expander."""
    with st.sidebar.expander("Priority Rules Config", expanded=False):
        w_bill = st.slider("Billing Potential Weight", 0, 50, 30, 5)
        w_dec = st.slider("Billing Decline Weight", 0, 50, 30, 5)
        w_vis = st.slider("Visit Recency Weight", 0, 50, 20, 5)
        w_fu = st.slider("Overdue Follow-up Weight", 0, 50, 20, 5)
        high_th = st.slider("High Priority Cutoff", 40, 90, 60, 5)
        med_th = st.slider("Medium Priority Cutoff", 15, 60, 35, 5)
    return PriorityConfig(
        weight_billing_potential=float(w_bill),
        weight_billing_decline=float(w_dec),
        weight_visit_recency=float(w_vis),
        weight_overdue_followup=float(w_fu),
        high_priority_threshold=float(high_th),
        medium_priority_threshold=float(min(med_th, high_th - 5)),
    )


def capture_browser_location() -> dict[str, float | str | None]:
    """Request browser geolocation via streamlit-geolocation, handling denial gracefully."""
    result: dict[str, float | str | None] = {
        "latitude": None,
        "longitude": None,
        "accuracy": None,
        "location_status": "unavailable",
    }
    try:
        from streamlit_geolocation import streamlit_geolocation

        loc = streamlit_geolocation()
    except Exception:
        return result

    if isinstance(loc, dict):
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        acc = loc.get("accuracy")
        if lat is not None and lon is not None:
            result["latitude"] = float(lat)
            result["longitude"] = float(lon)
            result["accuracy"] = float(acc) if acc is not None else None
            result["location_status"] = "captured"
        elif loc.get("error"):
            result["location_status"] = "denied"
    return result
