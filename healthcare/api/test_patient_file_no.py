# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api import patient as patient_api


class TestPatientFileNoSequence(UnitTestCase):
	"""Branch Patient Code Start drives 900 -> 901 independently of the global series."""

	def test_first_branch_patient_gets_the_configured_start(self):
		self.assertEqual(patient_api._next_number_from_used(900, []), 900)

	def test_branch_sequence_increments_from_the_highest_number(self):
		self.assertEqual(patient_api._next_number_from_used(900, [900, 901]), 902)
		self.assertEqual(patient_api._next_number_from_used(900, ["900", "901"]), 902)

	def test_numbers_below_the_start_are_ignored(self):
		self.assertEqual(patient_api._next_number_from_used(900, [100, 899]), 900)

	def test_json_string_number_is_handled(self):
		self.assertEqual(patient_api._next_number_from_used(900, ["ABC", 900]), 901)

	def test_uses_cost_center_sequence_when_start_is_configured(self):
		with (
			patch.object(
				patient_api, "_get_cost_center_patient_code_start", return_value=900
			),
			patch.object(
				patient_api, "_cost_center_file_numbers", return_value=[900, 901]
			),
			patch.object(patient_api, "_patient_file_no_exists", return_value=False),
		):
			self.assertEqual(
				patient_api.get_next_patient_file_no(cost_center="Juffair Branch"),
				"902",
			)

	def test_skips_a_number_already_used_elsewhere(self):
		with (
			patch.object(
				patient_api, "_get_cost_center_patient_code_start", return_value=900
			),
			patch.object(patient_api, "_cost_center_file_numbers", return_value=[]),
			patch.object(
				patient_api,
				"_patient_file_no_exists",
				side_effect=lambda file_no: str(file_no) == "900",
			),
		):
			self.assertEqual(
				patient_api.get_next_patient_file_no(cost_center="Juffair Branch"),
				"901",
			)

	def test_falls_back_to_global_sequence_when_cost_center_has_no_start(self):
		with (
			patch.object(patient_api, "_get_cost_center_patient_code_start", return_value=None),
			patch.object(
				patient_api, "_next_global_patient_file_no", return_value="862501"
			),
		):
			self.assertEqual(
				patient_api.get_next_patient_file_no(cost_center="Juffair Branch"),
				"862501",
			)
