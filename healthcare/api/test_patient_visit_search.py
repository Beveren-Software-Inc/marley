# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.api.patient_visit import _search_text_as_date


class TestPatientVisitSearch(UnitTestCase):
	"""A visit can be searched by its date as well as its number."""

	def test_full_dates_are_recognised(self):
		for text in ("2026-12-23", "23/12/2026", "23-12-2026", " 23/12/2026 "):
			self.assertEqual(_search_text_as_date(text), "2026-12-23")

	def test_visit_numbers_and_partial_dates_are_not_dates(self):
		for text in ("1007479", "125850", "23/12", "2026-12", "2026-13-40", ""):
			self.assertIsNone(_search_text_as_date(text))
