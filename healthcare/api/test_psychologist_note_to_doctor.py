# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from healthcare.api.psychologist_note_to_doctor import (
	DOCTOR_CR_IDS,
	NOTE_CR_ID,
	NOTE_IDS_BY_CR,
	SOURCE_TYPE,
	TARGET_ROLE,
	TARGET_TYPE,
	_classify,
	_clean_num,
	_target_role,
	_update_notes,
	preview_psychologist_note_to_doctor,
	run_psychologist_note_to_doctor,
)

NOTE_63 = NOTE_IDS_BY_CR["63"][0]
NOTE_296 = NOTE_IDS_BY_CR["296"][0]
NOTE_172 = NOTE_IDS_BY_CR["172"][0]
NOTE_110 = NOTE_IDS_BY_CR["110"][0]
NOTE_164 = NOTE_IDS_BY_CR["164"][0]
NOTE_221 = NOTE_IDS_BY_CR["221"][0]
EXTRA_NOTE = "999999"


def _note_row(name: str, cr_id: str, note_type: str, medical_role: str = "Psychologist") -> dict:
	return {
		"name": name,
		"patient": "849995",
		"patient_name": "TEST PATIENT",
		"practitioner": "HLC-PRAC-0001",
		"cr_id": cr_id,
		"clinical_note_type": note_type,
		"medical_role": medical_role,
		"posting_date": "2026-01-05 09:00:00",
		"inpatient_admission": "1981",
		"owner": "Administrator",
		"modified": "2026-01-05 09:00:00",
	}


def _plan(row: dict, role: str | None = TARGET_ROLE) -> dict:
	return {
		"row": row,
		"target": TARGET_TYPE,
		"role": role,
		"from": row["clinical_note_type"],
	}


class TestBuiltInList(IntegrationTestCase):
	def test_the_37_notes_are_stored_once_each(self):
		names = [name for notes in NOTE_IDS_BY_CR.values() for name in notes]
		self.assertEqual(len(names), 37)
		self.assertEqual(len(set(names)), 37)
		self.assertEqual(len(NOTE_CR_ID), 37)
		self.assertEqual(len(NOTE_IDS_BY_CR), 6)

	def test_the_six_doctor_cr_ids_are_the_ones_we_change(self):
		self.assertEqual(set(NOTE_IDS_BY_CR), set(DOCTOR_CR_IDS))
		self.assertEqual(
			set(DOCTOR_CR_IDS), {"296", "63", "172", "110", "164", "221"}
		)

	def test_each_cr_id_keeps_the_number_of_notes_the_sheet_lists(self):
		self.assertEqual(
			{cr_id: len(notes) for cr_id, notes in NOTE_IDS_BY_CR.items()},
			{"63": 15, "110": 1, "164": 1, "172": 2, "221": 1, "296": 17},
		)

	def test_every_note_keeps_the_cr_id_it_was_listed_under(self):
		for cr_id, notes in NOTE_IDS_BY_CR.items():
			for name in notes:
				self.assertEqual(NOTE_CR_ID[name], cr_id)

	def test_cr_88_is_left_alone(self):
		"""MOHAMED BARAKAT's IP notes are doctor notes - they stay as they are."""
		self.assertNotIn("88", DOCTOR_CR_IDS)
		self.assertEqual(SOURCE_TYPE, "Psychologist Note")
		self.assertEqual(TARGET_TYPE, "Doctor Progress Note")
		self.assertEqual(TARGET_ROLE, "Doctor")


class TestCleanNum(IntegrationTestCase):
	def test_leading_zeros_are_ignored(self):
		self.assertEqual(_clean_num("0296"), "296")
		self.assertEqual(_clean_num(296), "296")
		self.assertEqual(_clean_num(" 63 "), "63")

	def test_zero_and_blank_are_kept_apart(self):
		self.assertEqual(_clean_num("0"), "0")
		self.assertEqual(_clean_num(0), "0")
		self.assertEqual(_clean_num(None), "")
		self.assertEqual(_clean_num(""), "")


