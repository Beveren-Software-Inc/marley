# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api.clinical_note_opdx_visit_backfill import (
	_oracle_visit_num,
	backfill_opdx_visit_link,
)


class TestClinicalNoteOpdxVisitBackfill(UnitTestCase):
	def test_oracle_visit_num_from_trans_no(self):
		self.assertEqual(_oracle_visit_num("OPDX-859641"), "859641")
		self.assertIsNone(_oracle_visit_num("OPHX-1"))
		self.assertIsNone(_oracle_visit_num(""))

	def test_backfill_links_unique_same_day_visit(self):
		row = type(
			"R",
			(),
			{
				"name": "CN-1",
				"patient": "855558",
				"posting_date": "2026-07-05",
				"trans_no": "OPDX-136878",
				"reference_doctype": None,
				"reference_document": None,
				"reference_doc": None,
				"reference_name": None,
				"inpatient_admission": None,
			},
		)()
		updates = {}

		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.get_value",
			side_effect=lambda *args, **kwargs: row
			if args[0] == "Clinical Note"
			else None,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._same_day_visits",
			return_value=["1000366"],
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.exists",
			return_value=False,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.set_value",
			side_effect=lambda *args, **kwargs: updates.update(args[2] if len(args) > 2 else {}),
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._remember_oracle_visit_number"
		) as remember:
			result = backfill_opdx_visit_link("CN-1")

		self.assertEqual(result["status"], "ok")
		self.assertEqual(result["visit"], "1000366")
		self.assertEqual(updates["reference_document"], "1000366")
		remember.assert_called_once_with("1000366", "136878")

	def test_backfill_skips_ambiguous_without_oracle_row(self):
		row = type(
			"R",
			(),
			{
				"name": "CN-2",
				"patient": "855558",
				"posting_date": "2026-07-05",
				"trans_no": "OPDX-1",
				"reference_doctype": None,
				"reference_document": None,
				"reference_doc": None,
				"reference_name": None,
				"inpatient_admission": None,
			},
		)()
		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.get_value",
			return_value=row,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._same_day_visits",
			return_value=["A", "B"],
		):
			result = backfill_opdx_visit_link("CN-2", oracle_by_visit={})
		self.assertEqual(result["status"], "skip_no_oracle_row")

	def test_backfill_ambiguous_uses_oracle_identity(self):
		row = type(
			"R",
			(),
			{
				"name": "CN-3",
				"patient": "855558",
				"posting_date": "2026-07-05",
				"trans_no": "OPDX-859641",
				"reference_doctype": None,
				"reference_document": None,
				"reference_doc": None,
				"reference_name": None,
				"inpatient_admission": None,
			},
		)()
		oracle_row = {
			"VISIT_NUM": "859641",
			"VISIT_DATE": "2026-07-05",
			"VISIT_TYPE_NUM": "2",
		}
		updates = {}
		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.get_value",
			side_effect=lambda *args, **kwargs: row
			if args[0] == "Clinical Note"
			else None,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._same_day_visits",
			return_value=["A", "B"],
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._resolve_patient_visit",
			return_value="1009999",
		) as resolve, patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.exists",
			return_value=False,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.set_value",
			side_effect=lambda *args, **kwargs: updates.update(
				args[2] if len(args) > 2 else {}
			),
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._remember_oracle_visit_number"
		):
			result = backfill_opdx_visit_link(
				"CN-3", oracle_by_visit={"859641": oracle_row}
			)

		self.assertEqual(result["status"], "ok")
		self.assertEqual(result["via"], "oracle_identity")
		self.assertEqual(result["visit"], "1009999")
		resolve.assert_called_once()
		self.assertEqual(updates["reference_document"], "1009999")
