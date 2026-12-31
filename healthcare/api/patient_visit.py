# -*- coding: utf-8 -*-
# Copyright (c) 2025, Healthcare and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import nowdate, now_datetime, flt, cint
from datetime import datetime
import json

from healthcare.api.patient_visit_practitioner import (
	enrich_patient_visit_patient_names,
	enrich_patient_visit_practitioner_names,
	resolve_patient_visit_practitioner_name,
)
from healthcare.api.patient_visit_type_legacy import (
	apply_legacy_visit_type_fallback,
	legacy_codes_for_visit_type,
)
from healthcare.api.utils.api_utility import get_next_transaction_number
from healthcare.healthcare.doctype.patient_visit.open_visit_guard import (
	ensure_patient_can_open_new_visit,
	get_open_patient_visits_for_patient,
	is_block_new_patient_visit_if_open_exist_enabled,
)
from healthcare.healthcare.editing_lock import assert_editing_allowed


def _search_text_as_date(search: str) -> str | None:
	"""Return a full date typed in a visit search (2026-12-23, 23/12/2026 or 23-12-2026)."""
	for date_format in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
		try:
			return datetime.strptime(search.strip(), date_format).strftime("%Y-%m-%d")
		except ValueError:
			continue
	return None


def ensure_doctor_may_create_patient_or_visit():
	"""Doctors need Healthcare Settings.allow_doctors_to_create_patient_visit to create patients or visits."""
	roles = set(frappe.get_roles())
	if roles & {"Administrator", "System Manager", "Healthcare Administrator"}:
		return
	if not (roles & {"Doctor", "Physician"}):
		return
	if cint(frappe.db.get_single_value("Healthcare Settings", "allow_doctors_to_create_patient_visit")):
		return
	frappe.throw(
		_(
			"Doctors are not allowed to create patients or patient visits. "
			"Enable Allow Doctors To Create Patient Visit in Healthcare Settings."
		),
		frappe.PermissionError,
	)


@frappe.whitelist()
def check_can_create_patient_visit(patient=None):
	"""Portal: whether a new Patient Visit is allowed for this patient."""
	if not patient:
		return {"allowed": True, "open_visits": [], "blocking_enabled": False}
	if not is_block_new_patient_visit_if_open_exist_enabled():
		return {"allowed": True, "open_visits": [], "blocking_enabled": False}
	open_visits = get_open_patient_visits_for_patient(patient)
	return {
		"allowed": not open_visits,
		"open_visits": open_visits,
		"blocking_enabled": True,
	}


@frappe.whitelist()
def get_patient_visits(
	status: str = None,
	search: str = None,
	patient: str = None,
	visit_name: str = None,
	practitioner: str = None,
	from_date: str = None,
	to_date: str = None
):
	"""
	Get list of Patient Visits with optional filters:
	:param status: Visit status ('Open', 'Ordered', 'Completed', 'Cancelled')
	:param search: Search term for patient name or visit name
	:param patient: Filter by patient ID
	:param visit_name: Filter by specific visit name
	:param practitioner: Filter by healthcare practitioner
	:param from_date: Filter visits from this date (YYYY-MM-DD)
	:param to_date: Filter visits up to this date (YYYY-MM-DD)
	"""
	from healthcare.api.common import apply_cost_center_scope_to_filters
	from healthcare.api.daily_patient_visit import exclude_daily_auto_visits

	filters = exclude_daily_auto_visits({})

	if apply_cost_center_scope_to_filters(filters):
		return []

	if status:
		filters["status"] = status
	if patient:
		filters["patient"] = patient
	if visit_name:
		filters["name"] = visit_name
	if practitioner:
		filters["practitioner"] = practitioner
	if from_date:
		filters["encounter_date"] = [">=", from_date]
	if to_date:
		if "encounter_date" in filters:
			# Already has a ">=" filter, so use between
			filters["encounter_date"] = ["between", [from_date, to_date]]
		else:
			filters["encounter_date"] = ["<=", to_date]

	# Use Frappe ORM to get visits
	visits = frappe.get_all(
		"Patient Visit",
		filters=filters,
		fields=[
			"name",
			"patient",
			"patient_name",
			"status",
			"encounter_date",
			"encounter_time",
			"practitioner",
			"practitioner_name",
			"medical_department",
			"visit_type",
			"old_visit_type_",
			"file_number",
			"inpatient_record",
			"ip_admission_no",
			"inpatient_status",
			"appointment",
			"company",
			"invoice_created"
		],
		order_by="encounter_date desc, creation desc",
		limit_page_length=500
	)

	enrich_patient_visit_practitioner_names(visits)
	enrich_patient_visit_patient_names(visits)
	apply_legacy_visit_type_fallback(visits)

	# Optional: further search filtering
	if search:
		search_lower = search.lower()
		visits = [
			v for v in visits
			if search_lower in (v.get("patient_name") or "").lower()
			or search_lower in (v.get("name") or "").lower()
		]

	return visits


