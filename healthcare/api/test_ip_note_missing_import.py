# Copyright (c) 2026, Healthcare contributors
# See license.txt

import contextlib
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api import ip_note_missing_import as module
from healthcare.api.ip_note_missing_import import (
	MISSING_ROWS,
	_records,
)

ORACLE_ROW = {
	"TRANS_NUM": "14222",
	"ADMISSION_NUM": "794",
	"DIAGNOSES_FLAG": "1",
	"DIAGNOSES_DESC": "Patient is stable, continue the same medication.",
	"DIAGNOSES_DATE": "2019-11-15 00:00:00",
	"DIAGNOSES_TIME": "11:00",
	"CR_ID": "31",
}


def _plan_for(row, *, present=None, admission="794", patient_exists=True, note_name_free=True):
	"""``_plan`` of one sheet row against a stubbed Oracle and a stubbed ERPNext."""
	records = (
		(
			row["TRANS_NUM"],
			row.get("ADMISSION_NUM") or "",
			"854801",
			"2019-11-15",
			row.get("CR_ID") or "",
			41,
		),
	)
	exists = {
		("Patient", "854801"): patient_exists,
		("Clinical Note", row["TRANS_NUM"]): not note_name_free,
	}
	with (
		patch.object(module, "MISSING_ROWS", records),
		patch.object(module, "_present_notes", return_value=present or {}),
		patch.object(module, "_oracle_rows", return_value=({row["TRANS_NUM"]: row}, [])),
		patch.object(module, "_source_label", return_value="stub"),
		patch.object(
			module, "_resolve_inpatient_admission", return_value=admission
		),
		patch.object(module, "_series_note_name", return_value="9"),
		patch.object(frappe.db, "exists", side_effect=lambda dt, name: exists.get((dt, name), False)),
	):
		plans, errors, label = module._plan()
	return plans[0], errors, label


def _updatable_plan(status="updatable"):
	"""The plan entry of one sheet row that is ready to be created."""
	return {
		"trans_num": "14222",
		"admission_num": "794",
		"patient": "854801",
		"note_date": "2019-11-15",
		"cr_id": "31",
		"sheet_length": 41,
		"status": status,
		"note": "",
		"note_type": "",
		"fresh_name": None,
		"admission": "794",
	}


class TestSheetRows(IntegrationTestCase):
	def test_the_83_migrate_rows_of_the_missing_sheet(self):
		self.assertEqual(len(MISSING_ROWS), 83)
		trans_nums = [row[0] for row in MISSING_ROWS]
		self.assertEqual(len(set(trans_nums)), 83)
		self.assertIn(("14222", "794", "854801", "2019-11-15", "31", 41), MISSING_ROWS)
		self.assertIn(("109317", "2091", "852384", "2025-05-15", "281", 1265), MISSING_ROWS)

	def test_the_one_to_three_character_rows_are_not_migrated(self):
		# Sheet "Missing" marks those 182 rows "skip (1-3 chars)".
		self.assertEqual([row for row in MISSING_ROWS if row[5] <= 3], [])

	def test_records_normalise_the_numbers(self):
		records = _records()
		self.assertEqual(len(records), 83)
		first = records[0]
		self.assertEqual(first["trans_num"], "14222")
		self.assertEqual(first["admission_num"], "794")
		self.assertEqual(first["patient"], "854801")
		self.assertEqual(first["note_date"], "2019-11-15")
		self.assertEqual(first["cr_id"], "31")
		self.assertEqual(first["sheet_length"], 41)

	def test_repeated_numbers_are_dropped_once(self):
		rows = (("14222", "794", "854801", "2019-11-15", "31", 41),) * 2
		with patch.object(module, "MISSING_ROWS", rows):
			self.assertEqual(len(_records()), 1)


