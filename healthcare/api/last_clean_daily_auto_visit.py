# Copyright (c) 2026, Healthcare and contributors
# For license information, please see license.txt
"""Last Clean: split Daily Auto Visit billing days off clinical Patient Visits.

Phase 1 (migrate): for each legacy Patient Visit with visit_type Daily Auto Visit,
create/link a Daily Auto Visit DocType row, re-point Sales Orders and Clinical Notes
to it, and keep the Patient Visit in place (linked via patient_visit).

Phase 2 (delete legacy, optional later): delete those Patient Visits after ensuring
notes/SOs point at the Daily Auto Visit DocType.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from healthcare.api.daily_patient_visit import (
	DAILY_AUTO_VISIT_DOCTYPE,
	DAILY_AUTO_VISIT_LEGACY_CODE,
	DAILY_AUTO_VISIT_TYPE,
	get_or_create_daily_session_charge_item,
)
from healthcare.api.utils.api_utility import get_next_transaction_number

BATCH = 200


def _resolve_patient(patient: str | None = None, file_no: str | None = None) -> str | None:
	patient = (patient or "").strip() or None
	file_no = (file_no or "").strip() or None
	if patient and frappe.db.exists("Patient", patient):
		return patient
	if file_no:
		name = frappe.db.get_value("Patient", {"name": file_no}, "name")
		if name:
			return name
		name = frappe.db.get_value("Patient", {"file_no": file_no}, "name")
		if name:
			return name
	return patient


def _legacy_visit_filters(patient: str | None = None) -> dict:
	filters = {
		"visit_type": DAILY_AUTO_VISIT_TYPE,
		"docstatus": ["!=", 2],
	}
	if patient:
		filters["patient"] = patient
	return filters


def _ensure_dav_doctype():
	if not frappe.db.exists("DocType", DAILY_AUTO_VISIT_DOCTYPE):
		frappe.throw(
			_("DocType {0} is missing. Run bench migrate first.").format(DAILY_AUTO_VISIT_DOCTYPE)
		)


def _find_existing_dav_for_visit(visit_name: str, patient: str, charge_date) -> str | None:
	name = frappe.db.get_value(
		DAILY_AUTO_VISIT_DOCTYPE,
		{"patient_visit": visit_name},
		"name",
	)
	if name:
		return name
	if patient and charge_date:
		return frappe.db.get_value(
			DAILY_AUTO_VISIT_DOCTYPE,
			{
				"patient": patient,
				"charge_date": charge_date,
				"status": ["!=", "Cancelled"],
			},
			"name",
		)
	return None


def _amount_from_visit(visit) -> float:
	item_code = get_or_create_daily_session_charge_item()
	total = 0.0
	for row in visit.get("charges") or []:
		if (row.get("charges_item") or row.charges_item) == item_code:
			total += flt(row.get("amount") if hasattr(row, "get") else row.amount)
	if total > 0:
		return total
	so_names = frappe.get_all(
		"Sales Order",
		filters={
			"custom_base_reference": "Patient Visit",
			"custom_base_reference_name": visit.name,
			"docstatus": ["!=", 2],
		},
		pluck="name",
	)
	for so_name in so_names:
		amt = frappe.db.get_value(
			"Sales Order Item",
			{"parent": so_name, "item_code": item_code},
			"amount",
		)
		if amt:
			total += flt(amt)
	return total


def _names_by_visit(doctype: str, type_field: str, name_field: str, visits: list[str]) -> dict[str, list[str]]:
	"""Records linked to each visit. The link fields have no index, so ask once for all visits."""
	found: dict[str, list[str]] = {}
	for row in frappe.get_all(
		doctype,
		filters={type_field: "Patient Visit", name_field: ["in", visits], "docstatus": ["!=", 2]},
		fields=["name", f"{name_field} as visit"],
	):
		found.setdefault(row.visit, []).append(row.name)
	return found


def _linked_records(visits: list[str]) -> dict[str, dict[str, list[str]]]:
	"""Orders and notes of these visits, read once for the whole batch."""
	return {
		"orders": _names_by_visit("Sales Order", "custom_reference_type", "custom_reference_name", visits),
		# Orders that only set the base reference.
		"base_orders": _names_by_visit(
			"Sales Order", "custom_base_reference", "custom_base_reference_name", visits
		),
		"notes": _names_by_visit("Clinical Note", "reference_doctype", "reference_document", visits),
		# Legacy alternate field names used by some imports.
		"legacy_notes": _names_by_visit("Clinical Note", "reference_doc", "reference_name", visits)
		if frappe.db.has_column("Clinical Note", "reference_doc")
		else {},
	}


def _rewire_sales_orders(from_visit: str, to_dav: str, links: dict | None = None) -> int:
	links = links or _linked_records([from_visit])
	names = dict.fromkeys(links["orders"].get(from_visit, []) + links["base_orders"].get(from_visit, []))
	for so_name in names:
		frappe.db.set_value(
			"Sales Order",
			so_name,
			{
				"custom_reference_type": DAILY_AUTO_VISIT_DOCTYPE,
				"custom_reference_name": to_dav,
				"custom_base_reference": DAILY_AUTO_VISIT_DOCTYPE,
				"custom_base_reference_name": to_dav,
			},
			update_modified=False,
		)
	return len(names)


def _rewire_clinical_notes(from_visit: str, to_dav: str, links: dict | None = None) -> int:
	links = links or _linked_records([from_visit])
	notes = links["notes"].get(from_visit, [])
	legacy_notes = links["legacy_notes"].get(from_visit, [])
	for note_name in notes:
		frappe.db.set_value(
			"Clinical Note",
			note_name,
			{"reference_doctype": DAILY_AUTO_VISIT_DOCTYPE, "reference_document": to_dav},
			update_modified=False,
		)
	for note_name in legacy_notes:
		frappe.db.set_value(
			"Clinical Note",
			note_name,
			{"reference_doc": DAILY_AUTO_VISIT_DOCTYPE, "reference_name": to_dav},
			update_modified=False,
		)
	return len(notes) + len(legacy_notes)


def _create_dav_from_visit(visit) -> str:
	existing = _find_existing_dav_for_visit(visit.name, visit.patient, visit.encounter_date)
	if existing:
		# Keep the legacy link populated.
		if not frappe.db.get_value(DAILY_AUTO_VISIT_DOCTYPE, existing, "patient_visit"):
			frappe.db.set_value(
				DAILY_AUTO_VISIT_DOCTYPE,
				existing,
				"patient_visit",
				visit.name,
				update_modified=False,
			)
		return existing

	amount = _amount_from_visit(visit)
	fields = {
		"doctype": DAILY_AUTO_VISIT_DOCTYPE,
		"patient": visit.patient,
		"patient_name": visit.patient_name,
		"charge_date": visit.encounter_date,
		"charge_time": visit.encounter_time or "00:00:00",
		"visit_type": DAILY_AUTO_VISIT_TYPE,
		"status": "Open" if (visit.status or "") != "Cancelled" else "Cancelled",
		"amount": amount,
		"cost_center": visit.cost_center,
		"company": visit.company,
		"inpatient_record": visit.inpatient_record,
		"patient_visit": visit.name,
		"old_trans_num": visit.get("old_trans_num"),
		"case_no": get_next_transaction_number("Daily Auto Visit", fieldname="case_no"),
	}
	# Prefer matching setup by patient + date range.
	setups = frappe.get_all(
		"Daily Patient Visit Setup",
		filters={"patient": visit.patient},
		fields=["name", "from_date", "to_date", "admission"],
		limit_page_length=0,
	)
	charge_date = getdate(visit.encounter_date) if visit.encounter_date else None
	for row in setups:
		if charge_date and row.from_date and getdate(row.from_date) > charge_date:
			continue
		if charge_date and row.to_date and getdate(row.to_date) < charge_date:
			continue
		if visit.inpatient_record and row.admission and row.admission != visit.inpatient_record:
			continue
		fields["setup"] = row.name
		break

	doc = frappe.get_doc(fields)
	doc.insert(ignore_permissions=True)
	return doc.name


@frappe.whitelist()
def preview_migrate_daily_auto_visits(patient=None, file_no=None):
	"""Count legacy Daily Auto Patient Visits ready to mirror onto the new DocType."""
	_ensure_dav_doctype()
	patient = _resolve_patient(patient, file_no)
	filters = _legacy_visit_filters(patient)
	total = cint(frappe.db.count("Patient Visit", filters))
	already = 0
	if total:
		linked = frappe.get_all(
			DAILY_AUTO_VISIT_DOCTYPE,
			filters={"patient_visit": ["is", "set"]},
			pluck="patient_visit",
		)
		linked_set = set(linked)
		for name in frappe.get_all("Patient Visit", filters=filters, pluck="name", limit_page_length=0):
			if name in linked_set:
				already += 1
	samples = frappe.get_all(
		"Patient Visit",
		filters=filters,
		fields=["name", "patient", "patient_name", "encounter_date", "case_no", "cost_center", "status"],
		order_by="encounter_date desc",
		limit_page_length=8,
	)
	return {
		"patient": patient,
		"legacy_visits": total,
		"already_linked": already,
		"will_create_or_link": max(total - already, 0),
		"samples": samples,
	}


MIGRATE_JOB = "daily_auto_visit_migrate"
DELETE_JOB = "daily_auto_visit_delete_legacy"


def _names_cache_key(job: str) -> str:
	return f"healthcare:data_migration:{job}:names"


def _migrate_one(visit_name: str, links: dict | None = None) -> dict:
	visit = frappe.get_doc("Patient Visit", visit_name)
	existed = bool(_find_existing_dav_for_visit(visit.name, visit.patient, visit.encounter_date))
	dav_name = _create_dav_from_visit(visit)
	so_n = _rewire_sales_orders(visit.name, dav_name, links)
	note_n = _rewire_clinical_notes(visit.name, dav_name, links)
	return {
		"created": 0 if existed else 1,
		"linked": 1 if existed else 0,
		"sales_orders_rewired": so_n,
		"notes_rewired": note_n,
	}


@frappe.whitelist()
def start_migrate_daily_auto_visits(patient=None, file_no=None, limit=0):
	"""Enqueue background migration of legacy Daily Auto Patient Visits → Daily Auto Visit DocType."""
	from healthcare.api.data_migration_jobs import (
		_acquire_lock,
		_require_admin,
		_set_progress,
	)

	_require_admin()
	_ensure_dav_doctype()
	patient = _resolve_patient(patient, file_no)
	filters = _legacy_visit_filters(patient)
	limit = cint(limit) or 0
	names = frappe.get_all(
		"Patient Visit",
		filters=filters,
		pluck="name",
		order_by="encounter_date asc, creation asc",
		limit_page_length=limit or 0,
	)
	_acquire_lock(MIGRATE_JOB)
	frappe.cache().set_value(_names_cache_key(MIGRATE_JOB), names, expires_in_sec=7200)
	_set_progress(
		MIGRATE_JOB,
		0,
		total=len(names),
		patient=patient or "",
		created=0,
		linked=0,
		sales_orders_rewired=0,
		notes_rewired=0,
		errors=0,
	)
	frappe.enqueue(
		"healthcare.api.last_clean_daily_auto_visit.process_migrate_daily_auto_visits_batch",
		offset=0,
		queue="long",
		timeout=3600,
		job_name="healthcare_daily_auto_visit_migrate",
	)
	return {
		"ok": True,
		"total": len(names),
		"patient": patient,
		"message": _("Daily Auto Visit migrate started in the background ({0} visits).").format(
			len(names)
		),
	}


def process_migrate_daily_auto_visits_batch(offset: int = 0):
	"""Background worker: migrate a batch, then re-enqueue until done."""
	from healthcare.api.data_migration_jobs import (
		_release_lock,
		_renew_lock,
		_set_progress,
		_stop_requested,
	)

	job = MIGRATE_JOB
	offset = cint(offset) or 0
	names = frappe.cache().get_value(_names_cache_key(job)) or []
	total = len(names)
	progress = frappe.cache().get_value(f"healthcare:data_migration:{job}:progress") or {}
	created = cint(progress.get("created"))
	linked = cint(progress.get("linked"))
	so_rewired = cint(progress.get("sales_orders_rewired"))
	notes_rewired = cint(progress.get("notes_rewired"))
	errors = cint(progress.get("errors"))
	patient = progress.get("patient") or ""

	if _stop_requested(job):
		_set_progress(
			job,
			offset,
			done=True,
			stopped=True,
			total=total,
			patient=patient,
			created=created,
			linked=linked,
			sales_orders_rewired=so_rewired,
			notes_rewired=notes_rewired,
			errors=errors,
		)
		_release_lock(job)
		return

	end = min(offset + BATCH, total)
	links = _linked_records(names[offset:end]) if end > offset else None
	for visit_name in names[offset:end]:
		try:
			result = _migrate_one(visit_name, links)
			created += result["created"]
			linked += result["linked"]
			so_rewired += result["sales_orders_rewired"]
			notes_rewired += result["notes_rewired"]
		except Exception:
			errors += 1
			frappe.log_error(
				title=f"Daily Auto Visit migrate failed: {visit_name}",
				message=frappe.get_traceback(),
			)
	frappe.db.commit()
	_renew_lock(job)
	_set_progress(
		job,
		end,
		total=total,
		patient=patient,
		created=created,
		linked=linked,
		sales_orders_rewired=so_rewired,
		notes_rewired=notes_rewired,
		errors=errors,
	)

	if end >= total:
		_set_progress(
			job,
			end,
			done=True,
			total=total,
			patient=patient,
			created=created,
			linked=linked,
			sales_orders_rewired=so_rewired,
			notes_rewired=notes_rewired,
			errors=errors,
		)
		_release_lock(job)
		frappe.cache().delete_value(_names_cache_key(job))
		return

	frappe.enqueue(
		"healthcare.api.last_clean_daily_auto_visit.process_migrate_daily_auto_visits_batch",
		offset=end,
		queue="long",
		timeout=3600,
		job_name="healthcare_daily_auto_visit_migrate",
	)


@frappe.whitelist()
def run_migrate_daily_auto_visits(patient=None, file_no=None, limit=0):
	"""Backward-compatible sync entry — prefer start_migrate_daily_auto_visits."""
	return start_migrate_daily_auto_visits(patient=patient, file_no=file_no, limit=limit)


@frappe.whitelist()
def preview_delete_legacy_daily_auto_visits(patient=None, file_no=None):
	"""Preview deleting legacy Patient Visits that already have a Daily Auto Visit mirror."""
	_ensure_dav_doctype()
	patient = _resolve_patient(patient, file_no)
	filters = _legacy_visit_filters(patient)
	candidates = []
	not_ready = []
	for visit in frappe.get_all(
		"Patient Visit",
		filters=filters,
		fields=["name", "patient", "patient_name", "encounter_date", "case_no"],
		limit_page_length=0,
	):
		dav = frappe.db.get_value(DAILY_AUTO_VISIT_DOCTYPE, {"patient_visit": visit.name}, "name")
		if not dav:
			not_ready.append(visit.name)
			continue
		# Notes still on PV?
		notes_left = cint(
			frappe.db.count(
				"Clinical Note",
				{"reference_doctype": "Patient Visit", "reference_document": visit.name, "docstatus": ["!=", 2]},
			)
		)
		so_left = cint(
			frappe.db.count(
				"Sales Order",
				{
					"custom_base_reference": "Patient Visit",
					"custom_base_reference_name": visit.name,
					"docstatus": ["!=", 2],
				},
			)
		)
		candidates.append(
			{
				**visit,
				"daily_auto_visit": dav,
				"notes_still_on_visit": notes_left,
				"sales_orders_still_on_visit": so_left,
			}
		)
	return {
		"patient": patient,
		"ready_to_delete": len(candidates),
		"not_migrated": len(not_ready),
		"samples": candidates[:8],
		"not_migrated_samples": not_ready[:8],
	}


def _delete_one(visit_name: str) -> dict:
	visit = frappe.get_doc("Patient Visit", visit_name)
	dav_name = _create_dav_from_visit(visit)
	so_n = _rewire_sales_orders(visit.name, dav_name)
	note_n = _rewire_clinical_notes(visit.name, dav_name)
	notes_left = cint(
		frappe.db.count(
			"Clinical Note",
			{
				"reference_doctype": "Patient Visit",
				"reference_document": visit.name,
				"docstatus": ["!=", 2],
			},
		)
	)
	if notes_left:
		return {
			"deleted": 0,
			"skipped": 1,
			"sales_orders_rewired": so_n,
			"notes_rewired": note_n,
		}
	frappe.delete_doc("Patient Visit", visit.name, force=1, ignore_permissions=True)
	frappe.db.set_value(
		DAILY_AUTO_VISIT_DOCTYPE,
		dav_name,
		"patient_visit",
		None,
		update_modified=False,
	)
	return {
		"deleted": 1,
		"skipped": 0,
		"sales_orders_rewired": so_n,
		"notes_rewired": note_n,
	}


@frappe.whitelist()
def start_delete_legacy_daily_auto_visits(patient=None, file_no=None, limit=0):
	"""Enqueue background delete of legacy Daily Auto Patient Visits (after rewire)."""
	from healthcare.api.data_migration_jobs import (
		_acquire_lock,
		_require_admin,
		_set_progress,
	)

	_require_admin()
	_ensure_dav_doctype()
	patient = _resolve_patient(patient, file_no)
	filters = _legacy_visit_filters(patient)
	limit = cint(limit) or 0
	names = frappe.get_all(
		"Patient Visit",
		filters=filters,
		pluck="name",
		order_by="encounter_date asc",
		limit_page_length=limit or 0,
	)
	_acquire_lock(DELETE_JOB)
	frappe.cache().set_value(_names_cache_key(DELETE_JOB), names, expires_in_sec=7200)
	_set_progress(
		DELETE_JOB,
		0,
		total=len(names),
		patient=patient or "",
		deleted=0,
		skipped=0,
		sales_orders_rewired=0,
		notes_rewired=0,
		errors=0,
	)
	frappe.enqueue(
		"healthcare.api.last_clean_daily_auto_visit.process_delete_legacy_daily_auto_visits_batch",
		offset=0,
		queue="long",
		timeout=3600,
		job_name="healthcare_daily_auto_visit_delete_legacy",
	)
	return {
		"ok": True,
		"total": len(names),
		"patient": patient,
		"message": _(
			"Legacy Daily Auto Patient Visit delete started in the background ({0} visits)."
		).format(len(names)),
	}


def process_delete_legacy_daily_auto_visits_batch(offset: int = 0):
	"""Background worker: delete a batch of legacy visits, then re-enqueue until done."""
	from healthcare.api.data_migration_jobs import (
		_release_lock,
		_renew_lock,
		_set_progress,
		_stop_requested,
	)

	job = DELETE_JOB
	offset = cint(offset) or 0
	names = frappe.cache().get_value(_names_cache_key(job)) or []
	total = len(names)
	progress = frappe.cache().get_value(f"healthcare:data_migration:{job}:progress") or {}
	deleted = cint(progress.get("deleted"))
	skipped = cint(progress.get("skipped"))
	so_rewired = cint(progress.get("sales_orders_rewired"))
	notes_rewired = cint(progress.get("notes_rewired"))
	errors = cint(progress.get("errors"))
	patient = progress.get("patient") or ""

	if _stop_requested(job):
		_set_progress(
			job,
			offset,
			done=True,
			stopped=True,
			total=total,
			patient=patient,
			deleted=deleted,
			skipped=skipped,
			sales_orders_rewired=so_rewired,
			notes_rewired=notes_rewired,
			errors=errors,
		)
		_release_lock(job)
		return

	end = min(offset + BATCH, total)
	for visit_name in names[offset:end]:
		try:
			result = _delete_one(visit_name)
			deleted += result["deleted"]
			skipped += result["skipped"]
			so_rewired += result["sales_orders_rewired"]
			notes_rewired += result["notes_rewired"]
		except Exception:
			errors += 1
			frappe.log_error(
				title=f"Daily Auto Visit legacy delete failed: {visit_name}",
				message=frappe.get_traceback(),
			)
	frappe.db.commit()
	_renew_lock(job)
	_set_progress(
		job,
		end,
		total=total,
		patient=patient,
		deleted=deleted,
		skipped=skipped,
		sales_orders_rewired=so_rewired,
		notes_rewired=notes_rewired,
		errors=errors,
	)

	if end >= total:
		_set_progress(
			job,
			end,
			done=True,
			total=total,
			patient=patient,
			deleted=deleted,
			skipped=skipped,
			sales_orders_rewired=so_rewired,
			notes_rewired=notes_rewired,
			errors=errors,
		)
		_release_lock(job)
		frappe.cache().delete_value(_names_cache_key(job))
		return

	frappe.enqueue(
		"healthcare.api.last_clean_daily_auto_visit.process_delete_legacy_daily_auto_visits_batch",
		offset=end,
		queue="long",
		timeout=3600,
		job_name="healthcare_daily_auto_visit_delete_legacy",
	)


@frappe.whitelist()
def run_delete_legacy_daily_auto_visits(patient=None, file_no=None, limit=0):
	"""Backward-compatible sync entry — prefer start_delete_legacy_daily_auto_visits."""
	return start_delete_legacy_daily_auto_visits(patient=patient, file_no=file_no, limit=limit)


# ── Old system auto visits (visit type code 11) ─────────────────────────────
# These have no visit type in ERPNext, only the old code. The copy leaves the old
# visit and everything linked to it untouched; the delete is a separate job.

CODE11_COPY_JOB = "daily_auto_visit_code11_copy"
CODE11_DELETE_JOB = "daily_auto_visit_code11_delete"

# Records that commonly point at an old visit. A visit used by any of them is kept.
CODE11_LINKS = (
	("Clinical Note", "reference_document"),
	("Clinical Note", "reference_name"),
	("Service Request", "patient_visit"),
	("Service Request", "order_group"),
	("IP Service", "patient_visit"),
	("Lab Test", "patient_visit"),
	("Legacy Sales Transactions", "patient_visit"),
	("Sales Order", "custom_base_reference_name"),
	("Sales Order", "custom_reference_name"),
	("Sales Invoice", "custom_base_reference_name"),
	("Sales Invoice", "custom_reference_name"),
)


def _code11_visit_names(patient: str | None = None) -> list[str]:
	filters = {
		"old_visit_type_": DAILY_AUTO_VISIT_LEGACY_CODE,
		"visit_type": ["!=", DAILY_AUTO_VISIT_TYPE],
		"docstatus": ["!=", 2],
	}
	if patient:
		filters["patient"] = patient
	return frappe.get_all(
		"Patient Visit", filters=filters, pluck="name", order_by="encounter_date asc, creation asc"
	)


def _code11_copies(names: list[str]) -> dict[str, str]:
	"""Old visit → its Daily Auto Visit copy."""
	wanted = set(names)
	rows = frappe.get_all(
		DAILY_AUTO_VISIT_DOCTYPE,
		filters={"patient_visit": ["is", "set"]},
		fields=["name", "patient_visit"],
	)
	return {row.patient_visit: row.name for row in rows if row.patient_visit in wanted}


def _code11_visits_in_use(names: list[str]) -> set[str]:
	"""Visits that other records still point at."""
	used: set[str] = set()
	if not names:
		return used
	# These columns have no index, so each table is read once for all names.
	for doctype, fieldname in CODE11_LINKS:
		if frappe.db.has_column(doctype, fieldname):
			used.update(
				frappe.get_all(
					doctype, filters={fieldname: ["in", names]}, pluck=fieldname, distinct=True
				)
			)
	return used


def _code11_patient(file_no: str | None) -> str | None:
	"""Blank means all patients; an unknown file number must never fall back to all."""
	file_no = (file_no or "").strip()
	if not file_no:
		return None
	patient = _resolve_patient(None, file_no)
	if not patient:
		frappe.throw(_("Patient file {0} not found.").format(file_no))
	return patient


@frappe.whitelist()
def preview_code11_auto_visits(file_no: str | None = None):
	"""Counts shown before either code 11 button starts its job."""
	from healthcare.api.data_migration_jobs import _require_admin

	_require_admin()
	_ensure_dav_doctype()
	patient = _code11_patient(file_no)
	names = _code11_visit_names(patient)
	copied = _code11_copies(names)
	in_use = _code11_visits_in_use(names)
	return {
		"patient": patient,
		"total": len(names),
		"copied": len(copied),
		"to_copy": len(names) - len(copied),
		"in_use": len(in_use),
		"can_delete": sum(1 for name in names if name in copied and name not in in_use),
	}


def _copy_code11_visit(visit_name: str) -> str:
	"""Create the Daily Auto Visit copy. The old visit and its links are not changed."""
	visit = frappe.get_doc("Patient Visit", visit_name)
	return (
		frappe.get_doc(
			{
				"doctype": DAILY_AUTO_VISIT_DOCTYPE,
				"patient": visit.patient,
				"patient_name": visit.patient_name,
				"charge_date": visit.encounter_date,
				"charge_time": visit.encounter_time or "00:00:00",
				"status": "Cancelled" if visit.status == "Cancelled" else "Open",
				"amount": _amount_from_visit(visit),
				"cost_center": visit.cost_center,
				"company": visit.company,
				"inpatient_record": visit.inpatient_record,
				"patient_visit": visit.name,
				"old_trans_num": visit.get("old_trans_num") or visit.name,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _delete_code11_visit(visit_name: str, copy_name: str) -> None:
	"""Delete one copied visit. Frappe raises LinkExistsError if anything still uses it."""
	from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked

	# The copy itself links to the visit; its number stays in old_trans_num.
	frappe.db.set_value(
		DAILY_AUTO_VISIT_DOCTYPE, copy_name, "patient_visit", None, update_modified=False
	)
	visit = frappe.get_doc("Patient Visit", visit_name)
	# Checked before cancel, because cancelling a visit also cancels its service requests.
	check_if_doc_is_linked(visit)
	check_if_doc_is_dynamically_linked(visit)
	if visit.docstatus == 1:
		visit.flags.ignore_permissions = True
		visit.cancel()
	frappe.delete_doc("Patient Visit", visit_name, ignore_permissions=True)


def _start_code11_job(job: str, file_no: str | None) -> dict:
	from healthcare.api.data_migration_jobs import _acquire_lock, _job_is_marked_running, _require_admin

	_require_admin()
	_ensure_dav_doctype()
	other_job = CODE11_DELETE_JOB if job == CODE11_COPY_JOB else CODE11_COPY_JOB
	if _job_is_marked_running(other_job):
		frappe.throw(_("Wait for the other code 11 job to finish first."))
	names = _code11_visit_names(_code11_patient(file_no))
	_acquire_lock(job)
	frappe.cache().set_value(_names_cache_key(job), names, expires_in_sec=7200)
	_queue_code11_batch(job, 0, {"total": len(names), "ok": 0, "skipped": 0, "errors": 0})
	return {"ok": True, "message": _("Started in the background ({0} visits).").format(len(names))}


def _queue_code11_batch(job: str, offset: int, counts: dict) -> None:
	from healthcare.api.data_migration_jobs import _set_progress

	_set_progress(job, offset, **counts)
	frappe.enqueue(
		"healthcare.api.last_clean_daily_auto_visit.process_code11_batch",
		job=job,
		offset=offset,
		counts=counts,
		queue="long",
		timeout=3600,
		job_name=f"healthcare_{job}",
	)


@frappe.whitelist()
def start_copy_code11_auto_visits(file_no: str | None = None):
	return _start_code11_job(CODE11_COPY_JOB, file_no)


@frappe.whitelist()
def start_delete_code11_auto_visits(file_no: str | None = None):
	return _start_code11_job(CODE11_DELETE_JOB, file_no)


def process_code11_batch(job: str, offset: int, counts: dict):
	"""Background worker: copy or delete one batch, then queue the next one."""
	from healthcare.api.data_migration_jobs import (
		_release_lock,
		_renew_lock,
		_set_progress,
		_stop_requested,
	)

	names = frappe.cache().get_value(_names_cache_key(job)) or []
	batch = names[offset : offset + BATCH]
	stopped = _stop_requested(job)
	if batch and not stopped:
		copies = _code11_copies(batch)
		deleting = job == CODE11_DELETE_JOB
		in_use = _code11_visits_in_use(batch) if deleting else set()
		for name in batch:
			if (name not in copies or name in in_use) if deleting else name in copies:
				counts["skipped"] += 1
				continue
			frappe.db.savepoint("code11_visit")
			try:
				if deleting:
					_delete_code11_visit(name, copies[name])
				else:
					_copy_code11_visit(name)
				counts["ok"] += 1
			except frappe.LinkExistsError:
				frappe.db.rollback(save_point="code11_visit")
				counts["skipped"] += 1
			except Exception:
				frappe.db.rollback(save_point="code11_visit")
				counts["errors"] += 1
				frappe.log_error(title=f"Code 11 auto visit failed: {name}", message=frappe.get_traceback())
		offset += len(batch)
		_renew_lock(job)
		frappe.db.commit()

	if stopped or offset >= len(names):
		_set_progress(job, offset, done=True, stopped=stopped, **counts)
		_release_lock(job)
		frappe.cache().delete_value(_names_cache_key(job))
		return
	_queue_code11_batch(job, offset, counts)
