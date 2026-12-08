# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Delete user-created duplicate Patient Visits from an Excel list.

Expected columns (header row): ``ID`` (Patient Visit name), optional Patient /
Encounter Date / Status / Created By for preview only.

Before cancel/delete, soft links are cleared (Sales Order / Invoice custom
reference, PMO header + ``transferred_to_visit`` lines, appointments, SRs, etc.)
so Desk does not cascade into pharmacy stock/GL documents. Linked billing and
pharmacy docs themselves are kept.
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


def _chunked(names: list[str]):
	for start in range(0, len(names), QUERY_CHUNK):
		yield names[start : start + QUERY_CHUNK]


def _count_where(sql: str, visit_names: list[str]) -> int:
	total = 0
	for chunk in _chunked(visit_names):
		placeholders = ", ".join(["%s"] * len(chunk))
		total += cint(frappe.db.sql(sql.format(placeholders), tuple(chunk))[0][0])
	return total


def _preview_unlink_counts(visit_names: list[str]) -> dict[str, int]:
	"""How many soft links will be cleared before delete."""
	if not visit_names:
		return {}
	counts: dict[str, int] = {}

	def add(label: str, sql: str):
		counts[label] = _count_where(sql, visit_names)

	if (
		frappe.db.exists("DocType", "Sales Order")
		and frappe.db.has_column("Sales Order", "custom_reference_name")
		and frappe.db.has_column("Sales Order", "custom_reference_type")
	):
		add(
			"sales_orders",
			"""
			select count(*) from `tabSales Order`
			where custom_reference_type='Patient Visit'
				and custom_reference_name in ({})
			""",
		)
	if (
		frappe.db.exists("DocType", "Sales Invoice")
		and frappe.db.has_column("Sales Invoice", "custom_reference_name")
		and frappe.db.has_column("Sales Invoice", "custom_reference_type")
	):
		add(
			"sales_invoices",
			"""
			select count(*) from `tabSales Invoice`
			where custom_reference_type='Patient Visit'
				and custom_reference_name in ({})
			""",
		)
	if frappe.db.exists("DocType", "Sales Invoice Item") and frappe.db.has_column(
		"Sales Invoice Item", "reference_dn"
	):
		add(
			"sales_invoice_items",
			"""
			select count(*) from `tabSales Invoice Item`
			where reference_dt='Patient Visit' and reference_dn in ({})
			""",
		)
	if frappe.db.exists("DocType", "Patient Medication Order") and frappe.db.has_column(
		"Patient Medication Order", "patient_encounter"
	):
		total = 0
		for chunk in _chunked(visit_names):
			ph = ", ".join(["%s"] * len(chunk))
			total += cint(
				frappe.db.sql(
					f"""
					select count(*) from `tabPatient Medication Order`
					where patient_encounter in ({ph})
						or ifnull(visit_cd, '') in ({ph})
					""",
					tuple(chunk) + tuple(chunk),
				)[0][0]
			)
		counts["pmo_headers"] = total

	if frappe.db.exists("DocType", "Inpatient Medication Order Entry") and frappe.db.has_column(
		"Inpatient Medication Order Entry", "transferred_to_visit"
	):
		add(
			"pmo_transferred_lines",
			"""
			select count(*) from `tabInpatient Medication Order Entry`
			where transferred_to_visit in ({})
			""",
		)
	if frappe.db.exists("DocType", "Service Request") and frappe.db.has_column(
		"Service Request", "patient_visit"
	):
		add(
			"service_requests",
			"""
			select count(*) from `tabService Request`
			where patient_visit in ({})
			""",
		)
	if frappe.db.exists("DocType", "Patient Appointment") and frappe.db.has_column(
		"Patient Appointment", "patient_visit"
	):
		add(
			"appointments",
			"""
			select count(*) from `tabPatient Appointment`
			where patient_visit in ({})
			""",
		)
	if frappe.db.exists("DocType", "Clinical Note"):
		add(
			"clinical_notes",
			"""
			select count(*) from `tabClinical Note`
			where reference_doc='Patient Visit' and reference_name in ({})
			""",
		)
	if frappe.db.exists("DocType", "Lab Test") and frappe.db.has_column("Lab Test", "patient_visit"):
		add(
			"lab_tests",
			"""
			select count(*) from `tabLab Test`
			where patient_visit in ({})
			""",
		)
	if frappe.db.exists("DocType", "Vital Signs") and frappe.db.has_column("Vital Signs", "encounter"):
		add(
			"vital_signs",
			"""
			select count(*) from `tabVital Signs`
			where encounter in ({})
			""",
		)
	if frappe.db.exists("DocType", "VISIT_00_01_HISTORY") and frappe.db.has_column(
		"VISIT_00_01_HISTORY", "patient_visit"
	):
		add(
			"visit_history",
			"""
			select count(*) from `tabVISIT_00_01_HISTORY`
			where patient_visit in ({})
			""",
		)
	return {k: v for k, v in counts.items() if v}


