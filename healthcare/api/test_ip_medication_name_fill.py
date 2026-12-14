# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api.ip_medication_name_fill import (
	SOURCE_ERP_ITEM,
	SOURCE_ORACLE_ITEM,
	_build_item_master_plan,
	_classify_item_master_rows,
	_classify_rows,
	_code_variants,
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

	def test_code_variants_include_negative_legacy_code(self):
		self.assertIn("-55", _code_variants("55"))
		self.assertIn("55", _code_variants("-55"))
		self.assertIn("-55", _code_variants("0055"))

	def test_fill_workbook_file_names_are_recognised(self):
		self.assertTrue(_is_fill_workbook_name("IP_Medicines_Check_20261213.xlsx"))
		self.assertTrue(_is_fill_workbook_name("IP_Medicines_Check_20261213abc123def456.xlsx"))
		self.assertTrue(_is_fill_workbook_name("Fill Medicine Name.xlsx"))
		self.assertFalse(_is_fill_workbook_name("IP_ADMISSION_MEDICINE.xlsx"))

	def test_item_master_fallback_fills_blank_medicine_number_lines(self):
		row = _erp_row(
			name="row-9",
			parent="2051",
			reference_no="92214",
			medicine_no="514117",
		)
		plan = _classify_item_master_rows(
			[row],
			{"514117": "HYOPAN"},
			{"514117": SOURCE_ERP_ITEM},
		)

		self.assertEqual(len(plan["updates"]), 1)
		self.assertEqual(plan["updates"][0]["target_name"], "HYOPAN")
		self.assertEqual(plan["updates"][0]["source"], SOURCE_ERP_ITEM)
		self.assertEqual(plan["unresolved"], [])

	def test_item_master_fallback_reports_unresolved_and_conflicts(self):
		rows = [
			_erp_row(
				name="row-ok",
				parent="2051",
				reference_no="92214",
				medicine_no="514117",
			),
			_erp_row(
				name="row-conflict",
				parent="2054",
				reference_no="91986",
				medicine_no="514573",
				old_medicine_name="HALDOL",
			),
			_erp_row(
				name="row-unresolved",
				parent="783579",
				reference_no="95001",
				medicine_no="400",
			),
		]
		plan = _classify_item_master_rows(
			rows,
			{"514117": "HYOPAN", "514573": "ZYPREXA"},
			{"514117": SOURCE_ORACLE_ITEM, "514573": SOURCE_ERP_ITEM},
		)

		self.assertEqual([target["erp"]["name"] for target in plan["updates"]], ["row-ok"])
		self.assertEqual(plan["updates"][0]["source"], SOURCE_ORACLE_ITEM)
		self.assertEqual(len(plan["conflicts"]), 1)
		self.assertEqual(plan["conflicts"][0]["field"], "old_medicine_name")
		self.assertEqual(len(plan["unresolved"]), 1)
		self.assertEqual(plan["unresolved"][0]["medicine_no"], "400")

	def test_summary_counts_sheet_and_item_master_updates(self):
		sheet_plan = _classify_rows([], {})
		item_plan = _classify_item_master_rows(
			[
				_erp_row(
					name="row-ok",
					parent="2051",
					reference_no="92214",
					medicine_no="514117",
				),
				_erp_row(
					name="row-unresolved",
					parent="783579",
					reference_no="95001",
					medicine_no="400",
				),
			],
			{"514117": "HYOPAN"},
			{"514117": SOURCE_ERP_ITEM},
		)
		item_plan["scanned_rows"] = 2
		sheet_plan["item_master"] = item_plan

		summary = _summarize(sheet_plan, 0)

		self.assertEqual(summary["rows_to_update"], 1)
		self.assertEqual(summary["sheet_rows_to_update"], 0)
		self.assertEqual(summary["item_rows_to_update"], 1)
		self.assertEqual(summary["item_erp_master_rows"], 1)
		self.assertEqual(summary["item_oracle_master_rows"], 0)
		self.assertEqual(summary["item_unresolved"], 1)
		self.assertTrue(summary["can_run"])

	def test_summary_cannot_run_when_item_master_has_no_resolved_rows(self):
		sheet_plan = _classify_rows([], {})
		item_plan = _classify_item_master_rows(
			[_erp_row(name="row-unresolved", medicine_no="400")],
			{},
		)
		item_plan["scanned_rows"] = 1
		sheet_plan["item_master"] = item_plan

		summary = _summarize(sheet_plan, 0)

		self.assertEqual(summary["item_rows_to_update"], 0)
		self.assertEqual(summary["item_unresolved"], 1)
		self.assertFalse(summary["can_run"])

	def test_item_master_plan_reads_oracle_names_from_uploaded_excel(self):
		row = _erp_row(
			name="row-oracle",
			parent="783579",
			reference_no="95001",
			medicine_no="400",
		)
		oracle_files = '[{"table": "ITEM_00_01", "file_url": "/files/item_00_01.xlsx"}]'
		with (
			patch(
				"healthcare.api.ip_medication_name_fill._fetch_erp_item_names",
				return_value={},
			),
			patch(
				"healthcare.api.ip_medication_name_fill._fetch_oracle_item_names",
				return_value={"400": "ORACLE MEDICINE"},
			),
			patch(
				"healthcare.api.oracle_excel_source.normalize_files",
				return_value=[{"table": "ITEM_00_01", "file_url": "/files/item_00_01.xlsx"}],
			),
			patch("healthcare.api.oracle_excel_source.excel_source") as excel_source,
		):
			excel_source.return_value.__enter__.return_value = None
			excel_source.return_value.__exit__.return_value = False
			plan = _build_item_master_plan([row], oracle_files)

		self.assertEqual(plan["updates"][0]["target_name"], "ORACLE MEDICINE")
		self.assertEqual(plan["updates"][0]["source"], SOURCE_ORACLE_ITEM)
		self.assertTrue(plan["oracle_excel_uploaded"])
		self.assertIsNone(plan["oracle_error"])
		excel_source.assert_called_once_with(
			[{"table": "ITEM_00_01", "file_url": "/files/item_00_01.xlsx"}],
			tables=["ITEM_00_01"],
		)

	def test_summary_explains_oracle_excel_upload_when_live_oracle_fails(self):
		sheet_plan = _classify_rows([], {})
		item_plan = _classify_item_master_rows(
			[_erp_row(name="row-unresolved", medicine_no="400")],
			{},
		)
		item_plan.update(
			{
				"scanned_rows": 1,
				"oracle_error": "Docker is not available on this server.",
				"oracle_excel_uploaded": False,
				"oracle_upload_hint": "SELECT * FROM CLINIC2.ITEM_00_01 saved as .xlsx",
			}
		)
		sheet_plan["item_master"] = item_plan

		summary = _summarize(sheet_plan, 0)

		self.assertIn("You do not need Docker", summary["message"])
		self.assertIn("SELECT * FROM CLINIC2.ITEM_00_01", summary["message"])
		self.assertFalse(summary["item_oracle_excel_uploaded"])
