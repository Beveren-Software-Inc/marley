# Copyright (c) 2026, healthcare contributors
"""Daily Auto Visits, new and migrated, stay out of the clinical screens."""

import unittest

from healthcare.api.daily_patient_visit import exclude_daily_auto_visits, is_daily_auto_visit


class TestDailyAutoVisitFilter(unittest.TestCase):
	def test_new_and_migrated_auto_visits_are_recognised(self):
		self.assertTrue(is_daily_auto_visit({"visit_type": "Daily Auto Visit"}))
		self.assertTrue(is_daily_auto_visit({"visit_type": None, "old_visit_type_": "11"}))

	def test_clinical_visits_are_not_auto_visits(self):
		self.assertFalse(is_daily_auto_visit({"visit_type": "Followup"}))
		self.assertFalse(is_daily_auto_visit({"visit_type": None, "old_visit_type_": "7"}))
		self.assertFalse(is_daily_auto_visit({"visit_type": None, "old_visit_type_": None}))

	def test_filters_work_for_dict_and_list(self):
		self.assertEqual(
			exclude_daily_auto_visits({"patient": "P"}),
			{
				"patient": "P",
				"visit_type": ["!=", "Daily Auto Visit"],
				"old_visit_type_": ["!=", "11"],
			},
		)
		self.assertEqual(
			exclude_daily_auto_visits([["patient", "=", "P"]]),
			[["patient", "=", "P"], ["visit_type", "!=", "Daily Auto Visit"], ["old_visit_type_", "!=", "11"]],
		)