class TestPlan(IntegrationTestCase):
	def test_a_note_that_is_already_stored_is_only_counted(self):
		plan, _, _ = _plan_for(
			ORACLE_ROW, present={"14222": {"name": "14222", "clinical_note_type": "Doctor Progress Note"}}
		)
		self.assertEqual(plan["status"], "present")
		self.assertEqual(plan["note"], "14222")
		self.assertEqual(plan["note_type"], "Doctor Progress Note")

	def test_text_with_real_words_is_updatable(self):
		plan, errors, label = _plan_for(ORACLE_ROW)
		self.assertEqual(errors, [])
		self.assertEqual(label, "stub")
		self.assertEqual(plan["status"], "updatable")
		self.assertEqual(plan["admission"], "794")
		self.assertEqual(plan["oracle_length"], len(ORACLE_ROW["DIAGNOSES_DESC"]))
		self.assertEqual(plan["oracle_date"], "2019-11-15")
		self.assertIsNone(plan["fresh_name"])

	def test_a_note_of_line_breaks_only_is_blank(self):
		# 14222 in the sheet has LEN 41 and is 41 newlines in Oracle.
		row = {**ORACLE_ROW, "DIAGNOSES_DESC": "\n" * 41}
		plan, _, _ = _plan_for(row)
		self.assertEqual(plan["sheet_length"], 41)
		self.assertEqual(plan["oracle_length"], 0)
		self.assertEqual(plan["status"], "blank")

	def test_spaces_and_tabs_are_blank_too(self):
		plan, _, _ = _plan_for({**ORACLE_ROW, "DIAGNOSES_DESC": " \t \n "})
		self.assertEqual(plan["status"], "blank")

	def test_a_note_that_oracle_does_not_return_is_reported(self):
		with (
			patch.object(module, "MISSING_ROWS", (("14222", "794", "854801", "2019-11-15", "31", 41),)),
			patch.object(module, "_present_notes", return_value={}),
			patch.object(module, "_oracle_rows", return_value=({}, [])),
			patch.object(module, "_source_label", return_value="stub"),
		):
			plans, errors, _ = module._plan()
		self.assertEqual(plans[0]["status"], "not_in_oracle")
		self.assertEqual(errors, [])

	def test_an_unreachable_oracle_asks_for_the_export(self):
		with (
			patch.object(module, "MISSING_ROWS", (("14222", "794", "854801", "2019-11-15", "31", 41),)),
			patch.object(module, "_present_notes", return_value={}),
			patch.object(
				module,
				"_oracle_rows",
				return_value=({}, ["IP_ADMISSION_DIAGNOSES TRANS_NUM=14222: could not be read from Oracle"]),
			),
		):
			with self.assertRaises(frappe.ValidationError) as raised:
				module._plan()
		self.assertIn("Upload the export", str(raised.exception))

	def test_a_patient_that_is_not_in_erpnext_is_reported(self):
		plan, _, _ = _plan_for(ORACLE_ROW, patient_exists=False)
		self.assertEqual(plan["status"], "no_patient")

	def test_an_admission_that_is_not_in_erpnext_is_reported(self):
		plan, _, _ = _plan_for(ORACLE_ROW, admission=None)
		self.assertEqual(plan["status"], "no_admission")

	def test_a_taken_note_name_forces_a_fresh_series_name(self):
		plan, _, _ = _plan_for(ORACLE_ROW, note_name_free=False)
		self.assertEqual(plan["status"], "updatable")
		self.assertEqual(plan["fresh_name"], "9")


class TestSummary(IntegrationTestCase):
	def test_the_summary_counts_every_bucket(self):
		plans = [
			{"trans_num": "1", "status": "present"},
			{"trans_num": "2", "status": "updatable"},
			{"trans_num": "3", "status": "blank"},
			{"trans_num": "4", "status": "not_in_oracle"},
			{"trans_num": "5", "status": "no_admission"},
			{"trans_num": "6", "status": "no_patient"},
		]
		for plan in plans:
			plan.update(
				{
					"patient": "1",
					"admission_num": "",
					"note_date": "",
					"sheet_length": 0,
					"note": "",
					"note_type": "",
					"fresh_name": None,
					"admission": None,
				}
			)

		summary = module._summary(plans, ["boom"], "stub", dry_run=1)

		self.assertEqual(summary["requested"], 6)
		self.assertEqual(summary["already_present"], 1)
		self.assertEqual(summary["updatable_count"], 1)
		self.assertEqual(summary["blank"], 1)
		self.assertEqual(summary["not_in_oracle"], 1)
		self.assertEqual(summary["no_admission"], 1)
		self.assertEqual(summary["no_patient"], 1)
		self.assertEqual(summary["oracle_errors"], 1)
		self.assertEqual(summary["dry_run"], 1)
		self.assertIn("would be created", summary["message"])

	def test_the_source_names_the_sheet(self):
		summary = module._summary([], [], "stub", dry_run=1)
		self.assertIn("sheet Missing", summary["source"])
		self.assertIn("83 notes", summary["source"])

	def test_notes_missing_from_oracle_mention_the_export_age(self):
		plans = [
			{
				"trans_num": "4",
				"status": "not_in_oracle",
				"patient": "1",
				"admission_num": "",
				"note_date": "",
				"sheet_length": 0,
				"note": "",
				"note_type": "",
				"fresh_name": None,
				"admission": None,
			}
		]
		summary = module._summary(plans, [], "stub", dry_run=1)
		self.assertIn("current export", summary["message"])

	def test_no_hint_when_every_row_was_found(self):
		summary = module._summary([], [], "stub", dry_run=1)
		self.assertNotIn("current export", summary["message"])


