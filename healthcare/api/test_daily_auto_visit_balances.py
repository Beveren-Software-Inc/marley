# Copyright (c) 2026, healthcare contributors
"""Billing "All DV" tab: reads Daily Auto Visit records and old Patient Visit days."""

import unittest
from unittest.mock import patch

import frappe

from healthcare.api import billing


class TestDailyAutoVisitDays(unittest.TestCase):
	def test_copied_visit_is_listed_once(self):
		def get_all(doctype, **_kwargs):
			if doctype == "Daily Auto Visit":
				return [frappe._dict(name="DAV-1", patient_visit="100"), frappe._dict(name="DAV-2")]
			return [frappe._dict(name="100"), frappe._dict(name="101")]

		with patch.object(billing.frappe, "get_all", side_effect=get_all):
			days = billing._daily_auto_visit_days("P1")
		self.assertEqual(
			[(d.reference_doctype, d.name) for d in days],
			[("Daily Auto Visit", "DAV-1"), ("Daily Auto Visit", "DAV-2"), ("Patient Visit", "101")],
		)

	def test_document_on_the_old_visit_belongs_to_its_copy(self):
		days = [frappe._dict(name="DAV-1", reference_doctype="Daily Auto Visit", patient_visit="100")]

		def get_all(_doctype, filters, **_kwargs):
			return [
				frappe._dict(name=f"INV-{name}", custom_reference_name=name)
				for name in filters["custom_reference_name"][1]
			]

		with patch.object(billing.frappe, "get_all", side_effect=get_all):
			found = billing._documents_by_day("Sales Invoice", days, [])
		self.assertEqual([row.name for row in found["DAV-1"]], ["INV-DAV-1", "INV-100"])
