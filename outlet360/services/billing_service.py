"""Monthly billing aggregation, outlet performance metrics, and activity classification."""

from __future__ import annotations

import numpy as np
import pandas as pd

DECLINING_DROP_THRESHOLD = 0.30  # >=30% drop from first 3M to last 3M


def _safe_pct_change(current: float, previous: float) -> float:
    """Compute percentage change while guarding against missing data and division by zero."""
    if pd.isna(current) or pd.isna(previous) or previous <= 0:
        return np.nan
    return ((current - previous) / previous) * 100.0


def classify_outlet_status(
    six_month_total: float,
    first_3m_total: float,
    last_3m_total: float,
    declining_drop_threshold: float = DECLINING_DROP_THRESHOLD,
) -> str:
    """Classify an outlet's billing activity status using transparent business rules.

    Rules:
    - Never billed: Zero positive billing across the entire 6-month window.
    - Dormant: Billed earlier, but zero positive billing in the latest 3 months.
    - Declining: Positive billing in the latest 3 months, but dropped by >=30% vs. first 3 months.
    - Active: Positive billing in the latest 3 months without a >=30% decline.
    """
    if six_month_total <= 0:
        return "Never billed"
    if last_3m_total <= 0:
        return "Dormant"
    if first_3m_total > 0 and last_3m_total < first_3m_total * (1.0 - declining_drop_threshold):
        return "Declining"
    return "Active"


def aggregate_monthly_billing(
    billing_df: pd.DataFrame,
    outlets_df: pd.DataFrame | None = None,
    bdm_code: str | None = None,
) -> pd.DataFrame:
    """Aggregate monthly units, value, billing outlet counts, and ASP.

    If `bdm_code` is provided alongside `outlets_df`, scopes results to that BDM's outlets.
    """
    df = billing_df.copy()
    if bdm_code is not None:
        if outlets_df is None:
            raise ValueError("outlets_df is required when filtering by bdm_code.")
        assigned = set(
            outlets_df.loc[outlets_df["assigned_bdm_code"] == bdm_code, "outlet_code"]
        )
        df = df[df["outlet_code"].isin(assigned)]

    if df.empty:
        return pd.DataFrame(
            columns=[
                "month",
                "recorded_outlets",
                "positive_billing_outlets",
                "total_units",
                "total_value",
                "avg_value_per_positive_outlet",
                "asp",
            ]
        )

    df["units_num"] = pd.to_numeric(df["units"], errors="coerce")
    df["value_num"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["units_num", "value_num"])
    df = df[(df["units_num"] >= 0) & (df["value_num"] >= 0)]
    df["is_positive"] = df["value_num"] > 0

    summary = (
        df.groupby("month", as_index=False)
        .agg(
            recorded_outlets=("outlet_code", "nunique"),
            positive_billing_outlets=("is_positive", "sum"),
            total_units=("units_num", "sum"),
            total_value=("value_num", "sum"),
        )
        .sort_values("month")
        .reset_index(drop=True)
    )
    summary["positive_billing_outlets"] = summary["positive_billing_outlets"].astype(int)
    summary["avg_value_per_positive_outlet"] = np.where(
        summary["positive_billing_outlets"] > 0,
        summary["total_value"] / summary["positive_billing_outlets"],
        np.nan,
    )
    summary["asp"] = np.where(
        summary["total_units"] > 0,
        summary["total_value"] / summary["total_units"],
        np.nan,
    )
    return summary