def _classify_visits(visit_ids: list[str]) -> dict[str, Any]:
	existing_rows = []
	for chunk in _chunked(visit_ids):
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
	existing_names = list(by_name.keys())
	unlink_counts = _preview_unlink_counts(existing_names)

	deletable: list[dict] = []
	missing: list[str] = []
	for visit_id in visit_ids:
		row = by_name.get(visit_id)
		if not row:
			missing.append(visit_id)
			continue
		deletable.append(
			{
				"visit": row.name,
				"patient": row.patient,
				"encounter_date": cstr(row.encounter_date),
				"status": row.status,
				"docstatus": cint(row.docstatus),
				"owner": row.owner,
				"visit_type": row.visit_type or row.old_visit_type_ or "",
			}
		)

	return {
		"excel_ids": len(visit_ids),
		"existing": len(by_name),
		"missing": len(missing),
		"missing_sample": missing[:SAMPLE_LIMIT],
		"deletable": len(deletable),
		"blocked": 0,
		"blocked_sample": [],
		"deletable_sample": deletable[:SAMPLE_LIMIT],
		"draft": sum(1 for r in deletable if cint(r["docstatus"]) == 0),
		"submitted": sum(1 for r in deletable if cint(r["docstatus"]) == 1),
		"will_unlink": unlink_counts,
		"will_unlink_total": sum(unlink_counts.values()),
		"_deletable_rows": deletable,
	}


@frappe.whitelist()
def preview_user_created_visit_cleanup(file_url: str) -> dict:
	"""Preview unlink + delete for listed Patient Visits."""
	_require_admin()
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the Excel file of user-created visits."))
	visit_ids = _parse_visit_ids_from_excel(file_url)
	if not visit_ids:
		frappe.throw(_("No visit IDs found. Expected a column named ID."))
	result = _classify_visits(visit_ids)
	result.pop("_deletable_rows", None)
	return result


def _unlink_visit_references(visit_name: str) -> dict[str, int]:
	"""Clear soft links that make Desk offer Delete All Documents. Keep other docs."""
	cleared: dict[str, int] = {}

	def clear(label: str, table: str, set_sql: str, where_sql: str, values: tuple):
		before = cint(frappe.db.sql(f"select count(*) from `{table}` where {where_sql}", values)[0][0])
		if not before:
			return
		frappe.db.sql(f"update `{table}` set {set_sql} where {where_sql}", values)
		cleared[label] = before

	# Sales Order / Invoice custom visit pointer
	if frappe.db.has_column("Sales Order", "custom_reference_name"):
		clear(
			"sales_orders",
			"Sales Order",
			"custom_reference_type=NULL, custom_reference_name=NULL",
			"custom_reference_type='Patient Visit' and custom_reference_name=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Sales Invoice", "custom_reference_name"):
		clear(
			"sales_invoices",
			"Sales Invoice",
			"custom_reference_type=NULL, custom_reference_name=NULL",
			"custom_reference_type='Patient Visit' and custom_reference_name=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Sales Invoice Item", "reference_dn"):
		clear(
			"sales_invoice_items",
			"Sales Invoice Item",
			"reference_dt=NULL, reference_dn=NULL",
			"reference_dt='Patient Visit' and reference_dn=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Payment Entry", "custom_case_no") and frappe.db.has_column(
		"Payment Entry", "custom_op_or_ip"
	):
		clear(
			"payment_entries",
			"Payment Entry",
			"custom_case_no=NULL, custom_op_or_ip=NULL",
			"custom_op_or_ip='Patient Visit' and custom_case_no=%s",
			(visit_name,),
		)

	# PMO header + transferred lines (this was the 1002465 blocker)
	if frappe.db.exists("DocType", "Patient Medication Order"):
		sets = []
		if frappe.db.has_column("Patient Medication Order", "patient_encounter"):
			sets.append("patient_encounter=NULL")
		if frappe.db.has_column("Patient Medication Order", "visit_cd"):
			sets.append("visit_cd=NULL")
		if sets:
			where_parts = []
			vals: list = []
			if frappe.db.has_column("Patient Medication Order", "patient_encounter"):
				where_parts.append("patient_encounter=%s")
				vals.append(visit_name)
			if frappe.db.has_column("Patient Medication Order", "visit_cd"):
				where_parts.append("visit_cd=%s")
				vals.append(visit_name)
			before = cint(
				frappe.db.sql(
					f"select count(*) from `tabPatient Medication Order` where {' or '.join(where_parts)}",
					tuple(vals),
				)[0][0]
			)
			if before:
				frappe.db.sql(
					f"update `tabPatient Medication Order` set {', '.join(sets)} where {' or '.join(where_parts)}",
					tuple(vals),
				)
				cleared["pmo_headers"] = before

	if frappe.db.has_column("Inpatient Medication Order Entry", "transferred_to_visit"):
		clear(
			"pmo_transferred_lines",
			"Inpatient Medication Order Entry",
			"transferred_to_visit=NULL",
			"transferred_to_visit=%s",
			(visit_name,),
		)

	if frappe.db.has_column("Service Request", "patient_visit"):
		clear(
			"service_requests",
			"Service Request",
			"patient_visit=NULL",
			"patient_visit=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Patient Appointment", "patient_visit"):
		clear(
			"appointments",
			"Patient Appointment",
			"patient_visit=NULL",
			"patient_visit=%s",
			(visit_name,),
		)
	if frappe.db.exists("DocType", "Clinical Note"):
		clear(
			"clinical_notes",
			"Clinical Note",
			"reference_name=NULL, reference_doc=NULL",
			"reference_doc='Patient Visit' and reference_name=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Lab Test", "patient_visit"):
		clear(
			"lab_tests",
			"Lab Test",
			"patient_visit=NULL",
			"patient_visit=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Vital Signs", "encounter"):
		clear(
			"vital_signs",
			"Vital Signs",
			"encounter=NULL",
			"encounter=%s",
			(visit_name,),
		)
	if frappe.db.has_column("VISIT_00_01_HISTORY", "patient_visit"):
		clear(
			"visit_history",
			"VISIT_00_01_HISTORY",
			"patient_visit=NULL",
			"patient_visit=%s",
			(visit_name,),
		)
	if frappe.db.has_column("Patient History", "patient_visit"):
		clear(
			"patient_history",
			"Patient History",
			"patient_visit=NULL",
			"patient_visit=%s",
			(visit_name,),
		)

	return cleared


