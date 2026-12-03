# Copyright (c) 2026, Healthcare contributors
# See license.txt

from datetime import date, datetime

from frappe.tests import IntegrationTestCase

from healthcare.api.patient_appointment_info_import import (
	_classify_missing_row,
	_fallback_appointment_date,
)
from healthcare.api.patient_visit_prescription_common import (
	NOVISIT_KEY_PREFIX,
	_novisit_row_covers,
	is_novisit_key,
	novisit_group_key,
	parse_novisit_key,
)
from healthcare.api.patient_visit_prescription_his_import import (
	_group_rows_by_visit as group_his_rows,
)
from healthcare.api.patient_visit_prescription_his_import import (
	_prepare_line_row as prepare_his_row,
)
from healthcare.api.patient_visit_prescription_import import (
	_group_rows_by_visit,
)
from healthcare.api.patient_visit_prescription_import import (
	_prepare_line_row as prepare_op_row,
)


def _row(**values) -> dict:
	row = {
		"visit_cd": None,
		"patient_file_no": None,
		"prescrip_id": None,
		"medicine_cd": None,
		"create_date": None,
		"start_date": None,
		"branch_num": 1,
	}
	row.update(values)
	return row


class TestVisitlessPrescriptionImport(IntegrationTestCase):
	"""Rows the Oracle export left without a VISIT_CD are imported, never dropped.

	They become legacy PMOs with no ``patient_encounter`` / ``visit_cd``: one per patient +
	prescription date, or one per source row when the export has no ``PATIENT_FILE_NO`` either.
	The queue key carries the values the idempotency check needs, so a re-run updates instead of
	duplicating.
	"""

	def test_group_key_round_trip_with_patient(self):
		key = novisit_group_key(
			patient="856648", group_date=date(2021, 8, 16), prescrip_id="102405"
		)
		self.assertTrue(is_novisit_key(key))
		self.assertTrue(key.startswith(NOVISIT_KEY_PREFIX))
		self.assertEqual(
			parse_novisit_key(key),
			{"patient": "856648", "date": "2021-08-16", "prescrip_id": "", "medicine": ""},
		)

	def test_group_key_round_trip_without_patient(self):
		key = novisit_group_key(
			patient=None,
			group_date=datetime(2023, 10, 3, 18, 16, 2),
			prescrip_id="128951",
			medicine=502724,
		)
		self.assertEqual(
			parse_novisit_key(key),
			{
				"patient": "",
				"date": "2023-10-03",
				"prescrip_id": "128951",
				"medicine": "502724",
			},
		)

	def test_group_key_without_any_date_or_prescrip_id(self):
		key = novisit_group_key(patient="", group_date=None, prescrip_id=None, medicine=56)
		self.assertEqual(
			parse_novisit_key(key),
			{"patient": "", "date": "", "prescrip_id": "", "medicine": "56"},
		)
		# "-" is the placeholder for a blank value.
		self.assertIn("p-", key)
		self.assertIn("d-", key)
		self.assertIn("x-", key)

	def test_visit_keys_are_not_no_visit_keys(self):
		self.assertFalse(is_novisit_key("85907"))
		self.assertFalse(is_novisit_key(None))
		self.assertEqual(parse_novisit_key("85907")["patient"], "")

	def test_patient_row_is_covered_by_patient_and_date(self):
		info = parse_novisit_key(
			novisit_group_key(patient="856648", group_date=date(2021, 8, 16))
		)
		header = {"patient": "856648", "posting_date": date(2021, 8, 16)}
		self.assertTrue(_novisit_row_covers(info, header, [{"prescrip_id": "102405"}]))
		# Same patient on another day is a different prescription.
		self.assertFalse(
			_novisit_row_covers(
				info, {"patient": "856648", "posting_date": date(2021, 8, 17)}, []
			)
		)
		# Never takes another patient's prescription.
		self.assertFalse(
			_novisit_row_covers(
				info, {"patient": "860470", "posting_date": date(2021, 8, 16)}, []
			)
		)

	def test_patient_row_without_date_matches_the_patient(self):
		info = parse_novisit_key(novisit_group_key(patient="856648", group_date=None))
		self.assertTrue(
			_novisit_row_covers(info, {"patient": "856648", "posting_date": None}, [])
		)

	def test_patientless_row_is_covered_by_prescrip_id(self):
		info = parse_novisit_key(
			novisit_group_key(
				patient=None, group_date=date(2023, 10, 3), prescrip_id="128951"
			)
		)
		header = {"patient": None, "posting_date": date(2023, 10, 3)}
		self.assertTrue(_novisit_row_covers(info, header, [{"prescrip_id": "128951"}]))
		self.assertFalse(_novisit_row_covers(info, header, [{"prescrip_id": "999"}]))
		# A patient-owned prescription is never matched by a patient-less key.
		self.assertFalse(
			_novisit_row_covers(
				info,
				{"patient": "856648", "posting_date": date(2023, 10, 3)},
				[{"prescrip_id": "128951"}],
			)
		)

	def test_patientless_row_without_prescrip_id_matches_medicine(self):
		info = parse_novisit_key(
			novisit_group_key(patient=None, group_date=date(2023, 10, 3), medicine="502724")
		)
		header = {"patient": "", "posting_date": date(2023, 10, 3)}
		self.assertTrue(
			_novisit_row_covers(
				info, header, [{"prescrip_id": "", "medicine_no": "502724"}]
			)
		)
		# A line that carries a PRESCRIP_ID belongs to the row that has one.
		self.assertFalse(
			_novisit_row_covers(
				info, header, [{"prescrip_id": "128951", "medicine_no": "502724"}]
			)
		)


