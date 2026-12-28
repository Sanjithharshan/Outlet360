"""Configurable, transparent outlet prioritisation for BDM field productivity."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PriorityConfig:
    """Configurable weights and thresholds for outlet prioritisation (max 100 pts)."""

    weight_billing_potential: float = 30.0
    weight_billing_decline: float = 30.0
    weight_visit_recency: float = 20.0
    weight_overdue_followup: float = 20.0

    high_priority_threshold: float = 60.0
    medium_priority_threshold: float = 35.0
    substantial_billing_threshold: float = 500_000.0  # ₹5L over 6 months
    high_billing_threshold: float = 2_000_000.0       # ₹20L over 6 months
    overdue_visit_days: int = 30
    stale_visit_days: int = 15


def _format_lakhs(amount: float) -> str:
    """Format INR amount into compact Lakhs string."""
    if pd.isna(amount) or amount <= 0:
        return "₹0"
    if amount >= 100_000:
        return f"₹{amount / 100_000:.1f}L"
    return f"₹{amount:,.0f}"


def _score_billing_potential(six_month_total: float, cfg: PriorityConfig) -> float:
    """Score historical billing importance (0 to weight_billing_potential)."""
    w = cfg.weight_billing_potential
    if six_month_total >= cfg.high_billing_threshold:
        return w
    if six_month_total >= cfg.substantial_billing_threshold:
        return w * 0.70
    if six_month_total > 0:
        return w * 0.35
    return w * 0.15  # Never-billed outlets still get baseline potential


def _score_billing_decline(
    activity_status: str,
    mom_pct_change: float,
    cfg: PriorityConfig,
) -> float:
    """Score urgency from billing drop or dormancy (0 to weight_billing_decline)."""
    w = cfg.weight_billing_decline
    if activity_status == "Dormant":
        return w
    if activity_status == "Declining":
        return w * 0.85
    if activity_status == "Active":
        if not pd.isna(mom_pct_change) and mom_pct_change <= -20.0:
            return w * 0.40
        return 0.0
    # Never billed
    return w * 0.25


def _score_visit_recency(days_since_visit: float, cfg: PriorityConfig) -> float:
    """Score urgency based on days since last visit (0 to weight_visit_recency)."""
    w = cfg.weight_visit_recency
    if pd.isna(days_since_visit):
        return w
    if days_since_visit >= cfg.overdue_visit_days:
        return w * 0.90
    if days_since_visit >= cfg.stale_visit_days:
        return w * 0.60
    if days_since_visit >= 7:
        return w * 0.25
    return 0.0


def _score_followups(overdue_count: int, open_count: int, cfg: PriorityConfig) -> float:
    """Score urgency from overdue or open follow-ups (0 to weight_overdue_followup)."""
    w = cfg.weight_overdue_followup
    if overdue_count > 0:
        return w
    if open_count > 0:
        return w * 0.50
    return 0.0


def _build_reason(
    tier: str,
    activity_status: str,
    six_month_total: float,
    first_3m_total: float,
    last_3m_total: float,
    months_without_billing: int,
    days_since_visit: float,
    overdue_count: int,
    open_count: int,
    cfg: PriorityConfig,
) -> str:
    """Generate a transparent, human-readable explanation for an outlet's priority score."""
    reasons: list[str] = []

    if activity_status == "Dormant":
        if six_month_total >= cfg.substantial_billing_threshold:
            reasons.append(
                f"Previously generated substantial billing ({_format_lakhs(six_month_total)}) "
                f"but has had no billing in the latest {min(months_without_billing, 3)} months"
            )
        else:
            reasons.append(
                f"Billed {_format_lakhs(six_month_total)} earlier but has had no billing in the latest 3 months"
            )
    elif activity_status == "Declining":
        drop_pct = (
            ((first_3m_total - last_3m_total) / first_3m_total) * 100.0
            if first_3m_total > 0
            else 0.0
        )
        reasons.append(
            f"Recent 3M billing declined {drop_pct:.0f}% vs. prior 3M "
            f"(6M total {_format_lakhs(six_month_total)})"
        )
    elif activity_status == "Never billed":
        reasons.append("No billing recorded across the 6-month window")
    else:
        reasons.append(f"Active billing ({_format_lakhs(six_month_total)} in 6M)")

    if overdue_count > 0:
        reasons.append(f"{overdue_count} overdue follow-up(s)")
    elif open_count > 0:
        reasons.append(f"{open_count} open follow-up(s)")

    if pd.isna(days_since_visit):
        reasons.append("never visited")
    elif days_since_visit >= cfg.stale_visit_days:
        reasons.append(f"not visited in {int(days_since_visit)} days")
    else:
        reasons.append(f"visited {int(days_since_visit)}d ago")

    return f"{tier} priority: " + "; ".join(reasons) + "."


