# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Re-price Sales Order lines up to the insured rate a draft Sales Invoice bills.

A Sales Order is priced when the charge is ordered (the cash tariff). The insurance
contract is applied later, when the Sales Invoice validates: a patient registered
with an insurer *after* the order was raised (registers carry a retro-active
``valid_from``) gets an invoice billed at the insured rate while the order still
carries the tariff.

ERPNext treats ``Sales Order Item.amount`` as the billing limit, so that mismatch
blocks the submit with ``OverAllowanceError`` ("This document is over limit by
Amount ... for item ...") unless an over-billing allowance is configured.

What one run does
-----------------
1. Prices the invoice in memory exactly as ``Sales Invoice.validate`` will
   (``healthcare.controllers.discount_validation.apply_insurance_discounts``).
2. Compares every Sales-Order-linked line with its ``Sales Order Item.amount``.
3. Re-prices the order lines the invoice would over-bill (insured list price, %
   and net rate), then recalculates the order totals.
4. Re-saves the invoice so its lines and totals show the insured rate.
5. Reports what a price fix cannot solve (quantity invoiced above the order).

Zero-value order lines are left alone: ERPNext skips them in ``validate_qty``
(``0`` is falsy), so they can never raise the over-billing error.

Usage::

    bench --site <site> execute healthcare.api.sales_order_insurance_repricing.preview_sales_order_insurance_repricing --args '["ACC-SINV-2026-14489"]'
    bench --site <site> execute healthcare.api.sales_order_insurance_repricing.reprice_sales_orders_for_insured_invoice --kwargs '{"invoice": "ACC-SINV-2026-14489", "dry_run": 0}'
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt

TOLERANCE = 0.005
REPRICE_ROLES = ("System Manager", "Healthcare Administrator")

ORDER_ITEM_READ_FIELDS = (
	"name",
	"parent",
	"item_code",
	"qty",
	"price_list_rate",
	"discount_percentage",
	"rate",
	"amount",
	"net_rate",
	"net_amount",
	"billed_amt",
)

ORDER_ITEM_WRITE_FIELDS = (
	"price_list_rate",
	"base_price_list_rate",
	"discount_percentage",
	"discount_amount",
	"rate",
	"base_rate",
	"amount",
	"base_amount",
	"net_rate",
	"base_net_rate",
	"net_amount",
	"base_net_amount",
	"margin_type",
	"margin_rate_or_amount",
	"rate_with_margin",
)

ORDER_TOTAL_FIELDS = (
	"total",
	"net_total",
	"base_total",
	"base_net_total",
	"grand_total",
	"base_grand_total",
	"rounded_total",
	"base_rounded_total",
	"rounding_adjustment",
	"base_rounding_adjustment",
	"total_taxes_and_charges",
	"base_total_taxes_and_charges",
)

TAX_ROW_WRITE_FIELDS = ("tax_amount", "total", "base_tax_amount", "base_total")


def _value(row, fieldname: str, default: Any = None) -> Any:
	"""Read a field from a Document, a ``frappe._dict`` or a plain mapping."""
	value = row.get(fieldname) if isinstance(row, Mapping) else getattr(row, fieldname, None)
	return default if value is None else value


def build_repricing_plan(
	invoice_rows: Iterable[Any],
	order_rows: Mapping[str, Any],
	*,
	tolerance: float = TOLERANCE,
) -> dict:
	"""Work out which Sales Order lines have to follow the insured rate.

	``invoice_rows`` are invoice lines already carrying the insured pricing
	(``price_list_rate``, ``discount_percentage`` and the resulting ``rate`` /
	``net_rate``); ``order_rows`` maps ``Sales Invoice Item.so_detail`` to the
	``Sales Order Item`` values. Pure function, no database access, so the plan
	can be unit tested.
	"""
	order_rows = order_rows or {}
	plan: list[dict] = []
	skipped_zero_amount: list[dict] = []
	skipped_quantity: list[dict] = []
	already_covered = 0

	for row in invoice_rows or []:
		so_detail = _value(row, "so_detail")
		order = order_rows.get(so_detail) if so_detail else None
		if not order:
			continue

		item_code = _value(row, "item_code") or _value(order, "item_code")
		order_qty = flt(_value(order, "qty"))
		order_amount = flt(_value(order, "amount"))
		invoice_qty = flt(_value(row, "qty")) or 1.0
		unit_rate = flt(_value(row, "net_rate")) or flt(_value(row, "rate"))
		list_rate = flt(_value(row, "price_list_rate")) or unit_rate
		discount_percentage = flt(_value(row, "discount_percentage"))

		if order_amount <= 0:
			skipped_zero_amount.append(
				{
					"sales_order": _value(order, "parent"),
					"sales_order_item": so_detail,
					"item_code": item_code,
					"invoice_amount": flt(_value(row, "amount")),
				}
			)
			continue

		if order_qty and invoice_qty > order_qty + tolerance:
			# More units invoiced than ordered: only an order amendment fixes that.
			skipped_quantity.append(
				{
					"sales_order": _value(order, "parent"),
					"sales_order_item": so_detail,
					"item_code": item_code,
					"order_qty": order_qty,
					"invoice_qty": invoice_qty,
				}
			)
			continue

		new_amount = round(unit_rate * (order_qty or invoice_qty), 2)
		if new_amount <= order_amount + tolerance:
			already_covered += 1
			continue

		plan.append(
			{
				"invoice_item": _value(row, "name"),
				"invoice_idx": _value(row, "idx"),
				"sales_order": _value(order, "parent"),
				"sales_order_item": so_detail,
				"item_code": item_code,
				"order_qty": order_qty or invoice_qty,
				"invoice_qty": invoice_qty,
				"old_list_rate": flt(_value(order, "price_list_rate")),
				"old_discount_percentage": flt(_value(order, "discount_percentage")),
				"old_rate": flt(_value(order, "rate")),
				"old_amount": order_amount,
				"new_list_rate": list_rate,
				"new_discount_percentage": discount_percentage,
				"new_rate": unit_rate,
				"new_amount": new_amount,
				"increase": round(new_amount - order_amount, 2),
			}
		)

	return {
		"rows": plan,
		"skipped_zero_amount": skipped_zero_amount,
		"skipped_quantity": skipped_quantity,
		"already_covered": already_covered,
	}


def _require_role() -> None:
	roles = set(frappe.get_roles())
	if not roles.intersection(REPRICE_ROLES):
		frappe.throw(
			_("Only System Manager or Healthcare Administrator can re-price Sales Orders."),
			frappe.PermissionError,
		)


def _load_insured_invoice(invoice: str):
	"""Load the draft invoice and price it in memory the way ``validate`` will."""
	doc = frappe.get_doc("Sales Invoice", invoice)
	if doc.docstatus != 0:
		frappe.throw(
			_("Only draft invoices can be re-priced: {0} is submitted.").format(frappe.bold(doc.name))
		)

	from healthcare.controllers.discount_validation import apply_insurance_discounts

	apply_insurance_discounts(doc)
	try:
		doc.run_method("calculate_taxes_and_totals")
	except Exception:
		frappe.log_error(
			title=f"Sales Invoice {doc.name}: recalculation after insurance pricing failed",
			message=frappe.get_traceback(),
		)
	return doc


def _order_rows(invoice_doc) -> dict[str, Any]:
	so_details = [
		row.get("so_detail") for row in invoice_doc.get("items") or [] if row.get("so_detail")
	]
	if not so_details:
		return {}

	rows = frappe.get_all(
		"Sales Order Item",
		filters={"name": ["in", list(dict.fromkeys(so_details))]},
		fields=list(ORDER_ITEM_READ_FIELDS),
		limit=0,
	)
	return {row.name: row for row in rows}


def collect_repricing(invoice: str) -> tuple[Any, dict]:
	"""Return the priced invoice and the plan for its Sales Order lines."""
	doc = _load_insured_invoice(invoice)
	plan = build_repricing_plan(doc.get("items") or [], _order_rows(doc))
	for row in plan["rows"]:
		row["invoice"] = doc.name
	return doc, plan


def _apply_entry_to_order_row(row, entry: dict, conversion_rate: float = 1.0) -> None:
	"""Mirror ``_apply_line_discount``: insured list price + % on the order line."""
	list_rate = flt(entry["new_list_rate"])
	rate = flt(entry["new_rate"])
	amount = flt(entry["new_amount"])
	conversion_rate = flt(conversion_rate) or 1.0

	row.price_list_rate = list_rate
	row.base_price_list_rate = flt(list_rate * conversion_rate)
	row.discount_percentage = flt(entry["new_discount_percentage"])
	row.discount_amount = 0
	row.rate = rate
	row.base_rate = flt(rate * conversion_rate)
	row.amount = amount
	row.base_amount = flt(amount * conversion_rate)
	row.net_rate = rate
	row.base_net_rate = flt(rate * conversion_rate)
	row.net_amount = amount
	row.base_net_amount = flt(amount * conversion_rate)

	# Clear margins so ERPNext cannot read the discount as rate > price_list_rate.
	if hasattr(row, "margin_type"):
		row.margin_type = ""
	if hasattr(row, "margin_rate_or_amount"):
		row.margin_rate_or_amount = 0
	if hasattr(row, "rate_with_margin"):
		row.rate_with_margin = 0


def _apply_plan(plan_rows: Iterable[dict]) -> list[dict]:
	"""Write the planned values onto the (submitted) Sales Orders and refresh totals."""
	by_order: dict[str, list[dict]] = {}
	for entry in plan_rows:
		by_order.setdefault(entry["sales_order"], []).append(entry)

	updated: list[dict] = []
	for so_name in sorted(by_order):
		so = frappe.get_doc("Sales Order", so_name)
		rows = {row.name: row for row in so.get("items") or []}
		conversion_rate = flt(so.get("conversion_rate")) or 1.0
		before_totals = {field: flt(so.get(field)) for field in ORDER_TOTAL_FIELDS}
		before_taxes = {
			row.get("name"): {field: flt(row.get(field)) for field in TAX_ROW_WRITE_FIELDS}
			for row in so.get("taxes") or []
			if row.get("name")
		}

		applied = []
		for entry in by_order[so_name]:
			row = rows.get(entry["sales_order_item"])
			if not row:
				continue
			_apply_entry_to_order_row(row, entry, conversion_rate)
			applied.append(entry)
		if not applied:
			continue

		# Recalculate from the in-memory lines we just changed, then persist.
		so.run_method("calculate_taxes_and_totals")

		for entry in applied:
			row = rows[entry["sales_order_item"]]
			values = {field: row.get(field) for field in ORDER_ITEM_WRITE_FIELDS}
			frappe.db.set_value("Sales Order Item", row.name, values, update_modified=False)

		totals = {
			field: so.get(field)
			for field in ORDER_TOTAL_FIELDS
			if flt(so.get(field)) != before_totals.get(field)
		}
		if totals:
			frappe.db.set_value("Sales Order", so_name, totals, update_modified=False)

		for row in so.get("taxes") or []:
			if not row.get("name"):
				continue
			values = {
				field: row.get(field)
				for field in TAX_ROW_WRITE_FIELDS
				if flt(row.get(field)) != before_taxes.get(row.get("name"), {}).get(field)
			}
			if values:
				frappe.db.set_value(
					"Sales Taxes and Charges", row.get("name"), values, update_modified=False
				)

		updated.append(
			{
				"sales_order": so_name,
				"lines": len(applied),
				"previous_total": before_totals.get("grand_total"),
				"total": flt(so.get("grand_total")),
			}
		)

	return updated


def _log_reprice(entry: dict) -> None:
	message = _(
		"Line {0} ({1}) re-priced from {2} to {3} so that {4} can bill the insured rate."
	).format(
		frappe.bold(entry["sales_order_item"]),
		entry["item_code"],
		frappe.bold(f"{flt(entry['old_rate']):.2f}"),
		frappe.bold(f"{flt(entry['new_rate']):.2f}"),
		frappe.bold(entry.get("invoice") or ""),
	)
	try:
		frappe.get_doc("Sales Order", entry["sales_order"]).add_comment("Comment", message)
	except Exception:
		frappe.log_error(
			title=f"Sales Order re-price comment failed: {entry['sales_order']}",
			message=frappe.get_traceback(),
		)


def _over_billing_risks(invoice_doc) -> list[dict]:
	"""Lines ERPNext rejects on submit: invoiced amount above ``Sales Order Item.amount``."""
	risks = []
	for row in invoice_doc.get("items") or []:
		so_detail = row.get("so_detail")
		if not so_detail:
			continue
		order = frappe.db.get_value(
			"Sales Order Item", so_detail, ["parent", "amount"], as_dict=True
		)
		if not order or flt(order.amount) <= 0:
			continue
		over = flt(row.get("amount")) - flt(order.amount)
		if over > TOLERANCE:
			risks.append(
				{
					"invoice_item": row.get("name"),
					"item_code": row.get("item_code"),
					"sales_order": order.parent,
					"sales_order_item": so_detail,
					"invoice_amount": flt(row.get("amount")),
					"order_amount": flt(order.amount),
					"over_by": round(over, 2),
				}
			)
	return risks


def _rebuild_invoice(invoice: str) -> dict:
	"""Re-save the draft so its lines, taxes and totals carry the insured rate."""
	doc = frappe.get_doc("Sales Invoice", invoice)
	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)
	return {
		"name": doc.name,
		"grand_total": flt(doc.get("grand_total")),
		"total_taxes_and_charges": flt(doc.get("total_taxes_and_charges")),
	}


