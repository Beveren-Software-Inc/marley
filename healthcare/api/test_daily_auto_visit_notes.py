# Copyright (c) 2026, healthcare contributors
"""Clinical notes and Daily Auto Visit: old notes stay in the OP list, new ones are blocked."""

import unittest
from unittest.mock import patch

import frappe

from healthcare.api.clinical_note import _clinical_note_list_filters
from healthcare.healthcare.doctype.clinical_note import clinical_note as cn


class TestDailyAutoVisitNotes(unittest.TestCase):
	def _blocked(self, is_new=True, visit=None, **fields):
		doc = frappe._dict(fields, is_new=lambda: is_new, flags=frappe._dict())
		with (
			patch.object(cn, "_skip_one_note_per_op_visit_guard", return_value=False),
			patch.object(cn, "_", side_effect=lambda text: text),
			patch.object(cn, "frappe") as fr,
		):
			fr.db.get_value.return_value = visit
			fr.throw.side_effect = frappe.ValidationError
			try:
				cn.assert_not_on_daily_auto_visit(doc)
			except frappe.ValidationError:
				return True
		return False

	def test_new_note_on_an_auto_visit_is_blocked(self):
		self.assertTrue(self._blocked(reference_doctype="Daily Auto Visit", reference_document="DAV-1"))
		for visit in ({"visit_type": "Daily Auto Visit"}, {"old_visit_type_": "11"}):
			self.assertTrue(
				self._blocked(visit=visit, reference_doctype="Patient Visit", reference_document="1")
			)

	def test_normal_visit_admission_and_existing_note_are_allowed(self):
		self.assertFalse(
			self._blocked(
				visit={"visit_type": "Followup"}, reference_doctype="Patient Visit", reference_document="1"
			)
		)
		self.assertFalse(self._blocked(reference_doctype="Inpatient Admission", reference_document="1"))
		self.assertFalse(
			self._blocked(is_new=False, reference_doctype="Daily Auto Visit", reference_document="DAV-1")
		)

	def test_op_list_includes_notes_moved_to_daily_auto_visit(self):
		with patch("healthcare.api.clinical_note._hide_note_with_no_visit_enabled", return_value=False):
			_filters, or_filters = _clinical_note_list_filters(
				{"patient": "P1", "ref_doctype": "Patient Visit"}
			)
		self.assertIn(["reference_doctype", "=", "Daily Auto Visit"], or_filters)
