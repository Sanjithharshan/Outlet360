"""Unit tests for Outlet360 visit management lifecycle and business rules."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.db import fetch_df, init_db
from services.visit_service import (
    ActiveVisitExistsError,
    TerritoryAccessError,
    VisitStateError,
    abandon_visit,
    complete_visit,
    get_active_visits,
    get_pending_followups,
    start_visit,
)


class TestVisitManagement(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "visits_test.db"
        init_db(self.db_path)

        self.outlets_df = pd.DataFrame(
            {
                "outlet_code": ["OA0001", "OA0002"],
                "assigned_bdm_code": ["BDM001", "BDM002"],
                "latitude": [13.0827, 9.9252],
                "longitude": [80.2707, 78.1198],
            }
        )

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_start_and_complete_visit_with_gps_and_followup(self) -> None:
        t0 = datetime(2026, 8, 5, 10, 0, 0)
        t1 = t0 + timedelta(minutes=25)

        started = start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            checkin_lat=13.0830,
            checkin_lon=80.2710,
            gps_accuracy_m=12.5,
            started_at=t0,
            db_path=self.db_path,
        )
        self.assertEqual(started["status"], "IN_PROGRESS")
        self.assertEqual(started["location_status"], "captured")
        self.assertIsNotNone(started["distance_m"])

        active = get_active_visits("BDM001", db_path=self.db_path)
        self.assertEqual(len(active), 1)
        self.assertEqual(active.iloc[0]["gps_accuracy_m"], 12.5)

        checklist = {"display_compliant": True, "stock_checked": True}
        completed = complete_visit(
            visit_id=started["visit_id"],
            bdm_code="BDM001",
            purpose="Order",
            checklist_responses=checklist,
            outcome="Order Committed",
            remarks="Confirmed 5 units",
            followup_action="Verify invoice dispatch",
            followup_due_date=date(2026, 8, 8),
            completed_at=t1,
            db_path=self.db_path,
        )
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual(completed["duration_mins"], 25)
        self.assertIsNotNone(completed["followup_id"])

        # Active list is now empty; follow-up is persisted
        self.assertEqual(len(get_active_visits("BDM001", db_path=self.db_path)), 0)
        fu = get_pending_followups("BDM001", reference_date=date(2026, 8, 5), db_path=self.db_path)
        self.assertEqual(len(fu), 1)
        self.assertEqual(fu.iloc[0]["action_item"], "Verify invoice dispatch")

        # Verify checklist JSON persisted
        v_row = fetch_df(
            "SELECT status, checklist_json, outcome FROM visits WHERE visit_id = ?",
            params=(started["visit_id"],),
            db_path=self.db_path,
        ).iloc[0]
        self.assertEqual(v_row["status"], "COMPLETED")
        self.assertEqual(json.loads(v_row["checklist_json"]), checklist)
        self.assertEqual(v_row["outcome"], "Order Committed")

    def test_gps_denied_or_unavailable_does_not_block_visit(self) -> None:
        started = start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            checkin_lat=None,
            checkin_lon=None,
            gps_accuracy_m=None,
            location_status="denied",
            db_path=self.db_path,
        )
        self.assertEqual(started["status"], "IN_PROGRESS")
        self.assertEqual(started["location_status"], "denied")
        self.assertIsNone(started["distance_m"])

    def test_cross_territory_visit_rejected(self) -> None:
        with self.assertRaises(TerritoryAccessError):
            start_visit(
                outlets_df=self.outlets_df,
                bdm_code="BDM001",
                outlet_code="OA0002",  # Assigned to BDM002
                db_path=self.db_path,
            )

    def test_duplicate_active_visit_rejected(self) -> None:
        start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            db_path=self.db_path,
        )
        with self.assertRaises(ActiveVisitExistsError):
            start_visit(
                outlets_df=self.outlets_df,
                bdm_code="BDM001",
                outlet_code="OA0001",
                db_path=self.db_path,
            )

    def test_abandon_and_invalid_state_transitions(self) -> None:
        started = start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            db_path=self.db_path,
        )
        abandoned = abandon_visit(
            visit_id=started["visit_id"],
            bdm_code="BDM001",
            reason="Shop closed",
            db_path=self.db_path,
        )
        self.assertEqual(abandoned["status"], "ABANDONED")

        # Cannot complete an ABANDONED visit
        with self.assertRaises(VisitStateError):
            complete_visit(
                visit_id=started["visit_id"],
                bdm_code="BDM001",
                purpose="Routine Visit",
                checklist_responses={},
                outcome="Shop Closed / Owner Unavailable",
                db_path=self.db_path,
            )

        # Now BDM can start a new visit for the same outlet since the previous one is ABANDONED
        restarted = start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            db_path=self.db_path,
        )
        self.assertEqual(restarted["status"], "IN_PROGRESS")


if __name__ == "__main__":
    unittest.main()