@frappe.whitelist()
def preview_sales_order_insurance_repricing(invoice: str) -> dict:
	"""Dry run: the Sales Order lines the draft invoice would over-bill."""
	return reprice_sales_orders_for_insured_invoice(invoice=invoice, dry_run=1, rebuild_invoice=0)


@frappe.whitelist()
def reprice_sales_orders_for_insured_invoice(
	invoice: str,
	dry_run: int | str = 1,
	rebuild_invoice: int | str = 1,
	submit_invoice: int | str = 0,
) -> dict:
	"""Re-price the Sales Order lines up to the insured rate this draft invoice bills.

	``dry_run=1`` (default) only reports. ``rebuild_invoice=1`` re-saves the invoice
	after the orders are fixed, ``submit_invoice=1`` submits it once nothing is left
	over the order limit.
	"""
	_require_role()
	dry_run = cint(dry_run)

	doc, plan = collect_repricing(invoice)
	result = {
		"dry_run": bool(dry_run),
		"invoice": doc.name,
		"patient": doc.get("patient"),
		"grand_total": flt(doc.get("grand_total")),
		"reprice_count": len(plan["rows"]),
		"lines": plan["rows"],
		"skipped_zero_amount": plan["skipped_zero_amount"],
		"skipped_quantity": plan["skipped_quantity"],
		"already_covered": plan["already_covered"],
		"orders_updated": [],
		"over_billing_risks": [],
		"ready_to_submit": False,
		"submitted": None,
	}

	if dry_run:
		result["over_billing_risks"] = _over_billing_risks(doc)
		result["ready_to_submit"] = not result["over_billing_risks"]
		result["message"] = (
			_("{0} Sales Order line(s) would be re-priced.").format(len(plan["rows"]))
			if plan["rows"]
			else _("Nothing to re-price: the Sales Order lines already allow the insured rate.")
		)
		return result

	if plan["rows"]:
		result["orders_updated"] = _apply_plan(plan["rows"])
		for entry in plan["rows"]:
			_log_reprice(entry)
		frappe.db.commit()

	if cint(rebuild_invoice):
		result["invoice_values"] = _rebuild_invoice(invoice)
		frappe.db.commit()

	doc = frappe.get_doc("Sales Invoice", invoice)
	result["grand_total"] = flt(doc.get("grand_total"))
	result["over_billing_risks"] = _over_billing_risks(doc)
	result["ready_to_submit"] = not result["over_billing_risks"]

	if cint(submit_invoice):
		if not result["ready_to_submit"]:
			frappe.throw(
				_("{0} still bills more than its Sales Order lines allow ({1} line(s)).").format(
					frappe.bold(invoice), len(result["over_billing_risks"])
				)
			)
		from healthcare.api.billing import submit_sales_invoice_doc

		result["submitted"] = submit_sales_invoice_doc(invoice)

	result["message"] = _("Re-priced {0} Sales Order line(s) across {1} order(s).").format(
		len(plan["rows"]), len(result["orders_updated"])
	)
	return result
