# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Delete user-created duplicate Patient Visits from an Excel list.

Expected columns (header row): ``ID`` (Patient Visit name), optional Patient /
Encounter Date / Status / Created By for preview only.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr

from healthcare.api.patient_info_import import (
	_clean_oracle_num,
	_excel_file_path,
	_require_admin,
)

SAMPLE_LIMIT = 25
QUERY_CHUNK = 400


def _parse_visit_ids_from_excel(file_url: str) -> list[str]:
	try:
		from openpyxl import load_workbook
	except ImportError:
		frappe.throw(
			_("openpyxl is required to read Excel files. Install it in the bench environment.")
		)

	path = _excel_file_path(file_url)
	wb = load_workbook(path, read_only=True, data_only=True)
	ids: list[str] = []
	seen: set[str] = set()
	try:
		for sheet in wb.sheetnames:
			ws = wb[sheet]
			rows = ws.iter_rows(values_only=True)
			try:
				header = next(rows)
			except StopIteration:
				continue
			headers = [str(h or "").strip().upper().replace(" ", "_") for h in header]
			id_col = None
			for cand in ("ID", "NAME", "VISIT", "VISIT_ID", "PATIENT_VISIT", "CASE_NO"):
				if cand in headers:
					id_col = headers.index(cand)
					break
			if id_col is None:
				continue
			for raw in rows:
				if not raw or id_col >= len(raw) or raw[id_col] in (None, ""):
					continue
				val = raw[id_col]
				if isinstance(val, float) and val.is_integer():
					visit_id = str(int(val))
				else:
					visit_id = _clean_oracle_num(val) or str(val).strip()
				if not visit_id or visit_id in seen:
					continue
				seen.add(visit_id)
				ids.append(visit_id)
	finally:
		wb.close()
	return ids


def _link_counts(visit_names: list[str]) -> dict[str, dict[str, int]]:
	"""visit -> {service_requests, medication_orders, clinical_notes, invoices, lab_tests}."""
	out = {
		name: {
			"service_requests": 0,
			"medication_orders": 0,
			"clinical_notes": 0,
			"invoices": 0,
			"lab_tests": 0,
		}
		for name in visit_names
	}
	if not visit_names:
		return out

	def _bump(sql: str, key: str):
		for start in range(0, len(visit_names), QUERY_CHUNK):
			chunk = visit_names[start : start + QUERY_CHUNK]
			placeholders = ", ".join(["%s"] * len(chunk))
			rows = frappe.db.sql(sql.format(placeholders), tuple(chunk), as_dict=True)
			for row in rows:
				visit = row.get("visit")
				if visit in out:
					out[visit][key] = cint(row.get("c"))

	if frappe.db.exists("DocType", "Service Request") and frappe.db.has_column(
		"Service Request", "patient_visit"
	):
		_bump(
			"""
			select patient_visit as visit, count(*) as c
			from `tabService Request`
			where patient_visit in ({}) and docstatus < 2
			group by patient_visit
			""",
			"service_requests",
		)
	if frappe.db.exists("DocType", "Patient Medication Order") and frappe.db.has_column(
		"Patient Medication Order", "patient_encounter"
	):
		_bump(
			"""
			select patient_encounter as visit, count(*) as c
			from `tabPatient Medication Order`
			where patient_encounter in ({}) and docstatus < 2
			group by patient_encounter
			""",
			"medication_orders",
		)
	if frappe.db.exists("DocType", "Clinical Note"):
		_bump(
			"""
			select reference_name as visit, count(*) as c
			from `tabClinical Note`
			where reference_doc='Patient Visit' and reference_name in ({})
			group by reference_name
			""",
			"clinical_notes",
		)
	if frappe.db.exists("DocType", "Sales Invoice Item"):
		_bump(
			"""
			select reference_dn as visit, count(*) as c
			from `tabSales Invoice Item`
			where reference_dt='Patient Visit' and reference_dn in ({})
			group by reference_dn
			""",
			"invoices",
		)
	if frappe.db.exists("DocType", "Lab Test") and frappe.db.has_column("Lab Test", "patient_visit"):
		_bump(
			"""
			select patient_visit as visit, count(*) as c
			from `tabLab Test`
			where patient_visit in ({}) and docstatus < 2
			group by patient_visit
			""",
			"lab_tests",
		)
	# Sales Order custom_reference_* links are cleared at delete time (not blocking).
	return out


