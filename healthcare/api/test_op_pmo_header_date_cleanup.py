# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.api.op_pmo_header_date_cleanup import _planned_dates


class TestOpPmoHeaderDateCleanup(UnitTestCase):
	def test_older_header_dates_are_raised_to_the_visit_date(self):
		posting, start = _planned_dates("2020-09-07", "2020-09-07", "2026-10-29")
		self.assertEqual(str(posting), "2026-10-29")
		self.assertEqual(str(start), "2026-10-29")

	def test_later_existing_dates_are_left_alone(self):
		posting, start = _planned_dates("2026-11-02", "2026-11-03", "2026-10-29")
		self.assertEqual(str(posting), "2026-11-02")
		self.assertEqual(str(start), "2026-11-03")

	def test_blank_header_dates_fall_back_to_the_visit_date(self):
		posting, start = _planned_dates(None, None, "2026-10-29")
		self.assertEqual(str(posting), "2026-10-29")
		self.assertEqual(str(start), "2026-10-29")
