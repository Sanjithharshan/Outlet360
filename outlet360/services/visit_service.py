"""Visit management and follow-up services combining CSV history and SQLite transactions."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
from typing import Any
import uuid

import pandas as pd

from database.db import DEFAULT_DB_PATH, fetch_df, get_connection
from services.checklist_service import validate_checklist_responses

VALID_VISIT_STATUSES = ("IN_PROGRESS", "COMPLETED", "ABANDONED")
VALID_LOCATION_STATUSES = ("captured", "denied", "unavailable")


class TerritoryAccessError(PermissionError):
    """Raised when a BDM attempts to access or visit an outlet outside their territory."""


class ActiveVisitExistsError(ValueError):
    """Raised when a BDM tries to start a second IN_PROGRESS visit for the same outlet."""


class VisitStateError(ValueError):
    """Raised when a visit operation is invalid for the visit's current state."""


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in meters between two WGS84 coordinates."""
    radius_m = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return round(2.0 * radius_m * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)), 1)


def _now_local() -> datetime:
    """Return current local timezone-aware timestamp."""
    return datetime.now().astimezone()


def _validate_outlet_ownership(
    outlets_df: pd.DataFrame,
    bdm_code: str,
    outlet_code: str,
) -> pd.Series:
    """Verify outlet exists and is assigned to the given BDM."""
    match = outlets_df[outlets_df["outlet_code"] == outlet_code]
    if match.empty:
        raise ValueError(f"Outlet '{outlet_code}' does not exist.")
    outlet = match.iloc[0]
    if str(outlet["assigned_bdm_code"]) != bdm_code:
        raise TerritoryAccessError(
            f"BDM '{bdm_code}' is not assigned to outlet '{outlet_code}' "
            f"(assigned to '{outlet['assigned_bdm_code']}')."
        )
    return outlet


def start_visit(
    outlets_df: pd.DataFrame,
    bdm_code: str,
    outlet_code: str,
    checkin_lat: float | None = None,
    checkin_lon: float | None = None,
    gps_accuracy_m: float | None = None,
    location_status: str = "unavailable",
    started_at: datetime | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Start a new IN_PROGRESS visit in SQLite after enforcing territory and concurrency rules."""
    outlet = _validate_outlet_ownership(outlets_df, bdm_code, outlet_code)

    if location_status not in VALID_LOCATION_STATUSES:
        raise ValueError(f"Invalid location_status: {location_status}")

    if (checkin_lat is None) != (checkin_lon is None):
        raise ValueError("Both latitude and longitude must be provided together.")
    if checkin_lat is not None and checkin_lon is not None:
        if (
            not math.isfinite(checkin_lat)
            or not math.isfinite(checkin_lon)
            or not (-90.0 <= checkin_lat <= 90.0)
            or not (-180.0 <= checkin_lon <= 180.0)
        ):
            raise ValueError("GPS coordinates are out of valid bounds.")
    if gps_accuracy_m is not None and (not math.isfinite(gps_accuracy_m) or gps_accuracy_m < 0):
        raise ValueError("GPS accuracy must be a non-negative number.")

    has_coords = checkin_lat is not None and checkin_lon is not None
    if has_coords:
        location_status = "captured"

    distance_m: float | None = None
    if (
        has_coords
        and not pd.isna(outlet.get("latitude"))
        and not pd.isna(outlet.get("longitude"))
    ):
        distance_m = haversine_meters(
            float(checkin_lat),
            float(checkin_lon),
            float(outlet["latitude"]),
            float(outlet["longitude"]),
        )

    now = started_at or _now_local()
    visit_id = f"APP-{uuid.uuid4().hex[:8].upper()}"
    started_iso = now.isoformat()
    visit_date_str = now.date().isoformat()
    checkin_str = now.strftime("%H:%M")

    try:
        with get_connection(db_path) as conn:
            active_other = conn.execute(
                "SELECT visit_id, outlet_code FROM visits WHERE bdm_code = ? AND status = 'IN_PROGRESS'",
                (bdm_code,),
            ).fetchone()
            if active_other is not None:
                raise ActiveVisitExistsError(
                    f"BDM '{bdm_code}' already has an IN_PROGRESS visit "
                    f"('{active_other['visit_id']}' at '{active_other['outlet_code']}')."
                )
            conn.execute(
                """
                INSERT INTO visits (
                    visit_id, bdm_code, outlet_code, visit_date, check_in_time,
                    started_at, status, checkin_lat, checkin_lon, gps_accuracy_m,
                    distance_m, location_status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'IN_PROGRESS', ?, ?, ?, ?, ?, ?)
                """,
                (
                    visit_id,
                    bdm_code,
                    outlet_code,
                    visit_date_str,
                    checkin_str,
                    started_iso,
                    checkin_lat,
                    checkin_lon,
                    gps_accuracy_m,
                    distance_m,
                    location_status,
                    started_iso,
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise ActiveVisitExistsError(
            f"An IN_PROGRESS visit already exists for outlet '{outlet_code}' and BDM '{bdm_code}'."
        ) from exc

    return {
        "visit_id": visit_id,
        "bdm_code": bdm_code,
        "outlet_code": outlet_code,
        "visit_date": visit_date_str,
        "started_at": started_iso,
        "status": "IN_PROGRESS",
        "distance_m": distance_m,
        "location_status": location_status,
    }


def complete_visit(
    visit_id: str,
    bdm_code: str,
    purpose: str,
    checklist_responses: dict[str, Any],
    outcome: str,
    remarks: str | None = None,
    followup_action: str | None = None,
    followup_due_date: date | str | None = None,
    completed_at: datetime | None = None,
    outlet_type: str | None = None,
    outcome_details: dict[str, Any] | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Complete an IN_PROGRESS visit and optionally create a follow-up in one transaction."""
    if outlet_type is not None:
        missing_q = validate_checklist_responses(outlet_type, checklist_responses)
        if missing_q:
            raise ValueError(
                "Mandatory checklist question(s) unanswered: " + "; ".join(missing_q)
            )
    if not outcome or not outcome.strip():
        raise ValueError("Business outcome is required to complete a visit.")
    if outcome_details is not None:
        pay = outcome_details.get("payment_collected")
        if pay is not None and (isinstance(pay, bool) or not isinstance(pay, (int, float)) or pay < 0):
            raise ValueError("Payment collected must be a non-negative number.")
    if followup_action and not followup_due_date:
        raise ValueError("Follow-up due date is required when a follow-up action is provided.")
    if followup_due_date is not None and not isinstance(followup_due_date, date):
        try:
            date.fromisoformat(str(followup_due_date))
        except ValueError as exc:
            raise ValueError("Follow-up due date must be a valid YYYY-MM-DD date.") from exc

    now = completed_at or _now_local()
    completed_iso = now.isoformat()
    checklist_json = json.dumps(checklist_responses or {}, ensure_ascii=False)
    outcome_json = (
        json.dumps(outcome_details, ensure_ascii=False)
        if outcome_details is not None
        else None
    )

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT visit_id, bdm_code, outlet_code, started_at, status FROM visits WHERE visit_id = ?",
            (visit_id,),
        ).fetchone()
        if row is None:
            raise VisitStateError(f"Visit '{visit_id}' not found.")
        if row["bdm_code"] != bdm_code:
            raise TerritoryAccessError(
                f"BDM '{bdm_code}' cannot complete visit '{visit_id}' owned by '{row['bdm_code']}'."
            )
        if row["status"] != "IN_PROGRESS":
            raise VisitStateError(
                f"Visit '{visit_id}' cannot be completed because its status is '{row['status']}'."
            )

        duration_mins: int | None = None
        if row["started_at"]:
            try:
                start_dt = datetime.fromisoformat(row["started_at"])
                if start_dt.tzinfo is None and now.tzinfo is not None:
                    start_dt = start_dt.replace(tzinfo=now.tzinfo)
                elif start_dt.tzinfo is not None and now.tzinfo is None:
                    now = now.replace(tzinfo=start_dt.tzinfo)
                duration_mins = max(0, int(round((now - start_dt).total_seconds() / 60.0)))
            except ValueError:
                duration_mins = None

        conn.execute(
            """
            UPDATE visits
            SET completed_at = ?,
                duration_mins = ?,
                status = 'COMPLETED',
                purpose = ?,
                checklist_json = ?,
                outcome = ?,
                outcome_json = ?,
                remarks = ?
            WHERE visit_id = ? AND bdm_code = ?
            """,
            (
                completed_iso,
                duration_mins,
                purpose.strip() if purpose else None,
                checklist_json,
                outcome.strip(),
                outcome_json,
                remarks.strip() if remarks and remarks.strip() else None,
                visit_id,
                bdm_code,
            ),
        )

        followup_id: int | None = None
        if followup_action and followup_action.strip():
            due_str = (
                followup_due_date.isoformat()
                if isinstance(followup_due_date, date)
                else str(followup_due_date)
            )
            cur = conn.execute(
                """
                INSERT INTO follow_ups (
                    visit_id, outlet_code, bdm_code, due_date, action_item, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, 'open', ?)
                """,
                (
                    visit_id,
                    row["outlet_code"],
                    bdm_code,
                    due_str,
                    followup_action.strip(),
                    completed_iso,
                ),
            )
            followup_id = int(cur.lastrowid)

    return {
        "visit_id": visit_id,
        "status": "COMPLETED",
        "completed_at": completed_iso,
        "duration_mins": duration_mins,
        "followup_id": followup_id,
    }


def abandon_visit(
    visit_id: str,
    bdm_code: str,
    reason: str | None = None,
    abandoned_at: datetime | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Mark an IN_PROGRESS visit as ABANDONED."""
    now = abandoned_at or _now_local()
    abandoned_iso = now.isoformat()

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT visit_id, bdm_code, status FROM visits WHERE visit_id = ?",
            (visit_id,),
        ).fetchone()
        if row is None:
            raise VisitStateError(f"Visit '{visit_id}' not found.")
        if row["bdm_code"] != bdm_code:
            raise TerritoryAccessError(
                f"BDM '{bdm_code}' cannot abandon visit '{visit_id}' owned by '{row['bdm_code']}'."
            )
        if row["status"] != "IN_PROGRESS":
            raise VisitStateError(
                f"Visit '{visit_id}' cannot be abandoned because its status is '{row['status']}'."
            )

        conn.execute(
            """
            UPDATE visits
            SET completed_at = ?,
                status = 'ABANDONED',
                remarks = ?
            WHERE visit_id = ? AND bdm_code = ?
            """,
            (
                abandoned_iso,
                reason.strip() if reason and reason.strip() else "Abandoned by BDM",
                visit_id,
                bdm_code,
            ),
        )

    return {"visit_id": visit_id, "status": "ABANDONED", "completed_at": abandoned_iso}


def get_active_visits(
    bdm_code: str,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Return all currently IN_PROGRESS visits for a BDM."""
    return fetch_df(
        """
        SELECT visit_id, bdm_code, outlet_code, visit_date, check_in_time,
               started_at, status, checkin_lat, checkin_lon, gps_accuracy_m,
               distance_m, location_status
        FROM visits
        WHERE bdm_code = ? AND status = 'IN_PROGRESS'
        ORDER BY started_at DESC
        """,
        params=(bdm_code,),
        db_path=db_path,
    )


def get_app_visits(
    bdm_code: str,
    db_path: Path | str = DEFAULT_DB_PATH,
    include_non_completed: bool = False,
) -> pd.DataFrame:
    """Fetch visits logged through the application for a given BDM."""
    where_clause = "WHERE bdm_code = ?"
    if not include_non_completed:
        where_clause += " AND status = 'COMPLETED'"

    df = fetch_df(
        f"""
        SELECT visit_id, bdm_code, outlet_code, visit_date, check_in_time,
               started_at, completed_at, duration_mins, status, purpose,
               checklist_json, outcome, remarks, checkin_lat, checkin_lon,
               gps_accuracy_m, distance_m, location_status
        FROM visits
        {where_clause}
        ORDER BY started_at DESC
        """,
        params=(bdm_code,),
        db_path=db_path,
    )
    if not df.empty:
        df["visit_date"] = pd.to_datetime(df["visit_date"], errors="coerce")
    return df


def get_combined_visits(
    historical_visits_df: pd.DataFrame,
    bdm_code: str,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Combine historical CSV visits and COMPLETED SQLite app visits for a BDM."""
    hist = historical_visits_df[historical_visits_df["bdm_code"] == bdm_code][
        ["visit_id", "bdm_code", "outlet_code", "visit_date"]
    ].copy()
    app_visits = get_app_visits(bdm_code, db_path=db_path, include_non_completed=False)
    if app_visits.empty:
        return hist
    app_sub = app_visits[["visit_id", "bdm_code", "outlet_code", "visit_date"]].copy()
    return pd.concat([hist, app_sub], ignore_index=True).drop_duplicates(
        subset=["visit_id"], keep="last"
    )


def count_visits_today(
    historical_visits_df: pd.DataFrame,
    bdm_code: str,
    target_date: date | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    """Count COMPLETED visits today for a BDM across SQLite and historical logs."""
    day = target_date or date.today()
    day_str = day.isoformat()

    app_df = fetch_df(
        """
        SELECT COUNT(*) AS cnt
        FROM visits
        WHERE bdm_code = ? AND visit_date = ? AND status = 'COMPLETED'
        """,
        params=(bdm_code, day_str),
        db_path=db_path,
    )
    app_count = int(app_df.iloc[0]["cnt"]) if not app_df.empty else 0

    hist_count = int(
        (
            (historical_visits_df["bdm_code"] == bdm_code)
            & (historical_visits_df["visit_date"].dt.date == day)
        ).sum()
    )
    return app_count + hist_count


def get_pending_followups(
    bdm_code: str,
    reference_date: date | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Fetch open follow-ups for a BDM and flag overdue items."""
    ref_day = (reference_date or date.today()).isoformat()
    df = fetch_df(
        """
        SELECT followup_id, visit_id, outlet_code, bdm_code, due_date,
               action_item, status, created_at
        FROM follow_ups
        WHERE bdm_code = ? AND status = 'open'
        ORDER BY due_date ASC
        """,
        params=(bdm_code,),
        db_path=db_path,
    )
    if df.empty:
        df["is_overdue"] = pd.Series(dtype=bool)
        return df
    df["is_overdue"] = df["due_date"] < ref_day
    return df


def complete_followup(
    followup_id: int,
    bdm_code: str,
    completed_at: datetime | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Mark an open follow-up as completed for the owning BDM."""
    now = completed_at or _now_local()
    completed_iso = now.isoformat()
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT followup_id, bdm_code, status FROM follow_ups WHERE followup_id = ?",
            (followup_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Follow-up #{followup_id} not found.")
        if row["bdm_code"] != bdm_code:
            raise TerritoryAccessError(
                f"BDM '{bdm_code}' cannot complete follow-up #{followup_id}."
            )
        if row["status"] != "open":
            raise VisitStateError(
                f"Follow-up #{followup_id} is already '{row['status']}'."
            )
        conn.execute(
            """
            UPDATE follow_ups
            SET status = 'completed', completed_at = ?
            WHERE followup_id = ? AND bdm_code = ?
            """,
            (completed_iso, followup_id, bdm_code),
        )
    return {
        "followup_id": followup_id,
        "status": "completed",
        "completed_at": completed_iso,
    }
