# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.api.ip_medication_name_fill import (
	_classify_rows,
	_is_fill_workbook_name,
	_summarize,
)


def _fill_row(trans_num: str, item_name: str, order: str = "PMO-1", medicine: str = "5") -> dict:
	return {
		"ERP_ORDER": order,
		"TRANS_NUM": trans_num,
		"MEDICINE_NUM": medicine,
		"ITEM_NAM": item_name,
	}


def _erp_row(**overrides) -> dict:
	row = {
		"name": "row-1",
		"parent": "PMO-1",
		"idx": 1,
		"reference_no": "100",
		"medicine_no": "5",
		"old_medicine_code": "5",
		"old_medicine_name": "",
		"medication": "",
		"drug": "",
		"drug_name": "",
		"modified": None,
		"modified_by": None,
	}
	row.update(overrides)
	return row


class TestIpMedicationNameFill(UnitTestCase):
	def test_blank_fields_are_filled_from_the_sheet(self):
		plan = _classify_rows([_fill_row("100", "ZYPREXA")], {"100": [_erp_row()]})
		summary = _summarize(plan, 1)

		self.assertEqual(len(plan["updates"]), 1)
		self.assertEqual(plan["updates"][0]["target_name"], "ZYPREXA")
		self.assertTrue(summary["can_run"])
		self.assertEqual(summary["rows_to_update"], 1)

	def test_existing_same_name_is_already_ok(self):
		erp = _erp_row(old_medicine_name="ZYPREXA", medication="ZYPREXA")
		plan = _classify_rows([_fill_row("100", "ZYPREXA")], {"100": [erp]})
		summary = _summarize(plan, 1)

		self.assertEqual(len(plan["updates"]), 0)
		self.assertEqual(len(plan["already_ok"]), 1)
		self.assertFalse(summary["can_run"])

	def test_different_existing_name_is_a_conflict_and_not_an_update(self):
		erp = _erp_row(old_medicine_name="HALDOL")
		plan = _classify_rows([_fill_row("100", "ZYPREXA")], {"100": [erp]})
		summary = _summarize(plan, 1)

		self.assertEqual(len(plan["updates"]), 0)
		self.assertEqual(len(plan["conflicts"]), 1)
		self.assertEqual(plan["conflicts"][0]["field"], "old_medicine_name")
		self.assertFalse(summary["can_run"])

	def test_order_mismatch_is_reported_but_matching_is_by_trans_num(self):
		erp = _erp_row(reference_no="94149", parent="772631")
		fill = _fill_row("94149", "ZYPREXA", order="772630")
		plan = _classify_rows([fill], {"94149": [erp]})
		summary = _summarize(plan, 1)

		self.assertEqual(len(plan["updates"]), 1)
		self.assertEqual(len(plan["order_mismatch"]), 1)
		self.assertEqual(plan["updates"][0]["erp"]["parent"], "772631")
		self.assertTrue(summary["can_run"])

	def test_missing_duplicate_and_blank_name_rows_block_the_run(self):
		plan = _classify_rows(
			[
				_fill_row("200", "ZYPREXA"),
				_fill_row("300", "HYOPAN"),
				_fill_row("400", ""),
			],
			{
				"300": [
					_erp_row(name="row-2", reference_no="300", parent="PMO-2"),
					_erp_row(name="row-3", reference_no="300", parent="PMO-3"),
				]
			},
		)
		summary = _summarize(plan, 3)

		self.assertEqual(plan["missing_refs"], ["200"])
		self.assertEqual(plan["duplicate_refs"], {"300": 2})
		self.assertEqual(plan["blank_names"], ["400"])
		self.assertFalse(summary["can_run"])

	def test_fill_workbook_file_names_are_recognised(self):
		self.assertTrue(_is_fill_workbook_name("IP_Medicines_Check_20261213.xlsx"))
		self.assertTrue(_is_fill_workbook_name("IP_Medicines_Check_20261213abc123def456.xlsx"))
		self.assertTrue(_is_fill_workbook_name("Fill Medicine Name.xlsx"))
		self.assertFalse(_is_fill_workbook_name("IP_ADMISSION_MEDICINE.xlsx"))
