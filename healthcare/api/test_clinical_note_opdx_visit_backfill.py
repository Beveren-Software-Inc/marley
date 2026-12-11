# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api.clinical_note_opdx_visit_backfill import (
	_oracle_visit_num,
	_resolve_by_identifier,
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
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._resolve_by_identifier",
			return_value=None,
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
			"healthcare.api.clinical_note_opdx_visit_backfill._resolve_by_identifier",
			return_value=None,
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

	def test_resolve_by_identifier_prefers_visit_named_after_oracle_number(self):
		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.exists",
			return_value=True,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.get_value",
			return_value="859983",
		):
			self.assertEqual(_resolve_by_identifier("859983", "859794"), "859794")

	def test_resolve_by_identifier_ignores_visit_of_another_patient(self):
		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.exists",
			return_value=True,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.get_value",
			return_value="111111",
		):
			self.assertIsNone(_resolve_by_identifier("859983", "859794"))

	def test_resolve_by_identifier_falls_back_to_old_trans_num(self):
		def exists(doctype, filters):
			if isinstance(filters, dict):
				return "1005554" if filters.get("old_trans_num") == "859799" else None
			return False

		with patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.exists",
			side_effect=exists,
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.has_column",
			return_value=True,
		):
			self.assertEqual(_resolve_by_identifier("861283", "859799"), "1005554")



	def test_backfill_ambiguous_links_by_exact_identifier_without_oracle_row(self):
		row = type(
			"R",
			(),
			{
				"name": "CN-4",
				"patient": "859983",
				"posting_date": "2026-11-05",
				"trans_no": "OPDX-859794",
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
			return_value=["1005559", "859794"],
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._resolve_by_identifier",
			return_value="859794",
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill.frappe.db.set_value",
			side_effect=lambda *args, **kwargs: updates.update(
				args[2] if len(args) > 2 else {}
			),
		), patch(
			"healthcare.api.clinical_note_opdx_visit_backfill._remember_oracle_visit_number"
		):
			result = backfill_opdx_visit_link("CN-4", oracle_by_visit={})

		self.assertEqual(result["status"], "ok")
		self.assertEqual(result["via"], "identifier")
		self.assertEqual(result["visit"], "859794")
		self.assertEqual(updates["reference_document"], "859794")
		self.assertEqual(updates["reference_doctype"], "Patient Visit")