def _classify_visits(visit_ids: list[str]) -> dict[str, Any]:
	existing_rows = []
	for start in range(0, len(visit_ids), QUERY_CHUNK):
		chunk = visit_ids[start : start + QUERY_CHUNK]
		placeholders = ", ".join(["%s"] * len(chunk))
		existing_rows.extend(
			frappe.db.sql(
				f"""
				select name, patient, encounter_date, status, docstatus, owner, creation,
					visit_type, old_visit_type_, case_no
				from `tabPatient Visit`
				where name in ({placeholders})
				""",
				tuple(chunk),
				as_dict=True,
			)
		)
	by_name = {r.name: r for r in existing_rows}
	links = _link_counts(list(by_name.keys()))

	deletable: list[dict] = []
	blocked: list[dict] = []
	missing: list[str] = []
	for visit_id in visit_ids:
		row = by_name.get(visit_id)
		if not row:
			missing.append(visit_id)
			continue
		link = links.get(visit_id) or {}
		blocking = sum(cint(v) for v in link.values())
		payload = {
			"visit": row.name,
			"patient": row.patient,
			"encounter_date": cstr(row.encounter_date),
			"status": row.status,
			"docstatus": cint(row.docstatus),
			"owner": row.owner,
			"visit_type": row.visit_type or row.old_visit_type_ or "",
			"links": link,
		}
		if blocking:
			payload["block_reason"] = _("Has linked documents: {0}").format(
				", ".join(f"{k}={v}" for k, v in link.items() if v)
			)
			blocked.append(payload)
		else:
			deletable.append(payload)

	return {
		"excel_ids": len(visit_ids),
		"existing": len(by_name),
		"missing": len(missing),
		"missing_sample": missing[:SAMPLE_LIMIT],
		"deletable": len(deletable),
		"blocked": len(blocked),
		"deletable_sample": deletable[:SAMPLE_LIMIT],
		"blocked_sample": blocked[:SAMPLE_LIMIT],
		"draft": sum(1 for r in deletable if cint(r["docstatus"]) == 0),
		"submitted": sum(1 for r in deletable if cint(r["docstatus"]) == 1),
		"_deletable_rows": deletable,
		"_blocked_rows": blocked,
	}


@frappe.whitelist()
def preview_user_created_visit_cleanup(file_url: str) -> dict:
	"""Preview which listed Patient Visits can be cancelled/deleted."""
	_require_admin()
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the Excel file of user-created visits."))
	visit_ids = _parse_visit_ids_from_excel(file_url)
	if not visit_ids:
		frappe.throw(_("No visit IDs found. Expected a column named ID."))
	result = _classify_visits(visit_ids)
	result.pop("_deletable_rows", None)
	result.pop("_blocked_rows", None)
	return result


def _clear_sales_order_visit_links(visit_name: str) -> int:
	"""Detach Sales Orders that point at this visit so cancel/delete can proceed."""
	if not (
		frappe.db.exists("DocType", "Sales Order")
		and frappe.db.has_column("Sales Order", "custom_reference_name")
		and frappe.db.has_column("Sales Order", "custom_reference_type")
	):
		return 0
	names = frappe.db.get_all(
		"Sales Order",
		filters={
			"custom_reference_type": "Patient Visit",
			"custom_reference_name": visit_name,
		},
		pluck="name",
	)
	if not names:
		return 0
	frappe.db.sql(
		"""
		update `tabSales Order`
		set custom_reference_type=NULL, custom_reference_name=NULL
		where name in ({})
		""".format(", ".join(["%s"] * len(names))),
		tuple(names),
	)
	return len(names)


def _delete_one_visit(visit_name: str) -> str:
	"""Cancel if submitted, then force-delete. Returns action label."""
	_clear_sales_order_visit_links(visit_name)
	doc = frappe.get_doc("Patient Visit", visit_name)
	action = "deleted"
	if cint(doc.docstatus) == 1:
		doc.flags.ignore_permissions = True
		doc.flags.ignore_links = True
		doc.cancel()
		action = "cancelled_deleted"
		doc = frappe.get_doc("Patient Visit", visit_name)
	frappe.delete_doc(
		"Patient Visit",
		visit_name,
		force=True,
		ignore_permissions=True,
		delete_permanently=True,
	)
	return action


@frappe.whitelist()
def run_user_created_visit_cleanup(
	file_url: str,
	dry_run: int | bool = 0,
) -> dict:
	"""Cancel + delete listed Patient Visits that have no linked clinical docs."""
	_require_admin()
	dry_run = cint(dry_run or 0)
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the Excel file of user-created visits."))

	visit_ids = _parse_visit_ids_from_excel(file_url)
	classified = _classify_visits(visit_ids)
	deletable = classified.pop("_deletable_rows", [])
	classified.pop("_blocked_rows", None)

	if dry_run:
		return {
			**classified,
			"dry_run": 1,
			"deleted": 0,
			"errors": 0,
			"message": _("Dry run: {0} visits would be deleted, {1} blocked, {2} missing.").format(
				len(deletable), classified["blocked"], classified["missing"]
			),
		}

	deleted = 0
	errors: list[str] = []
	done_sample: list[dict] = []
	for row in deletable:
		try:
			action = _delete_one_visit(row["visit"])
			deleted += 1
			if len(done_sample) < SAMPLE_LIMIT:
				done_sample.append({"visit": row["visit"], "action": action, "patient": row["patient"]})
			if deleted % 25 == 0:
				frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors.append(row["visit"])
			frappe.log_error(title=f"User-created visit delete failed: {row['visit']}")

	frappe.db.commit()
	return {
		**classified,
		"deleted": deleted,
		"errors": len(errors),
		"error_sample": errors[:10],
		"sample": done_sample,
		"message": _(
			"Deleted {0} Patient Visit(s). Blocked (linked docs): {1}. Missing: {2}. Errors: {3}."
		).format(deleted, classified["blocked"], classified["missing"], len(errors)),
	}
