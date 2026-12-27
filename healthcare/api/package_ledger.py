"""Which Package Detail rows still count as charged room days.

A Package Detail stops counting when its Sales Order is cancelled. The row is
kept (status Cancelled) as history. Rows cancelled before this rule existed keep
their old status, so readers also look at the linked Sales Order.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, strip_html

CANCELLED = "Cancelled"
_NEEDED = ("name", "admission_no", "from_date", "to_date", "total_days", "sales_order", "vch_status")
_DATE_RANGE = re.compile(r"\((\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})\)")


def _dead_orders(order_names) -> set[str]:
	"""Cancelled orders whose room charge was not carried on by a submitted amendment."""
	names = {n for n in order_names if n}
	if not names:
		return set()
	cancelled = set(
		frappe.get_all("Sales Order", filters={"name": ["in", list(names)], "docstatus": 2}, pluck="name")
	)
	dead = set()
	for name in cancelled:
		current, seen = name, set()
		alive = False
		while current and current not in seen:
			seen.add(current)
			amended = frappe.db.get_value(
				"Sales Order", {"amended_from": current}, ["name", "docstatus"], as_dict=True
			)
			if not amended:
				break
			if cint(amended.docstatus) == 1:
				# The amendment's own ledger row, when present, counts instead.
				alive = not frappe.db.exists(
					"Package Detail", {"sales_order": amended.name}
				) and bool(room_orders([amended.name]))
				break
			current = amended.name
		if not alive:
			dead.add(name)
	return dead


def mark_cancelled_rows(rows) -> None:
	"""Show rows of cancelled orders as Cancelled, in memory only."""
	dead = _dead_orders(row.get("sales_order") for row in rows if row.get("vch_status") != CANCELLED)
	for row in rows:
		if row.get("sales_order") in dead:
			row["vch_status"] = CANCELLED


def active_rows(rows) -> list:
	return [row for row in rows if row.get("vch_status") != CANCELLED]


def get_ledger_rows(admission: str) -> list:
	"""All rows of an admission, with rows of cancelled orders shown as Cancelled."""
	rows = frappe.get_all(
		"Package Detail", filters={"admission_no": admission}, fields=list(_NEEDED), limit_page_length=0
	)
	mark_cancelled_rows(rows)
	return rows


def _room_items(item_codes) -> set[str]:
	"""Which of these Items are room charges, decided by setup links and never by text."""
	codes = {code for code in item_codes if code}
	if not codes:
		return set()
	among = ["in", list(codes)]
	rooms = set()
	for fieldname in ("item", "item_code"):
		rooms.update(
			frappe.get_all(
				"Healthcare Service Unit Type",
				filters={"inpatient_occupancy": 1, fieldname: among},
				pluck=fieldname,
			)
		)
	unknown = codes - rooms
	if unknown:
		services = set(
			frappe.get_all(
				"Healthcare Service Template", filters={"item_code": ["in", list(unknown)]}, pluck="item_code"
			)
		)
		rooms.update(_retired_room_items(unknown - services))
	return rooms


def _retired_room_items(item_codes) -> set[str]:
	"""Old room Items no longer on a room type: the only Item of an order with a ledger row."""
	if not item_codes:
		return set()
	orders = frappe.get_all(
		"Sales Order Item", filters={"item_code": ["in", list(item_codes)]}, pluck="parent", limit_page_length=0
	)
	if not orders:
		return set()
	ledgered = frappe.get_all(
		"Package Detail", filters={"sales_order": ["in", list(set(orders))]}, pluck="sales_order", limit_page_length=0
	)
	if not ledgered:
		return set()
	items_by_order = {}
	for line in frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", list(set(ledgered))]},
		fields=["parent", "item_code"],
		limit_page_length=0,
	):
		items_by_order.setdefault(line.parent, set()).add(line.item_code)
	return {next(iter(codes)) for codes in items_by_order.values() if len(codes) == 1} & set(item_codes)


def room_lines(lines) -> list:
	"""Package/room order lines, leaving out supervision and every other service."""
	lines = list(lines or [])
	items = _room_items(line.get("item_code") for line in lines)
	return [line for line in lines if line.get("item_code") in items]


def room_orders(order_names) -> set[str]:
	names = {n for n in order_names if n}
	if not names:
		return set()
	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", list(names)]},
		fields=["parent", "item_code"],
		limit_page_length=0,
	)
	return {line.parent for line in room_lines(lines)}


def _order_with_ledger(order_name) -> str | None:
	"""The order itself, or the nearest order it was amended from, that has a row."""
	seen = set()
	while order_name and order_name not in seen:
		if frappe.db.exists("Package Detail", {"sales_order": order_name}):
			return order_name
		seen.add(order_name)
		order_name = frappe.db.get_value("Sales Order", order_name, "amended_from")
	return None


def on_sales_order_cancel(doc, method=None) -> None:
	"""Cancel the order's Package Detail rows and recount the billed days."""
	from healthcare.api.package_charge_to_today import _sync_admission_days_billed

	ledger_order = _order_with_ledger(doc.name)
	if not ledger_order:
		return
	rows = frappe.get_all(
		"Package Detail",
		filters={"sales_order": ledger_order},
		fields=["name", "admission_no", "vch_status"],
		limit_page_length=0,
	)
	for admission in sorted({row.admission_no for row in rows if row.admission_no}):
		# Same lock as charging and package changes.
		frappe.db.get_value("Inpatient Admission", admission, "name", for_update=True)
	for row in rows:
		if row.vch_status != CANCELLED:
			frappe.db.set_value("Package Detail", row.name, "vch_status", CANCELLED)
	for admission in sorted({row.admission_no for row in rows if row.admission_no}):
		_sync_admission_days_billed(admission)


