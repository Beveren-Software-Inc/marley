"""get_inpatient_records status filter regressions; no DB access."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import frappe
from healthcare.api import inpatient_admission


class InpatientRecordsStatusFilterTest(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.enterContext(patch.object(frappe, "db", self.db, create=True))
        self.enterContext(
            patch.object(
                inpatient_admission,
                "_annotate_discharge_in_progress",
                side_effect=lambda records: None,
            )
        )
        # Both are imported lazily inside get_inpatient_records.
        self.enterContext(
            patch("healthcare.api.common.get_permitted_cost_centers", return_value=None)
        )
        self.enterContext(patch("healthcare.api.common.fill_missing_patient_names"))
        self.enterContext(
            patch("healthcare.api.common.fill_missing_practitioner_names")
        )
        self.enterContext(patch.object(frappe, "get_all", return_value=[]))
        self.sql_calls = []

        def fake_sql(query, params=None, as_dict=False):
            self.sql_calls.append((query, dict(params or {})))
            if "COUNT(*)" in query:
                return [SimpleNamespace(cnt=1)]
            return [frappe._dict(name="HLC-ADM-0001", status="Admitted")]

        self.db.sql.side_effect = fake_sql

    def _record_query(self):
        return next(
            query
            for query, _ in self.sql_calls
            if "FROM `tabInpatient Admission` ia" in query and "COUNT(*)" not in query
        )

    def test_single_status_uses_equality(self):
        """Existing single-status callers keep the exact-match filter."""
        result = inpatient_admission.get_inpatient_records(status="Admitted")

        self.assertIn("ia.status = %(status)s", self._record_query())
        self.assertEqual(self.sql_calls[-1][1]["status"], "Admitted")
        self.assertEqual(result["total_count"], 1)

    def test_comma_separated_statuses_use_in_clause(self):
        """Navbar IP picker: discharge-scheduled patients are still in-house."""
        result = inpatient_admission.get_inpatient_records(
            status="Admitted,Discharge Scheduled"
        )

        query = self._record_query()
        params = self.sql_calls[-1][1]
        self.assertIn("ia.status IN (%(status_0)s, %(status_1)s)", query)
        self.assertEqual(params["status_0"], "Admitted")
        self.assertEqual(params["status_1"], "Discharge Scheduled")
        self.assertEqual(result["total_count"], 1)

    def test_blank_status_values_do_not_filter(self):
        """A stray comma must not produce an empty `IN ()` clause."""
        inpatient_admission.get_inpatient_records(status=",")

        self.assertFalse(
            any("ia.status" in query for query, _ in self.sql_calls),
            "blank status list should skip the status condition entirely",
        )


if __name__ == "__main__":
    unittest.main()