class TestClassify(IntegrationTestCase):
	def _classify_with(
		self, rows: dict[str, dict], extras: list[dict] | None = None, role: str | None = TARGET_ROLE
	) -> dict:
		with (
			patch("healthcare.api.psychologist_note_to_doctor._load_notes", return_value=rows),
			patch(
				"healthcare.api.psychologist_note_to_doctor._source_type_rows",
				return_value=extras or [],
			),
			patch("healthcare.api.psychologist_note_to_doctor._target_role", return_value=role),
		):
			return _classify()

	def _mixed_rows(self) -> dict[str, dict]:
		return {
			NOTE_63: _note_row(NOTE_63, "63", "Psychologist Note", "Psychologist"),
			NOTE_296: _note_row(NOTE_296, "296", "Doctor Progress Note", "Doctor"),
			NOTE_172: _note_row(NOTE_172, "172", "General Note", "Doctor"),
			NOTE_110: _note_row(NOTE_110, "", "Psychologist Note", "Psychologist"),
			NOTE_164: _note_row(NOTE_164, "88", "Psychologist Note", "Psychologist"),
			NOTE_221: _note_row(NOTE_221, "172", "Psychologist Note", "Psychologist"),
		}

	def test_the_37_rows_are_split_into_updatable_already_correct_and_skipped(self):
		classified = self._classify_with(self._mixed_rows())

		self.assertEqual(classified["requested"], 37)
		self.assertEqual(classified["existing"], 6)
		self.assertEqual(classified["updatable_count"], 1)
		self.assertEqual([plan["row"]["name"] for plan in classified["_plans"]], [NOTE_63])
		self.assertEqual(classified["by_type"], {"Doctor Progress Note": 1})
		self.assertEqual(classified["already_correct"], 1)
		self.assertEqual(classified["missing"], 31)
		self.assertEqual(classified["skipped_count"], 4)

	def test_a_note_stored_as_another_type_is_skipped_not_changed(self):
		classified = self._classify_with(self._mixed_rows())
		reasons = {row["name"]: row["reason"] for row in classified["skipped"]}

		self.assertIn("General Note", reasons[NOTE_172])
		self.assertNotIn(NOTE_172, [plan["row"]["name"] for plan in classified["_plans"]])

	def test_a_blank_cr_id_is_skipped(self):
		classified = self._classify_with(self._mixed_rows())
		reasons = {row["name"]: row["reason"] for row in classified["skipped"]}

		self.assertIn("blank", reasons[NOTE_110])

	def test_a_cr_id_that_is_not_a_doctor_cr_id_is_skipped(self):
		classified = self._classify_with(self._mixed_rows())
		reasons = {row["name"]: row["reason"] for row in classified["skipped"]}

		self.assertIn("88", reasons[NOTE_164])

	def test_a_note_whose_cr_id_changed_is_skipped(self):
		classified = self._classify_with(self._mixed_rows())
		reasons = {row["name"]: row["reason"] for row in classified["skipped"]}

		self.assertIn("172", reasons[NOTE_221])
		self.assertIn("221", reasons[NOTE_221])

	def test_the_plans_carry_the_section_and_role_to_write(self):
		classified = self._classify_with(self._mixed_rows())
		plan = classified["_plans"][0]

		self.assertEqual(plan["target"], "Doctor Progress Note")
		self.assertEqual(plan["role"], "Doctor")
		self.assertEqual(plan["from"], "Psychologist Note")
		self.assertEqual(classified["updatable_sample"][0]["to"], "Doctor Progress Note")
		self.assertEqual(classified["updatable_sample"][0]["medical_role_to"], "Doctor")

	def test_a_note_that_is_gone_is_not_an_error(self):
		classified = self._classify_with({})

		self.assertEqual(classified["existing"], 0)
		self.assertEqual(classified["missing"], 37)
		self.assertEqual(classified["updatable_count"], 0)
		self.assertEqual(classified["_plans"], [])

	def test_a_psychologist_note_outside_the_37_notes_is_only_reported(self):
		extra = _note_row(EXTRA_NOTE, "296", "Psychologist Note", "Psychologist")
		classified = self._classify_with({}, [extra])

		self.assertEqual(classified["updatable_count"], 0)
		self.assertEqual(classified["outside_list_count"], 1)
		self.assertEqual(classified["outside_list"][0]["name"], EXTRA_NOTE)

	def test_a_psychologist_note_inside_the_37_notes_is_not_reported_outside(self):
		extra = _note_row(NOTE_296, "296", "Psychologist Note", "Psychologist")
		classified = self._classify_with({NOTE_296: extra}, [extra])

		self.assertEqual(classified["outside_list_count"], 0)

	def test_medical_role_follows_only_when_it_changes(self):
		rows = {
			NOTE_63: _note_row(NOTE_63, "63", "Psychologist Note", "Doctor"),
			NOTE_296: _note_row(NOTE_296, "296", "Psychologist Note", "Psychologist"),
		}
		classified = self._classify_with(rows)

		self.assertEqual(classified["updatable_count"], 2)
		self.assertEqual(classified["medical_role_changes"], 1)

	def test_a_site_without_the_doctor_role_only_writes_the_section(self):
		rows = {NOTE_63: _note_row(NOTE_63, "63", "Psychologist Note", "Psychologist")}
		classified = self._classify_with(rows, role=None)

		plan = classified["_plans"][0]
		self.assertEqual(plan["target"], "Doctor Progress Note")
		self.assertIsNone(plan["role"])
		self.assertEqual(classified["medical_role_changes"], 0)


