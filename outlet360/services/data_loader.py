"""Data loading, validation, cleaning, and outlet-to-BDM mapping for Outlet360."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

import pandas as pd

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

REQUIRED_COLUMNS: dict[str, list[str]] = {
    "bdms.csv": ["BDM Code", "Name", "Territory", "Phone", "Joined"],
    "outlets.csv": [
        "Outlet Code",
        "Outlet Name",
        "Type",
        "Town",
        "Owner Name",
        "Phone",
        "Onboarded",
        "Credit Days",
        "Latitude",
        "Longitude",
        "Status",
    ],
    "billing-monthly.csv": ["Outlet Code", "Month", "Units", "Value"],
    "visit-log.csv": [
        "Visit ID",
        "BDM Code",
        "BDM Name",
        "Outlet Code",
        "Outlet Name",
        "Visit Date",
        "Check In",
        "Duration (mins)",
        "Purpose",
        "Remarks",
    ],
}

TOWN_TO_TERRITORY: dict[str, str] = {
    "chennai": "Chennai",
    "madras": "Chennai",
    "madurai": "Madurai",
    "mdu": "Madurai",
    "karur": "Karur",
    "tirupur": "Tirupur",
    "tiruppur": "Tirupur",
    "vellore": "Vellore",
    "thanjavur": "Thanjavur",
    "tanjore": "Thanjavur",
    "dindigul": "Dindigul",
    "coimbatore": "Coimbatore",
    "cbe": "Coimbatore",
    "trichy": "Trichy",
    "tiruchirappalli": "Trichy",
    "tirunelveli": "Tirunelveli",
    "nellai": "Tirunelveli",
    "erode": "Erode",
    "salem": "Salem",
}

PURPOSE_NORMALIZATION: dict[str, str] = {
    "routine visit": "Routine Visit",
    "routine": "Routine Visit",
    "follow up": "Follow Up",
    "followup": "Follow Up",
    "new onboarding": "New Onboarding",
    "collection": "Collection",
    "order": "Order",
    "complaint": "Complaint",
    "stock check": "Stock Check",
}


@dataclass
class LoadedData:
    """Container for cleaned DataFrames and validation findings."""

    bdms: pd.DataFrame
    outlets: pd.DataFrame
    billing_monthly: pd.DataFrame
    visits: pd.DataFrame
    validation_report: dict[str, Any] = field(default_factory=dict)


def _clean_phone(value: Any) -> str | None:
    """Normalize Indian phone numbers to 10 digits; return None if missing/invalid."""
    if value is None or pd.isna(value):
        return None
    digits = re.sub(r"\D", "", str(value).strip())
    if not digits or digits == "0":
        return None
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 10:
        return digits
    return None


def _parse_credit_days(value: Any) -> int | pd.NA:
    """Convert Credit Days strings ('COD', '30 days', '45') into nullable integers."""
    if value is None or pd.isna(value):
        return pd.NA
    text = str(value).strip().upper()
    if not text:
        return pd.NA
    if text == "COD":
        return 0
    match = re.search(r"\d+", text)
    return int(match.group()) if match else pd.NA


def _normalize_text_or_none(series: pd.Series) -> pd.Series:
    """Strip whitespace and convert empty strings to None."""
    cleaned = series.astype(str).str.strip()
    return cleaned.where(cleaned != "", None)


def _validate_columns(df: pd.DataFrame, filename: str) -> None:
    """Ensure all expected columns exist in the loaded CSV."""
    expected = set(REQUIRED_COLUMNS[filename])
    missing = sorted(expected - set(df.columns))
    if missing:
        raise ValueError(f"{filename} is missing required columns: {missing}")


def load_raw_csvs(data_dir: Path | str = DEFAULT_DATA_DIR) -> dict[str, pd.DataFrame]:
    """Read the four source CSVs without modifying them."""
    base = Path(data_dir)
    raw: dict[str, pd.DataFrame] = {}
    for filename in REQUIRED_COLUMNS:
        path = base / filename
        if not path.exists():
            raise FileNotFoundError(f"Required CSV not found: {path}")
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        _validate_columns(df, filename)
        raw[filename] = df
    return raw


def clean_bdms(raw_bdms: pd.DataFrame) -> pd.DataFrame:
    """Clean and standardize bdms.csv."""
    df = raw_bdms.copy()
    df["bdm_code"] = df["BDM Code"].str.strip()
    df["name"] = df["Name"].str.strip()
    df["territory"] = df["Territory"].str.strip()
    df["phone"] = df["Phone"].map(_clean_phone)
    df["joined_date"] = pd.to_datetime(df["Joined"].str.strip(), errors="coerce")
    return df[["bdm_code", "name", "territory", "phone", "joined_date"]]


def clean_outlets(raw_outlets: pd.DataFrame, bdms_df: pd.DataFrame) -> pd.DataFrame:
    """Clean outlets.csv and map each outlet to its territory and assigned BDM."""
    df = raw_outlets.copy()
    df["outlet_code"] = df["Outlet Code"].str.strip()
    df["outlet_name"] = _normalize_text_or_none(df["Outlet Name"])
    df["outlet_type"] = df["Type"].str.strip()
    df["town_raw"] = df["Town"].str.strip()
    df["territory"] = df["town_raw"].str.lower().map(TOWN_TO_TERRITORY)
    df["owner_name"] = df["Owner Name"].str.strip()
    df["phone"] = df["Phone"].map(_clean_phone)
    df["onboarded_date"] = pd.to_datetime(
        df["Onboarded"].str.strip(), format="mixed", dayfirst=True, errors="coerce"
    )
    df["credit_days"] = pd.Series(
        [_parse_credit_days(v) for v in df["Credit Days"]], dtype="Int64"
    )
    df["latitude"] = pd.to_numeric(df["Latitude"].str.strip(), errors="coerce")
    df["longitude"] = pd.to_numeric(df["Longitude"].str.strip(), errors="coerce")

    status_clean = df["Status"].str.strip().str.lower()
    df["crm_status"] = status_clean.where(status_clean != "", None)

    territory_to_bdm = bdms_df.set_index("territory")["bdm_code"].to_dict()
    df["assigned_bdm_code"] = df["territory"].map(territory_to_bdm)

    return df[
        [
            "outlet_code",
            "outlet_name",
            "outlet_type",
            "town_raw",
            "territory",
            "assigned_bdm_code",
            "owner_name",
            "phone",
            "onboarded_date",
            "credit_days",
            "latitude",
            "longitude",
            "crm_status",
        ]
    ]


def clean_billing(raw_billing: pd.DataFrame) -> pd.DataFrame:
    """Clean billing-monthly.csv while preserving confirmed zero-billing rows."""
    df = raw_billing.copy()
    df["outlet_code"] = df["Outlet Code"].str.strip()
    df["month"] = df["Month"].str.strip()
    df["units"] = pd.to_numeric(df["Units"].str.strip(), errors="coerce").astype("Int64")
    df["value"] = pd.to_numeric(df["Value"].str.strip(), errors="coerce").astype("Int64")
    return df[["outlet_code", "month", "units", "value"]]


def clean_visits(raw_visits: pd.DataFrame) -> pd.DataFrame:
    """Clean visit-log.csv, normalizing dates, durations, and purpose labels."""
    df = raw_visits.copy()
    df["visit_id"] = df["Visit ID"].str.strip()
    df["bdm_code"] = df["BDM Code"].str.strip()
    df["bdm_name"] = df["BDM Name"].str.strip()
    df["outlet_code"] = df["Outlet Code"].str.strip()
    df["outlet_name"] = _normalize_text_or_none(df["Outlet Name"])
    df["visit_date"] = pd.to_datetime(
        df["Visit Date"].str.strip(), format="mixed", dayfirst=True, errors="coerce"
    )
    df["check_in_time"] = _normalize_text_or_none(df["Check In"])
    df["duration_mins"] = pd.to_numeric(
        df["Duration (mins)"].str.strip(), errors="coerce"
    ).astype("Int64")

    purpose_raw = df["Purpose"].str.strip().str.lower()
    df["purpose"] = purpose_raw.map(PURPOSE_NORMALIZATION).where(purpose_raw != "", None)
    df["remarks"] = _normalize_text_or_none(df["Remarks"])
    return df[
        [
            "visit_id",
            "bdm_code",
            "bdm_name",
            "outlet_code",
            "outlet_name",
            "visit_date",
            "check_in_time",
            "duration_mins",
            "purpose",
            "remarks",
        ]
    ]


def validate_datasets(
    raw: dict[str, pd.DataFrame],
    bdms: pd.DataFrame,
    outlets: pd.DataFrame,
    billing: pd.DataFrame,
    visits: pd.DataFrame,
) -> dict[str, Any]:
    """Generate a structured data quality, duplicate, and referential integrity report."""
    outlet_codes = set(outlets["outlet_code"])
    bdm_codes = set(bdms["bdm_code"])

    visits_with_bdm = visits.merge(
        outlets[["outlet_code", "assigned_bdm_code"]], on="outlet_code", how="left"
    )
    cross_territory = int(
        (visits_with_bdm["bdm_code"] != visits_with_bdm["assigned_bdm_code"]).sum()
    )

    same_day_dups = int(
        visits.duplicated(subset=["bdm_code", "outlet_code", "visit_date"], keep=False).sum()
    )

    return {
        "row_counts": {
            "bdms": len(bdms),
            "outlets": len(outlets),
            "billing_monthly": len(billing),
            "visits": len(visits),
        },
        "exact_duplicate_rows": {name: int(df.duplicated().sum()) for name, df in raw.items()},
        "duplicate_primary_keys": {
            "bdm_code": int(bdms["bdm_code"].duplicated().sum()),
            "outlet_code": int(outlets["outlet_code"].duplicated().sum()),
            "billing_outlet_month": int(
                billing.duplicated(subset=["outlet_code", "month"]).sum()
            ),
            "visit_id": int(visits["visit_id"].duplicated().sum()),
        },
        "referential_integrity": {
            "billing_orphan_outlets": len(set(billing["outlet_code"]) - outlet_codes),
            "visit_orphan_outlets": len(set(visits["outlet_code"]) - outlet_codes),
            "visit_orphan_bdms": len(set(visits["bdm_code"]) - bdm_codes),
            "unmapped_outlet_territories": int(outlets["assigned_bdm_code"].isna().sum()),
        },
        "missing_values": {
            "bdms": bdms.isna().sum().to_dict(),
            "outlets": outlets.isna().sum().to_dict(),
            "billing_monthly": billing.isna().sum().to_dict(),
            "visits": visits.isna().sum().to_dict(),
        },
        "visit_anomalies": {
            "same_bdm_outlet_date_rows": same_day_dups,
            "cross_territory_visits": cross_territory,
        },
    }


def load_all_data(data_dir: Path | str = DEFAULT_DATA_DIR) -> LoadedData:
    """Load, validate, clean, and link all four Outlet360 CSV datasets."""
    raw = load_raw_csvs(data_dir)
    bdms = clean_bdms(raw["bdms.csv"])
    outlets = clean_outlets(raw["outlets.csv"], bdms)
    billing = clean_billing(raw["billing-monthly.csv"])
    visits = clean_visits(raw["visit-log.csv"])
    report = validate_datasets(raw, bdms, outlets, billing, visits)
    return LoadedData(
        bdms=bdms,
        outlets=outlets,
        billing_monthly=billing,
        visits=visits,
        validation_report=report,
    )