def _delete_one_visit(visit_name: str) -> dict:
	"""Unlink soft refs, cancel if submitted, then force-delete."""
	cleared = _unlink_visit_references(visit_name)
	doc = frappe.get_doc("Patient Visit", visit_name)
	action = "deleted"
	if cint(doc.docstatus) == 1:
		doc.flags.ignore_permissions = True
		doc.flags.ignore_links = True
		doc.cancel()
		action = "cancelled_deleted"
	frappe.delete_doc(
		"Patient Visit",
		visit_name,
		force=True,
		ignore_permissions=True,
		delete_permanently=True,
	)
	return {"action": action, "unlinked": cleared}


@frappe.whitelist()
def run_user_created_visit_cleanup(
	file_url: str,
	dry_run: int | bool = 0,
) -> dict:
	"""Unlink soft references, then cancel + delete listed Patient Visits."""
	_require_admin()
	dry_run = cint(dry_run or 0)
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the Excel file of user-created visits."))

	visit_ids = _parse_visit_ids_from_excel(file_url)
	classified = _classify_visits(visit_ids)
	deletable = classified.pop("_deletable_rows", [])

	if dry_run:
		return {
			**classified,
			"dry_run": 1,
			"deleted": 0,
			"errors": 0,
			"message": _(
				"Dry run: would unlink soft links on {0} visit(s), then delete them. Missing: {1}."
			).format(len(deletable), classified["missing"]),
		}

	deleted = 0
	unlinked_total = 0
	errors: list[str] = []
	done_sample: list[dict] = []
	for row in deletable:
		try:
			outcome = _delete_one_visit(row["visit"])
			deleted += 1
			unlinked_total += sum(cint(v) for v in (outcome.get("unlinked") or {}).values())
			if len(done_sample) < SAMPLE_LIMIT:
				done_sample.append(
					{
						"visit": row["visit"],
						"action": outcome.get("action"),
						"patient": row["patient"],
						"unlinked": outcome.get("unlinked") or {},
					}
				)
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
		"unlinked_total": unlinked_total,
		"errors": len(errors),
		"error_sample": errors[:10],
		"sample": done_sample,
		"message": _(
			"Unlinked soft references, then deleted {0} Patient Visit(s). "
			"Link rows cleared: {1}. Missing: {2}. Errors: {3}."
		).format(deleted, unlinked_total, classified["missing"], len(errors)),
	}
