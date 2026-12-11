# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api.oracle_missing_diagnosis_cleanup import (
	DEFAULT_ENTRIES,
	ORACLE_MISSING_DIAGNOSES,
	TEST_ENTRIES,
	_classify,
	_clean_num,
	_date_only,
	_delete_entries,
	_differences,
	_parse_entry_names_from_excel,
	_resolve_entries,
	run_oracle_missing_diagnosis_cleanup,
)

# ``VD-61084`` from the checker's sheet, the row every drift test starts from.
SHEET_ENTRY = next(
	entry for entry in ORACLE_MISSING_DIAGNOSES if entry["name"] == "VD-61084"
)
SHEET_ROW = {
	"name": "VD-61084",
	"patient": "148667",
	"patient_name": "TEST PATIENT",
	"diagnosis": "50-47",
	"details": "",
	"posting_date": "2026-10-29 16:39:59",
	"diagnoses_time": "2026-10-29 16:39:59",
	"visit_num": "",
	"inpatient_admission": "2385",
	"owner": "Administrator",
}


class TestBuiltInList(IntegrationTestCase):
	def test_list_holds_the_35_checker_rows_plus_the_test_entry(self):
		names = [entry["name"] for entry in ORACLE_MISSING_DIAGNOSES]
		self.assertEqual(len(names), 35)
		self.assertEqual(len(set(names)), 35)
		self.assertEqual(len(TEST_ENTRIES), 1)
		self.assertEqual(TEST_ENTRIES[0]["name"], "VD-61055")
		self.assertEqual(len(DEFAULT_ENTRIES), 36)

	def test_every_row_names_a_medical_diagnosis_entry(self):
		for entry in DEFAULT_ENTRIES:
			self.assertRegex(entry["name"], r"^VD-\d+$")

	def test_repeated_patient_admission_rows_carry_different_codes(self):
		seen: dict[tuple, str] = {}
		for entry in ORACLE_MISSING_DIAGNOSES:
			key = (
				entry.get("patient"),
				entry.get("inpatient_admission") or entry.get("visit_num"),
			)
			diagnosis = entry.get("diagnosis")
			if key in seen and diagnosis:
				self.assertNotEqual(seen[key], diagnosis, entry["name"])
			seen[key] = diagnosis or ""


class TestCleanNum(IntegrationTestCase):
	def test_leading_zeros_are_ignored(self):
		self.assertEqual(_clean_num("0283613"), "283613")
		self.assertEqual(_clean_num(283613), "283613")
		self.assertEqual(_clean_num(" 283613 "), "283613")

	def test_zero_and_blank_are_kept_apart_from_numbers(self):
		self.assertEqual(_clean_num("0000"), "0")
		self.assertEqual(_clean_num(0), "0")
		self.assertEqual(_clean_num(None), "")
		self.assertEqual(_clean_num(""), "")

	def test_codes_are_not_numbers(self):
		self.assertEqual(_clean_num("9-26"), "9-26")


class TestDateOnly(IntegrationTestCase):
	def test_time_drift_on_the_same_day_is_dropped(self):
		self.assertEqual(_date_only("2026-10-29 16:39:59"), "2026-10-29")
		self.assertEqual(_date_only("2026-10-29"), "2026-10-29")

	def test_blank_dates_stay_blank(self):
		self.assertEqual(_date_only(None), "")
		self.assertEqual(_date_only(""), "")


