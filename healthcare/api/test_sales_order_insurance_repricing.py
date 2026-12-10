# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Sales Order lines must follow the insured rate a Sales Invoice bills.

A Sales Order is priced at the cash tariff when the charge is ordered, and the
insurance contract only lands on the invoice (``validate``). A patient registered
after the order was raised therefore bills the insured rate against a tariff-priced
order, and ERPNext refuses the submit with ``OverAllowanceError``.

``build_repricing_plan`` decides which order lines have to follow the insured rate:
pure data in, pure data out, so the rules are pinned down here instead of in a
running database.
"""

import frappe
from frappe.tests import UnitTestCase

from healthcare.api.sales_order_insurance_repricing import build_repricing_plan


def _invoice_row(**values):
	"""Invoice line as ``apply_insurance_discounts`` leaves it (defaults: tariff 30.00)."""
	row = frappe._dict(
		{
			"name": "sii-1",
			"idx": 1,
			"qty": 1.0,
			"so_detail": "soi-1",
			"item_code": "IP-0018",
			"price_list_rate": 30.0,
			"discount_percentage": 0.0,
			"rate": 30.0,
			"net_rate": 30.0,
			"amount": 30.0,
		}
	)
	row.update(values)
	return row


def _insured_row(**values):
	"""Invoice line at the TRICARE rate: 35.00 list minus 3 % = 33.95."""
	row = _invoice_row(
		price_list_rate=35.0,
		discount_percentage=3.0,
		rate=33.95,
		net_rate=33.95,
		amount=33.95,
	)
	row.update(values)
	return row


def _order_row(**values):
	"""Sales Order line as it was priced when the charge was ordered."""
	row = frappe._dict(
		{
			"name": "soi-1",
			"parent": "SAL-ORD-0001",
			"item_code": "IP-0018",
			"qty": 1.0,
			"price_list_rate": 30.0,
			"discount_percentage": 0.0,
			"rate": 30.0,
			"amount": 30.0,
		}
	)
	row.update(values)
	return row


class TestBuildRepricingPlan(UnitTestCase):
	def test_insured_rate_above_the_order_is_re_priced(self):
		plan = build_repricing_plan([_insured_row()], {"soi-1": _order_row()})

		self.assertEqual(len(plan["rows"]), 1)
		row = plan["rows"][0]
		self.assertEqual(row["sales_order"], "SAL-ORD-0001")
		self.assertEqual(row["sales_order_item"], "soi-1")
		self.assertEqual(row["old_rate"], 30.0)
		self.assertEqual(row["old_amount"], 30.0)
		self.assertEqual(row["new_list_rate"], 35.0)
		self.assertEqual(row["new_discount_percentage"], 3.0)
		self.assertEqual(row["new_rate"], 33.95)
		self.assertEqual(row["new_amount"], 33.95)
		self.assertEqual(row["increase"], 3.95)

	def test_order_already_at_the_insured_rate_is_left_alone(self):
		plan = build_repricing_plan(
			[_insured_row()],
			{
				"soi-1": _order_row(
					price_list_rate=35.0, discount_percentage=3.0, rate=33.95, amount=33.95
				)
			},
		)

		self.assertEqual(plan["rows"], [])
		self.assertEqual(plan["already_covered"], 1)

	def test_order_above_the_insured_rate_is_never_lowered(self):
		plan = build_repricing_plan(
			[_insured_row()],
			{"soi-1": _order_row(price_list_rate=40.0, rate=40.0, amount=40.0)},
		)

		self.assertEqual(plan["rows"], [])
		self.assertEqual(plan["already_covered"], 1)

	def test_zero_value_order_lines_are_skipped(self):
		"""Lab components are ordered at 0.00 and ERPNext never checks those lines."""
		plan = build_repricing_plan(
			[_insured_row(item_code="WBC", price_list_rate=1.0, discount_percentage=1.0, rate=0.99, net_rate=0.99, amount=0.99)],
			{"soi-1": _order_row(item_code="WBC", price_list_rate=0.0, rate=0.0, amount=0.0)},
		)

		self.assertEqual(plan["rows"], [])
		self.assertEqual(len(plan["skipped_zero_amount"]), 1)
		self.assertEqual(plan["skipped_zero_amount"][0]["item_code"], "WBC")

	def test_invoiced_quantity_above_the_order_needs_an_amendment(self):
		plan = build_repricing_plan(
			[_insured_row(qty=2.0, amount=67.9)],
			{"soi-1": _order_row(qty=1.0)},
		)

		self.assertEqual(plan["rows"], [])
		self.assertEqual(len(plan["skipped_quantity"]), 1)
		self.assertEqual(plan["skipped_quantity"][0]["invoice_qty"], 2.0)
		self.assertEqual(plan["skipped_quantity"][0]["order_qty"], 1.0)

	def test_amount_follows_the_ordered_quantity(self):
		plan = build_repricing_plan(
			[_insured_row(qty=3.0, amount=101.85)],
			{"soi-1": _order_row(qty=3.0, rate=90.0, amount=90.0, price_list_rate=90.0)},
		)

		self.assertEqual(plan["rows"][0]["new_amount"], 101.85)
		self.assertEqual(plan["rows"][0]["increase"], 11.85)

	def test_lines_without_a_sales_order_are_ignored(self):
		plan = build_repricing_plan([_insured_row(so_detail=None)], {"soi-1": _order_row()})

		self.assertEqual(plan["rows"], [])
		self.assertEqual(plan["already_covered"], 0)
		self.assertEqual(plan["skipped_zero_amount"], [])
		self.assertEqual(plan["skipped_quantity"], [])

	def test_float_noise_does_not_create_a_plan_row(self):
		plan = build_repricing_plan(
			[_insured_row(price_list_rate=30.001, discount_percentage=0.0, rate=30.001, net_rate=30.001, amount=30.001)],
			{"soi-1": _order_row(amount=30.0)},
		)

		self.assertEqual(plan["rows"], [])
		self.assertEqual(plan["already_covered"], 1)
