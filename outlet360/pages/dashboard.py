"""BDM Dashboard page for Outlet360."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from components.ui import format_inr_compact
from services.billing_service import (
    aggregate_monthly_billing,
    build_outlet_performance_table,
)
from services.data_loader import LoadedData
from services.outlet_service import get_bdm_profile
from services.priority_service import PriorityConfig, prioritise_outlets
from services.visit_service import (
    count_visits_today,
    get_combined_visits,
    get_pending_followups,
)


def _render_billing_trend_chart(monthly_df: pd.DataFrame) -> None:
    """Render a clean 6-month billing trend chart (Value bars + Units line)."""
    if monthly_df.empty:
        st.info("No monthly billing records available for this territory.")
        return

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=monthly_df["month"],
            y=monthly_df["total_value"] / 100_000.0,
            name="Billing Value (₹ Lakhs)",
            marker_color="#2563eb",
            hovertemplate="Month: %{x}<br>Value: ₹%{y:.2f}L<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=monthly_df["month"],
            y=monthly_df["total_units"],
            name="Units Billed",
            mode="lines+markers",
            line=dict(color="#0f172a", width=2.5),
            marker=dict(size=7),
            hovertemplate="Month: %{x}<br>Units: %{y}<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        height=320,
        margin=dict(l=10, r=10, t=25, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="Value (₹ Lakhs)", secondary_y=False)
    fig.update_yaxes(title_text="Units", secondary_y=True, showgrid=False)
    st.plotly_chart(fig, width="stretch")


def render_dashboard(
    data: LoadedData,
    bdm_code: str,
    priority_cfg: PriorityConfig,
    outlet_details_page: st.Page | None = None,
) -> None:
    """Render the BDM-scoped productivity dashboard."""
    profile = get_bdm_profile(data.bdms, bdm_code)
    st.title(f"Outlet360 — {profile['name']}")
    st.caption(f"Territory: **{profile['territory']}** · BDM Code: `{profile['bdm_code']}`")

    combined_visits = get_combined_visits(data.visits, bdm_code=bdm_code)
    perf_df = build_outlet_performance_table(
        outlets_df=data.outlets,
        billing_df=data.billing_monthly,
        visits_df=combined_visits,
        bdm_code=bdm_code,
    )
    followups_df = get_pending_followups(bdm_code=bdm_code)
    prioritised_df = prioritise_outlets(
        perf_df=perf_df,
        followups_df=followups_df,
        config=priority_cfg,
    )

    visits_today = count_visits_today(data.visits, bdm_code=bdm_code)
    pending_fu_count = len(followups_df)
    overdue_fu_count = int(followups_df["is_overdue"].sum()) if not followups_df.empty else 0

    status_counts = prioritised_df["activity_status"].value_counts().to_dict()
    total_outlets = len(prioritised_df)
    active_count = status_counts.get("Active", 0)
    declining_count = status_counts.get("Declining", 0)
    dormant_count = status_counts.get("Dormant", 0)
    never_billed_count = status_counts.get("Never billed", 0)

    # Row 1: Core Productivity & Field Execution KPIs
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Assigned Outlets", total_outlets)
    c2.metric("Visits Today", visits_today)
    c3.metric(
        "Pending Follow-ups",
        pending_fu_count,
        delta=f"{overdue_fu_count} overdue" if overdue_fu_count > 0 else "On track",
        delta_color="inverse" if overdue_fu_count > 0 else "normal",
    )
    c4.metric(
        "6M Territory Billing",
        format_inr_compact(float(prioritised_df["six_month_total"].sum())),
    )

    # Row 2: Outlet Lifecycle Breakdown
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Active", active_count)
    s2.metric("Declining", declining_count)
    s3.metric("Dormant", dormant_count)
    s4.metric("Never Billed", never_billed_count)

    st.divider()

    # Section: 6-Month Billing Trend
    st.subheader("6-Month Billing Trend")
    monthly_df = aggregate_monthly_billing(
        billing_df=data.billing_monthly,
        outlets_df=data.outlets,
        bdm_code=bdm_code,
    )
    _render_billing_trend_chart(monthly_df)

    st.divider()

    # Section: Prioritised Outlet List & Declining Outlets
    tab_priority, tab_declining = st.tabs(
        [
            f"Prioritised Outlets ({total_outlets})",
            f"Declining Billing ({declining_count})",
        ]
    )

    with tab_priority:
        f1, f2 = st.columns([1, 2])
        with f1:
            tier_filter = st.multiselect(
                "Priority Tier",
                options=["High", "Medium", "Low"],
                default=["High", "Medium"],
            )
        with f2:
            search_q = st.text_input(
                "Search outlet name or code",
                placeholder="e.g. OA0012 or Sakthi",
            ).strip().lower()

        view_df = prioritised_df.copy()
        if tier_filter:
            view_df = view_df[view_df["priority_tier"].isin(tier_filter)]
        if search_q:
            name_match = view_df["outlet_name"].fillna("").str.lower().str.contains(search_q)
            code_match = view_df["outlet_code"].str.lower().str.contains(search_q)
            view_df = view_df[name_match | code_match]

        display_df = pd.DataFrame(
            {
                "Score": view_df["priority_score"],
                "Tier": view_df["priority_tier"],
                "Outlet": view_df["outlet_name"].fillna("(Unnamed)") + " (" + view_df["outlet_code"] + ")",
                "Status": view_df["activity_status"],
                "6M Billing": view_df["six_month_total"].map(format_inr_compact),
                "Latest Month": view_df["latest_month_billing"].map(format_inr_compact),
                "Last Visit": pd.to_datetime(view_df["last_visit_date"]).dt.strftime("%Y-%m-%d").fillna("Never"),
                "Why Prioritised": view_df["priority_reason"],
            }
        )
        st.dataframe(display_df, width="stretch", hide_index=True)

        if outlet_details_page is not None and not view_df.empty:
            q1, q2 = st.columns([3, 1])
            jump_options = view_df["outlet_code"].tolist()
            jump_labels = {
                r["outlet_code"]: f"{r['outlet_name'] or '(Unnamed)'} ({r['outlet_code']})"
                for r in view_df.to_dict("records")
            }
            chosen = q1.selectbox(
                "Inspect Outlet Brief",
                options=jump_options,
                format_func=lambda c: jump_labels[c],
                label_visibility="collapsed",
            )
            if q2.button("Open Outlet Brief", use_container_width=True):
                st.session_state["selected_outlet_code"] = chosen
                st.switch_page(outlet_details_page)

    with tab_declining:
        declining_df = prioritised_df[prioritised_df["activity_status"] == "Declining"]
        if declining_df.empty:
            st.success("No outlets with declining billing in this territory.")
        else:
            dec_display = pd.DataFrame(
                {
                    "Outlet": declining_df["outlet_name"].fillna("(Unnamed)") + " (" + declining_df["outlet_code"] + ")",
                    "Type": declining_df["outlet_type"],
                    "First 3M": declining_df["first_3m_total"].map(format_inr_compact),
                    "Last 3M": declining_df["last_3m_total"].map(format_inr_compact),
                    "MoM %": declining_df["mom_pct_change"].map(
                        lambda v: "—" if pd.isna(v) else f"{v:+.1f}%"
                    ),
                    "Last Visit": pd.to_datetime(declining_df["last_visit_date"]).dt.strftime("%Y-%m-%d").fillna("Never"),
                    "Priority": declining_df["priority_tier"] + " (" + declining_df["priority_score"].astype(str) + ")",
                }
            )
            st.dataframe(dec_display, width="stretch", hide_index=True)