class TestDifferences(IntegrationTestCase):
	def test_a_matching_row_has_no_differences(self):
		self.assertEqual(_differences(SHEET_ENTRY, dict(SHEET_ROW)), [])

	def test_the_same_day_at_another_time_still_matches(self):
		row = dict(SHEET_ROW, posting_date="2026-10-29 00:00:00")
		self.assertEqual(_differences(SHEET_ENTRY, row), [])

	def test_patient_admission_and_code_drift_are_reported(self):
		row = dict(SHEET_ROW, patient="999999", inpatient_admission="9999", diagnosis="1-2")
		differences = _differences(SHEET_ENTRY, row)
		self.assertEqual(len(differences), 3)
		self.assertTrue(any("999999" in text for text in differences))
		self.assertTrue(any("9999" in text for text in differences))
		self.assertTrue(any("1-2" in text for text in differences))

	def test_another_posting_day_is_reported(self):
		row = dict(SHEET_ROW, posting_date="2026-10-30 16:39:59")
		differences = _differences(SHEET_ENTRY, row)
		self.assertEqual(len(differences), 1)
		self.assertIn("2026-10-30", differences[0])

	def test_the_test_entry_needs_its_details(self):
		entry = TEST_ENTRIES[0]
		matching = {"name": "VD-61055", "inpatient_admission": "2290", "details": "Testing the system"}
		self.assertEqual(_differences(entry, matching), [])
		differences = _differences(entry, dict(matching, details="Follow up"))
		self.assertEqual(len(differences), 1)
		self.assertIn("testing the", differences[0])

	def test_the_test_entry_needs_its_admission(self):
		entry = TEST_ENTRIES[0]
		differences = _differences(
			entry,
			{"name": "VD-61055", "inpatient_admission": "3000", "details": "testing the system"},
		)
		self.assertEqual(len(differences), 1)
		self.assertIn("3000", differences[0])

class TestClassify(IntegrationTestCase):
	def test_rows_are_split_into_deletable_missing_drift_and_blocked(self):
		entries = [
			{"name": "VD-1", "patient": "148667", "posting_date": "2026-10-29 16:39:59"},
			{"name": "VD-2", "patient": "148667", "posting_date": "2026-10-29 16:39:59"},
			{"name": "VD-3"},
			{"name": "VD-4", "must_match": True, "details_contains": "testing the"},
		]
		rows = {
			"VD-1": dict(SHEET_ROW, name="VD-1"),
			"VD-2": dict(SHEET_ROW, name="VD-2", patient="999999"),
			"VD-4": dict(SHEET_ROW, name="VD-4", details="real diagnosis"),
		}

		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._load_entries",
			return_value=rows,
		):
			classified = _classify(entries)

		self.assertEqual(classified["requested"], 4)
		self.assertEqual(classified["existing"], 3)
		self.assertEqual(classified["deletable_count"], 2)
		self.assertEqual(
			[row["name"] for row in classified["_deletable"]], ["VD-1", "VD-2"]
		)
		self.assertEqual(classified["missing"], 1)
		self.assertEqual(classified["missing_sample"], ["VD-3"])
		self.assertEqual(classified["drift_count"], 1)
		self.assertEqual(classified["drift"][0]["name"], "VD-2")
		self.assertTrue(classified["drift"][0]["differences"])
		self.assertEqual(classified["blocked_count"], 1)
		self.assertEqual(classified["blocked"][0]["name"], "VD-4")

	def test_a_drifted_must_match_row_is_never_deletable(self):
		entries = [{"name": "VD-9", "must_match": True, "details_contains": "testing the"}]
		rows = {"VD-9": dict(SHEET_ROW, name="VD-9", details="something else")}

		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._load_entries",
			return_value=rows,
		):
			classified = _classify(entries)

		self.assertEqual(classified["deletable_count"], 0)
		self.assertEqual(classified["_deletable"], [])
		self.assertEqual(classified["blocked_count"], 1)

	def test_a_row_that_is_already_gone_is_not_an_error(self):
		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._load_entries",
			return_value={},
		):
			classified = _classify([{"name": "VD-1"}])

		self.assertEqual(classified["deletable_count"], 0)
		self.assertEqual(classified["missing"], 1)


class TestDeleteEntries(IntegrationTestCase):
	def test_rows_are_force_deleted_and_committed(self):
		calls: list[str] = []

		with (
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup.frappe.delete_doc",
				side_effect=lambda doctype, name, **kwargs: calls.append(
					f"delete:{doctype}:{name}:{kwargs.get('force')}"
				),
			),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup.frappe.db.commit"),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup.frappe.log_error"),
		):
			deleted, errors = _delete_entries([{"name": "VD-1"}, {"name": "VD-2"}])

		self.assertEqual(
			calls,
			[
				"delete:Medical Diagnosis Entry:VD-1:True",
				"delete:Medical Diagnosis Entry:VD-2:True",
			],
		)
		self.assertEqual([row["name"] for row in deleted], ["VD-1", "VD-2"])
		self.assertEqual(errors, [])

	def test_one_failing_row_does_not_stop_the_rest(self):
		calls: list[str] = []

		def fake_delete(doctype, name, **kwargs):
			if name == "VD-2":
				raise ValueError("Could not find Medical Diagnosis Entry: VD-2")
			calls.append(name)

		with (
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup.frappe.delete_doc",
				side_effect=fake_delete,
			),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup.frappe.db.commit"),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup.frappe.db.rollback"),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup.frappe.log_error"),
		):
			deleted, errors = _delete_entries(
				[{"name": "VD-1"}, {"name": "VD-2"}, {"name": "VD-3"}]
			)

		self.assertEqual(calls, ["VD-1", "VD-3"])
		self.assertEqual([row["name"] for row in deleted], ["VD-1", "VD-3"])
		self.assertEqual(len(errors), 1)
		self.assertEqual(errors[0]["name"], "VD-2")
		self.assertIn("Could not find", errors[0]["error"])