def aggregate_outlet_visits(visits_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate historical visit count and last visit date per outlet."""
    if visits_df.empty:
        return pd.DataFrame(columns=["outlet_code", "visit_count", "last_visit_date"])

    agg = (
        visits_df.groupby("outlet_code", as_index=False)
        .agg(
            visit_count=("visit_id", "count"),
            last_visit_date=("visit_date", "max"),
        )
    )
    agg["visit_count"] = agg["visit_count"].astype(int)
    return agg


def build_outlet_performance_table(
    outlets_df: pd.DataFrame,
    billing_df: pd.DataFrame,
    visits_df: pd.DataFrame,
    bdm_code: str | None = None,
    declining_drop_threshold: float = DECLINING_DROP_THRESHOLD,
) -> pd.DataFrame:
    """Compute per-outlet billing performance, visit summary, and activity status.

    Distinguishes missing billing records (NaN) from confirmed zero billing (0.0).
    Keeps numeric performance indicators separate from `activity_status`.
    """
    scoped_outlets = outlets_df.copy()
    if bdm_code is not None:
        scoped_outlets = scoped_outlets[scoped_outlets["assigned_bdm_code"] == bdm_code].copy()

    months = sorted(billing_df["month"].dropna().unique().tolist())
    if not months:
        raise ValueError("billing_df contains no months to aggregate.")

    latest_month = months[-1]
    prev_month = months[-2] if len(months) >= 2 else None
    split_idx = len(months) // 2
    first_half_months = months[:split_idx]
    second_half_months = months[split_idx:]

    # Pivot preserves NaN for missing (outlet_code, month) vs 0.0 for confirmed zero billing
    billing_clean = billing_df.copy()
    billing_clean["value_num"] = pd.to_numeric(billing_clean["value"], errors="coerce")
    billing_clean = billing_clean[billing_clean["value_num"].isna() | (billing_clean["value_num"] >= 0)]
    piv = (
        billing_clean.pivot_table(
            index="outlet_code",
            columns="month",
            values="value_num",
            aggfunc="sum",
        )
        .reindex(index=scoped_outlets["outlet_code"], columns=months)
    )

    latest_billing = piv[latest_month].astype(float)
    prev_billing = (
        piv[prev_month].astype(float)
        if prev_month is not None
        else pd.Series(np.nan, index=piv.index, dtype=float)
    )

    six_month_total = piv.fillna(0.0).sum(axis=1).astype(float)
    recorded_months_count = piv.notna().sum(axis=1).astype(int)
    missing_billing_months = piv.isna().sum(axis=1).astype(int)
    confirmed_zero_months = (piv == 0).sum(axis=1).astype(int)
    months_without_billing = (missing_billing_months + confirmed_zero_months).astype(int)

    avg_monthly_billing = np.where(
        recorded_months_count > 0,
        piv.mean(axis=1, skipna=True),
        0.0,
    )

    mom_pct_change = pd.Series(
        [_safe_pct_change(cur, prev) for cur, prev in zip(latest_billing, prev_billing)],
        index=piv.index,
        dtype=float,
    )

    first_3m_total = (
        piv[first_half_months].fillna(0.0).sum(axis=1).astype(float)
        if first_half_months
        else pd.Series(0.0, index=piv.index, dtype=float)
    )
    last_3m_total = (
        piv[second_half_months].fillna(0.0).sum(axis=1).astype(float)
        if second_half_months
        else pd.Series(0.0, index=piv.index, dtype=float)
    )

    activity_status = pd.Series(
        [
            classify_outlet_status(tot, f3, l3, declining_drop_threshold)
            for tot, f3, l3 in zip(six_month_total, first_3m_total, last_3m_total)
        ],
        index=piv.index,
        dtype=str,
    )

    is_active_recently = (last_3m_total > 0).values
    performance_trend = [
        "No recent billing"
        if l3 <= 0
        else (
            "Declining"
            if (f3 > 0 and l3 < f3 * (1.0 - declining_drop_threshold))
            else ("Growing" if (f3 > 0 and l3 > f3 * 1.10) else "Stable")
        )
        for f3, l3 in zip(first_3m_total, last_3m_total)
    ]

    perf = pd.DataFrame(
        {
            "outlet_code": piv.index,
            "latest_month": latest_month,
            "latest_month_billing": latest_billing.values,
            "prev_month_billing": prev_billing.values,
            "six_month_total": six_month_total.values,
            "avg_monthly_billing": avg_monthly_billing,
            "mom_pct_change": mom_pct_change.values,
            "recorded_months_count": recorded_months_count.values,
            "missing_billing_months": missing_billing_months.values,
            "confirmed_zero_months": confirmed_zero_months.values,
            "months_without_billing": months_without_billing.values,
            "first_3m_total": first_3m_total.values,
            "last_3m_total": last_3m_total.values,
            "is_active_recently": is_active_recently,
            "performance_trend": performance_trend,
            "activity_status": activity_status.values,
        }
    )

    visit_agg = aggregate_outlet_visits(visits_df)
    result = (
        scoped_outlets.merge(perf, on="outlet_code", how="left")
        .merge(visit_agg, on="outlet_code", how="left")
    )
    result["visit_count"] = (
        pd.to_numeric(result["visit_count"], errors="coerce").fillna(0).astype(int)
    )
    return result
