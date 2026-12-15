# Copyright (c) 2026, Healthcare contributors
# See license.txt

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api import patient as patient_api
from healthcare.api import patient_file_no_charge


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


class _FakeSalesOrderItem:
	def __init__(self, **values):
		self.cost_center = None
		self.__dict__.update(values)


class _FakeSalesOrder:
	"""Just enough of a Sales Order for the file-no charge order to be built."""

	def __init__(self):
		self.name = "SO-TEST-0001"
		self.status = "Draft"
		self.docstatus = 0
		self.cost_center = None
		self.items = []
		self.flags = SimpleNamespace(ignore_permissions=False)
		self.inserted = False

	def get(self, key, default=None):
		return getattr(self, key, default)

	def append(self, key, value):
		row = _FakeSalesOrderItem(**value)
		getattr(self, key).append(row)
		return row

	def insert(self, ignore_permissions=False):
		self.inserted = True

	def submit(self):
		self.docstatus = 1
		self.status = "To Bill"


class TestPatientFileNoChargeCostCenter(UnitTestCase):
	"""File-number Sales Order must carry the branch chosen at registration."""

	CONFIG = {
		"configured": True,
		"template": "File No Charge",
		"service_name": "File Number Charge",
		"item_code": "FILE-NO-CHARGE",
		"item_name": "File Number Charge",
		"rate": 10,
	}

	def _meta(self, fields):
		return SimpleNamespace(has_field=lambda fieldname: fieldname in fields)

	def _create_order(self, *, cost_center=None):
		so = _FakeSalesOrder()
		patient = SimpleNamespace(name="PAT-0001", patient_name="Test Patient")
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_doc", return_value=patient),
			patch("frappe.new_doc", return_value=so),
			patch("frappe.defaults.get_user_default", return_value="Test Company"),
			patch.object(patient_file_no_charge, "nowdate", return_value="2026-12-15"),
			patch.object(
				patient_file_no_charge,
				"get_file_no_charge_config",
				return_value=dict(self.CONFIG),
			),
			patch.object(
				patient_file_no_charge,
				"_existing_file_no_charge_sales_order",
				return_value=None,
			),
			patch.object(
				patient_file_no_charge,
				"_ensure_patient_customer",
				return_value="CUST-0001",
			),
		):
			return so, patient_file_no_charge.create_patient_file_no_sales_order(
				"PAT-0001", cost_center=cost_center
			)

	def test_branch_read_from_patient_custom_cost_center(self):
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_meta", return_value=self._meta({"custom_cost_center"})),
			patch("frappe.db.get_value", return_value=" Juffair Branch "),
		):
			self.assertEqual(
				patient_file_no_charge.cost_center_from_patient("PAT-0001"),
				"Juffair Branch",
			)

	def test_branch_is_none_when_patient_has_no_branch(self):
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_meta", return_value=self._meta({"custom_cost_center"})),
			patch("frappe.db.get_value", return_value=None),
		):
			self.assertIsNone(patient_file_no_charge.cost_center_from_patient("PAT-0001"))

	def test_branch_is_none_for_unknown_patient(self):
		with patch("frappe.db.exists", return_value=False):
			self.assertIsNone(patient_file_no_charge.cost_center_from_patient("MISSING"))

	def test_explicit_registration_branch_lands_on_sales_order_and_items(self):
		so, result = self._create_order(cost_center="Juffair Branch")

		self.assertEqual(so.cost_center, "Juffair Branch")
		self.assertEqual(so.items[0].cost_center, "Juffair Branch")
		self.assertEqual(result["cost_center"], "Juffair Branch")

	def test_patient_branch_used_when_not_passed_explicitly(self):
		with patch.object(
			patient_file_no_charge,
			"cost_center_from_patient",
			return_value="Salmaniya Branch",
		):
			so, result = self._create_order()

		self.assertEqual(so.cost_center, "Salmaniya Branch")
		self.assertEqual(so.items[0].cost_center, "Salmaniya Branch")
		self.assertEqual(result["cost_center"], "Salmaniya Branch")