def prioritise_outlets(
    perf_df: pd.DataFrame,
    followups_df: pd.DataFrame | None = None,
    config: PriorityConfig = PriorityConfig(),
    reference_date: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Compute priority scores (0-100), tiers, and transparent reasons for each outlet."""
    df = perf_df.copy()
    if df.empty:
        return df

    ref_ts = (
        reference_date.normalize()
        if reference_date is not None
        else pd.Timestamp.today().normalize()
    )

    last_visit_ts = pd.to_datetime(df["last_visit_date"], errors="coerce")
    df["days_since_last_visit"] = (ref_ts - last_visit_ts).dt.days

    if followups_df is not None and not followups_df.empty:
        fu_agg = followups_df.groupby("outlet_code", as_index=False).agg(
            open_followups_count=("followup_id", "count"),
            overdue_followups_count=("is_overdue", "sum"),
        )
        df = df.merge(fu_agg, on="outlet_code", how="left")
    else:
        df["open_followups_count"] = 0
        df["overdue_followups_count"] = 0

    df["open_followups_count"] = (
        pd.to_numeric(df["open_followups_count"], errors="coerce").fillna(0).astype(int)
    )
    df["overdue_followups_count"] = (
        pd.to_numeric(df["overdue_followups_count"], errors="coerce").fillna(0).astype(int)
    )

    scores: list[float] = []
    tiers: list[str] = []
    reasons: list[str] = []

    for row in df.itertuples(index=False):
        s_bill = _score_billing_potential(float(row.six_month_total), config)
        s_dec = _score_billing_decline(
            str(row.activity_status),
            float(row.mom_pct_change) if not pd.isna(row.mom_pct_change) else np.nan,
            config,
        )
        s_vis = _score_visit_recency(
            float(row.days_since_last_visit)
            if not pd.isna(row.days_since_last_visit)
            else np.nan,
            config,
        )
        s_fu = _score_followups(
            int(row.overdue_followups_count),
            int(row.open_followups_count),
            config,
        )
        total_score = round(min(100.0, s_bill + s_dec + s_vis + s_fu), 1)

        if total_score >= config.high_priority_threshold:
            tier = "High"
        elif total_score >= config.medium_priority_threshold:
            tier = "Medium"
        else:
            tier = "Low"

        reason = _build_reason(
            tier=tier,
            activity_status=str(row.activity_status),
            six_month_total=float(row.six_month_total),
            first_3m_total=float(row.first_3m_total),
            last_3m_total=float(row.last_3m_total),
            months_without_billing=int(row.months_without_billing),
            days_since_visit=(
                float(row.days_since_last_visit)
                if not pd.isna(row.days_since_last_visit)
                else np.nan
            ),
            overdue_count=int(row.overdue_followups_count),
            open_count=int(row.open_followups_count),
            cfg=config,
        )
        scores.append(total_score)
        tiers.append(tier)
        reasons.append(reason)

    df["priority_score"] = scores
    df["priority_tier"] = tiers
    df["priority_reason"] = reasons
    return df.sort_values(
        by=["priority_score", "six_month_total"], ascending=[False, False]
    ).reset_index(drop=True)