class TestTargetRole(IntegrationTestCase):
	def test_the_doctor_role_is_used_when_the_site_has_it(self):
		with patch(
			"healthcare.api.psychologist_note_to_doctor.frappe.db.exists",
			return_value=True,
		):
			self.assertEqual(_target_role(), "Doctor")

	def test_a_site_without_the_role_writes_no_role(self):
		with patch(
			"healthcare.api.psychologist_note_to_doctor.frappe.db.exists",
			return_value=False,
		):
			self.assertIsNone(_target_role())


class TestUpdateNotes(IntegrationTestCase):
	def test_the_new_section_and_role_are_written(self):
		row = _note_row(NOTE_63, "63", "Psychologist Note", "Psychologist")
		calls: list[tuple[str, dict, dict]] = []

		def fake_set_value(doctype, name, values, **kwargs):
			calls.append((name, values, kwargs))

		with (
			patch(
				"healthcare.api.psychologist_note_to_doctor.frappe.db.set_value",
				side_effect=fake_set_value,
			),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.db.commit"),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.log_error"),
		):
			updated, errors = _update_notes([_plan(row)])

		self.assertEqual(len(calls), 1)
		name, values, kwargs = calls[0]
		self.assertEqual(name, NOTE_63)
		self.assertEqual(
			values,
			{"clinical_note_type": "Doctor Progress Note", "medical_role": "Doctor"},
		)
		self.assertFalse(kwargs.get("update_modified"))
		self.assertEqual([plan["row"]["name"] for plan in updated], [NOTE_63])
		self.assertEqual(errors, [])

	def test_a_note_without_a_role_only_gets_the_section(self):
		row = _note_row(NOTE_296, "296", "Psychologist Note", "Psychologist")
		calls: list[dict] = []

		with (
			patch(
				"healthcare.api.psychologist_note_to_doctor.frappe.db.set_value",
				side_effect=lambda doctype, name, values, **kwargs: calls.append(values),
			),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.db.commit"),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.log_error"),
		):
			_update_notes([_plan(row, role=None)])

		self.assertEqual(calls, [{"clinical_note_type": "Doctor Progress Note"}])

	def test_one_failing_note_does_not_stop_the_rest(self):
		names = NOTE_IDS_BY_CR["63"][:3]
		plans = [_plan(_note_row(name, "63", "Psychologist Note")) for name in names]
		written: list[str] = []

		def fake_set_value(doctype, name, values, **kwargs):
			if name == names[1]:
				raise ValueError(f"Could not find Clinical Note: {name}")
			written.append(name)

		with (
			patch(
				"healthcare.api.psychologist_note_to_doctor.frappe.db.set_value",
				side_effect=fake_set_value,
			),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.db.commit"),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.db.rollback"),
			patch("healthcare.api.psychologist_note_to_doctor.frappe.log_error"),
		):
			updated, errors = _update_notes(plans)

		self.assertEqual(written, [names[0], names[2]])
		self.assertEqual([plan["row"]["name"] for plan in updated], [names[0], names[2]])
		self.assertEqual(len(errors), 1)
		self.assertEqual(errors[0]["name"], names[1])
		self.assertIn("Could not find", errors[0]["error"])