def _covered_periods(lines, days: int, original_start) -> list[tuple]:
	"""Inclusive periods charged by an amended order.

	Dates written on the room lines win. Without any, the order keeps the original
	start date. Dates that do not match the quantity are refused, never guessed.
	"""
	dates = set()
	for line in lines:
		for first, last in _DATE_RANGE.findall(strip_html(str(line.get("description") or ""))):
			first, last = getdate(first), getdate(last)
			dates.update(getdate(add_days(first, n)) for n in range((last - first).days + 1))
	if not dates:
		start = getdate(original_start)
		return [(start, getdate(add_days(start, days - 1)))]
	if len(dates) != days:
		frappe.throw(
			_("The room lines charge {0} day(s) but their dates cover {1} day(s). Correct the dates in the item description or the quantity.").format(
				days, len(dates)
			)
		)
	periods = []
	for date in sorted(dates):
		if periods and (date - periods[-1][1]).days == 1:
			periods[-1] = (periods[-1][0], date)
		else:
			periods.append((date, date))
	return periods


def on_sales_order_submit(doc, method=None) -> None:
	"""An amended room order charges its days again, so give it its own ledger."""
	if not doc.get("amended_from") or frappe.db.exists("Package Detail", {"sales_order": doc.name}):
		return
	old_order = _order_with_ledger(doc.amended_from)
	if not old_order:
		return
	# Staff may split one room line into one line per day.
	lines = room_lines(doc.get("items"))
	days = cint(sum(flt(row.get("qty")) for row in lines))
	if days <= 0:
		return
	amount = flt(sum(flt(row.get("amount")) for row in lines), 2)

	from healthcare.api.package_charge_to_today import _sync_admission_days_billed

	old_name = frappe.get_all(
		"Package Detail", filters={"sales_order": old_order}, order_by="from_date", pluck="name"
	)[0]
	old = frappe.get_doc("Package Detail", old_name)
	frappe.db.get_value("Inpatient Admission", old.admission_no, "name", for_update=True)
	periods = _covered_periods(lines, days, old.from_date)
	others = [
		row
		for row in active_rows(get_ledger_rows(old.admission_no))
		if row.sales_order not in (doc.name, old_order) and row.from_date and row.to_date
	]
	for start, end in periods:
		for row in others:
			if getdate(row.from_date) <= end and getdate(row.to_date) >= start:
				frappe.throw(
					_("Room days {0} to {1} are already charged on Sales Order {2}.").format(
						start, end, row.sales_order or row.name
					)
				)
	left = amount
	for index, (start, end) in enumerate(periods):
		count = (end - start).days + 1
		share = flt(left, 2) if index == len(periods) - 1 else flt(amount * count / days, 2)
		left -= share
		detail = frappe.copy_doc(old)
		detail.sales_order = doc.name
		detail.from_date, detail.to_date, detail.total_days = start, end, count
		detail.amount_per_day = amount / days
		detail.transaction_amount = share
		detail.vch_status = "Open"
		detail.remarks = _("Amended from Sales Order {0} → Sales Order {1}.").format(doc.amended_from, doc.name)
		detail.insert(ignore_permissions=True)
	_sync_admission_days_billed(old.admission_no)


def list_cancelled_order_leftovers() -> list[dict]:
	"""Read-only: old rows still marked as charged although their order is cancelled.

	bench --site <site> execute healthcare.api.package_ledger.list_cancelled_order_leftovers
	"""
	rows = frappe.get_all(
		"Package Detail",
		filters={"sales_order": ["is", "set"]},
		fields=[*_NEEDED, "transaction_amount"],
		order_by="admission_no, from_date",
		limit_page_length=0,
	)
	rows = active_rows(rows)
	dead = _dead_orders(row.sales_order for row in rows)
	result = []
	for row in rows:
		if row.sales_order not in dead:
			continue
		admission = (
			frappe.db.get_value(
				"Inpatient Admission", row.admission_no, ["status", "package_days_billed"], as_dict=True
			)
			or frappe._dict()
		)
		result.append(
			{
				"admission": row.admission_no,
				"admission_status": admission.get("status"),
				"package_detail": row.name,
				"cancelled_order": row.sales_order,
				"from_date": str(row.from_date or ""),
				"to_date": str(row.to_date or ""),
				"days": cint(row.total_days),
				"amount": flt(row.transaction_amount),
				"days_billed_now": cint(admission.get("package_days_billed")),
				"days_billed_correct": sum(
					cint(r.total_days) for r in active_rows(get_ledger_rows(row.admission_no))
				),
			}
		)
	return result
