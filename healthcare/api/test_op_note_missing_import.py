# Copyright (c) 2026, Healthcare contributors
# See license.txt

import contextlib
from datetime import date, time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api import op_note_missing_import as module
from healthcare.api.op_note_missing_import import (
	MISSING_ROWS,
	_records,
)

VISIT_854015 = ("854015", "862043", "2026-07-14", "1", "1", "Patient Progress Note (Doctor)")
VISIT_856569 = ("856569", "858432", "2026-08-30", "2", "296", "Patient Progress Note (Doctor)")

VISIT_FIELDS = {
	"name": "1000020",
	"patient_name": "Abdulla Abdulrasool",
	"practitioner": "",
	"cost_center": "Serene Hospital - SPH",
	"inpatient_record": None,
	"encounter_date": date(2026, 7, 14),
	"encounter_time": time(17, 44),
	"encounter_comment": "",
}


def _plan_for(
	*,
	present=None,
	visit="1000020",
	oracle_text=None,
	oracle_row=True,
	source=module.SOURCE_VISIT,
	comment="",
	patient_exists=True,
	oracle_errors=(),
):
	"""``_plan`` of one sheet row against a stubbed Oracle and ERPNext."""
	records = (VISIT_854015,)
	texts = {}
	if oracle_row:
		# The module reads Oracle text through _cell_text, which strips it.
		text = (oracle_text or "").strip()
		texts["854015"] = {
			"text": text,
			"source": source,
			"length": len(text),
			"oracle_date": "2026-07-14",
			"cr_id": "1",
			"cr_date": "2026-07-14 09:00:00",
		}
	visit_rows = {"1000020": {**VISIT_FIELDS, "encounter_comment": comment}} if visit else {}
	with (
		patch.object(module, "MISSING_ROWS", records),
		patch.object(module, "_resolve_visits", return_value={"854015": visit}),
		patch.object(module, "_present_notes", return_value=present or {}),
		patch.object(module, "_oracle_texts", return_value=(texts, list(oracle_errors))),
		patch.object(module, "_visit_rows", return_value=visit_rows),
		patch.object(module, "_source_label", return_value="stub"),
		patch.object(
			module.frappe.db,
			"exists",
			side_effect=lambda dt, name: patient_exists if dt == "Patient" else True,
		),
	):
		plans, errors, label = module._plan()
	return plans[0], errors, label


def _creatable_plan(status="creatable"):
	return {
		"visit_num": "854015",
		"patient": "862043",
		"visit": "1000020",
		"visit_date": "2026-07-14",
		"visit_type_num": "1",
		"oracle_doctor": "268",
		"section": "Psychology Notes",
		"note_type": "Psychologist Note",
		"status": status,
		"note": "",
		"existing_note_type": "",
		"text": "patient is calm and sleeping better",
		"text_source": module.SOURCE_VISIT,
		"text_length": 32,
		"cr_id": "268",
		"cr_date": "2026-07-14 09:00:00",
	}


class TestSheetRows(IntegrationTestCase):
	def test_the_113_rows_of_both_sheets(self):
		self.assertEqual(len(MISSING_ROWS), 113)
		self.assertEqual(len({row[0] for row in MISSING_ROWS}), 113)
		self.assertEqual(len(MISSING_ROWS) - 37, 76)

	def test_the_visit_and_note_sheet_comes_first(self):
		self.assertEqual(MISSING_ROWS[0], VISIT_854015)
		self.assertIn(VISIT_856569, MISSING_ROWS[:37])
		self.assertIn(
			("31197", "851577", "2017-01-31", "4", "44", "Patient Progress Note (Doctor)"),
			MISSING_ROWS,
		)
		# The 38th row is the first one of "Missing - Add Note (76)".
		self.assertEqual(MISSING_ROWS[37][0], "5495")

	def test_records_normalise_the_numbers(self):
		records = _records()
		self.assertEqual(len(records), 113)
		first = records[0]
		self.assertEqual(first["visit_num"], "854015")
		self.assertEqual(first["patient"], "862043")
		self.assertEqual(first["visit_date"], "2026-07-14")
		self.assertEqual(first["visit_type_num"], "1")
		self.assertEqual(first["note_type"], "Doctor Progress Note")

	def test_the_section_map_sets_the_note_type(self):
		by_visit = {record["visit_num"]: record for record in _records()}
		self.assertEqual(by_visit["856214"]["note_type"], "Psychologist Note")
		self.assertEqual(by_visit["856214"]["section"], "Psychology Notes")

	def test_an_unknown_section_leaves_the_type_open(self):
		rows = (("854015", "862043", "2026-07-14", "1", "1", "Something else"),)
		with patch.object(module, "MISSING_ROWS", rows):
			self.assertIsNone(_records()[0]["note_type"])

	def test_repeated_visit_numbers_are_dropped_once(self):
		rows = (VISIT_854015,) * 2
		with patch.object(module, "MISSING_ROWS", rows):
			self.assertEqual(len(_records()), 1)


