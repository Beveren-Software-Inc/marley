# Copyright (c) 2026, healthcare contributors
"""Laboratory page: OP and IP lab tests are listed separately."""

import unittest
from unittest.mock import patch

from healthcare.api import lab_test

IP = [["inpatient_admission", "is", "set"], ["inpatient_record", "is", "set"]]


class TestLabTestCareType(unittest.TestCase):
	def test_op_has_no_admission_on_either_field(self):
		filters = {}
		self.assertEqual(lab_test._apply_lab_test_care_type(filters, [], "OP"), [])
		self.assertEqual(
			filters, {"inpatient_admission": ["is", "not set"], "inpatient_record": ["is", "not set"]}
		)

	def test_ip_matches_either_field(self):
		filters = {}
		self.assertEqual(lab_test._apply_lab_test_care_type(filters, [], "IP"), IP)
		self.assertEqual(filters, {})

	def test_ip_keeps_an_existing_or_filter(self):
		filters, existing = {}, [["template", "=", "CBC"]]
		with patch.object(lab_test.frappe, "get_all", return_value=["LT-1"]):
			self.assertEqual(lab_test._apply_lab_test_care_type(filters, existing, "IP"), existing)
		self.assertEqual(filters, {"name": ["in", ["LT-1"]]})

	def test_blank_shows_everything(self):
		filters = {}
		self.assertEqual(lab_test._apply_lab_test_care_type(filters, [], None), [])
		self.assertEqual(filters, {})