@frappe.whitelist()
def get_patient_visit(name):
	"""Get single Patient Visit by name"""
	if not name:
		frappe.throw(_("Patient Visit name is required"))

	visit = frappe.get_doc('Patient Visit', name)
	# Base fields
	data = {
		'name': visit.name,
		'patient': visit.patient,
		'patient_name': visit.patient_name,
		'status': visit.status,
		'encounter_date': visit.encounter_date,
		'encounter_time': visit.encounter_time,
		'practitioner': visit.practitioner,
		'practitioner_name': resolve_patient_visit_practitioner_name({
			'practitioner': visit.practitioner,
			'practitioner_name': visit.practitioner_name,
			'inpatient_record': visit.inpatient_record,
			'ip_admission_no': visit.ip_admission_no,
			'patient': visit.patient,
			'appointment': visit.appointment,
		}),
		'medical_department': visit.medical_department,
		'visit_type': visit.visit_type,
		'old_visit_type_': visit.get('old_visit_type_'),
		'file_number': visit.file_number,
		'inpatient_record': visit.inpatient_record,
		'inpatient_status': visit.inpatient_status,
		'appointment': visit.appointment,
		'company': visit.company,
		'cost_center': visit.cost_center,
		'encounter_comment': visit.encounter_comment,
		'visit_price': visit.get('visit_price'),
		'discount_percentage': visit.get('discount_percentage'),
		'discount_amount': visit.get('discount_amount'),
	}

	# Attach uploaded documents from the Patient Visit's "documents" child table
	try:
		documents = []
		for row in (visit.get("documents") or []):
			documents.append({
				"name": row.name,
				"document_name": getattr(row, "document_name", None),
				"file_name": getattr(row, "file_name", None),
				"document_type": getattr(row, "document_type", None),
				"transaction_no": getattr(row, "transaction_no", None),
				"upload_remarks": getattr(row, "upload_remarks", None),
				"document": getattr(row, "document", None),
			})
		if documents:
			data["documents"] = documents
	except Exception:
		# Do not block details view if something goes wrong with documents
		pass

	apply_legacy_visit_type_fallback([data])

	return data


@frappe.whitelist()
def get_patient_visit_barcode_label(name):
	"""Patient barcode (PB) label data for a Patient Visit.

	Same 2.299in x 1.5in label as the Inpatient Admission PB, but it carries the
	visit no and visit date instead of the admission / discharge dates.
	"""
	from frappe.utils import cstr, getdate

	from healthcare.api.service_request import _lab_sample_patient_label_fields

	if not name:
		frappe.throw(_("Patient Visit name is required"))
	if not frappe.db.exists("Patient Visit", name):
		frappe.throw(_("Patient Visit not found"))

	doc = frappe.get_doc("Patient Visit", name)
	fields = _lab_sample_patient_label_fields(doc.patient, doc.get("patient_sex"))

	def _fmt(dt):
		if not dt:
			return ""
		try:
			return getdate(dt).strftime("%d-%b-%y").upper()
		except Exception:  # noqa: BLE001 - fall back to the raw value for unparsable dates
			return cstr(dt)

	return {
		"visit": doc.name,
		"visit_no": doc.name,
		"file_no": fields.get("file_no") or doc.get("file_number") or doc.patient or "",
		"patient_name": fields.get("patient_name") or doc.get("patient_name") or "",
		"sex": fields.get("sex") or doc.get("patient_sex") or "",
		"id_number": fields.get("id_number") or doc.get("patient_id_no") or "",
		"visit_date": _fmt(doc.get("encounter_date")),
	}


def _add_pharmacy_amounts_net_of_returns(rows, pharmacy_amount_map, discount_map, paid_map):
	"""Add pharmacy SO amounts to visit maps after subtracting POS/DN returns.

	Sales Order grand_total is left unchanged on return (the return is on the
	Delivery Note). Visit pharmacy cost must show only remaining dispensed value.
	"""
	from healthcare.api.pos_dispense_return import (
		get_returned_amount_map_for_sales_orders,
		net_grand_total_after_returns,
	)

	returned_map = get_returned_amount_map_for_sales_orders([row.name for row in rows if row.get("name")])
	for row in rows:
		visit_name = row.get("visit_name")
		if not visit_name:
			continue
		net = net_grand_total_after_returns(row.get("amount"), returned_map.get(row.name, 0))
		pharmacy_amount_map[visit_name] = pharmacy_amount_map.get(visit_name, 0) + net
		discount_map[visit_name] = discount_map.get(visit_name, 0) + float(row.get("discount") or 0)
		paid_map[visit_name] = paid_map.get(visit_name, 0) + float(row.get("paid") or 0)


