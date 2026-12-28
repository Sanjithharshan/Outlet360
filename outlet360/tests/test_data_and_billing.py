"""Unit tests for Outlet360 data_loader and billing_service."""

from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.billing_service import (
    aggregate_monthly_billing,
    build_outlet_performance_table,
    classify_outlet_status,
)
from services.data_loader import load_all_data


class TestDataLoaderAndBillingService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load_all_data(ROOT_DIR / "data")

    def test_real_data_loaded_and_mapped(self) -> None:
        self.assertEqual(len(self.data.bdms), 12)
        self.assertEqual(len(self.data.outlets), 820)
        self.assertEqual(len(self.data.billing_monthly), 2142)
        self.assertEqual(len(self.data.visits), 5904)

        integrity = self.data.validation_report["referential_integrity"]
        self.assertEqual(integrity["billing_orphan_outlets"], 0)
        self.assertEqual(integrity["visit_orphan_outlets"], 0)
        self.assertEqual(integrity["visit_orphan_bdms"], 0)
        self.assertEqual(integrity["unmapped_outlet_territories"], 0)

    def test_outlet_classification_rules(self) -> None:
        self.assertEqual(classify_outlet_status(0, 0, 0), "Never billed")
        self.assertEqual(classify_outlet_status(100000, 100000, 0), "Dormant")
        self.assertEqual(classify_outlet_status(150000, 100000, 50000), "Declining")
        self.assertEqual(classify_outlet_status(200000, 100000, 100000), "Active")
        # New outlet that started billing only in the latest 3 months
        self.assertEqual(classify_outlet_status(80000, 0, 80000), "Active")

    def test_missing_vs_zero_billing_and_division_by_zero(self) -> None:
        outlets = pd.DataFrame(
            {
                "outlet_code": ["O1", "O2", "O3"],
                "assigned_bdm_code": ["B1", "B1", "B1"],
            }
        )
        # O1: confirmed zero in prev month (2026-06), positive in latest (2026-07) -> MoM must be NaN (no div by 0)
        # O2: missing in latest month (2026-07), positive in prev month (2026-06) -> latest must be NaN
        # O3: positive in both -> MoM = +50%
        billing = pd.DataFrame(
            {
                "outlet_code": ["O1", "O1", "O2", "O3", "O3"],
                "month": ["2026-06", "2026-07", "2026-06", "2026-06", "2026-07"],
                "units": [0, 2, 1, 2, 3],
                "value": [0, 150000, 80000, 100000, 150000],
            }
        )
        visits = pd.DataFrame(columns=["visit_id", "outlet_code", "visit_date"])

        perf = build_outlet_performance_table(outlets, billing, visits).set_index("outlet_code")

        # O1: confirmed zero in prev_month_billing (0.0, not NaN), MoM is NaN
        self.assertEqual(perf.loc["O1", "prev_month_billing"], 0.0)
        self.assertEqual(perf.loc["O1", "confirmed_zero_months"], 1)
        self.assertEqual(perf.loc["O1", "missing_billing_months"], 0)
        self.assertTrue(math.isnan(perf.loc["O1", "mom_pct_change"]))

        # O2: missing in latest_month_billing (NaN, not 0.0)
        self.assertTrue(math.isnan(perf.loc["O2", "latest_month_billing"]))
        self.assertEqual(perf.loc["O2", "missing_billing_months"], 1)
        self.assertEqual(perf.loc["O2", "confirmed_zero_months"], 0)
        self.assertTrue(math.isnan(perf.loc["O2", "mom_pct_change"]))

        # O3: +50% MoM
        self.assertAlmostEqual(perf.loc["O3", "mom_pct_change"], 50.0)

    def test_real_performance_table_and_bdm_scoping(self) -> None:
        perf_all = build_outlet_performance_table(
            self.data.outlets, self.data.billing_monthly, self.data.visits
        )
        self.assertEqual(len(perf_all), 820)
        counts = perf_all["activity_status"].value_counts().to_dict()
        self.assertEqual(counts["Never billed"], 328)
        self.assertEqual(counts["Dormant"], 163)
        self.assertEqual(counts["Declining"], 107)
        self.assertEqual(counts["Active"], 222)

        # OA0807 has 0 visits
        oa0807 = perf_all.loc[perf_all["outlet_code"] == "OA0807"].iloc[0]
        self.assertEqual(oa0807["visit_count"], 0)
        self.assertTrue(pd.isna(oa0807["last_visit_date"]))

        # BDM001 (Chennai) has 61 outlets
        perf_b1 = build_outlet_performance_table(
            self.data.outlets,
            self.data.billing_monthly,
            self.data.visits,
            bdm_code="BDM001",
        )
        self.assertEqual(len(perf_b1), 61)

        monthly_b1 = aggregate_monthly_billing(
            self.data.billing_monthly, self.data.outlets, bdm_code="BDM001"
        )
        self.assertEqual(len(monthly_b1), 6)


if __name__ == "__main__":
    unittest.main()