class TestEndpoints(IntegrationTestCase):
	def _classified(self) -> dict:
		row = _note_row(NOTE_63, "63", "Psychologist Note", "Psychologist")
		return {
			"requested": 37,
			"existing": 1,
			"missing": 36,
			"missing_sample": [],
			"updatable_count": 1,
			"updatable_sample": [],
			"by_type": {"Doctor Progress Note": 1},
			"already_correct": 0,
			"medical_role_changes": 1,
			"skipped_count": 0,
			"skipped": [],
			"outside_list_count": 0,
			"outside_list": [],
			"doctor_cr_ids": list(DOCTOR_CR_IDS),
			"_plans": [_plan(row)],
		}

	def test_a_dry_run_writes_nothing(self):
		with (
			patch("healthcare.api.psychologist_note_to_doctor._require_admin"),
			patch(
				"healthcare.api.psychologist_note_to_doctor._classify",
				side_effect=lambda: self._classified(),
			),
			patch("healthcare.api.psychologist_note_to_doctor._update_notes") as updater,
		):
			result = run_psychologist_note_to_doctor(dry_run=1)

		updater.assert_not_called()
		self.assertEqual(result["dry_run"], 1)
		self.assertEqual(result["updated"], 0)
		self.assertEqual(result["updatable_count"], 1)
		self.assertIn("Dry run", result["message"])

	def test_the_updated_count_is_reported_and_audited(self):
		plans = self._classified()["_plans"]

		with (
			patch("healthcare.api.psychologist_note_to_doctor._require_admin"),
			patch(
				"healthcare.api.psychologist_note_to_doctor._classify",
				side_effect=lambda: self._classified(),
			),
			patch("healthcare.api.clinical_note._get_or_create_clinical_note_type"),
			patch(
				"healthcare.api.psychologist_note_to_doctor._update_notes",
				return_value=(plans, []),
			),
			patch("healthcare.api.psychologist_note_to_doctor._audit") as audit,
		):
			result = run_psychologist_note_to_doctor()

		self.assertEqual(result["dry_run"], 0)
		self.assertEqual(result["updated"], 1)
		self.assertEqual(result["errors"], 0)
		self.assertEqual([row["name"] for row in result["updated_sample"]], [NOTE_63])
		self.assertEqual(result["updated_sample"][0]["to"], "Doctor Progress Note")
		self.assertIn("Changed 1 of 37", result["message"])
		audit.assert_called_once()

	def test_the_preview_hides_the_plans(self):
		with (
			patch("healthcare.api.psychologist_note_to_doctor._require_admin"),
			patch(
				"healthcare.api.psychologist_note_to_doctor._classify",
				side_effect=lambda: self._classified(),
			),
		):
			result = preview_psychologist_note_to_doctor()

		self.assertTrue(result["ok"])
		self.assertNotIn("_plans", result)
		self.assertIn("IP_Notes_Type_Change_37_20261210.xlsx", result["source"])
		self.assertEqual(result["updatable_count"], 1)
