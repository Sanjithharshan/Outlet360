"""BDM-scoped outlet retrieval and metadata helpers."""

from __future__ import annotations

import pandas as pd


def get_bdm_outlets(outlets_df: pd.DataFrame, bdm_code: str) -> pd.DataFrame:
    """Return only outlets assigned to the specified BDM."""
    return outlets_df[outlets_df["assigned_bdm_code"] == bdm_code].copy()


def get_bdm_profile(bdms_df: pd.DataFrame, bdm_code: str) -> dict[str, str]:
    """Return profile metadata for the selected BDM."""
    match = bdms_df[bdms_df["bdm_code"] == bdm_code]
    if match.empty:
        raise ValueError(f"Unknown BDM code: {bdm_code}")
    row = match.iloc[0]
    return {
        "bdm_code": str(row["bdm_code"]),
        "name": str(row["name"]),
        "territory": str(row["territory"]),
        "phone": "" if pd.isna(row["phone"]) else str(row["phone"]),
    }
