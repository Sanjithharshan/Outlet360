"""Unit tests for dynamic outlet checklists, visit outcomes, and follow-up completion."""

from __future__ import annotations

from datetime import date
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
from services.checklist_service import (
    CATEGORY_CHECKLISTS,
    get_checklist_for_category,
    validate_checklist_responses,
)
from services.visit_service import (
    TerritoryAccessError,
    VisitStateError,
    complete_followup,
    complete_visit,
    get_pending_followups,
    start_visit,
)


class TestChecklistAndFollowups(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "chk_test.db"
        init_db(self.db_path)
        self.outlets_df = pd.DataFrame(
            {
                "outlet_code": ["OA0001"],
                "assigned_bdm_code": ["BDM001"],
                "latitude": [13.0827],
                "longitude": [80.2707],
            }
        )

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_each_category_checklist_has_max_five_questions(self) -> None:
        self.assertEqual(len(CATEGORY_CHECKLISTS), 4)
        for cat, questions in CATEGORY_CHECKLISTS.items():
            self.assertLessEqual(len(questions), 5, f"{cat} exceeds 5 questions")
            self.assertGreaterEqual(len(questions), 3)

        # Fallback for unknown category
        self.assertEqual(
            get_checklist_for_category("Unknown"),
            CATEGORY_CHECKLISTS["General Trade"],
        )

    def test_mandatory_checklist_validation_blocks_incomplete_visit(self) -> None:
        started = start_visit(
            outlets_df=self.outlets_df,
            bdm_code="BDM001",
            outlet_code="OA0001",
            db_path=self.db_path,
        )
        incomplete_responses = {"demo_uptime": "Yes"}  # Missing pro_stock_units & promo_challenge
        missing = validate_checklist_responses("Premium Reseller", incomplete_responses)
        self.assertEqual(len(missing), 2)

        with self.assertRaises(ValueError):
            complete_visit(
                visit_id=started["visit_id"],
                bdm_code="BDM001",
                purpose="Order",
                checklist_responses=incomplete_responses,
                outcome="Order Committed",
                outlet_type="Premium Reseller",
                db_path=self.db_path,
            )

        # Now provide all mandatory answers
        valid_responses = {
            "demo_uptime": "Yes",
            "pro_stock_units": 4,
            "promo_challenge": "No major challenge",
        }
        outcome_details = {
            "problem_identified": None,
            "support_promised": "POS standee",
            "payment_collected": 120000.0,
            "order_value_or_qty": "3 units",
        }
        res = complete_visit(
            visit_id=started["visit_id"],
            bdm_code="BDM001",
            purpose="Order",
            checklist_responses=valid_responses,
            outcome="Order: 3 units | Collected: ₹120,000",
            followup_action="Confirm delivery",
            followup_due_date=date(2026, 8, 10),
            outlet_type="Premium Reseller",
            outcome_details=outcome_details,
            db_path=self.db_path,
        )
        self.assertEqual(res["status"], "COMPLETED")
        row = fetch_df(
            "SELECT checklist_json, outcome_json FROM visits WHERE visit_id = ?",
            params=(started["visit_id"],),
            db_path=self.db_path,
        ).iloc[0]
        self.assertEqual(json.loads(row["checklist_json"])["pro_stock_units"], 4)
        self.assertEqual(json.loads(row["outcome_json"])["payment_collected"], 120000.0)

        # Complete the follow-up and verify it leaves pending list
        fu_id = int(res["followup_id"])
        with self.assertRaises(TerritoryAccessError):
            complete_followup(fu_id, "BDM002", db_path=self.db_path)

        done = complete_followup(fu_id, "BDM001", db_path=self.db_path)
        self.assertEqual(done["status"], "completed")
        self.assertEqual(len(get_pending_followups("BDM001", db_path=self.db_path)), 0)

        with self.assertRaises(VisitStateError):
            complete_followup(fu_id, "BDM001", db_path=self.db_path)


if __name__ == "__main__":
    unittest.main()
