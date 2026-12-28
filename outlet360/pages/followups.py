"""Follow-ups management page for Outlet360."""

from __future__ import annotations

import streamlit as st

from services.data_loader import LoadedData
from services.outlet_service import get_bdm_outlets, get_bdm_profile
from services.visit_service import (
    TerritoryAccessError,
    VisitStateError,
    complete_followup,
    get_pending_followups,
)


def render_followups_page(
    data: LoadedData,
    bdm_code: str,
    visits_page: st.Page | None = None,
) -> None:
    """Render pending and overdue follow-ups with completion and outlet navigation."""
    profile = get_bdm_profile(data.bdms, bdm_code)
    st.title("Follow-ups")
    st.caption(f"BDM: **{profile['name']}** · Territory: **{profile['territory']}**")

    bdm_outlets = get_bdm_outlets(data.outlets, bdm_code)
    outlet_labels = {
        row["outlet_code"]: (
            f"{row['outlet_name'] or '(Unnamed)'} ({row['outlet_code']}) — {row['town_raw']}"
        )
        for row in bdm_outlets.to_dict("records")
    }

    fu_df = get_pending_followups(bdm_code)
    if fu_df.empty:
        st.success("No pending follow-ups. You are all caught up!")
        return

    overdue_df = fu_df[fu_df["is_overdue"]]
    upcoming_df = fu_df[~fu_df["is_overdue"]]

    m1, m2 = st.columns(2)
    m1.metric("Pending Follow-ups", len(fu_df))
    m2.metric(
        "Overdue",
        len(overdue_df),
        delta="Needs attention" if len(overdue_df) > 0 else "On track",
        delta_color="inverse" if len(overdue_df) > 0 else "normal",
    )

    tab_overdue, tab_all = st.tabs(
        [f"Overdue ({len(overdue_df)})", f"All Pending ({len(fu_df)})"]
    )

    def _render_list(df_slice) -> None:
        if df_slice.empty:
            st.info("No follow-ups in this view.")
            return
        for row in df_slice.to_dict("records"):
            fu_id = int(row["followup_id"])
            o_code = str(row["outlet_code"])
            o_label = outlet_labels.get(o_code, o_code)
            badge = "🔴 OVERDUE" if row["is_overdue"] else "🟡 Pending"

            with st.container(border=True):
                st.markdown(f"**{o_label}** · {badge}")
                st.write(f"**Action:** {row['action_item']}")
                st.caption(f"Due: `{row['due_date']}` · Visit ID: `{row['visit_id'] or '—'}`")

                b1, b2 = st.columns(2)
                if b1.button(
                    "Mark Completed",
                    key=f"fu_done_{fu_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        complete_followup(followup_id=fu_id, bdm_code=bdm_code)
                        st.success(f"Follow-up #{fu_id} marked completed.")
                        st.rerun()
                    except (ValueError, TerritoryAccessError, VisitStateError) as exc:
                        st.error(str(exc))

                if b2.button(
                    "Go to Outlet",
                    key=f"fu_nav_{fu_id}",
                    use_container_width=True,
                ):
                    st.session_state["selected_outlet_for_visit"] = o_code
                    if visits_page is not None:
                        st.switch_page(visits_page)

    with tab_overdue:
        _render_list(overdue_df)

    with tab_all:
        _render_list(fu_df)