class TestPlan(IntegrationTestCase):
	def test_a_note_that_is_already_on_the_visit_is_only_counted(self):
		plan, _, _ = _plan_for(
			present={
				"854015": {"name": "CN-222836", "clinical_note_type": "Doctor Progress Note"}
			}
		)
		self.assertEqual(plan["status"], "present")
		self.assertEqual(plan["note"], "CN-222836")
		self.assertEqual(plan["existing_note_type"], "Doctor Progress Note")
		# Nothing of a present row is written, so its text is not carried along.
		self.assertEqual(plan["text"], "")
		self.assertEqual(plan["text_length"], 0)

	def test_the_visit_number_is_resolved_to_the_existing_visit(self):
		# 854015 was never imported: ERPNext already had visit 1000020 that day.
		plan, _, _ = _plan_for(oracle_text="patient is stable")
		self.assertEqual(plan["visit"], "1000020")
		self.assertEqual(plan["status"], "creatable")
		self.assertEqual(plan["text"], "patient is stable")
		self.assertEqual(plan["text_source"], module.SOURCE_VISIT)
		self.assertEqual(plan["text_length"], 17)

	def test_the_note_type_follows_the_correct_section(self):
		plan, _, _ = _plan_for(oracle_text="patient is calm")
		self.assertEqual(plan["note_type"], "Doctor Progress Note")
		by_visit = {record["visit_num"]: record for record in _records()}
		self.assertEqual(by_visit["97341"]["note_type"], "Psychologist Note")

	def test_an_empty_oracle_note_is_blank(self):
		plan, _, _ = _plan_for(oracle_text="\n")
		self.assertEqual(plan["status"], "blank")
		self.assertEqual(plan["text_length"], 0)

	def test_a_visit_that_is_not_in_erpnext_is_reported(self):
		plan, _, _ = _plan_for(visit=None, oracle_text="patient is stable")
		self.assertEqual(plan["status"], "no_visit")
		self.assertIsNone(plan["visit"])

	def test_a_patient_that_is_not_in_erpnext_is_reported(self):
		plan, _, _ = _plan_for(patient_exists=False, oracle_text="patient is stable")
		self.assertEqual(plan["status"], "no_patient")

	def test_a_visit_without_an_oracle_row_is_reported(self):
		plan, errors, _ = _plan_for(oracle_row=False)
		self.assertEqual(plan["status"], "not_in_oracle")
		self.assertEqual(errors, [])

	def test_an_unreadable_oracle_leaves_the_text_unknown(self):
		plan, errors, _ = _plan_for(oracle_row=False, oracle_errors=("VISIT_00_01: boom",))
		self.assertEqual(plan["status"], "unknown")
		self.assertEqual(errors, ["VISIT_00_01: boom"])

	def test_the_visit_review_details_are_used_when_oracle_is_silent(self):
		# 95648 has its note in Patient Visit.encounter_comment already.
		plan, _, _ = _plan_for(oracle_row=False, comment="INSOMNIA\nADDICT ON LYRICA")
		self.assertEqual(plan["status"], "creatable")
		self.assertEqual(plan["text_source"], module.SOURCE_COMMENT)
		self.assertIn("INSOMNIA", plan["text"])

	def test_a_visit_link_alone_counts_as_present(self):
		plan, _, _ = _plan_for(
			present={"854015": {"name": "CN-223942", "clinical_note_type": "Doctor Progress Note"}}
		)
		self.assertEqual(plan["status"], "present")
		self.assertEqual(plan["note"], "CN-223942")


