# Copyright (c) 2026, earthians Health Informatics Pvt. Ltd. and Contributors
# See license.txt

from frappe.tests import IntegrationTestCase

from healthcare.api.common import (
	OUTSTANDING_INVOICE_STATUSES,
	_invoice_row_status_label,
	_parse_invoice_status_filter,
)


class TestInvoiceNeedingClaimStatusFilter(IntegrationTestCase):
	"""The Invoices Needing Claim tab filters by Sales Invoice status.

	Drafts always surface as "Draft", and ERPNext's " and Discounted" suffixes must
	fall back onto their base status — otherwise filtering by Unpaid hides discounted
	invoices that still carry an outstanding balance.
	"""

	def test_draft_rows_read_as_draft(self):
		self.assertEqual(_invoice_row_status_label({"docstatus": 0, "status": "Draft"}), "Draft")
		self.assertEqual(_invoice_row_status_label({"docstatus": 0, "status": "Unpaid"}), "Draft")

	def test_discounted_suffix_is_stripped(self):
		for status, expected in (
			("Unpaid and Discounted", "Unpaid"),
			("Partly Paid and Discounted", "Partly Paid"),
			("Overdue and Discounted", "Overdue"),
		):
			with self.subTest(status=status):
				self.assertEqual(
					_invoice_row_status_label({"docstatus": 1, "status": status}), expected
				)

	def test_parse_accepts_single_and_multiple_values(self):
		self.assertEqual(_parse_invoice_status_filter(None), set())
		self.assertEqual(_parse_invoice_status_filter(""), set())
		self.assertEqual(_parse_invoice_status_filter("Unpaid"), {"unpaid"})
		self.assertEqual(_parse_invoice_status_filter("Draft,Unpaid"), {"draft", "unpaid"})
		self.assertEqual(_parse_invoice_status_filter(["Draft", " Overdue "]), {"draft", "overdue"})

	def test_unpaid_filter_keeps_discounted_rows_only(self):
		wanted = _parse_invoice_status_filter("Unpaid")
		self.assertIn(
			_invoice_row_status_label({"docstatus": 1, "status": "Unpaid and Discounted"}).lower(), wanted
		)
		self.assertNotIn(
			_invoice_row_status_label({"docstatus": 1, "status": "Partly Paid"}).lower(), wanted
		)

	def test_each_ui_option_keeps_its_discounted_variant(self):
		for want in ("Unpaid", "Partly Paid", "Overdue"):
			wanted = _parse_invoice_status_filter(want)
			submitted = [
				status
				for status in OUTSTANDING_INVOICE_STATUSES
				if _invoice_row_status_label({"docstatus": 1, "status": status}).lower() in wanted
			]
			with self.subTest(want=want):
				self.assertEqual(submitted, [want, f"{want} and Discounted"])
