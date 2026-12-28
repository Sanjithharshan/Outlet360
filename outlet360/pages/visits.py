"""Mobile-friendly Visit Management page with dynamic category checklists."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from components.ui import capture_browser_location
from services.checklist_service import (
    ChecklistQuestion,
    get_checklist_for_category,
)
from services.data_loader import LoadedData
from services.outlet_service import get_bdm_outlets, get_bdm_profile
from services.visit_service import (
    ActiveVisitExistsError,
    TerritoryAccessError,
    VisitStateError,
    abandon_visit,
    complete_visit,
    get_active_visits,
    get_app_visits,
    start_visit,
)

PURPOSES = [
    "Routine Visit",
    "Order",
    "Collection",
    "Follow Up",
    "Stock Check",
    "Complaint",
    "New Onboarding",
]


def _render_question_widget(q: ChecklistQuestion, visit_id: str) -> Any:
    """Render a lightweight input widget for a single checklist question."""
    req_tag = " *" if q.mandatory else ""
    label = f"{q.label}{req_tag}"
    widget_key = f"chk_{visit_id}_{q.key}"

    if q.input_type == "yes_no":
        choice = st.radio(
            label,
            options=["— Select —", "Yes", "No"],
            horizontal=True,
            key=widget_key,
        )
        return None if choice == "— Select —" else choice

    if q.input_type == "dropdown":
        choice = st.selectbox(
            label,
            options=["— Select —", *q.options],
            key=widget_key,
        )
        return None if choice == "— Select —" else choice

    if q.input_type == "number":
        return st.number_input(
            label,
            min_value=0,
            step=1,
            value=None,
            placeholder="Enter number",
            key=widget_key,
        )

    return st.text_input(
        label,
        placeholder="Short note (optional)" if not q.mandatory else "Required",
        key=widget_key,
    )


def render_visits_page(data: LoadedData, bdm_code: str) -> None:
    """Render the Start Visit, Complete/Abandon Active Visit, and Visit Log views."""
    profile = get_bdm_profile(data.bdms, bdm_code)
    st.title("Field Visits")
    st.caption(f"BDM: **{profile['name']}** · Territory: **{profile['territory']}**")

    bdm_outlets = get_bdm_outlets(data.outlets, bdm_code).sort_values("outlet_code")
    outlet_type_map = bdm_outlets.set_index("outlet_code")["outlet_type"].to_dict()
    outlet_labels = {
        row["outlet_code"]: (
            f"{row['outlet_name'] or '(Unnamed)'} ({row['outlet_code']}) · "
            f"{row['outlet_type']} — {row['town_raw']}"
        )
        for row in bdm_outlets.to_dict("records")
    }

    active_df = get_active_visits(bdm_code)

    # 1. Active (IN_PROGRESS) Visits Section
    if not active_df.empty:
        st.subheader(f"Active Visit(s) — IN_PROGRESS ({len(active_df)})")
        for row in active_df.to_dict("records"):
            v_id = row["visit_id"]
            o_code = row["outlet_code"]
            o_type = outlet_type_map.get(o_code, "General Trade")
            o_label = outlet_labels.get(o_code, o_code)

            with st.container(border=True):
                st.markdown(f"**{o_label}**")
                loc_text = f"GPS: `{row['location_status']}`"
                if row["checkin_lat"] is not None and row["checkin_lon"] is not None:
                    acc_str = (
                        f" (±{row['gps_accuracy_m']:.0f}m)"
                        if row["gps_accuracy_m"] is not None
                        else ""
                    )
                    dist_str = (
                        f" · {row['distance_m']:.0f}m from outlet"
                        if row["distance_m"] is not None
                        else ""
                    )
                    loc_text = f"GPS captured{acc_str}{dist_str}"

                st.caption(f"Visit ID: `{v_id}` · Started: `{row['check_in_time']}` · {loc_text}")

                with st.form(key=f"complete_form_{v_id}"):
                    purpose = st.selectbox("Visit Purpose", PURPOSES, key=f"purpose_{v_id}")

                    st.markdown(f"**Conversation Checklist — {o_type}**")
                    st.caption("Fields marked `*` are mandatory.")
                    questions = get_checklist_for_category(o_type)
                    responses: dict[str, Any] = {}
                    for q in questions:
                        responses[q.key] = _render_question_widget(q, v_id)

                    st.markdown("**Visit Outcome**")
                    oc1, oc2 = st.columns(2)
                    problem_identified = oc1.text_input(
                        "Problem identified",
                        placeholder="e.g. Low stock on Pro Max",
                        key=f"prob_{v_id}",
                    )
                    support_promised = oc2.text_input(
                        "Support promised",
                        placeholder="e.g. Expedite 5-unit allocation",
                        key=f"supp_{v_id}",
                    )
                    oc3, oc4 = st.columns(2)
                    payment_collected = oc3.number_input(
                        "Payment collected (₹)",
                        min_value=0,
                        step=1000,
                        value=0,
                        key=f"pay_{v_id}",
                    )
                    order_val_qty = oc4.text_input(
                        "Order value or quantity",
                        placeholder="e.g. 4 units / ₹3.4L",
                        key=f"ord_{v_id}",
                    )
                    fu1, fu2 = st.columns(2)
                    next_action = fu1.text_input(
                        "Next action (creates follow-up)",
                        placeholder="e.g. Confirm invoice dispatch",
                        key=f"next_{v_id}",
                    )
                    followup_date = fu2.date_input(
                        "Follow-up date",
                        value=date.today() + timedelta(days=3),
                        min_value=date.today(),
                        key=f"fdate_{v_id}",
                    )

                    submitted = st.form_submit_button(
                        "Complete Visit", type="primary", use_container_width=True
                    )
                    if submitted:
                        outcome_parts = []
                        if order_val_qty.strip():
                            outcome_parts.append(f"Order: {order_val_qty.strip()}")
                        if payment_collected > 0:
                            outcome_parts.append(f"Collected: ₹{payment_collected:,.0f}")
                        if problem_identified.strip():
                            outcome_parts.append(f"Issue: {problem_identified.strip()}")
                        if support_promised.strip():
                            outcome_parts.append(f"Support: {support_promised.strip()}")
                        outcome_summary = (
                            " | ".join(outcome_parts)
                            if outcome_parts
                            else f"{purpose} completed"
                        )

                        outcome_details = {
                            "problem_identified": problem_identified.strip() or None,
                            "support_promised": support_promised.strip() or None,
                            "payment_collected": float(payment_collected),
                            "order_value_or_qty": order_val_qty.strip() or None,
                            "next_action": next_action.strip() or None,
                            "followup_date": followup_date.isoformat() if next_action.strip() else None,
                        }

                        try:
                            res = complete_visit(
                                visit_id=v_id,
                                bdm_code=bdm_code,
                                purpose=purpose,
                                checklist_responses=responses,
                                outcome=outcome_summary,
                                remarks=problem_identified.strip() or None,
                                followup_action=next_action.strip() or None,
                                followup_due_date=followup_date if next_action.strip() else None,
                                outlet_type=o_type,
                                outcome_details=outcome_details,
                            )
                            st.success(
                                f"Visit `{res['visit_id']}` completed "
                                f"({res['duration_mins']} mins)."
                            )
                            st.rerun()
                        except (ValueError, VisitStateError, TerritoryAccessError) as exc:
                            st.error(str(exc))

                with st.expander("Abandon this visit"):
                    ab_reason = st.text_input(
                        "Reason for abandoning",
                        placeholder="e.g. Started by mistake / outlet closed",
                        key=f"ab_reason_{v_id}",
                    )
                    if st.button("Mark as ABANDONED", key=f"ab_btn_{v_id}"):
                        try:
                            abandon_visit(visit_id=v_id, bdm_code=bdm_code, reason=ab_reason)
                            st.warning(f"Visit `{v_id}` marked as ABANDONED.")
                            st.rerun()
                        except (VisitStateError, TerritoryAccessError) as exc:
                            st.error(str(exc))

        st.divider()

    # 2. Start New Visit Section
    st.subheader("Start New Visit")
    with st.container(border=True):
        outlet_codes = list(outlet_labels.keys())
        preselected = st.session_state.pop("selected_outlet_for_visit", None)
        default_idx = outlet_codes.index(preselected) if preselected in outlet_codes else 0

        selected_outlet = st.selectbox(
            "Select Assigned Outlet",
            options=outlet_codes,
            index=default_idx,
            format_func=lambda c: outlet_labels[c],
        )

        st.markdown("**Location Check-in (Supporting Evidence)**")
        st.caption(
            "Click the location icon below to capture GPS. If permission is denied or GPS is "
            "unavailable, you can still start your visit."
        )
        loc = capture_browser_location()

        if loc["location_status"] == "captured":
            st.success(
                f"Location captured: `{loc['latitude']:.5f}, {loc['longitude']:.5f}` "
                + (
                    f"(±{loc['accuracy']:.0f}m)"
                    if loc["accuracy"] is not None
                    else ""
                )
            )
        else:
            perm_denied = st.checkbox(
                "Browser location permission denied / blocked",
                value=(loc["location_status"] == "denied"),
                help="Recorded for audit clarity; does not block starting a legitimate visit.",
            )
            loc["location_status"] = "denied" if perm_denied else "unavailable"

        if st.button("Start Visit", type="primary", use_container_width=True):
            try:
                started = start_visit(
                    outlets_df=data.outlets,
                    bdm_code=bdm_code,
                    outlet_code=selected_outlet,
                    checkin_lat=loc["latitude"],  # type: ignore[arg-type]
                    checkin_lon=loc["longitude"],  # type: ignore[arg-type]
                    gps_accuracy_m=loc["accuracy"],  # type: ignore[arg-type]
                    location_status=str(loc["location_status"]),
                )
                st.success(f"Visit `{started['visit_id']}` started (IN_PROGRESS).")
                st.rerun()
            except (ActiveVisitExistsError, TerritoryAccessError, ValueError) as exc:
                st.error(str(exc))

    st.divider()

    # 3. Recent App Visits Log (IN_PROGRESS / COMPLETED / ABANDONED)
    st.subheader("Recent Field Visits (App Log)")
    app_visits_df = get_app_visits(bdm_code, include_non_completed=True)
    if app_visits_df.empty:
        st.info("No visits started in the app yet for this BDM.")
    else:
        log_view = pd.DataFrame(
            {
                "Visit ID": app_visits_df["visit_id"],
                "Outlet": app_visits_df["outlet_code"].map(
                    lambda c: outlet_labels.get(c, c)
                ),
                "Status": app_visits_df["status"],
                "Date": pd.to_datetime(app_visits_df["visit_date"]).dt.strftime("%Y-%m-%d"),
                "Check-in": app_visits_df["check_in_time"].fillna("—"),
                "Duration (m)": app_visits_df["duration_mins"].map(
                    lambda v: "—" if pd.isna(v) else str(int(v))
                ),
                "GPS": app_visits_df["location_status"],
                "Outcome": app_visits_df["outcome"].fillna("—"),
            }
        )
        st.dataframe(log_view, width="stretch", hide_index=True)