class TestVisitlessPrescriptionParsing(IntegrationTestCase):
	def test_blank_visit_with_patient_is_kept(self):
		row = prepare_op_row(_row(visit_cd=None, patient_file_no=856648, medicine_cd=671))
		self.assertIsNotNone(row)
		self.assertIsNone(row["visit_cd"])
		self.assertEqual(row["patient_file_no"], "856648")

	def test_blank_visit_without_patient_is_kept(self):
		row = prepare_his_row(_row(visit_cd="", prescrip_id=128951, medicine_cd=502724))
		self.assertIsNotNone(row)
		self.assertIsNone(row["visit_cd"])
		self.assertEqual(row["prescrip_id"], "128951")

	def test_row_with_no_prescription_at_all_is_dropped(self):
		self.assertIsNone(prepare_op_row(_row(branch_num=1)))
		self.assertIsNone(prepare_his_row(_row(branch_num=1)))

	def test_rows_are_grouped_per_patient_and_day(self):
		grouped = _group_rows_by_visit(
			[
				_row(patient_file_no=856648, medicine_cd=671, create_date=date(2021, 8, 16)),
				_row(patient_file_no=856648, medicine_cd=672, create_date=date(2021, 8, 16)),
				_row(patient_file_no=856648, medicine_cd=673, create_date=date(2021, 8, 17)),
				_row(visit_cd="85907", patient_file_no=856648, medicine_cd=671),
			]
		)
		keys = sorted(key for key in grouped if key != "85907")
		self.assertEqual(len(grouped), 3)
		self.assertIn("85907", grouped)
		self.assertEqual(len(grouped["85907"]["lines"]), 1)
		self.assertEqual(len(grouped[keys[0]]["lines"]), 2)
		self.assertIsNone(grouped[keys[0]]["visit_cd"])

	def test_patientless_rows_stay_separate_rows(self):
		grouped = group_his_rows(
			[
				_row(prescrip_id=128951, medicine_cd=502724, start_date=date(2023, 10, 3)),
				_row(prescrip_id=153465, medicine_cd=507391, start_date=date(2025, 8, 11)),
			]
		)
		self.assertEqual(len(grouped), 2)
		for key, payload in grouped.items():
			self.assertTrue(is_novisit_key(key))
			self.assertEqual(len(payload["lines"]), 1)
			self.assertIsNone(payload["visit_cd"])


class TestAppointmentWithoutDate(IntegrationTestCase):
	"""Appointments without APP_DATE are imported on a fallback date; APP_NUM keeps them unique."""

	def test_fallback_date_prefers_cr_date(self):
		self.assertEqual(
			_fallback_appointment_date(
				{"cr_date": date(2019, 4, 9), "up_date": date(2019, 4, 10)}
			),
			date(2019, 4, 9),
		)

	def test_fallback_date_uses_up_date_then_today(self):
		self.assertEqual(
			_fallback_appointment_date({"cr_date": None, "up_date": date(2019, 4, 10)}),
			date(2019, 4, 10),
		)
		self.assertIsNotNone(_fallback_appointment_date({}))

	def test_missing_row_without_date_is_reported_but_importable(self):
		reason = _classify_missing_row({"app_num": "519139", "app_date": None}, set())
		self.assertEqual(reason, "no_app_date")
