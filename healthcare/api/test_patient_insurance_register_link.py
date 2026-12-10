# Copyright (c) 2026, earthians Health Informatics Pvt. Ltd. and Contributors
# See license.txt

"""Patient ↔ Insurance Patient Register links must survive a save.

Regression: the register picked on the Patient form was blanked on save whenever
the primary `patient_insurance_coverage` row had none (rows created before
registers existed, or linked from the register side, never carried one), so
adding an Insurance Register to a patient removed it again on the next save.
Every save also appended a duplicate coverage row, which is what kept the stale
row "primary".
"""

import frappe
from frappe.tests import UnitTestCase

from healthcare.api.patient import (
	_apply_patient_insurance_coverages,
	_merge_into_primary_insurance_row,
)
from healthcare.healthcare.doctype.patient.patient import resolve_insurance_register


class _CoverRow(frappe._dict):
	"""Patient Insurance Cover stand-in: the child Document bits the sync uses."""

	def set(self, fieldname, value=None):
		self[fieldname] = value


class _PatientStub(frappe._dict):
	"""Patient stand-in: field values plus the Document methods the sync calls."""

	def __init__(self, values=None, changed=()):
		super().__init__(values or {})
		self._changed = set(changed)

	def has_value_changed(self, fieldname):
		return fieldname in self._changed

	def append(self, fieldname, value):
		self.setdefault(fieldname, []).append(_CoverRow(value))


class TestResolveInsuranceRegister(UnitTestCase):
	def test_patient_register_survives_a_row_that_predates_registers(self):
		patient = _PatientStub({"insurance_register": "IPR-0001"})
		row = _CoverRow(insurance_register=None)

		self.assertEqual(resolve_insurance_register(patient, row), "IPR-0001")
		self.assertEqual(row.insurance_register, "IPR-0001")

	def test_register_picked_on_the_form_beats_a_stale_row(self):
		patient = _PatientStub({"insurance_register": "IPR-0002"}, changed={"insurance_register"})
		row = _CoverRow(insurance_register="IPR-0001")

		self.assertEqual(resolve_insurance_register(patient, row), "IPR-0002")
		self.assertEqual(row.insurance_register, "IPR-0002")

	def test_clearing_the_register_on_the_form_clears_the_row(self):
		patient = _PatientStub({"insurance_register": None}, changed={"insurance_register"})
		row = _CoverRow(insurance_register="IPR-0001")

		self.assertIsNone(resolve_insurance_register(patient, row))
		self.assertIsNone(row.insurance_register)

	def test_untouched_patient_keeps_the_row_register(self):
		patient = _PatientStub({"insurance_register": None})
		row = _CoverRow(insurance_register="IPR-0001")

		self.assertEqual(resolve_insurance_register(patient, row), "IPR-0001")
		self.assertEqual(row.insurance_register, "IPR-0001")


class TestPatientInsuranceCoverageSave(UnitTestCase):
	def test_saving_the_form_refreshes_the_existing_row(self):
		patient = _PatientStub(
			{
				"patient_insurance_coverage": [
					_CoverRow(
						health_insurance="TRICARE",
						insurance_register=None,
						insurance_policy_no="POL-1",
					)
				]
			}
		)

		_apply_patient_insurance_coverages(patient, {"has_insurance": 1, "insurance_register": "IPR-0002"})

		rows = patient.patient_insurance_coverage
		self.assertEqual(len(rows), 1, "saving the patient form must not duplicate the coverage row")
		self.assertEqual(rows[0].insurance_register, "IPR-0002")
		self.assertEqual(rows[0].insurance_policy_no, "POL-1")
		self.assertEqual(patient.insurance_register, "IPR-0002")

	def test_saving_the_form_adds_a_row_when_there_is_none(self):
		# `_apply_patient_scalar_fields` copies the picked register onto the patient
		# before the coverage rows are applied.
		patient = _PatientStub({"insurance_register": "IPR-0003", "is_insurance": 1})

		_apply_patient_insurance_coverages(patient, {"has_insurance": 1, "insurance_register": "IPR-0003"})

		self.assertEqual(len(patient.patient_insurance_coverage), 1)
		self.assertEqual(patient.patient_insurance_coverage[0].insurance_register, "IPR-0003")
		self.assertEqual(patient.insurance_register, "IPR-0003")

	def test_merge_never_blanks_stored_details(self):
		row = _CoverRow(health_insurance="TRICARE", insurance_policy_no="POL-1")
		patient = _PatientStub({"patient_insurance_coverage": [row]})

		self.assertTrue(
			_merge_into_primary_insurance_row(
				patient,
				{"health_insurance": None, "insurance_register": "IPR-0004", "insurance_policy_no": None},
			)
		)
		self.assertEqual(row.insurance_register, "IPR-0004")
		self.assertEqual(row.insurance_policy_no, "POL-1")

	def test_merge_without_a_primary_row_reports_none(self):
		patient = _PatientStub({"patient_insurance_coverage": []})

		self.assertFalse(_merge_into_primary_insurance_row(patient, {"insurance_register": "IPR-0005"}))
		self.assertEqual(patient.patient_insurance_coverage, [])