class TestOracleTexts(IntegrationTestCase):
	def test_the_longest_history_version_is_taken(self):
		def rows(table, key_field, keys, **kwargs):
			if table == module.OP_TABLE:
				return []
			return [
				{
					"VISIT_NUM": "97341",
					"VISIT_DIAGNOSIS_DETAIL": "short",
					"CR_DATE": "2023-09-04 17:19:19",
				},
				{
					"VISIT_NUM": "97341",
					"VISIT_DIAGNOSIS_DETAIL": "the longer note",
					"CR_DATE": "2023-09-04 17:19:38",
				},
				{
					"VISIT_NUM": "97341",
					"VISIT_DIAGNOSIS_DETAIL": "",
					"CR_DATE": "2023-09-04 17:20:00",
				},
			]

		with (
			patch.object(module, "_table_rows", side_effect=rows),
			patch.object(module, "_history_available", return_value=True),
		):
			texts, errors = module._oracle_texts(["97341"])

		self.assertEqual(texts["97341"]["text"], "the longer note")
		self.assertEqual(texts["97341"]["source"], module.SOURCE_HISTORY)
		self.assertEqual(errors, [])

	def test_a_blank_current_row_is_kept_for_the_report(self):
		def rows(table, key_field, keys, **kwargs):
			if table == module.OP_TABLE:
				return [{"VISIT_NUM": "35937", "VISIT_DIAGNOSIS_DETAIL": "\n", "CR_ID": "13"}]
			return []

		with (
			patch.object(module, "_table_rows", side_effect=rows),
			patch.object(module, "_history_available", return_value=True),
		):
			texts, errors = module._oracle_texts(["35937"])

		self.assertEqual(texts["35937"]["text"], "")
		self.assertEqual(texts["35937"]["source"], module.SOURCE_VISIT)
		self.assertEqual(errors, [])

	def test_the_history_table_is_not_read_without_an_upload(self):
		calls = []

		def rows(table, key_field, keys, **kwargs):
			calls.append(table)
			return []

		with (
			patch.object(module, "_table_rows", side_effect=rows),
			patch.object(module, "_history_available", return_value=False),
		):
			texts, _ = module._oracle_texts(["97341"])

		self.assertEqual(texts, {})
		self.assertEqual(calls, [module.OP_TABLE])


class TestSummary(IntegrationTestCase):
	def _plan(self, status, **extra):
		plan = {
			"visit_num": "1",
			"patient": "862043",
			"status": status,
			"visit": "",
			"visit_date": "",
			"oracle_doctor": "",
			"note_type": "",
			"existing_note_type": "",
			"note": "",
			"text_length": 0,
			"text_source": "",
			"cr_id": "",
		}
		plan.update(extra)
		return plan

	def test_the_summary_counts_every_bucket(self):
		plans = [
			self._plan("present"),
			self._plan("creatable"),
			self._plan("blank"),
			self._plan("not_in_oracle"),
			self._plan("unknown"),
			self._plan("no_visit"),
			self._plan("no_patient"),
		]
		summary = module._summary(plans, ["boom"], "stub", dry_run=1)

		self.assertEqual(summary["requested"], 7)
		self.assertEqual(summary["already_present"], 1)
		self.assertEqual(summary["creatable_count"], 1)
		self.assertEqual(summary["blank"], 1)
		self.assertEqual(summary["not_in_oracle"], 1)
		self.assertEqual(summary["unknown"], 1)
		self.assertEqual(summary["no_visit"], 1)
		self.assertEqual(summary["no_patient"], 1)
		self.assertEqual(summary["oracle_errors"], 1)
		self.assertEqual(summary["dry_run"], 1)
		self.assertIn("can be attached", summary["message"])

	def test_the_source_names_both_sheets(self):
		summary = module._summary([], [], "stub", dry_run=1)
		self.assertIn("Missing - Visit+Note (37)", summary["source"])
		self.assertIn("Missing - Add Note (76)", summary["source"])
		self.assertIn("113 visits", summary["source"])

	def test_an_unreadable_oracle_asks_for_the_export(self):
		summary = module._summary([self._plan("unknown")], [], "stub", dry_run=1)
		self.assertIn("upload the current export", summary["message"])

	def test_no_hint_when_every_row_was_read(self):
		summary = module._summary([self._plan("creatable")], [], "stub", dry_run=1)
		self.assertNotIn("current export", summary["message"])

	def test_a_sample_carries_the_text_source_label(self):
		summary = module._summary(
			[self._plan("creatable", text_source=module.SOURCE_HISTORY, text_length=367)],
			[],
			"stub",
			dry_run=1,
		)
		self.assertIn("earlier version", summary["creatable_sample"][0]["text_source"])
		self.assertEqual(summary["creatable_sample"][0]["text_length"], 367)