@frappe.whitelist()
def get_patient_visits_full(search=None, patient=None, practitioner=None, from_date=None, to_date=None, visit_type=None, status=None, cost_center=None, visit_owner=None, limit=20, offset=0, visit_name=None, include_amounts=1):
	"""
	Fetch patient visits with all filters and pagination.
	Returns { data: [...], total_count: N }

	visit_owner filters by credited receptionist (visit_owner, falling back to owner).
	visit_name filters to one Patient Visit (header / active OP visit).
	include_amounts=0 skips the billing totals (they return as 0) for pickers that only list visits.
	"""
	from frappe.utils import cint
	from healthcare.api.common import resolve_cost_center_filter
	from healthcare.api.entry_user_reassign import resolve_credited_user

	limit = cint(limit) or 20
	offset = cint(offset) or 0

	filters = [["docstatus", "!=", 2]]
	# Daily Auto Visit is a billing day charge — never list it as a clinical visit.
	from healthcare.api.daily_patient_visit import exclude_daily_auto_visits

	exclude_daily_auto_visits(filters)
	# Navbar branch (cost_center) + User Permission scope — same resolver as pickers.
	resolved_cc = resolve_cost_center_filter(cost_center)
	if resolved_cc is False:
		return {"data": [], "total_count": 0}
	if isinstance(resolved_cc, (list, tuple)):
		filters.append(["cost_center", "in", list(resolved_cc)])
	elif resolved_cc:
		filters.append(["cost_center", "=", resolved_cc])
	if patient:
		filters.append(["patient", "=", patient])

	if visit_name:
		filters.append(["name", "=", visit_name])
	elif search:
		search_date = _search_text_as_date(search)
		if search_date:
			filters.append(["encounter_date", "=", search_date])
		else:
			filters.append(["name", "like", f"%{search}%"])

	if practitioner:
		filters.append(["practitioner", "=", practitioner])

	or_filters = None
	if visit_type:
		legacy_codes = legacy_codes_for_visit_type(visit_type)
		if legacy_codes:
			# Legacy visits only carry the old visit type number; include them
			# when filtering by the matching Patient Visit Type.
			or_filters = [["visit_type", "=", visit_type]]
			or_filters.extend([["old_visit_type_", "=", code] for code in legacy_codes])
		else:
			filters.append(["visit_type", "=", visit_type])

	if status:
		filters.append(["status", "=", status])

	if from_date:
		filters.append(["encounter_date", ">=", from_date])

	if to_date:
		filters.append(["encounter_date", "<=", to_date])

	if visit_owner:
		owner_names = frappe.db.sql(
			"""
			SELECT name FROM `tabPatient Visit`
			WHERE IFNULL(NULLIF(visit_owner, ''), owner) = %(visit_owner)s
				AND docstatus != 2
			""",
			{"visit_owner": visit_owner},
			pluck=True,
		)
		if not owner_names:
			return {"data": [], "total_count": 0}
		filters.append(["name", "in", owner_names])

	total_count = frappe.get_all(
		"Patient Visit",
		filters=filters,
		or_filters=or_filters,
		fields=[{"COUNT": "name", "as": "total"}],
		order_by=None,
	)[0].total

	visits = frappe.get_all(
		"Patient Visit",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"patient",
			"patient_name",
			"status",
			"encounter_date",
			"encounter_time",
			"practitioner",
			"practitioner_name",
			"medical_department",
			"visit_type",
			"old_visit_type_",
			"file_number",
			"inpatient_record",
			"ip_admission_no",
			"inpatient_status",
			"appointment",
			"company",
			"cost_center",
			"invoice_created",
			"owner",
			"visit_owner",
		],
		limit=limit,
		start=offset,
		order_by="encounter_date desc, encounter_time desc, creation desc",
	)

	enrich_patient_visit_practitioner_names(visits)
	enrich_patient_visit_patient_names(visits)
	apply_legacy_visit_type_fallback(visits)

	patient_ids = list({v.patient for v in visits if v.get("patient")})
	cpr_map = {}
	if patient_ids:
		for row in frappe.get_all("Patient", filters={"name": ["in", patient_ids]}, fields=["name", "id_number", "file_no"]):
			cpr_map[row.name] = row

	credited_ids = {
		resolve_credited_user(v.get("visit_owner"), v.get("owner"))
		for v in visits
	}
	credited_ids.discard("")
	user_name_map = {}
	if credited_ids:
		for row in frappe.get_all(
			"User",
			filters={"name": ["in", list(credited_ids)]},
			fields=["name", "full_name"],
		):
			user_name_map[row.name] = row.full_name or row.name

	visit_names = [v.name for v in visits if v.get("name")]
	lab_amount_map = {}
	service_amount_map = {}
	pharmacy_amount_map = {}
	discount_map = {}
	paid_map = {}

	if visit_names and cint(include_amounts):
		lab_rows = frappe.db.sql(
			"""
			SELECT
				sr.patient_visit AS visit_name,
				SUM(COALESCE(so.grand_total, 0)) AS amount,
					SUM(COALESCE(so.discount_amount, 0)) AS discount,
					SUM(COALESCE(so.advance_paid, 0)) AS paid
			FROM `tabService Request` sr
			INNER JOIN `tabSales Order` so
				ON (
					(so.custom_reference_type = 'Patient Visit'
						AND so.custom_reference_name = sr.patient_visit
						AND so.custom_base_reference = 'Service Request'
						AND so.custom_base_reference_name = sr.name)
					OR (so.custom_reference_type = 'Service Request'
						AND so.custom_reference_name = sr.name)
				)
			WHERE
				sr.patient_visit IN %(visit_names)s
				AND so.docstatus != 2
				AND sr.template_dt = 'Lab Test Template'
			GROUP BY sr.patient_visit
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)
		for row in lab_rows:
			lab_amount_map[row.visit_name] = float(row.amount or 0)
			discount_map[row.visit_name] = discount_map.get(row.visit_name, 0) + float(row.discount or 0)
			paid_map[row.visit_name] = paid_map.get(row.visit_name, 0) + float(row.paid or 0)

		service_rows = frappe.db.sql(
			"""
			SELECT
				sr.patient_visit AS visit_name,
				SUM(COALESCE(so.grand_total, 0)) AS amount,
					SUM(COALESCE(so.discount_amount, 0)) AS discount,
					SUM(COALESCE(so.advance_paid, 0)) AS paid
			FROM `tabService Request` sr
			INNER JOIN `tabSales Order` so
				ON (
					(so.custom_reference_type = 'Patient Visit'
						AND so.custom_reference_name = sr.patient_visit
						AND so.custom_base_reference = 'Service Request'
						AND so.custom_base_reference_name = sr.name)
					OR (so.custom_reference_type = 'Service Request'
						AND so.custom_reference_name = sr.name)
				)
			WHERE
				sr.patient_visit IN %(visit_names)s
				AND so.docstatus != 2
				AND sr.template_dt != 'Lab Test Template'
			GROUP BY sr.patient_visit
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)
		for row in service_rows:
			service_amount_map[row.visit_name] = float(row.amount or 0)
			discount_map[row.visit_name] = discount_map.get(row.visit_name, 0) + float(row.discount or 0)
			paid_map[row.visit_name] = paid_map.get(row.visit_name, 0) + float(row.paid or 0)

		direct_visit_charge_rows = frappe.db.sql(
			"""
			SELECT
				so.custom_reference_name AS visit_name,
				SUM(COALESCE(so.grand_total, 0)) AS amount,
					SUM(COALESCE(so.discount_amount, 0)) AS discount,
					SUM(COALESCE(so.advance_paid, 0)) AS paid
			FROM `tabSales Order` so
			WHERE
				so.custom_reference_name IN %(visit_names)s
				AND so.custom_reference_type = 'Patient Visit'
				AND so.custom_base_reference = 'Patient Visit'
				AND so.docstatus != 2
			GROUP BY so.custom_reference_name
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)
		for row in direct_visit_charge_rows:
			service_amount_map[row.visit_name] = service_amount_map.get(row.visit_name, 0) + float(
				row.amount or 0
			)
			discount_map[row.visit_name] = discount_map.get(row.visit_name, 0) + float(row.discount or 0)
			paid_map[row.visit_name] = paid_map.get(row.visit_name, 0) + float(row.paid or 0)

		ip_service_rows = frappe.db.sql(
			"""
			SELECT
				so.custom_reference_name AS visit_name,
				SUM(COALESCE(so.grand_total, 0)) AS amount,
					SUM(COALESCE(so.discount_amount, 0)) AS discount,
					SUM(COALESCE(so.advance_paid, 0)) AS paid
			FROM `tabSales Order` so
			WHERE
				so.custom_reference_name IN %(visit_names)s
				AND so.custom_reference_type = 'Patient Visit'
				AND so.custom_base_reference = 'IP Service'
				AND so.docstatus != 2
			GROUP BY so.custom_reference_name
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)
		for row in ip_service_rows:
			service_amount_map[row.visit_name] = service_amount_map.get(row.visit_name, 0) + float(
				row.amount or 0
			)
			discount_map[row.visit_name] = discount_map.get(row.visit_name, 0) + float(row.discount or 0)
			paid_map[row.visit_name] = paid_map.get(row.visit_name, 0) + float(row.paid or 0)

		# Pharmacy = any Sales Order billed as medicine: base reference is
		# Patient Medication Order. Count visit-linked SOs even when the
		# specific PMO document is missing / not the visit's order.
		# Per-SO rows so POS Delivery Note returns can reduce the visit amount
		# (SO grand_total stays at the original dispensed value).
		pharmacy_visit_rows = frappe.db.sql(
			"""
			SELECT
				so.name,
				so.custom_reference_name AS visit_name,
				COALESCE(so.grand_total, 0) AS amount,
				COALESCE(so.discount_amount, 0) AS discount,
				COALESCE(so.advance_paid, 0) AS paid
			FROM `tabSales Order` so
			WHERE
				so.custom_reference_name IN %(visit_names)s
				AND so.custom_reference_type = 'Patient Visit'
				AND so.custom_base_reference = 'Patient Medication Order'
				AND so.docstatus != 2
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)

		# SOs that only point at a PMO (no visit on custom_reference) still
		# count via the order's patient encounter, without double-counting.
		pharmacy_pmo_rows = frappe.db.sql(
			"""
			SELECT
				so.name,
				pmo.patient_encounter AS visit_name,
				COALESCE(so.grand_total, 0) AS amount,
				COALESCE(so.discount_amount, 0) AS discount,
				COALESCE(so.advance_paid, 0) AS paid
			FROM `tabPatient Medication Order` pmo
			INNER JOIN `tabSales Order` so
				ON so.custom_base_reference = 'Patient Medication Order'
				AND so.custom_base_reference_name = pmo.name
			WHERE
				pmo.patient_encounter IN %(visit_names)s
				AND so.docstatus != 2
				AND NOT (
					IFNULL(so.custom_reference_type, '') = 'Patient Visit'
					AND so.custom_reference_name = pmo.patient_encounter
				)
			""",
			{"visit_names": tuple(visit_names)},
			as_dict=True,
		)
		_add_pharmacy_amounts_net_of_returns(
			list(pharmacy_visit_rows) + list(pharmacy_pmo_rows),
			pharmacy_amount_map,
			discount_map,
			paid_map,
		)

	appointment_amount_map = {}
	appointment_names = [v.appointment for v in visits if v.get("appointment")]
	if appointment_names:
		for row in frappe.get_all(
			"Patient Appointment",
			filters={"name": ["in", appointment_names]},
			fields=["name", "paid_amount"],
		):
			appointment_amount_map[row.name] = float(row.paid_amount or 0)

	return {
		"data": [
			{
				"name": v.name,
				"label": f"{v.name} - {v.patient_name}" if v.get("patient_name") else v.name,
				"patient": v.patient or '',
				"patient_name": v.patient_name or '',
				"encounter_date": str(v.encounter_date) if v.encounter_date else None,
				"practitioner_name": v.practitioner_name,
				"status": v.status,
				"lab_amount": lab_amount_map.get(v.name, 0),
				"service_amount": service_amount_map.get(v.name, 0),
				"pharmacy_amount": pharmacy_amount_map.get(v.name, 0),
				"cost_center": v.get("cost_center") or '',
				"visit_type": v.get("visit_type") or '',
				"visit_type_label": v.get("visit_type_label") or v.get("visit_type") or '',
				"old_visit_type_": v.get("old_visit_type_") or '',
				"legacy_visit_type": bool(v.get("legacy_visit_type")),
				"file_no": v.get("file_number") or (cpr_map.get(v.patient) or {}).get("file_no") or '',
				"cpr_no": (cpr_map.get(v.patient) or {}).get("id_number") or '',
				"user": resolve_credited_user(v.get("visit_owner"), v.get("owner")),
				"user_name": user_name_map.get(
					resolve_credited_user(v.get("visit_owner"), v.get("owner")),
					resolve_credited_user(v.get("visit_owner"), v.get("owner")),
				),
				"discount": discount_map.get(v.name, 0),
				"total_due": lab_amount_map.get(v.name, 0) + service_amount_map.get(v.name, 0) + pharmacy_amount_map.get(v.name, 0),
				"balance": (lab_amount_map.get(v.name, 0) + service_amount_map.get(v.name, 0) + pharmacy_amount_map.get(v.name, 0)) - paid_map.get(v.name, 0),
				"appointment_amount": appointment_amount_map.get(v.appointment, 0)
				if v.get("appointment")
				else 0,
			}
			for v in visits
		],
		"total_count": total_count,
	}
	
@frappe.whitelist()
def cancel_patient_visit(visit_name: str, reason_for_cancel: str = None):
	"""
	Cancel a Patient Visit with a reason and trigger standard document cancellation
	:param visit_name: Name of the Patient Visit
	:param reason_for_cancel: Reason for cancelling the visit
	"""
	if not visit_name:
		frappe.throw(_("Visit name is required"))

	visit = frappe.get_doc("Patient Visit", visit_name)

	visit.reason_for_cancel = reason_for_cancel

	visit.save(ignore_permissions=True)

	if visit.docstatus == 1:  
		visit.cancel()
	else:
		visit.status = "Cancelled"
		visit.save(ignore_permissions=True)

	frappe.db.commit()

	return "success"


@frappe.whitelist()
def update_patient_visit_status(visit_name, action, doc_name=None):
    assert_editing_allowed()
    ACTION_STATUS_MAP = {
        "medication_ordered": "Ordered",
        "invoice_created":    "Completed",
        "lab_test_created":   "Medication In Progress",
        "referral_created":   "External Referral",
        "cancel":             "Cancelled",
        "reopen":             "Open",
    }

    if action not in ACTION_STATUS_MAP:
        frappe.throw(
            f"Unknown action '{action}'. Valid actions: {', '.join(ACTION_STATUS_MAP.keys())}"
        )

    new_status = ACTION_STATUS_MAP[action]

    visit = frappe.get_doc("Patient Visit", visit_name)

    if visit.status == "Cancelled" and action != "reopen":
        frappe.msgprint(
            f"Patient Visit {visit_name} is Cancelled — status not changed.",
            indicator="orange",
            alert=True,
        )
        return {"updated": False, "status": visit.status}

    old_status = visit.status
    visit.status = new_status

    if action == "invoice_created":
        visit.invoice_created = 1
        visit.add_comment(
            "Info",
            f"Status changed from <b>{old_status}</b> to <b>{new_status}</b>"
            + (f" triggered by <b>{doc_name}</b>" if doc_name else ""),
        )
        visit.save(ignore_permissions=True)

        # Submit the Patient Visit if it's still in draft
        if visit.docstatus == 0:
            visit.submit()

    else:
        visit.add_comment(
            "Info",
            f"Status changed from <b>{old_status}</b> to <b>{new_status}</b>"
            + (f" triggered by <b>{doc_name}</b>" if doc_name else ""),
        )
        visit.save(ignore_permissions=True)

    return {"updated": True, "old_status": old_status, "new_status": new_status}


@frappe.whitelist()
def create_invoice(reference_doctype: str, reference_name: str):
    """
    Create a Sales Invoice combining all Sales Orders linked to a Patient Visit, Inpatient Admission
    or Daily Auto Visit.
    
    Args:
        reference_doctype: "Patient Visit", "Inpatient Admission" or "Daily Auto Visit"
        reference_name: Name of that document
    
    Returns:
        dict: Dictionary containing invoice name and status
    """
    if not reference_doctype or not reference_name:
        frappe.throw(_("Reference Doctype and Reference Name are required"))
    
    # Validate reference doctype
    allowed_doctypes = ["Patient Visit", "Inpatient Admission", "Daily Auto Visit"]
    if reference_doctype not in allowed_doctypes:
        frappe.throw(_("Reference Doctype must be Patient Visit, Inpatient Admission or Daily Auto Visit"))
    
    # Check if reference document exists
    if not frappe.db.exists(reference_doctype, reference_name):
        frappe.throw(_("{0} {1} does not exist").format(reference_doctype, reference_name))
    
    reference_doc = frappe.get_doc(reference_doctype, reference_name)
    # A Daily Auto Visit copied from an old Patient Visit may still have documents on that visit.
    reference_types = [reference_doctype]
    reference_names = [reference_name]
    if reference_doctype == "Daily Auto Visit" and reference_doc.patient_visit:
        reference_types.append("Patient Visit")
        reference_names.append(reference_doc.patient_visit)

    # Find all Sales Orders with this reference
    sales_orders = frappe.get_all(
        "Sales Order",
        filters={
            "custom_reference_type": ["in", reference_types],
            "custom_reference_name": ["in", reference_names],
            "docstatus": 1,
            "status": ["not in", ["Closed", "Completed"]],
            "per_billed": ["<", 100],
        },
        fields=["name", "company", "customer", "patient"],
        limit_page_length=0,
    )
    
    if not sales_orders:
        frappe.throw(_("No submitted Sales Orders found for this {0}").format(reference_doctype))
    
    # Check if invoice already exists
    existing_invoice = frappe.db.exists(
        "Sales Invoice",
        {
            "custom_reference_type": ["in", reference_types],
            "custom_reference_name": ["in", reference_names],
            "docstatus": 0  # Draft invoice
        }
    )
    
    if existing_invoice:
        invoice = frappe.get_doc("Sales Invoice", existing_invoice)
        return {
            "sales_invoice": invoice.name,
            "status": invoice.status,
            "message": _("Invoice already exists for this {0}").format(reference_doctype)
        }
    
    from healthcare.api.pos_dispense_return import sales_order_has_billable_qty
    order_docs = {so.name: frappe.get_doc("Sales Order", so.name) for so in sales_orders}
    sales_orders = [so for so in sales_orders if sales_order_has_billable_qty(order_docs[so.name])]
    if not sales_orders:
        frappe.throw(_("No remaining billable items on submitted Sales Orders for this {0}").format(reference_doctype))

    # Get company from first Sales Order
    company = sales_orders[0].company
    
    # Create new Sales Invoice
    invoice = frappe.new_doc("Sales Invoice")
    invoice.company = company
    invoice.customer = sales_orders[0].customer
    invoice.patient = sales_orders[0].patient
    invoice.ignore_pricing_rule = 1
    
    # Set transaction date
    invoice.posting_date = nowdate()
    
    # Set healthcare reference (align with Sales Order: IP/OP on custom_reference_*)
    invoice.custom_reference_type = reference_doctype
    invoice.custom_reference_name = reference_name
    invoice.custom_base_reference = reference_doctype
    invoice.custom_base_reference_name = reference_name

    # Set patient visit specific fields if applicable
    if reference_doctype == "Patient Visit":
        invoice.custom_patient_visit = reference_name
        if hasattr(reference_doc, "patient"):
            invoice.patient = reference_doc.patient
        if hasattr(reference_doc, "patient_name"):
            invoice.custom_patient_name = reference_doc.patient_name
    
    if reference_doctype == "Daily Auto Visit":
        invoice.patient = reference_doc.patient
        invoice.custom_patient_name = reference_doc.patient_name

    # Set inpatient admission specific fields if applicable
    if reference_doctype == "Inpatient Admission":
        invoice.custom_inpatient_admission = reference_name
        if hasattr(reference_doc, "patient"):
            invoice.patient = reference_doc.patient
        if hasattr(reference_doc, "patient_name"):
            invoice.custom_patient_name = reference_doc.patient_name
    
    # Combine items from all Sales Orders
    from healthcare.api.sales_order_cost_center import (
        apply_cost_center_to_sales_invoice,
        apply_sales_order_document_discount,
        cost_center_from_sales_order,
        cost_center_from_visit_or_admission,
        sales_invoice_item_from_sales_order_item,
    )

    header_cc = None
    loaded_sales_orders = []
    for so in sales_orders:
        sales_order_doc = order_docs[so.name]
        loaded_sales_orders.append(sales_order_doc)
        so_cc = cost_center_from_sales_order(sales_order_doc)
        if not header_cc and so_cc:
            header_cc = so_cc

        # Add items from this Sales Order
        for item in sales_order_doc.items:
            line = sales_invoice_item_from_sales_order_item(sales_order_doc, item)
            if not line:
                continue

            # Check if item already exists in invoice
            existing_item = None
            for inv_item in invoice.items:
                if inv_item.item_code == line["item_code"] and inv_item.so_detail == line.get("so_detail"):
                    existing_item = inv_item
                    break
                if inv_item.item_code == line["item_code"] and inv_item.description == line.get("description"):
                    existing_item = inv_item
                    break

            if existing_item:
                # Combine quantities
                existing_item.qty += line["qty"]
                existing_item.amount = flt(existing_item.qty) * flt(existing_item.rate)
            else:
                invoice.append("items", line)
        
        # Combine taxes from all Sales Orders
        for tax in sales_order_doc.taxes:
            existing_tax = None
            for inv_tax in invoice.taxes:
                if inv_tax.account_head == tax.account_head:
                    existing_tax = inv_tax
                    break
            
            if not existing_tax:
                invoice.append("taxes", {
                    "charge_type": tax.charge_type,
                    "account_head": tax.account_head,
                    "description": tax.description,
                    "rate": tax.rate,
                    "included_in_print_rate": tax.included_in_print_rate,
                    "included_in_paid_amount": tax.included_in_paid_amount
                })
    
    if not invoice.items:
        frappe.throw(_("No items found to create invoice"))

    # Order header discount (e.g. 10% package discount) must reach the invoice
    apply_sales_order_document_discount(invoice, loaded_sales_orders)

    if header_cc:
        apply_cost_center_to_sales_invoice(invoice, header_cc)
    else:
        visit_cc = cost_center_from_visit_or_admission(reference_doctype, reference_name)
        if visit_cc:
            apply_cost_center_to_sales_invoice(invoice, visit_cc)

    from healthcare.api.receptionist_shift import stamp_receptionist_shift_on_doc

    stamp_receptionist_shift_on_doc(invoice)
    # Insert invoice (draft)
    invoice.insert(ignore_permissions=True)
    
    # Link back to all Sales Orders
    for so in sales_orders:
        sales_order_doc = order_docs[so.name]
        sales_order_doc.custom_invoice_reference = invoice.name
        sales_order_doc.save(ignore_permissions=True)
    
    return {
        "sales_invoice": invoice.name,
        "status": invoice.status,
        "message": _("Invoice created successfully with {0} items from {1} sales orders").format(
            len(invoice.items), len(sales_orders)
        )
    }


@frappe.whitelist()
def create_invoice_from_visit(visit_name: str):
    """
    Create an invoice for a Patient Visit by combining all associated Sales Orders.
    
    Args:
        visit_name: Name of the Patient Visit
    
    Returns:
        dict: Dictionary containing invoice name and status
    """
    return create_invoice("Patient Visit", visit_name)



def try_create_patient_visit_for_iop_enrollment(enrollment_doc):
	"""Best-effort IOP Patient Visit when Healthcare Settings auto-create is enabled.

	Returns visit name if created or already linked, None if skipped.
	Does not raise — enrollment creation must still succeed.
	"""
	if not frappe.db.get_single_value(
		"Healthcare Settings", "auto_create_patient_visit_on_iop_enrollment"
	):
		return None

	existing_visit = frappe.db.get_value(
		"Patient Visit",
		{"iop_enrollment": enrollment_doc.name},
		"name",
	)
	if existing_visit:
		return existing_visit

	practitioner = enrollment_doc.doctor
	if not practitioner:
		from healthcare.utils import get_current_user_practitioner

		practitioner = get_current_user_practitioner()
	if not practitioner:
		frappe.log_error(
			title="IOP auto patient visit skipped",
			message=(
				f"Enrollment {enrollment_doc.name}: no doctor on enrollment and "
				f"no Healthcare Practitioner linked to user {frappe.session.user}."
			),
		)
		return None

	if (
		is_block_new_patient_visit_if_open_exist_enabled()
		and get_open_patient_visits_for_patient(enrollment_doc.patient)
	):
		frappe.log_error(
			title="IOP auto patient visit skipped",
			message=(
				f"Enrollment {enrollment_doc.name}: patient {enrollment_doc.patient} "
				"already has an open visit."
			),
		)
		return None

	encounter_date = enrollment_doc.posting_date or nowdate()
	encounter_time = now_datetime().strftime("%H:%M:%S")
	case_no = get_next_transaction_number("Patient Visit", fieldname="case_no")
	visit_doc = frappe.get_doc(
		{
			"doctype": "Patient Visit",
			"patient": enrollment_doc.patient,
			"case_no": case_no,
			"practitioner": practitioner,
			"encounter_date": encounter_date,
			"encounter_time": encounter_time,
			"visit_type": "IOP",
			"iop_enrollment": enrollment_doc.name,
			"status": "Open",
		}
	)
	visit_doc.insert(ignore_permissions=True)
	from healthcare.api.patient_visit_charge import maybe_create_iop_enrollment_visit_charge_sales_order

	cost_center = None
	if enrollment_doc.iop_day:
		cost_center = frappe.db.get_value("IOP Day", enrollment_doc.iop_day, "cost_center")

	maybe_create_iop_enrollment_visit_charge_sales_order(
		visit_doc.name,
		enrollment_doc,
		charge_visit=True,
		cost_center=cost_center,
	)
	return visit_doc.name


@frappe.whitelist()
def create_patient_visit(data):
	"""Create a new Patient Visit through backend API."""
	if isinstance(data, str):
		data = json.loads(data)

	if not data:
		frappe.throw(_("Patient Visit data is required"))

	ensure_doctor_may_create_patient_or_visit()

	required_fields = ["patient", "practitioner", "encounter_date", "encounter_time", "cost_center", "visit_type"]
	for field in required_fields:
		if not data.get(field):
			frappe.throw(_("{0} is required").format(field.replace("_", " ").title()))

	ensure_patient_can_open_new_visit(data.get("patient"))

	iop_enrollment = data.get("iop_enrollment")
	if iop_enrollment:
		existing_visit = frappe.db.get_value(
			"Patient Visit",
			{"iop_enrollment": iop_enrollment},
			"name",
		)
		if existing_visit:
			frappe.throw(
				_("A patient visit ({0}) is already linked to this IOP enrollment.").format(existing_visit),
				title=_("Visit Already Exists"),
			)

	case_no = get_next_transaction_number('Patient Visit', fieldname='case_no')
	patient_blacklist = frappe.db.get_value(
		"Patient",
		data.get("patient"),
		["is_black_list", "blacklist_reason"],
		as_dict=True,
	)
	visit_doc = frappe.get_doc({
		"doctype": "Patient Visit",
		"patient": data.get("patient"),
		"case_no": case_no,
		"practitioner": data.get("practitioner"),
		"encounter_date": data.get("encounter_date"),
		"encounter_time": data.get("encounter_time"),
		"visit_type": data.get("visit_type") or "New Visit",
		"appointment": data.get("appointment"),
		"iop_enrollment": data.get("iop_enrollment"),
		"status": data.get("status") or "Open",
		"visit_owner": data.get("visit_owner") or frappe.session.user,
		"is_blacklist": cint((patient_blacklist or {}).get("is_black_list")),
	})

	# Optional child table rows (Patient Upload Document table on Patient Visit).
	if data.get("documents") and isinstance(data.get("documents"), list):
		for row in data.get("documents"):
			if isinstance(row, dict):
				visit_doc.append("documents", row)

	from healthcare.api.sales_order_cost_center import resolve_cost_center_for_clinical_doc

	cost_center = resolve_cost_center_for_clinical_doc(data)
	if cost_center:
		visit_doc.cost_center = cost_center

	visit_doc.insert(ignore_permissions=True)

	charge_result = None
	charge_error = None
	if iop_enrollment:
		from healthcare.api.patient_visit_charge import maybe_create_iop_enrollment_visit_charge_sales_order

		enrollment_doc = frappe.get_doc("IOP Enrollment", iop_enrollment)
		charge_info = maybe_create_iop_enrollment_visit_charge_sales_order(
			visit_doc.name,
			enrollment_doc,
			charge_visit=data.get("charge_visit"),
			cost_center=cost_center,
		)
	else:
		from healthcare.api.patient_visit_charge import maybe_create_patient_visit_charge_sales_order

		charge_lines = data.get("charge_lines")
		if not isinstance(charge_lines, list):
			charge_lines = None
		charge_info = maybe_create_patient_visit_charge_sales_order(
			visit_doc.name,
			charge_visit=data.get("charge_visit"),
			visit_type=visit_doc.visit_type,
			cost_center=cost_center,
			charge_lines=charge_lines,
		)
	if charge_info and charge_info.get("error"):
		charge_error = _("Visit charge order could not be created. Visit was saved.")
	elif charge_info:
		charge_result = charge_info

	frappe.db.commit()

	result = {
		"name": visit_doc.name,
		"patient": visit_doc.patient,
		"patient_name": visit_doc.patient_name,
		"status": visit_doc.status,
		"encounter_date": visit_doc.encounter_date,
		"encounter_time": visit_doc.encounter_time,
		"practitioner": visit_doc.practitioner,
		"practitioner_name": visit_doc.practitioner_name,
		"medical_department": visit_doc.medical_department,
		"visit_type": visit_doc.visit_type,
		"file_number": visit_doc.file_number,
		"inpatient_record": visit_doc.inpatient_record,
		"inpatient_status": visit_doc.inpatient_status,
		"appointment": visit_doc.appointment,
		"company": visit_doc.company,
	}
	if charge_result:
		result["sales_order"] = charge_result.get("sales_order")
		result["visit_charge_rate"] = charge_result.get("rate")
		result["covered_by_package"] = bool(charge_result.get("covered_by_package"))
	if charge_error:
		result["visit_charge_error"] = charge_error

	return result


def _apply_patient_visit_documents(doc, documents_data):
	documents = frappe.parse_json(documents_data) if isinstance(documents_data, str) else documents_data
	if not isinstance(documents, list):
		return
	doc.set("documents", [])
	for idx, row in enumerate(documents, start=1):
		if not isinstance(row, dict):
			continue
		file_name = (row.get("file_name") or row.get("document_type") or "").strip()
		document_type = (row.get("document_type") or "").strip()
		document_url = (row.get("document") or "").strip()
		if document_url:
			from healthcare.api.common import ensure_file_url_public
			document_url = ensure_file_url_public(document_url)
		if not file_name and not document_type and not document_url:
			continue
		doc.append(
			"documents",
			{
				"idx": idx,
				"file_name": file_name or document_type or None,
				"document_type": document_type or None,
				"transaction_no": (row.get("transaction_no") or "").strip() or None,
				"upload_remarks": (row.get("upload_remarks") or "").strip() or None,
				"document": document_url or None,
			},
		)


@frappe.whitelist()
def update_patient_visit(name, data):
	"""Update editable Patient Visit fields from the portal."""
	assert_editing_allowed()
	if isinstance(data, str):
		data = json.loads(data)
	data = data or {}

	name = (name or data.get("name") or "").strip()
	if not name:
		frappe.throw(_("Patient Visit name is required"))
	if not frappe.db.exists("Patient Visit", name):
		frappe.throw(_("Patient Visit {0} not found").format(name))

	doc = frappe.get_doc("Patient Visit", name)
	if doc.status == "Cancelled":
		frappe.throw(_("Cancelled visits cannot be edited"))

	required_fields = ("practitioner", "encounter_date", "encounter_time")
	for field in required_fields:
		value = data.get(field, doc.get(field))
		if not value:
			frappe.throw(_("{0} is required").format(field.replace("_", " ").title()))

	allowed_fields = (
		"practitioner",
		"encounter_date",
		"encounter_time",
		"visit_type",
		"cost_center",
		"encounter_comment",
	)
	for field in allowed_fields:
		if field in data:
			doc.set(field, data.get(field))

	# Reception staff editing a visit take credit as receptionist (visit_owner).
	# Skip elevated/clinical users who may also hold a Reception role (e.g. CEO).
	if _should_stamp_visit_owner_on_reception_edit() and doc.meta.has_field("visit_owner"):
		doc.visit_owner = frappe.session.user

	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return get_patient_visit(doc.name)


def _should_stamp_visit_owner_on_reception_edit() -> bool:
	"""True when saver is Reception/Receptionist without System Manager, CEO, or Doctor."""
	roles = set(frappe.get_roles(frappe.session.user))
	if not roles.intersection({"Receptionist", "Reception"}):
		return False
	if roles.intersection({"System Manager", "CEO", "Doctor", "Physician"}):
		return False
	return True


@frappe.whitelist()
def update_patient_visit_documents(name, documents):
	"""Replace Patient Visit uploaded documents child table."""
	assert_editing_allowed()
	name = (name or "").strip()
	if not name:
		frappe.throw(_("Patient Visit name is required"))
	if not frappe.db.exists("Patient Visit", name):
		frappe.throw(_("Patient Visit {0} not found").format(name))

	doc = frappe.get_doc("Patient Visit", name)
	_apply_patient_visit_documents(doc, documents)
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"success": True, "name": doc.name}