class TestResolveEntries(IntegrationTestCase):
	def test_the_built_in_list_is_used_without_an_upload(self):
		entries, source = _resolve_entries(None)
		self.assertEqual(len(entries), len(DEFAULT_ENTRIES))
		self.assertEqual(entries[0]["name"], DEFAULT_ENTRIES[0]["name"])
		self.assertIn("ERP_Diagnoses_Not_In_Oracle_35_20261210.xlsx", source)

	def test_an_uploaded_sheet_only_supplies_the_id_column(self):
		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._parse_entry_names_from_excel",
			return_value=["VD-1", "VD-2"],
		):
			entries, source = _resolve_entries("/private/files/checker.xlsx")

		self.assertEqual(entries, [{"name": "VD-1"}, {"name": "VD-2"}])
		self.assertEqual(source, "/private/files/checker.xlsx")

	def test_an_empty_sheet_is_refused(self):
		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._parse_entry_names_from_excel",
			return_value=[],
		):
			self.assertRaises(frappe.ValidationError, _resolve_entries, "/private/files/empty.xlsx")


class TestExcelGuard(IntegrationTestCase):
	def test_a_legacy_xls_file_is_refused(self):
		with patch(
			"healthcare.api.oracle_missing_diagnosis_cleanup._excel_file_path",
			return_value="/tmp/checker.xls",
		):
			self.assertRaises(
				frappe.ValidationError,
				_parse_entry_names_from_excel,
				"/private/files/checker.xls",
			)


class TestRunCleanup(IntegrationTestCase):
	def _classified(self) -> dict:
		return {
			"requested": 36,
			"existing": 36,
			"missing": 0,
			"missing_sample": [],
			"deletable_count": 36,
			"deletable_sample": [],
			"drift_count": 0,
			"drift": [],
			"blocked_count": 0,
			"blocked": [],
			"_deletable": [{"name": "VD-1"}, {"name": "VD-2"}],
		}

	def test_a_dry_run_deletes_nothing(self):
		with (
			patch("healthcare.api.oracle_missing_diagnosis_cleanup._require_admin"),
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup._classify",
				side_effect=lambda entries: self._classified(),
			),
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup._delete_entries"
			) as deleter,
		):
			result = run_oracle_missing_diagnosis_cleanup(dry_run=1)

		deleter.assert_not_called()
		self.assertEqual(result["dry_run"], 1)
		self.assertEqual(result["deleted"], 0)
		self.assertEqual(result["deletable_count"], 36)
		self.assertIn("Dry run", result["message"])

	def test_the_deleted_count_is_reported_and_audited(self):
		with (
			patch("healthcare.api.oracle_missing_diagnosis_cleanup._require_admin"),
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup._classify",
				side_effect=lambda entries: self._classified(),
			),
			patch(
				"healthcare.api.oracle_missing_diagnosis_cleanup._delete_entries",
				return_value=([{"name": "VD-1", "patient": "148667"}], []),
			),
			patch("healthcare.api.oracle_missing_diagnosis_cleanup._audit") as audit,
		):
			result = run_oracle_missing_diagnosis_cleanup()

		self.assertEqual(result["dry_run"], 0)
		self.assertEqual(result["deleted"], 1)
		self.assertEqual(result["errors"], 0)
		self.assertEqual(
			[summary["name"] for summary in result["deleted_sample"]], ["VD-1"]
		)
		self.assertIn("Deleted 1 of 36", result["message"])
		audit.assert_called_once()