class TestCreateNote(IntegrationTestCase):
	def _create(self):
		captured = {}

		class _Doc:
			def __init__(self, data):
				self.data = data
				self.name = "CN-999999"
				self.flags = frappe._dict()
				captured["data"] = data

			def insert(self):
				captured["inserted"] = True

		with (
			patch.object(module, "_visit_rows", return_value={"1000020": VISIT_FIELDS}),
			patch.object(module.frappe.db, "exists", return_value=True),
			patch.object(module, "_get_or_create_clinical_note_type"),
			patch.object(module, "_remember_oracle_visit_number"),
			patch.object(module, "_apply_legacy_flags"),
			patch.object(
				module,
				"_resolve_author",
				return_value={"practitioner": "", "username": "Sana Saleem", "cr_id": "268"},
			),
			patch.object(module.frappe, "get_doc", side_effect=lambda data: _Doc(data)),
		):
			result = module._create_note(_creatable_plan())
		return result, captured

	def test_the_note_takes_the_op_import_shape(self):
		result, captured = self._create()
		self.assertEqual(result["name"], "CN-999999")
		self.assertTrue(captured["inserted"])
		data = captured["data"]
		self.assertEqual(data["trans_no"], "OPDX-854015")
		self.assertEqual(data["reference_doc"], "Patient Visit")
		self.assertEqual(data["reference_name"], "1000020")
		self.assertEqual(data["reference_document"], "1000020")
		self.assertEqual(data["clinical_note_type"], "Psychologist Note")
		self.assertEqual(data["medical_role"], "Psychologist")
		self.assertEqual(data["posting_date"].strftime("%Y-%m-%d %H:%M"), "2026-07-14 17:44")
		self.assertIn("patient is calm", data["note"])
		self.assertEqual(data["cost_center"], "Serene Hospital - SPH")
		self.assertEqual(data["cr_id"], "268")

	def test_the_username_falls_back_to_the_oracle_author(self):
		_, captured = self._create()
		self.assertEqual(captured["data"]["username"], "Sana Saleem")

	def test_the_visit_number_is_stamped_on_the_visit(self):
		class _Doc:
			def __init__(self):
				self.name = "CN-1"
				self.flags = frappe._dict()

			def insert(self):
				return None

		with (
			patch.object(module, "_visit_rows", return_value={"1000020": VISIT_FIELDS}),
			patch.object(module.frappe.db, "exists", return_value=True),
			patch.object(module, "_get_or_create_clinical_note_type"),
			patch.object(module, "_remember_oracle_visit_number") as remember,
			patch.object(module, "_apply_legacy_flags"),
			patch.object(
				module,
				"_resolve_author",
				return_value={"practitioner": "", "username": "", "cr_id": "268"},
			),
			patch.object(module.frappe, "get_doc", side_effect=lambda data: _Doc()),
		):
			module._create_note(_creatable_plan())
		remember.assert_called_once_with("1000020", "854015")


