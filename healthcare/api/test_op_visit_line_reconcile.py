# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import IntegrationTestCase

from healthcare.api.op_visit_line_reconcile import (
	ENTITIES,
	prepare_complain_row,
	prepare_ip_report_row,
	prepare_lab_test_row,
	prepare_patient_report_row,
	prepare_service_request_row,
)


class TestOpVisitLineReconcile(IntegrationTestCase):
	def test_entities_cover_the_six_missing_tables(self):
		self.assertEqual(ENTITIES["service_request"]["oracle_table"], "VISIT_00_02")
		self.assertEqual(ENTITIES["service_request"]["doctype"], "Service Request")
		self.assertEqual(ENTITIES["lab_test_visit"]["oracle_table"], "VISIT_00_03")
		self.assertEqual(ENTITIES["visit_complain"]["oracle_table"], "VISIT_COMPLAIN_01")
		self.assertEqual(ENTITIES["visit_positive_finding"]["oracle_table"], "VISIT_POSITIVE_FINDING_01")
		self.assertEqual(ENTITIES["patient_medical_report"]["oracle_table"], "PATIENT_MEDICAL_REPORT_01")
		self.assertEqual(ENTITIES["ip_medical_report"]["oracle_table"], "MEDICAL_REPORT")
		self.assertEqual(ENTITIES["ip_medical_report"]["doctype"], "IP Medical Report")

	def test_service_request_skips_same_visit_date_service(self):
		left = prepare_service_request_row(
			{
				"VISIT_NUM": "859785",
				"SR_NUM": "100",
				"SERV_NUM": "OP-0092",
				"CR_DATE": "2026-11-05 09:00:00",
			}
		)
		right = prepare_service_request_row(
			{
				"VISIT_NUM": "859785",
				"SR_NUM": "999",
				"SERV_NUM": "op-0092",
				"CR_DATE": "2026-11-05 18:00:00",
			}
		)
		self.assertNotEqual(left["legacy_record_key"], right["legacy_record_key"])
		self.assertEqual(left["content_key"], right["content_key"])
		self.assertTrue(ENTITIES["service_request"].get("match_content", True))

	def test_lab_test_skips_same_visit_lab_line(self):
		left = prepare_lab_test_row(
			{
				"VISIT_NUM": "12",
				"SR_NUM": "1",
				"LAB_GROUP_NUM": "LAB-001",
				"LAB_SUB_NUM": "LAB-001-001",
			}
		)
		right = prepare_lab_test_row(
			{
				"VISIT_NUM": "12",
				"SR_NUM": "88",
				"LAB_GROUP_NUM": "LAB-001",
				"LAB_SUB_NUM": "LAB-001-001",
			}
		)
		self.assertEqual(left["content_key"], right["content_key"])
		self.assertNotEqual(left["legacy_record_key"], right["legacy_record_key"])

	def test_complain_row_imports_without_code_num(self):
		row = prepare_complain_row(
			{
				"VISIT_NUM": "66243",
				"SR_NUM": "1",
				"CODE_NUM": "",
				"CODE_MORE_DETAIL": "feeling down, bored, disturbed sleep",
			}
		)
		self.assertIsNotNone(row)
		self.assertEqual(row["visit_num"], "66243")
		self.assertEqual(row["code_num"], "")
		self.assertTrue(row["legacy_record_key"].startswith("66243::"))

	def test_complain_content_ignores_sr_when_code_and_detail_match(self):
		left = prepare_complain_row(
			{"VISIT_NUM": "10", "SR_NUM": "1", "CODE_NUM": "C1", "CODE_MORE_DETAIL": " Headache "}
		)
		right = prepare_complain_row(
			{"VISIT_NUM": "10", "SR_NUM": "2", "CODE_NUM": "C1", "CODE_MORE_DETAIL": "headache"}
		)
		self.assertEqual(left["content_key"], right["content_key"])

	def test_patient_report_uses_trans_num_as_id(self):
		row = prepare_patient_report_row(
			{"TRANS_NUM": "888", "PATIENT_NUM": "850413", "VISIT_NUM": "859785", "REPORT_DATA_1_EN": "Stable"}
		)
		self.assertEqual(row["legacy_record_key"], "888")
		self.assertEqual(row["trans_no"], "888")

	def test_ip_medical_report_maps_trans_and_notes(self):
		row = prepare_ip_report_row(
			{
				"TRANS_NUM": "291",
				"PATIENT_NUM": "854050",
				"VISIT_NUM": "87395",
				"DETAILS_NOTES": "Follow up",
			}
		)
		self.assertEqual(row["legacy_record_key"], "291")
		self.assertIn("follow up", row["content_key"])

	def test_ip_medical_report_imports_without_trans_num(self):
		row = prepare_ip_report_row(
			{
				"TRANS_NUM": "",
				"PATIENT_NUM": "858381",
				"VISIT_NUM": "",
				"DETAILS_NOTES": "Mr. Hamad presented to Serene",
			}
		)
		self.assertIsNotNone(row)
		self.assertEqual(row["legacy_record_key"], "MR/858381/0/-")
		self.assertEqual(row["trans_num"], "MR/858381/0/-")

	def test_patient_report_imports_without_trans_num(self):
		row = prepare_patient_report_row(
			{
				"TRANS_NUM": "",
				"PATIENT_NUM": "850413",
				"VISIT_NUM": "859785",
				"REPORT_DATA_1_EN": "Stable",
			}
		)
		self.assertEqual(row["legacy_record_key"], "PMR/850413/859785/-")