class TestUpdate(IntegrationTestCase):
	def _plan(self, status="updatable"):
		return _updatable_plan(status)

	def test_every_updatable_row_goes_through_the_ip_note_import(self):
		plan = self._plan()
		with (
			patch.object(module, "_oracle_rows", return_value=({"14222": ORACLE_ROW}, [])),
			patch.object(
				module,
				"upsert_clinical_note_from_row",
				return_value={
					"status": "created",
					"name": "14222",
					"clinical_note_type": "Doctor Progress Note",
				},
			) as upsert,
			patch.object(module.frappe.db, "commit"),
			patch.object(module, "_log_audit"),
		):
			result = module._update([plan])

		self.assertEqual(result["created"], 1)
		self.assertEqual(result["errors"], 0)
		self.assertEqual(result["created_sample"][0]["name"], "14222")
		self.assertEqual(result["created_sample"][0]["note_type"], "Doctor Progress Note")
		row = upsert.call_args.args[0]
		self.assertEqual(row["trans_num"], "14222")
		self.assertEqual(row["admission_num"], "794")
		self.assertEqual(upsert.call_args.kwargs["create_name"], None)

	def test_a_fresh_name_is_passed_on(self):
		plan = self._plan()
		plan["fresh_name"] = "9"
		with (
			patch.object(module, "_oracle_rows", return_value=({"14222": ORACLE_ROW}, [])),
			patch.object(
				module,
				"upsert_clinical_note_from_row",
				return_value={"status": "created", "name": "9"},
			) as upsert,
			patch.object(module.frappe.db, "commit"),
			patch.object(module, "_log_audit"),
		):
			module._update([plan])
		self.assertEqual(upsert.call_args.kwargs["create_name"], "9")

	def test_nothing_is_written_when_no_row_is_updatable(self):
		with patch.object(module, "upsert_clinical_note_from_row") as upsert:
			result = module._update([self._plan(status="blank")])
		self.assertEqual(result["created"], 0)
		upsert.assert_not_called()

	def test_a_failing_row_is_rolled_back_and_reported(self):
		plan = self._plan()
		with (
			patch.object(module, "_oracle_rows", return_value=({"14222": ORACLE_ROW}, [])),
			patch.object(
				module, "upsert_clinical_note_from_row", side_effect=Exception("Oracle admission 794 is gone")
			),
			patch.object(module.frappe.db, "rollback"),
			patch.object(module.frappe, "log_error"),
			patch.object(module, "_log_audit"),
		):
			result = module._update([plan])

		self.assertEqual(result["created"], 0)
		self.assertEqual(result["errors"], 1)
		self.assertIn("Oracle admission 794 is gone", result["error_sample"][0]["error"])


class TestEndpoints(IntegrationTestCase):
	def test_preview_only_counts(self):
		plan = _updatable_plan()
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update") as update,
		):
			counts = module.preview_ip_note_missing_import()
		update.assert_not_called()
		self.assertEqual(counts["dry_run"], 1)
		self.assertEqual(counts["updatable_count"], 1)
		self.assertEqual(counts["oracle_source"], "stub")

	def test_run_with_dry_run_only_counts(self):
		plan = _updatable_plan()
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update") as update,
		):
			result = module.run_ip_note_missing_import(dry_run=1)
		update.assert_not_called()
		self.assertEqual(result["dry_run"], 1)
		self.assertNotIn("created", result)

	def test_run_creates_and_reports(self):
		plan = _updatable_plan()
		created = {
			"created": 1,
			"errors": 0,
			"oracle_errors": 0,
			"created_sample": [{"trans_num": "14222", "name": "14222"}],
			"error_sample": [],
		}
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update", return_value=created) as update,
		):
			result = module.run_ip_note_missing_import(dry_run=0)

		update.assert_called_once()
		self.assertEqual(result["created"], 1)
		self.assertEqual(result["updatable_count"], 1)
		self.assertEqual(result["dry_run"], 0)
		self.assertIn("Created 1 Clinical Note(s)", result["message"])

	def test_the_file_url_is_handed_to_the_source(self):
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()) as source,
			patch.object(module, "_plan", return_value=([], [], "stub")),
		):
			module.preview_ip_note_missing_import(file_url="/private/files/x.xlsx")
		source.assert_called_once_with("/private/files/x.xlsx")