class TestUpdate(IntegrationTestCase):
	def test_every_creatable_row_is_attached_and_committed(self):
		plan = _creatable_plan()
		created = {
			"visit_num": "854015",
			"visit": "1000020",
			"name": "CN-223999",
			"patient": "862043",
			"note_type": "Psychologist Note",
			"text_source": "Oracle VISIT_00_01 note",
			"text_length": 32,
		}
		with (
			patch.object(module, "_create_note", return_value=created) as create,
			patch.object(module.frappe.db, "commit") as commit,
			patch.object(module, "_log_audit"),
		):
			result = module._update([plan])

		create.assert_called_once_with(plan)
		self.assertEqual(commit.call_count, 1)
		self.assertEqual(result["created"], 1)
		self.assertEqual(result["errors"], 0)
		self.assertEqual(result["created_sample"][0]["name"], "CN-223999")

	def test_nothing_is_written_when_no_row_is_creatable(self):
		with patch.object(module, "_create_note") as create:
			result = module._update([_creatable_plan(status="blank")])
		self.assertEqual(result["created"], 0)
		create.assert_not_called()

	def test_a_creatable_row_without_text_is_skipped(self):
		plan = _creatable_plan()
		plan["text"] = "  \n "
		with patch.object(module, "_create_note") as create:
			result = module._update([plan])
		self.assertEqual(result["created"], 0)
		create.assert_not_called()

	def test_a_failing_row_is_rolled_back_and_reported(self):
		with (
			patch.object(module, "_create_note", side_effect=Exception("Visit 1000020 is gone")),
			patch.object(module.frappe.db, "rollback") as rollback,
			patch.object(module.frappe, "log_error"),
			patch.object(module, "_log_audit"),
		):
			result = module._update([_creatable_plan()])

		rollback.assert_called_once()
		self.assertEqual(result["created"], 0)
		self.assertEqual(result["errors"], 1)
		self.assertIn("Visit 1000020 is gone", result["error_sample"][0]["error"])

	def test_the_run_is_written_to_the_error_log(self):
		with (
			patch.object(module, "_create_note", return_value={"visit_num": "854015", "name": "CN-1"}),
			patch.object(module.frappe.db, "commit"),
			patch.object(module.frappe, "log_error") as log_error,
		):
			module._update([_creatable_plan()])
		self.assertIn("1 created", log_error.call_args.kwargs["title"])


class TestEndpoints(IntegrationTestCase):
	def test_preview_only_counts(self):
		plan = _creatable_plan()
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update") as update,
		):
			counts = module.preview_op_note_missing_import()
		update.assert_not_called()
		self.assertEqual(counts["dry_run"], 1)
		self.assertEqual(counts["creatable_count"], 1)
		self.assertEqual(counts["oracle_source"], "stub")

	def test_run_with_dry_run_only_counts(self):
		plan = _creatable_plan()
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update") as update,
		):
			result = module.run_op_note_missing_import(dry_run=1)
		update.assert_not_called()
		self.assertEqual(result["dry_run"], 1)
		self.assertNotIn("created", result)

	def test_run_reports_the_count_of_notes_added(self):
		plan = _creatable_plan()
		created = {
			"created": 1,
			"errors": 0,
			"created_sample": [{"visit_num": "854015", "name": "CN-223999"}],
			"error_sample": [],
		}
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()),
			patch.object(module, "_plan", return_value=([plan], [], "stub")),
			patch.object(module, "_update", return_value=created) as update,
		):
			result = module.run_op_note_missing_import(dry_run=0)

		update.assert_called_once()
		self.assertEqual(result["created"], 1)
		self.assertEqual(result["added_count"], 1)
		self.assertEqual(result["dry_run"], 0)
		self.assertIn("Added 1 Clinical Note(s)", result["message"])

	def test_the_uploads_are_handed_to_the_source(self):
		with (
			patch.object(module, "_source", return_value=contextlib.nullcontext()) as source,
			patch.object(module, "_plan", return_value=([], [], "stub")),
		):
			module.preview_op_note_missing_import(
				file_url="/files/VISIT_00_01.xlsx",
				history_file_url="/files/VISIT_00_01_HISTORY.xlsx",
			)
		source.assert_called_once_with("/files/VISIT_00_01.xlsx", "/files/VISIT_00_01_HISTORY.xlsx")

