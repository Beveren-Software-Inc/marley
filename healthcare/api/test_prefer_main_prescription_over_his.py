# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.api.patient_medication_order import (
	_drop_nameless_medication_lines,
	_his_line_identity,
	_prefer_main_prescription_over_his,
)


class TestPreferMainPrescriptionOverHis(UnitTestCase):
	"""Per visit: main prescription wins; HIS only when the visit has no main row."""

	def test_his_hidden_when_visit_already_has_main(self):
		orders = [
			{
				"name": "MAIN",
				"visit_cd": "7331",
				"patient_visit_prescription": 1,
				"patient_visit_prescription_his": 0,
				"medication_orders": [{"name": "L1", "prescrip_id": "100", "cr_date": "2023-10-01"}],
			},
			{
				"name": "HIS",
				"visit_cd": "7331",
				"patient_visit_prescription_his": 1,
				"medication_orders": [{"name": "H1", "prescrip_id": "100", "cr_date": "2023-10-02"}],
			},
		]
		kept = _prefer_main_prescription_over_his(orders)
		self.assertEqual([o["name"] for o in kept], ["MAIN"])

	def test_latest_his_line_when_visit_has_no_main(self):
		orders = [
			{
				"name": "HIS-OLD",
				"visit_cd": "8001",
				"patient_visit_prescription_his": 1,
				"medication_orders": [
					{"name": "H1", "prescrip_id": "55", "cr_date": "2023-10-01 10:00:00"}
				],
			},
			{
				"name": "HIS-NEW",
				"visit_cd": "8001",
				"patient_visit_prescription_his": 1,
				"medication_orders": [
					{"name": "H2", "prescrip_id": "55", "cr_date": "2023-10-01 11:00:00"},
					{"name": "H3", "prescrip_id": "56", "cr_date": "2023-10-01 11:00:00"},
				],
			},
		]
		kept = _prefer_main_prescription_over_his(orders)
		lines = [e["name"] for o in kept for e in o["medication_orders"]]
		self.assertEqual(sorted(lines), ["H2", "H3"])

	def test_empty_prescrip_id_groups_by_medicine(self):
		self.assertEqual(_his_line_identity({"prescrip_id": "9"}), "id:9")
		self.assertEqual(_his_line_identity({"medicine_no": "0044"}), "med:44")

	def test_nameless_his_line_is_dropped(self):
		orders = [
			{
				"name": "5758",
				"medication_orders": [
					{"name": "H1", "medication": "APO-ALPRAZ", "old_medicine_name": "APO-ALPRAZ"},
					{"name": "H2", "prescrip_id": "135423", "cr_date": "2024-03-23 13:07:31"},
				],
			}
		]
		kept = _drop_nameless_medication_lines(orders)
		self.assertEqual([e["name"] for o in kept for e in o["medication_orders"]], ["H1"])
