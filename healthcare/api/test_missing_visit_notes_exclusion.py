# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Non-clinical visit types must never get a Clinical Note from the Last Clean job.

Pharmacy (6), Medical Report (5), Payment Only (9), Discharge (10) and Daily Auto
Visit (11) are excluded both in the SQL selection and in the per-visit guard; a
visit skipped by one but selected by the other would loop the batch forever.
"""

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api import last_clean_missing_visit_notes as missing_notes


class MissingVisitNotesExclusionTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.flags.pop("_missing_visit_notes_type_maps", None)

	def test_legacy_codes_cover_pharmacy_medical_report_payment_discharge_daily_auto(self):
		codes = set(missing_notes._excluded_visit_type_legacy_codes())
		self.assertTrue({"5", "6", "9", "10", "11"}.issubset(codes), codes)

	def test_excluded_visit_types_are_skipped(self):
		cases = (
			{"visit_type": "Payment Only"},
			{"visit_type": "payment only"},
			{"visit_type": "Discharge"},
			{"visit_type": "Daily Auto Visit"},
			{"visit_type": "Medical Report"},
			{"visit_type": "Medical Report,"},
			{"visit_type": "PHARMACY"},
			{"old_visit_type_": "9"},  # Payment Only, legacy row with no visit_type
			{"old_visit_type_": "9.0"},
			{"old_visit_type_": "10"},  # Discharge
			{"old_visit_type_": "11"},  # Daily Auto Visit
			{"old_visit_type_": "5"},  # Medical Report
			{"old_visit_type_": "6"},  # Pharmacy
		)
		for visit in cases:
			with self.subTest(visit=visit):
				self.assertTrue(missing_notes._is_excluded_visit_type(visit))

	def test_clinical_visit_types_are_kept(self):
		cases = (
			{"visit_type": "New Visit", "old_visit_type_": "1"},
			{"visit_type": "Followup", "old_visit_type_": "2"},
			{"old_visit_type_": "7"},  # Psychology → Psychologist Note
			{"visit_type": "Lab Visit", "old_visit_type_": "8"},
			{"old_visit_type_": "4"},  # ECT Session
			{"old_visit_type_": ""},
		)
		for visit in cases:
			with self.subTest(visit=visit):
				self.assertFalse(missing_notes._is_excluded_visit_type(visit))

	def test_sql_filter_drops_excluded_codes_and_labels(self):
		type_sql, params = missing_notes._excluded_visit_type_sql()
		for code in ("5", "6", "9", "10", "11"):
			self.assertIn(code, params)
		self.assertIn("old_visit_type_", type_sql)

		for code in ("5", "6", "9", "10", "11"):
			with self.subTest(code=code):
				rows = frappe.db.sql(
					"SELECT pv.name FROM `tabPatient Visit` pv"
					" WHERE pv.old_visit_type_ = %s\n" + type_sql + " LIMIT 5",
					(code, *params),
				)
				self.assertFalse(rows, f"legacy code {code} must be filtered in SQL")

		rows = frappe.db.sql(
			"SELECT pv.name FROM `tabPatient Visit` pv"
			" WHERE pv.visit_type = 'Payment Only'\n" + type_sql + " LIMIT 5",
			tuple(params),
		)
		self.assertFalse(rows, "Payment Only visits must be filtered in SQL")

	def test_sql_filter_keeps_clinical_visits(self):
		type_sql, params = missing_notes._excluded_visit_type_sql()
		rows = frappe.db.sql(
			"SELECT pv.name FROM `tabPatient Visit` pv"
			" WHERE pv.old_visit_type_ = '2'\n" + type_sql + " LIMIT 5",
			tuple(params),
		)
		self.assertTrue(rows, "Followup (code 2) visits must still be selected")
