# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Delete Patient Visits whose ID starts with ``OPD/`` (e.g. ``OPD/2026/00055``).

Healthcare Settings → Cleanup → Delete OPD/ Visits.

The cleanup is bulk-first so it stays fast on large sites:

1. one scan finds every ``Patient Visit`` named ``OPD/...``;
2. submitted linked orders are cancelled first (Sales Order, Sales Invoice,
   Service Request, Lab Test, Patient Medication Order, Medication Request and
   IP Service - and Service Requests whose dynamic ``order_group`` points at
   the visit);
3. every link to those visits is cleared in bulk: static ``Link`` fields found
   on the site *and* the soft/custom references used by the billing, pharmacy
   and clinical screens;
4. the visits are cancelled (when submitted) and permanently deleted.

Linked documents are kept - only their visit pointer is removed. Orders are
cancelled before the delete so a live order never outlives its visit.
"""

from __future__ import annotations

import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from healthcare.api.patient_info_import import _require_admin

VISIT_PREFIX = "OPD/"
SAMPLE_LIMIT = 25
COMMIT_EVERY = 100

#: Linked documents that are real orders: cancel them before deleting the visit.
ORDER_DOCTYPES = frozenset(
	{
		"Sales Order",
		"Sales Invoice",
		"Service Request",
		"Lab Test",
		"Patient Medication Order",
		"Medication Request",
		"IP Service",
	}
)

#: Visit pointers kept outside static Link fields:
#: (referencing doctype, field holding "Patient Visit", field holding the visit ID, label).
SOFT_LINK_FIELDS = (
	("Sales Order", "custom_reference_type", "custom_reference_name", "sales_orders"),
	("Sales Invoice", "custom_reference_type", "custom_reference_name", "sales_invoices"),
	("Quotation", "custom_reference_type", "custom_reference_name", "quotations"),
	("Sales Invoice Item", "reference_dt", "reference_dn", "sales_invoice_items"),
	("Payment Entry", "custom_op_or_ip", "custom_case_no", "payment_entries"),
	("Service Request", "source_doc", "order_group", "service_request_order_group"),
	("Clinical Note", "reference_doc", "reference_name", "clinical_notes"),
)

#: Visit pointers stored as plain Data (no doctype selector field):
#: (referencing doctype, field holding the visit ID, label).
SOFT_DATA_FIELDS = (
	("Patient Medication Order", "visit_cd", "pmo_headers"),
	("Inpatient Medication Order Entry", "transferred_to_visit", "pmo_transferred_lines"),
)


def _columns_exist(doctype: str, *columns: str) -> bool:
	return bool(doctype) and bool(frappe.db.table_exists(doctype)) and all(
		frappe.db.has_column(doctype, column) for column in columns
	)


def _is_child_table(doctype: str) -> bool:
	try:
		return bool(cint(frappe.get_meta(doctype).istable))
	except frappe.DoesNotExistError:
		return False


def _pattern() -> str:
	return f"{VISIT_PREFIX}%"


def _is_target_visit(name: str | None) -> bool:
	"""True when ``name`` is a Patient Visit ID under the OPD/ series."""
	return cstr(name).startswith(VISIT_PREFIX)


def _target_visit_rows() -> list[dict]:
	"""Every Patient Visit whose name starts with ``OPD/`` (name, status, sample fields)."""
	return frappe.db.sql(
		"""
		SELECT name, patient, encounter_date, status, docstatus, owner, creation
		FROM `tabPatient Visit`
		WHERE name LIKE %(pattern)s
		ORDER BY name ASC
		""",
		{"pattern": _pattern()},
		as_dict=True,
	)


def _visit_summary(rows: list[dict]) -> dict:
	summary = {"visits": len(rows), "draft": 0, "submitted": 0, "cancelled": 0}
	for row in rows:
		docstatus = cint(row.get("docstatus"))
		if docstatus == 1:
			summary["submitted"] += 1
		elif docstatus == 2:
			summary["cancelled"] += 1
		else:
			summary["draft"] += 1
	return summary


def _bump(summary: dict[str, dict], doctype: str, docstatus: int, count: int) -> None:
	entry = summary.setdefault(
		doctype, {"total": 0, "draft": 0, "submitted": 0, "cancelled": 0}
	)
	entry["total"] += count
	if docstatus == 1:
		entry["submitted"] += count
	elif docstatus == 2:
		entry["cancelled"] += count
	else:
		entry["draft"] += count


def _patient_visit_link_fields() -> list[dict]:
	"""Every static Link field on the site that points at ``Patient Visit``.

	``frappe.model.rename_doc.get_link_fields`` returns DocField, Custom Field
	and Property Setter links, so site-added ``patient_visit`` pointers are
	included without hard-coding them here.
	"""
	cached = getattr(frappe.local, "_opd_cleanup_link_fields", None)
	if cached is not None:
		return cached

	from frappe.model.rename_doc import get_link_fields

	fields: list[dict] = []
	seen: set[tuple[str, str]] = set()
	for row in get_link_fields("Patient Visit"):
		parent = cstr(row.get("parent"))
		fieldname = cstr(row.get("fieldname"))
		key = (parent, fieldname)
		if not parent or not fieldname or parent == "Patient Visit" or key in seen:
			continue
		if fieldname == "amended_from":
			continue
		try:
			meta = frappe.get_meta(parent)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			continue
		if not meta:
			continue
		if meta.issingle:
			fields.append(
				{"parent": parent, "fieldname": fieldname, "issingle": 1, "istable": 0}
			)
			seen.add(key)
			continue
		if not frappe.db.table_exists(parent) or not frappe.db.has_column(parent, fieldname):
			continue
		fields.append(
			{
				"parent": parent,
				"fieldname": fieldname,
				"issingle": 0,
				"istable": cint(meta.istable),
			}
		)
		seen.add(key)

	frappe.local._opd_cleanup_link_fields = fields
	return fields


def _soft_field_conditions():
	"""Yield ``(doctype, where_sql)`` for every soft visit pointer."""
	for doctype, source_field, name_field, _label in SOFT_LINK_FIELDS:
		if _columns_exist(doctype, source_field, name_field):
			yield doctype, (
				f"`{source_field}` = 'Patient Visit' AND `{name_field}` LIKE %(pattern)s"
			)
	for doctype, field, _label in SOFT_DATA_FIELDS:
		if _columns_exist(doctype, field):
			yield doctype, f"`{field}` LIKE %(pattern)s"


def _soft_link_summary() -> tuple[dict[str, dict], int]:
	"""Count documents that point at the OPD/ visits through Data/custom fields."""
	pattern = _pattern()
	summary: dict[str, dict] = {}
	total = 0

	for doctype, where in _soft_field_conditions():
		table = f"tab{doctype}"
		if _is_child_table(doctype):
			rows = frappe.db.sql(
				f"""
				SELECT IFNULL(parenttype, %(doctype)s) AS doctype, docstatus,
					COUNT(DISTINCT parent) AS n
				FROM `{table}`
				WHERE {where}
				GROUP BY doctype, docstatus
				""",
				{"pattern": pattern, "doctype": doctype},
				as_dict=True,
			)
		else:
			rows = frappe.db.sql(
				f"""
				SELECT %(doctype)s AS doctype, docstatus, COUNT(DISTINCT name) AS n
				FROM `{table}`
				WHERE {where}
				GROUP BY docstatus
				""",
				{"pattern": pattern, "doctype": doctype},
				as_dict=True,
			)
		for row in rows:
			count = cint(row.get("n"))
			if not count:
				continue
			total += count
			_bump(summary, cstr(row.get("doctype") or doctype), cint(row.get("docstatus")), count)

	return summary, total


def _link_summary() -> tuple[dict[str, dict], int]:
	"""Count linked rows per referencing doctype/docstatus for the OPD/ visits."""
	pattern = _pattern()
	summary: dict[str, dict] = {}
	total = 0
	for lf in _patient_visit_link_fields():
		parent, field = lf["parent"], lf["fieldname"]
		if lf["issingle"]:
			value = frappe.db.get_single_value(parent, field)
			if _is_target_visit(value):
				_bump(summary, parent, 0, 1)
				total += 1
			continue

		table = f"tab{parent}"
		if lf["istable"]:
			rows = frappe.db.sql(
				f"""
				SELECT IFNULL(parenttype, %(parent)s) AS doctype, docstatus,
					COUNT(DISTINCT parent) AS n
				FROM `{table}`
				WHERE `{field}` IN (
					SELECT name FROM `tabPatient Visit` WHERE name LIKE %(pattern)s
				)
				GROUP BY doctype, docstatus
				""",
				{"pattern": pattern, "parent": parent},
				as_dict=True,
			)
		else:
			rows = frappe.db.sql(
				f"""
				SELECT %(parent)s AS doctype, docstatus, COUNT(DISTINCT name) AS n
				FROM `{table}`
				WHERE `{field}` IN (
					SELECT name FROM `tabPatient Visit` WHERE name LIKE %(pattern)s
				)
				GROUP BY docstatus
				""",
				{"pattern": pattern, "parent": parent},
				as_dict=True,
			)
		for row in rows:
			count = cint(row.get("n"))
			if not count:
				continue
			total += count
			_bump(summary, cstr(row.get("doctype") or parent), cint(row.get("docstatus")), count)

	# Custom/Data pointers (Sales Order visit pointer, PMO visit_cd, ...). A
	# document can be counted twice when it also carries a static Link; the run
	# cancels and clears both, so this only over-reports the preview slightly.
	soft, soft_total = _soft_link_summary()
	for doctype, soft_entry in soft.items():
		target = summary.setdefault(
			doctype, {"total": 0, "draft": 0, "submitted": 0, "cancelled": 0}
		)
		for key in ("total", "draft", "submitted", "cancelled"):
			target[key] += soft_entry[key]
	total += soft_total
	return summary, total


def _cancel_linked_orders() -> tuple[dict[str, int], list[str]]:
	"""Cancel submitted orders that point at an OPD/ visit.

	Returns the cancelled count per doctype and the ``"Doctype name"`` rows that
	could not be cancelled (they are logged and then unlinked anyway).
	"""
	pattern = _pattern()
	cancelled: dict[str, int] = {}
	errors: list[str] = []
	seen: set[tuple[str, str]] = set()

	def cancel_doc(doctype: str, name: str) -> None:
		key = (doctype, name)
		if key in seen:
			return
		seen.add(key)
		try:
			doc = frappe.get_doc(doctype, name)
			if cint(doc.docstatus) != 1:
				return
			doc.flags.ignore_permissions = True
			doc.flags.ignore_links = True
			doc.cancel()
			cancelled[doctype] = cancelled.get(doctype, 0) + 1
			# Commit per cancelled order: one failing order must not undo the rest.
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors.append(f"{doctype} {name}")
			frappe.log_error(
				title=f"OPD visit cleanup: cancel failed for {doctype} {name}",
				message=frappe.get_traceback(),
			)

	for lf in _patient_visit_link_fields():
		doctype = lf["parent"]
		if doctype not in ORDER_DOCTYPES or lf["issingle"] or lf["istable"]:
			continue
		field = lf["fieldname"]
		rows = frappe.db.sql(
			f"""
			SELECT name FROM `tab{doctype}`
			WHERE `{field}` IN (
				SELECT name FROM `tabPatient Visit` WHERE name LIKE %(pattern)s
			)
				AND docstatus = 1
			""",
			{"pattern": pattern},
		)
		for (name,) in rows:
			cancel_doc(doctype, name)

	# Custom/Data pointers: Sales Order / Sales Invoice / Quotation visit
	# reference, the Sales Invoice Item reference and the Service Request
	# order_group Dynamic Link. Child rows (Sales Invoice Item) resolve the
	# parent document, which is the one that gets cancelled.
	for doctype, where in _soft_field_conditions():
		table = f"tab{doctype}"
		if _is_child_table(doctype):
			rows = frappe.db.sql(
				f"""
				SELECT DISTINCT IFNULL(parenttype, '') AS parenttype, parent
				FROM `{table}`
				WHERE {where} AND docstatus = 1
				""",
				{"pattern": pattern},
				as_dict=True,
			)
			for row in rows:
				parenttype = cstr(row.get("parenttype"))
				if parenttype in ORDER_DOCTYPES:
					cancel_doc(parenttype, cstr(row.get("parent")))
		elif doctype in ORDER_DOCTYPES:
			rows = frappe.db.sql(
				f"""
				SELECT name FROM `{table}`
				WHERE {where} AND docstatus = 1
				""",
				{"pattern": pattern},
			)
			for (name,) in rows:
				cancel_doc(doctype, name)

	return cancelled, errors


def _clear_all_links() -> tuple[dict[str, int], int]:
	"""Clear every pointer to the OPD/ visits, in bulk. Returns per-field counts."""
	pattern = _pattern()
	cleared: dict[str, int] = {}
	total = 0

	for lf in _patient_visit_link_fields():
		parent, field = lf["parent"], lf["fieldname"]
		label = f"{parent}.{field}"

		if lf["issingle"]:
			count = cint(
				frappe.db.sql(
					"""
					SELECT COUNT(*) FROM `tabSingles`
					WHERE doctype = %(parent)s AND field = %(field)s AND value LIKE %(pattern)s
					""",
					{"parent": parent, "field": field, "pattern": pattern},
				)[0][0]
			)
			if not count:
				continue
			frappe.db.sql(
				"""
				UPDATE `tabSingles` SET value = NULL
				WHERE doctype = %(parent)s AND field = %(field)s AND value LIKE %(pattern)s
				""",
				{"parent": parent, "field": field, "pattern": pattern},
			)
			cleared[label] = count
			total += count
			continue

		table = f"tab{parent}"
		where = f"`{field}` IN (SELECT name FROM `tabPatient Visit` WHERE name LIKE %(pattern)s)"
		count = cint(
			frappe.db.sql(f"SELECT COUNT(*) FROM `{table}` WHERE {where}", {"pattern": pattern})[0][0]
		)
		if not count:
			continue
		frappe.db.sql(f"UPDATE `{table}` SET `{field}` = NULL WHERE {where}", {"pattern": pattern})
		cleared[label] = count
		total += count

	soft_cleared, soft_total = _clear_soft_links()
	cleared.update(soft_cleared)
	total += soft_total
	return cleared, total


def _clear_soft_links() -> tuple[dict[str, int], int]:
	"""Clear visit pointers stored in Data/Dynamic Link/custom fields.

	These are the references the billing, pharmacy and clinical screens keep in
	addition to the static Link fields (kept in sync with the existing visit
	cleanup so Desk does not cascade into pharmacy stock/GL documents).
	"""
	pattern = _pattern()
	cleared: dict[str, int] = {}
	total = 0

	specs: list[tuple[str, str, str, str]] = []
	for doctype, source_field, name_field, label in SOFT_LINK_FIELDS:
		if _columns_exist(doctype, source_field, name_field):
			specs.append(
				(
					label,
					doctype,
					f"`{source_field}` = NULL, `{name_field}` = NULL",
					f"`{source_field}` = 'Patient Visit' AND `{name_field}` LIKE %(pattern)s",
				)
			)
	for doctype, field, label in SOFT_DATA_FIELDS:
		if _columns_exist(doctype, field):
			specs.append((label, doctype, f"`{field}` = NULL", f"`{field}` LIKE %(pattern)s"))

	for label, doctype, set_sql, where_sql in specs:
		table = f"tab{doctype}"
		count = cint(
			frappe.db.sql(f"SELECT COUNT(*) FROM `{table}` WHERE {where_sql}", {"pattern": pattern})[0][0]
		)
		if not count:
			continue
		frappe.db.sql(f"UPDATE `{table}` SET {set_sql} WHERE {where_sql}", {"pattern": pattern})
		cleared[label] = count
		total += count

	return cleared, total


def _delete_visits(rows: list[dict]) -> tuple[int, int, int, list[str]]:
	"""Cancel (when submitted) and permanently delete the OPD/ visits.

	Returns ``(deleted, cancelled, hard_cancelled, errors)``. A visit whose
	``on_cancel`` validation fails is hard-cancelled (docstatus 2) so it can
	still be deleted - its orders were already cancelled by the caller.
	"""
	deleted = 0
	cancelled = 0
	hard_cancelled = 0
	errors: list[str] = []
	committed = {"deleted": 0, "cancelled": 0, "hard_cancelled": 0}

	def rollback() -> None:
		nonlocal deleted, cancelled, hard_cancelled
		frappe.db.rollback()
		deleted = committed["deleted"]
		cancelled = committed["cancelled"]
		hard_cancelled = committed["hard_cancelled"]

	for index, row in enumerate(rows, 1):
		name = cstr(row.get("name"))
		if not name:
			continue
		try:
			if cint(row.get("docstatus")) == 1:
				try:
					doc = frappe.get_doc("Patient Visit", name)
					doc.flags.ignore_permissions = True
					doc.flags.ignore_links = True
					doc.cancel()
					cancelled += 1
				except Exception:
					rollback()
					frappe.db.set_value("Patient Visit", name, "docstatus", 2)
					hard_cancelled += 1
					frappe.log_error(
						title=f"OPD visit cleanup: hard-cancel fallback for {name}",
						message=frappe.get_traceback(),
					)

			frappe.delete_doc(
				"Patient Visit",
				name,
				force=True,
				ignore_permissions=True,
				delete_permanently=True,
			)
			deleted += 1
		except Exception:
			rollback()
			errors.append(name)
			frappe.log_error(
				title=f"OPD visit cleanup: delete failed for {name}",
				message=frappe.get_traceback(),
			)

		if index % COMMIT_EVERY == 0:
			frappe.db.commit()
			committed = {
				"deleted": deleted,
				"cancelled": cancelled,
				"hard_cancelled": hard_cancelled,
			}

	frappe.db.commit()
	return deleted, cancelled, hard_cancelled, errors


def _orders_summary(link_summary: dict[str, dict]) -> tuple[dict[str, int], int]:
	orders = {
		doctype: entry["submitted"]
		for doctype, entry in link_summary.items()
		if doctype in ORDER_DOCTYPES and entry.get("submitted")
	}
	return orders, sum(orders.values())


@frappe.whitelist()
def preview_opd_visit_cleanup() -> dict:
	"""Read-only preview for Healthcare Settings → Cleanup → Delete OPD/ Visits."""
	_require_admin()
	rows = _target_visit_rows()
	summary = _visit_summary(rows)
	link_summary, linked_rows = _link_summary()
	orders, orders_to_cancel = _orders_summary(link_summary)
	linked_by_doctype = {
		doctype: entry
		for doctype, entry in sorted(link_summary.items(), key=lambda item: item[0])
		if entry.get("total")
	}

	return {
		"ok": 1,
		"prefix": VISIT_PREFIX,
		**summary,
		"linked_rows": linked_rows,
		"linked_by_doctype": linked_by_doctype,
		"orders_to_cancel": orders_to_cancel,
		"orders_by_doctype": orders,
		"sample": [
			{
				"visit": row.get("name"),
				"patient": row.get("patient"),
				"encounter_date": cstr(row.get("encounter_date")),
				"status": row.get("status"),
				"docstatus": cint(row.get("docstatus")),
			}
			for row in rows[:SAMPLE_LIMIT]
		],
		"message": _("{0} Patient Visit(s) start with {1}.").format(
			summary["visits"], VISIT_PREFIX
		),
	}


@frappe.whitelist()
def run_opd_visit_cleanup(dry_run: int | bool = 0) -> dict:
	"""Cancel the linked orders, clear the links and delete the OPD/ visits."""
	_require_admin()
	if cint(dry_run):
		result = preview_opd_visit_cleanup()
		result["dry_run"] = 1
		return result

	started = time.monotonic()
	rows = _target_visit_rows()
	summary = _visit_summary(rows)
	if not summary["visits"]:
		return {
			"ok": 1,
			"deleted": 0,
			"message": _("No Patient Visit starts with {0} - nothing to delete.").format(
				VISIT_PREFIX
			),
		}

	cancelled_orders, cancel_errors = _cancel_linked_orders()
	cleared_links, links_cleared = _clear_all_links()
	deleted, cancelled_visits, hard_cancelled, delete_errors = _delete_visits(rows)
	frappe.db.commit()

	orders_total = sum(cancelled_orders.values())
	errors = len(cancel_errors) + len(delete_errors)
	detail = []
	if cancel_errors:
		detail.append(_("Could not cancel: {0}").format(", ".join(cancel_errors[:SAMPLE_LIMIT])))
	if delete_errors:
		detail.append(_("Could not delete: {0}").format(", ".join(delete_errors[:SAMPLE_LIMIT])))
	if hard_cancelled:
		detail.append(
			_("Visits force-cancelled after a failing on_cancel hook: {0}").format(hard_cancelled)
		)

	message = _(
		"OPD/ visits found: {0}. Deleted: {1}. Orders cancelled: {2}. "
		"Link rows cleared: {3}. Errors: {4}. Took {5}s."
	).format(
		summary["visits"],
		deleted,
		orders_total,
		links_cleared,
		errors,
		round(time.monotonic() - started, 1),
	)
	if detail:
		message += "\n" + "\n".join(detail)

	return {
		"ok": not errors,
		"visits": summary["visits"],
		"deleted": deleted,
		"cancelled_visits": cancelled_visits,
		"hard_cancelled_visits": hard_cancelled,
		"cancelled_orders": orders_total,
		"orders_by_doctype": cancelled_orders,
		"links_cleared": links_cleared,
		"cleared_by_field": cleared_links,
		"errors": errors,
		"cancel_errors": cancel_errors,
		"delete_errors": delete_errors,
		"elapsed_seconds": round(time.monotonic() - started, 1),
		"message": message,
		"sample": [
			{"visit": row.get("name"), "patient": row.get("patient")}
			for row in rows[:SAMPLE_LIMIT]
			if row.get("name") not in delete_errors
		],
	}
