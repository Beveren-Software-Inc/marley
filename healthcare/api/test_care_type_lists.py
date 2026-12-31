from unittest import TestCase
from unittest.mock import MagicMock, patch

from healthcare.api import doctor_order, medical_diagnosis_entry


def _doctor_order_filters(**kwargs):
	with (
		patch.object(doctor_order.frappe, "get_all", return_value=[]) as get_all,
		patch.object(doctor_order.frappe, "db", MagicMock()) as db,
		patch("healthcare.api.common.fill_missing_practitioner_names"),
	):
		db.count.return_value = 0
		result = doctor_order.get_doctor_orders(**kwargs)
	assert result["success"], result
	return get_all.call_args.kwargs["filters"]


def _diagnosis_filters(**kwargs):
	with patch.object(medical_diagnosis_entry.frappe, "get_all", return_value=[]) as get_all:
		medical_diagnosis_entry.list_all_entries(**kwargs)
	return get_all.call_args.kwargs["filters"] or {}


class TestCareTypeLists(TestCase):
	def test_op_keeps_records_without_admission(self):
		for get_filters in (_doctor_order_filters, _diagnosis_filters):
			self.assertEqual(get_filters(care_type="OP")["inpatient_admission"], ["is", "not set"])

	def test_ip_keeps_records_with_admission(self):
		for get_filters in (_doctor_order_filters, _diagnosis_filters):
			self.assertEqual(get_filters(care_type="IP")["inpatient_admission"], ["is", "set"])

	def test_no_care_type_keeps_everything(self):
		for get_filters in (_doctor_order_filters, _diagnosis_filters):
			self.assertNotIn("inpatient_admission", get_filters())

	def test_selected_admission_is_used_for_doctor_orders(self):
		filters = _doctor_order_filters(admission="ADM-1", care_type="IP")
		self.assertEqual(filters["inpatient_admission"], "ADM-1")
