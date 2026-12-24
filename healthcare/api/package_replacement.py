"""Change a package from a date whose room days are already charged but not invoiced.

The affected room orders are cancelled and exactly the same days are charged again:
days before Effective From at their old rate, later days at the new one. The preview
performs the real steps and rolls everything back, so its amounts are the amounts the
confirmation will post.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

from healthcare.api import package_charge_to_today as charging
from healthcare.api.package_ledger import CANCELLED, mark_cancelled_rows, room_lines


def split_periods(rows, effective_from) -> tuple[list, list]:
	"""Split charged rows into old-rate periods and merged new-rate periods.

	Only days that were charged are returned; gaps stay uncharged.
	"""
	effective = getdate(effective_from)
	before, after_days = [], set()
	for row in sorted(rows, key=lambda r: getdate(r.from_date)):
		start, end = getdate(row.from_date), getdate(row.to_date)
		if start < effective:
			before.append((row, start, min(end, getdate(add_days(effective, -1)))))
		day = max(start, effective)
		while day <= end:
			if day in after_days:
				frappe.throw(_("Room day {0} is charged more than once. Review the package charges first.").format(day))
			after_days.add(day)
			day = getdate(add_days(day, 1))
	after = []
	for day in sorted(after_days):
		if after and (day - after[-1][1]).days == 1:
			after[-1] = (after[-1][0], day)
		else:
			after.append((day, day))
	return before, after


def _affected_rows(admission: str, effective_from) -> list:
	"""Charged ledger rows of every order that covers a day from Effective From on."""
	rows = frappe.get_all(
		"Package Detail",
		filters={"admission_no": admission},
		fields=["name", "from_date", "to_date", "total_days", "sales_order", "quotation", "inpatient_package", "vch_status"],
		order_by="from_date",
		limit_page_length=0,
	)
	mark_cancelled_rows(rows)
	rows = [row for row in rows if row.vch_status != CANCELLED and row.from_date and row.to_date]
	touched = [row for row in rows if getdate(row.to_date) >= getdate(effective_from)]
	orders = {row.sales_order for row in touched if row.sales_order}
	return [row for row in rows if row in touched or row.sales_order in orders]


def _live_order(name: str | None) -> str | None:
	"""The submitted order behind a ledger row, following amendments."""
	seen = set()
	while name and name not in seen:
		seen.add(name)
		if cint(frappe.db.get_value("Sales Order", name, "docstatus")) == 1:
			return name
		name = frappe.db.get_value("Sales Order", {"amended_from": name}, "name")
	return None


def _open_invoices(admission: str, orders) -> list[str]:
	"""Draft or submitted invoices that bill these orders, or room days without naming an order."""
	parents = set(
		frappe.get_all(
			"Sales Invoice Item", filters={"sales_order": ["in", list(orders)]}, pluck="parent", limit_page_length=0
		)
	)
	linked = set()
	for prefix in ("custom_reference", "custom_base_reference"):
		linked.update(
			frappe.get_all(
				"Sales Invoice",
				filters={
					f"{prefix}_type" if prefix == "custom_reference" else prefix: "Inpatient Admission",
					f"{prefix}_name": admission,
					"docstatus": ["<", 2],
					"is_return": 0,
				},
				pluck="name",
				limit_page_length=0,
			)
		)
	if linked:
		lines = frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": ["in", list(linked)], "sales_order": ["is", "not set"]},
			fields=["parent", "item_code"],
			limit_page_length=0,
		)
		parents.update(line.parent for line in room_lines(lines))
	if not parents:
		return []
	return sorted(
		frappe.get_all(
			"Sales Invoice", filters={"name": ["in", list(parents)], "docstatus": ["<", 2]}, pluck="name"
		)
	)


def _load_orders(admission: str, rows) -> dict:
	"""Return {ledger order: submitted Sales Order}, refusing anything unsafe to replace."""
	orders = {}
	for row in rows:
		if row.sales_order in orders:
			continue
		live = _live_order(row.sales_order)
		if not live:
			frappe.throw(
				_("Room days {0} to {1} have no active Sales Order. Review Package Detail {2} first.").format(
					row.from_date, row.to_date, row.name
				)
			)
		orders[row.sales_order] = frappe.get_doc("Sales Order", live)
	invoices = _open_invoices(admission, [order.name for order in orders.values()])
	if invoices:
		frappe.throw(
			_("These room days are already on invoice {0}. The package cannot be changed from this date.").format(
				", ".join(invoices)
			)
		)
	for order in orders.values():
		if flt(order.get("per_billed")) > 0:
			frappe.throw(_("Sales Order {0} is already billed.").format(order.name))
		if len(room_lines(order.items)) != len(order.items):
			frappe.throw(
				_("Sales Order {0} also contains other services. Review it before changing the package.").format(order.name)
			)
	return orders


def _charge(admission, period, *, rate, item, package, quotation) -> dict:
	"""Create one room order with its ledger row for an inclusive period."""
	start, end = period
	days = (end - start).days + 1
	base = str(item.get("description") or item.get("item_name") or item["item_code"]).split(" — ")[0]
	order = charging._make_standalone_package_sales_order(
		admission,
		days_to_charge=days,
		amount_per_day=rate,
		item_code=item["item_code"],
		item_name=item.get("item_name"),
		description=f"{base} — {days} day(s) @ {flt(rate):.2f}/day ({start} to {end})",
		note=_("Charged again after a backdated package change."),
		quotation=quotation,
		as_of=end,
	)
	amount = charging._ordered_amount(order)
	charging.record_partial_package_charge(
		quotation,
		order,
		days=days,
		amount=amount,
		amount_per_day=amount / days,
		from_date=start,
		to_date=end,
		admission=admission.name,
		package=package,
	)
	return {
		"sales_order": order, "package": package, "from_date": str(start), "to_date": str(end),
		"days": days, "amount": amount, "amount_per_day": amount / days,
	}


def _fingerprint(cancelled, charges) -> str:
	"""Identify what the user approved; new order numbers are left out on purpose."""
	seen = [
		[[row["sales_order"], row["modified"], row["amount"]] for row in cancelled],
		[[row["package"], row["from_date"], row["to_date"], row["amount"]] for row in charges],
	]
	return hashlib.sha256(json.dumps(seen, default=str).encode()).hexdigest()


def _replace(admission_name, package_name, rate_per_day, pricing_mode, effective_from) -> dict:
	from healthcare.api.inpatient_admission import _admission_package_is_editable, change_admission_package
	from healthcare.api.package_change_history import get_package_changes

	# Same lock as charging, cancelling and package changes.
	frappe.db.get_value("Inpatient Admission", admission_name, "name", for_update=True)
	admission = frappe.get_doc("Inpatient Admission", admission_name)
	admission.check_permission("write")
	if not _admission_package_is_editable(admission):
		frappe.throw(_("The package can only be changed before the patient is discharged"))
	rows = _affected_rows(admission_name, effective_from)
	if not rows:
		return {"required": False}

	orders = _load_orders(admission_name, rows)
	before, after = split_periods(rows, effective_from)
	old = {}
	cancelled = []
	for ledger_order, order in orders.items():
		own = [row for row in rows if row.sales_order == ledger_order]
		days = sum((getdate(row.to_date) - getdate(row.from_date)).days + 1 for row in own)
		amount = flt(sum(flt(item.amount) for item in order.items), 2)
		old[ledger_order] = {"rate": amount / days, "item": order.items[0].as_dict()}
		cancelled.append({
			"sales_order": order.name, "package": own[0].inpatient_package or "__custom__",
			"from_date": str(min(getdate(row.from_date) for row in own)),
			"to_date": str(max(getdate(row.to_date) for row in own)),
			"days": days, "amount": amount, "modified": str(order.modified),
		})
	supervision_before = _supervision_included(admission_name)
	for order in orders.values():
		order.flags.ignore_permissions = True
		order.cancel()

	# Charge the earlier days while the old package is still active on the admission.
	charges = []
	for row, start, end in before:
		quotation = frappe.get_doc("Quotation", row.quotation) if row.quotation else None
		source = old[row.sales_order]
		charges.append(_charge(admission, (start, end), rate=source["rate"], item=source["item"],
			package=row.inpatient_package or "__custom__", quotation=quotation))

	result = change_admission_package(
		admission_name, package_name, rate_per_day=rate_per_day, pricing_mode=pricing_mode, effective_from=effective_from
	)
	change = (get_package_changes(admission_name) or [{}])[0]
	if str(result.get("effective_from") or "") != str(getdate(effective_from)) or not change.get("new_billing"):
		frappe.throw(_("This package and rate are already active. Nothing was changed."))
	billing = change["new_billing"]
	quotation = frappe.get_doc("Quotation", billing["quotation"]) if billing.get("quotation") else None
	if quotation and cint(quotation.docstatus) == 0:
		frappe.flags.healthcare_skip_package_auto_so = True
		try:
			quotation.flags.ignore_permissions = True
			quotation.flags.ignore_mandatory = True
			quotation.submit()
		finally:
			frappe.flags.healthcare_skip_package_auto_so = False
	admission.reload()
	for period in after:
		charges.append(_charge(admission, period, rate=flt(billing["rate"]), item=billing["item"],
			package=billing["package"], quotation=quotation))

	charged = sum(row["days"] for row in charges)
	if charged != sum(row["days"] for row in cancelled):
		frappe.throw(_("The room days charged again do not match the cancelled days. Nothing was changed."))
	warnings = []
	supervision_after = _supervision_included(admission_name)
	if supervision_before != supervision_after:
		warnings.append(
			_("Medical Supervision is included in the new package but was not before. Supervision charges were not changed.")
			if supervision_after
			else _("Medical Supervision was included before but is not in the new package. Supervision charges were not changed.")
		)
	return {
		"required": True,
		"cancelled": cancelled,
		"charges": charges,
		"days": charged,
		"old_total": flt(sum(row["amount"] for row in cancelled), 2),
		"new_total": flt(sum(row["amount"] for row in charges), 2),
		"warnings": warnings,
		"token": _fingerprint(cancelled, charges),
	}


def _supervision_included(admission_name: str) -> bool:
	from healthcare.api.package_service_coverage import applicable_quotation

	quotation = applicable_quotation(frappe.get_doc("Inpatient Admission", admission_name))
	return bool(quotation and cint(quotation.get("custom_include_medical_supervision")))


@contextmanager
def _single_transaction():
	"""Turn any commit made by called code into a no-op until the work is complete."""
	frappe.db._disable_transaction_control += 1
	try:
		yield
	finally:
		frappe.db._disable_transaction_control -= 1


def _check_access(admission_name, effective_from) -> None:
	from healthcare.api.inpatient_admission import _assert_can_change_admission_package
	from healthcare.healthcare.editing_lock import assert_editing_allowed

	_assert_can_change_admission_package()
	assert_editing_allowed()
	if not admission_name or not frappe.db.exists("Inpatient Admission", admission_name):
		frappe.throw(_("Inpatient Admission not found"))
	if not effective_from:
		frappe.throw(_("Effective From is required."))


def _clear_trial_cache(admission_name: str) -> None:
	frappe.clear_document_cache("Inpatient Admission", admission_name)
	for name in frappe.get_all("Quotation", filters={"custom_inpatient_admission": admission_name}, pluck="name"):
		frappe.clear_document_cache("Quotation", name)


@frappe.whitelist(methods=["GET"])
def preview_replacement(admission_name, package_name, rate_per_day=None, pricing_mode=None, effective_from=None):
	"""Show what a backdated change would cancel and charge. Nothing is kept."""
	_check_access(admission_name, effective_from)
	previous = frappe.flags.in_patch
	frappe.flags.healthcare_trial_run = True
	frappe.flags.in_patch = True  # no Notifications or automations for a trial
	try:
		with _single_transaction():
			result = _replace(admission_name, package_name, rate_per_day, pricing_mode, effective_from)
	finally:
		frappe.db.rollback()
		frappe.flags.in_patch = previous
		frappe.flags.healthcare_trial_run = False
		_clear_trial_cache(admission_name)
	for row in result.get("charges") or []:
		row.pop("sales_order")  # trial numbers do not exist
	return result


@frappe.whitelist(methods=["POST"])
def replace_package(admission_name, package_name, token, rate_per_day=None, pricing_mode=None, effective_from=None):
	"""Apply a previewed change. Any error undoes the whole request."""
	from healthcare.api.inpatient_admission import get_admission_package_details

	_check_access(admission_name, effective_from)
	try:
		with _single_transaction():
			result = _replace(admission_name, package_name, rate_per_day, pricing_mode, effective_from)
			if not result.get("required") or result["token"] != token:
				frappe.throw(_("The charges changed since you reviewed them. Nothing was changed. Review the package change again."))
	except Exception:
		frappe.db.rollback()
		_clear_trial_cache(admission_name)
		raise
	details = get_admission_package_details(admission_name)
	details["replacement"] = result
	details["message"] = _("Package changed from {0}. {1} room day(s) charged again: {2} instead of {3}.").format(
		getdate(effective_from), result["days"], result["new_total"], result["old_total"]
	)
	return details
