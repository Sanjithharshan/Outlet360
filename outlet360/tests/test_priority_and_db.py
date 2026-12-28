"""Unit tests for Outlet360 priority_service, database, and visit_service."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.db import execute, init_db
from services.priority_service import PriorityConfig, prioritise_outlets
from services.visit_service import count_visits_today, get_pending_followups


class TestPriorityAndDb(unittest.TestCase):
    def test_priority_scoring_and_reasons(self) -> None:
        ref_date = pd.Timestamp("2026-08-05")
        perf_df = pd.DataFrame(
            {
                "outlet_code": ["O_DORMANT", "O_ACTIVE"],
                "outlet_name": ["Alpha Mobile", "Beta Gadgets"],
                "six_month_total": [1_500_000.0, 1_500_000.0],
                "first_3m_total": [1_500_000.0, 750_000.0],
                "last_3m_total": [0.0, 750_000.0],
                "mom_pct_change": [float("nan"), 10.0],
                "months_without_billing": [3, 0],
                "activity_status": ["Dormant", "Active"],
                "last_visit_date": [pd.Timestamp("2026-07-01"), pd.Timestamp("2026-08-03")],
            }
        )
        followups_df = pd.DataFrame(
            {
                "followup_id": [1],
                "outlet_code": ["O_DORMANT"],
                "is_overdue": [True],
            }
        )

        ranked = prioritise_outlets(
            perf_df,
            followups_df=followups_df,
            config=PriorityConfig(),
            reference_date=ref_date,
        )
        self.assertEqual(ranked.iloc[0]["outlet_code"], "O_DORMANT")
        self.assertEqual(ranked.iloc[0]["priority_tier"], "High")
        self.assertIn("substantial billing", ranked.iloc[0]["priority_reason"])
        self.assertIn("overdue follow-up", ranked.iloc[0]["priority_reason"])
        self.assertEqual(ranked.iloc[1]["priority_tier"], "Low")

    def test_sqlite_visits_today_and_pending_followups(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            init_db(db_path)

            today = date.today()
            yesterday = (today - timedelta(days=1)).isoformat()
            tomorrow = (today + timedelta(days=1)).isoformat()

            execute(
                """
                INSERT INTO visits (visit_id, bdm_code, outlet_code, visit_date, started_at, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'COMPLETED', ?)
                """,
                ("APP_V1", "BDM001", "OA0001", today.isoformat(), today.isoformat(), today.isoformat()),
                db_path=db_path,
            )
            execute(
                """
                INSERT INTO follow_ups (visit_id, outlet_code, bdm_code, due_date, action_item, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'open', ?)
                """,
                ("APP_V1", "OA0001", "BDM001", yesterday, "Collect payment", today.isoformat()),
                db_path=db_path,
            )
            execute(
                """
                INSERT INTO follow_ups (visit_id, outlet_code, bdm_code, due_date, action_item, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'open', ?)
                """,
                ("APP_V1", "OA0002", "BDM001", tomorrow, "Share new scheme", today.isoformat()),
                db_path=db_path,
            )

            empty_hist = pd.DataFrame(columns=["visit_id", "bdm_code", "outlet_code", "visit_date"])
            empty_hist["visit_date"] = pd.to_datetime(empty_hist["visit_date"])
            self.assertEqual(
                count_visits_today(empty_hist, "BDM001", target_date=today, db_path=db_path),
                1,
            )

            fu = get_pending_followups("BDM001", reference_date=today, db_path=db_path)
            self.assertEqual(len(fu), 2)
            self.assertEqual(int(fu["is_overdue"].sum()), 1)


if __name__ == "__main__":
    unittest.main()
