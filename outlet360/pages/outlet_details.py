"""Pre-visit Outlet Details page for Outlet360."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from components.ui import format_inr_compact
from services.billing_service import build_outlet_performance_table
from services.data_loader import LoadedData
from services.outlet_service import get_bdm_outlets
from services.priority_service import PriorityConfig, prioritise_outlets
from services.visit_service import (
    get_app_visits,
    get_combined_visits,
    get_pending_followups,
)


def render_outlet_details_page(
    data: LoadedData,
    bdm_code: str,
    priority_cfg: PriorityConfig,
    visits_page: st.Page | None = None,
) -> None:
    """Render a concise pre-visit brief for any outlet assigned to the active BDM."""
    st.title("Outlet Pre-Visit Brief")

    bdm_outlets = get_bdm_outlets(data.outlets, bdm_code).sort_values("outlet_code")
    if bdm_outlets.empty:
        st.warning("No outlets are assigned to this BDM.")
        return

    outlet_codes = bdm_outlets["outlet_code"].tolist()
    labels = {
        row["outlet_code"]: f"{row['outlet_name'] or '(Unnamed)'} ({row['outlet_code']}) — {row['town_raw']}"
        for row in bdm_outlets.to_dict("records")
    }

    preselected = st.session_state.get("selected_outlet_code")
    default_idx = outlet_codes.index(preselected) if preselected in outlet_codes else 0
    selected_code = st.selectbox(
        "Select Outlet",
        options=outlet_codes,
        index=default_idx,
        format_func=lambda c: labels[c],
    )
    st.session_state["selected_outlet_code"] = selected_code

    outlet = bdm_outlets[bdm_outlets["outlet_code"] == selected_code].iloc[0]
    combined_visits = get_combined_visits(data.visits, bdm_code=bdm_code)
    perf_df = build_outlet_performance_table(
        outlets_df=bdm_outlets[bdm_outlets["outlet_code"] == selected_code],
        billing_df=data.billing_monthly,
        visits_df=combined_visits,
        bdm_code=bdm_code,
    )
    followups_df = get_pending_followups(bdm_code=bdm_code)
    outlet_fu = followups_df[followups_df["outlet_code"] == selected_code]
    ranked = prioritise_outlets(perf_df, followups_df=outlet_fu, config=priority_cfg).iloc[0]

    # Header & Quick Action
    h1, h2 = st.columns([3, 1])
    with h1:
        st.subheader(outlet["outlet_name"] or "(Unnamed Outlet)")
        st.caption(
            f"`{selected_code}` · {outlet['outlet_type']} · {outlet['town_raw']} ({outlet['territory']})"
        )
    with h2:
        if st.button("Start / Open Visit", type="primary", use_container_width=True):
            st.session_state["selected_outlet_for_visit"] = selected_code
            if visits_page is not None:
                st.switch_page(visits_page)

    st.info(ranked["priority_reason"])

    # Key Pre-Visit Context
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Activity Status", ranked["activity_status"])
    c2.metric("6M Billing", format_inr_compact(float(ranked["six_month_total"])))
    c3.metric(
        "Credit Days",
        "N/A" if pd.isna(outlet["credit_days"]) else f"{int(outlet['credit_days'])} days",
    )
    c4.metric("Open Follow-ups", len(outlet_fu))

    phone_str = outlet["phone"] if pd.notna(outlet["phone"]) and outlet["phone"] else "Not available"
    st.markdown(f"**Owner:** {outlet['owner_name']} · **Phone:** `{phone_str}`")

    # 6-Month Billing History
    st.markdown("#### 6-Month Billing History")
    out_bill = data.billing_monthly[data.billing_monthly["outlet_code"] == selected_code].sort_values("month")
    if out_bill.empty:
        st.caption("No billing records found for this outlet in the 6-month window.")
    else:
        fig = px.bar(
            out_bill,
            x="month",
            y=out_bill["value"] / 100_000.0,
            text="units",
            labels={"month": "Month", "y": "Value (₹ Lakhs)"},
        )
        fig.update_traces(marker_color="#2563eb", texttemplate="%{text}u", textposition="outside")
        fig.update_layout(height=240, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig, width="stretch")

    # Open Follow-ups for this outlet
    if not outlet_fu.empty:
        st.markdown("#### Pending Follow-ups")
        for fu in outlet_fu.to_dict("records"):
            tag = "🔴 OVERDUE" if fu["is_overdue"] else "🟡 Pending"
            st.write(f"- {tag} (Due `{fu['due_date']}`): {fu['action_item']}")

    # Recent Visits (App + Historical)
    st.markdown("#### Recent Visits")
    app_v = get_app_visits(bdm_code, include_non_completed=True)
    app_v = app_v[app_v["outlet_code"] == selected_code]
    hist_v = data.visits[
        (data.visits["outlet_code"] == selected_code) & (data.visits["bdm_code"] == bdm_code)
    ].sort_values("visit_date", ascending=False).head(5)

    rows = []
    for r in app_v.head(3).to_dict("records"):
        rows.append(
            {
                "Date": pd.to_datetime(r["visit_date"]).strftime("%Y-%m-%d"),
                "Source": f"App ({r['status']})",
                "Purpose": r["purpose"] or "—",
                "Notes / Outcome": r["outcome"] or r["remarks"] or "—",
            }
        )
    for r in hist_v.to_dict("records"):
        rows.append(
            {
                "Date": pd.to_datetime(r["visit_date"]).strftime("%Y-%m-%d"),
                "Source": "Historical",
                "Purpose": r["purpose"] or "—",
                "Notes / Outcome": r["remarks"] or "—",
            }
        )
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.caption("No prior visits recorded for this outlet.")
