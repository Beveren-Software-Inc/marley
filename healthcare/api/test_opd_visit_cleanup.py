# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api.opd_visit_cleanup import (
	_bump,
	_delete_visits,
	_is_target_visit,
	_orders_summary,
	_visit_summary,
)


class TestOpdVisitNaming(IntegrationTestCase):
	def test_opd_series_matches(self):
		self.assertTrue(_is_target_visit("OPD/2026/00055"))
		self.assertTrue(_is_target_visit("OPD/2019/00001"))

	def test_other_series_do_not_match(self):
		self.assertFalse(_is_target_visit("OPDX-859641"))
		self.assertFalse(_is_target_visit("opd/2026/00055"))
		self.assertFalse(_is_target_visit("PVTEST-1234"))
		self.assertFalse(_is_target_visit("OPD-2026-00055"))
		self.assertFalse(_is_target_visit(""))
		self.assertFalse(_is_target_visit(None))


class TestVisitSummary(IntegrationTestCase):
	def test_visit_summary_splits_docstatus(self):
		summary = _visit_summary(
			[{"docstatus": 0}, {"docstatus": 1}, {"docstatus": 1}, {"docstatus": 2}]
		)
		self.assertEqual(
			summary, {"visits": 4, "draft": 1, "submitted": 2, "cancelled": 1}
		)

	def test_bump_splits_docstatus(self):
		summary: dict[str, dict] = {}
		_bump(summary, "Sales Order", 1, 2)
		_bump(summary, "Sales Order", 0, 1)
		_bump(summary, "Sales Order", 2, 3)
		self.assertEqual(
			summary["Sales Order"],
			{"total": 6, "draft": 1, "submitted": 2, "cancelled": 3},
		)

	def test_orders_summary_keeps_only_submitted_orders(self):
		summary = {
			"Sales Order": {"total": 3, "draft": 1, "submitted": 2, "cancelled": 0},
			"Lab Test": {"total": 1, "draft": 0, "submitted": 0, "cancelled": 1},
			"Clinical Note": {"total": 5, "draft": 0, "submitted": 5, "cancelled": 0},
		}
		orders, total = _orders_summary(summary)
		self.assertEqual(orders, {"Sales Order": 2})
		self.assertEqual(total, 2)


class _FakeVisit:
	def __init__(self, name: str, docstatus: int, fail_cancel: bool = False):
		self.name = name
		self.docstatus = docstatus
		self.flags = frappe._dict()
		self.fail_cancel = fail_cancel

	def cancel(self):
		if self.fail_cancel:
			raise frappe.ValidationError("Row #1 (Drug Prescription): Drug Code is mandatory")
		self.docstatus = 2


class TestDeleteVisits(IntegrationTestCase):
	def test_submitted_visit_is_cancelled_before_delete(self):
		calls: list[str] = []

		def fake_delete(doctype, name, **kwargs):
			calls.append(f"delete:{name}:{kwargs.get('force')}")

		with (
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.get_doc",
				return_value=_FakeVisit("OPD/2026/00001", 1),
			),
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.delete_doc",
				side_effect=fake_delete,
			),
		):
			deleted, cancelled, hard_cancelled, errors = _delete_visits(
				[{"name": "OPD/2026/00001", "docstatus": 1}]
			)

		self.assertEqual(calls, ["delete:OPD/2026/00001:True"])
		self.assertEqual((deleted, cancelled, hard_cancelled, errors), (1, 1, 0, []))

	def test_draft_visit_is_deleted_without_cancel(self):
		calls: list[str] = []

		with (
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.get_doc",
				side_effect=AssertionError("drafts must not be loaded to cancel"),
			),
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.delete_doc",
				side_effect=lambda doctype, name, **kwargs: calls.append(name),
			),
		):
			deleted, cancelled, hard_cancelled, errors = _delete_visits(
				[{"name": "OPD/2026/00002", "docstatus": 0}]
			)

		self.assertEqual(calls, ["OPD/2026/00002"])
		self.assertEqual((deleted, cancelled, hard_cancelled, errors), (1, 0, 0, []))

	def test_failing_cancel_falls_back_to_hard_cancel_then_deletes(self):
		calls: list[str] = []

		with (
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.get_doc",
				return_value=_FakeVisit("OPD/2026/00003", 1, fail_cancel=True),
			),
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.delete_doc",
				side_effect=lambda doctype, name, **kwargs: calls.append(f"delete:{name}"),
			),
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.db.set_value",
				side_effect=lambda doctype, name, field, value: calls.append(
					f"set:{name}:{field}={value}"
				),
			),
			patch("healthcare.api.opd_visit_cleanup.frappe.log_error"),
		):
			deleted, cancelled, hard_cancelled, errors = _delete_visits(
				[{"name": "OPD/2026/00003", "docstatus": 1}]
			)

		self.assertEqual(
			calls, ["set:OPD/2026/00003:docstatus=2", "delete:OPD/2026/00003"]
		)
		self.assertEqual((deleted, cancelled, hard_cancelled, errors), (1, 0, 1, []))

	def test_delete_failure_is_reported_and_does_not_stop_the_batch(self):
		calls: list[str] = []

		def fake_delete(doctype, name, **kwargs):
			calls.append(name)
			if name == "OPD/2026/00004":
				raise frappe.ValidationError("broken")

		with (
			patch(
				"healthcare.api.opd_visit_cleanup.frappe.delete_doc",
				side_effect=fake_delete,
			),
			patch("healthcare.api.opd_visit_cleanup.frappe.log_error"),
		):
			deleted, cancelled, hard_cancelled, errors = _delete_visits(
				[
					{"name": "OPD/2026/00004", "docstatus": 0},
					{"name": "OPD/2026/00005", "docstatus": 0},
				]
			)

		self.assertEqual(calls, ["OPD/2026/00004", "OPD/2026/00005"])
		self.assertEqual(deleted, 1)
		self.assertEqual(errors, ["OPD/2026/00004"])
