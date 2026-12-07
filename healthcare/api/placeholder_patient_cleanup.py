# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Cleanup Oracle visit-number placeholder Patients after visits were remapped.

The 31 IDs below are Oracle VISIT_NUMs that were also created as Patient files
(``Patient {visit_num}``). Visits/SRs were moved to the real patient; this module:

1. Remaps leftover linked docs (e.g. Medication Order still on the placeholder)
2. Reports appointment-backed IDs that must be kept (Oracle PATIENT_NUM on appointments)
3. Deletes only placeholders that are empty after repair (plus orphan Customers)
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, cstr

from healthcare.api.patient_info_import import _clean_oracle_num, _require_admin
from healthcare.api.service_request_visit_import import _patient_display_name

# User-verified: Oracle visit numbers, absent from PATIENT_INFO_01.
PLACEHOLDER_PATIENT_IDS: tuple[str, ...] = (
	"38037",
	"133875",
	"134927",
	"134987",
	"135120",
	"135195",
	"135248",
	"136667",
	"136669",
	"136799",
	"136800",
	"136801",
	"136803",
	"136810",
	"136811",
	"136812",
	"136814",
	"136875",
	"136876",
	"136877",
	"136879",
	"136888",
	"136889",
	"136896",
	"136897",
	"136902",
	"853758",
	"854043",
	"854172",
	"857892",
	"858063",
)

SAMPLE_LIMIT = 25


def _count_patient_links(doctype: str, patient: str, *, use_docstatus: bool = True) -> int:
	if not frappe.db.exists("DocType", doctype) or not frappe.db.has_column(doctype, "patient"):
		return 0
	filters: dict = {"patient": patient}
	if use_docstatus and frappe.get_meta(doctype).has_field("docstatus"):
		filters["docstatus"] = ("<", 2)
	return cint(frappe.db.count(doctype, filters=filters))


def _patient_link_counts(patient: str) -> dict[str, int]:
	out = {
		"visits": _count_patient_links("Patient Visit", patient),
		"service_requests": _count_patient_links("Service Request", patient),
		"medication_orders": _count_patient_links("Patient Medication Order", patient),
		"appointments": _count_patient_links("Patient Appointment", patient, use_docstatus=False),
		"clinical_notes": _count_patient_links("Clinical Note", patient, use_docstatus=False),
		"lab_tests": _count_patient_links("Lab Test", patient),
		"invoices": _count_patient_links("Sales Invoice", patient),
		"customer": 1 if frappe.db.exists("Customer", patient) else 0,
	}
	out["total_blocking"] = (
		out["visits"]
		+ out["service_requests"]
		+ out["medication_orders"]
		+ out["appointments"]
		+ out["clinical_notes"]
		+ out["lab_tests"]
		+ out["invoices"]
	)
	return out


def _correct_patient_from_visit(visit_name: str | None) -> str | None:
	visit_name = _clean_oracle_num(visit_name) or (visit_name or "").strip()
	if not visit_name or not frappe.db.exists("Patient Visit", visit_name):
		return None
	patient = frappe.db.get_value("Patient Visit", visit_name, "patient")
	patient = _clean_oracle_num(patient) or (patient or "").strip()
	if patient and patient != visit_name and frappe.db.exists("Patient", patient):
		return patient
	return None


def _collect_pmo_repairs() -> list[dict]:
	"""PMOs still on a placeholder whose encounter/visit already points at the real patient."""
	rows = frappe.db.sql(
		"""
		select name, patient, patient_name, patient_encounter, visit_cd, docstatus
		from `tabPatient Medication Order`
		where patient in ({})
			and docstatus < 2
		""".format(", ".join(["%s"] * len(PLACEHOLDER_PATIENT_IDS))),
		PLACEHOLDER_PATIENT_IDS,
		as_dict=True,
	)
	out: list[dict] = []
	for row in rows:
		visit_key = _clean_oracle_num(row.patient_encounter) or _clean_oracle_num(row.visit_cd)
		correct = _correct_patient_from_visit(visit_key)
		if not correct:
			continue
		out.append(
			{
				"pmo": row.name,
				"from_patient": row.patient,
				"to_patient": correct,
				"to_patient_name": _patient_display_name(correct) or correct,
				"visit": visit_key,
			}
		)
	return out


def _collect_appointment_blocks() -> list[dict]:
	"""Appointments whose Oracle PATIENT_NUM is the placeholder — keep that Patient."""
	rows = frappe.db.sql(
		"""
		select name, patient, patient_name, appointment_date, status, trans_no
		from `tabPatient Appointment`
		where patient in ({})
		""".format(", ".join(["%s"] * len(PLACEHOLDER_PATIENT_IDS))),
		PLACEHOLDER_PATIENT_IDS,
		as_dict=True,
	)
	return [
		{
			"appointment": row.name,
			"patient": row.patient,
			"patient_name": row.patient_name or _patient_display_name(row.patient) or row.patient,
			"appointment_date": cstr(row.appointment_date),
			"status": row.status,
			"trans_no": row.trans_no,
			"reason": _(
				"Oracle APPOINTMENTS_INFO_01 uses PATIENT_NUM={0} for this person — keep Patient {0}."
			).format(row.patient),
		}
		for row in rows
	]


def _scan_placeholders() -> list[dict]:
	rows: list[dict] = []
	for pid in PLACEHOLDER_PATIENT_IDS:
		exists = frappe.db.exists("Patient", pid)
		if not exists:
			rows.append(
				{
					"patient": pid,
					"exists": 0,
					"patient_name": "",
					"deletable": 0,
					"links": {},
					"block_reason": _("Patient already deleted"),
				}
			)
			continue
		pname = frappe.db.get_value("Patient", pid, "patient_name") or pid
		links = _patient_link_counts(pid)
		block = None
		if links["appointments"]:
			block = _("Has {0} appointment(s) — Oracle patient number for those appointments").format(
				links["appointments"]
			)
		elif links["total_blocking"]:
			block = _("Still has linked clinical/billing documents")
		rows.append(
			{
				"patient": pid,
				"exists": 1,
				"patient_name": pname,
				"deletable": 0 if block else 1,
				"links": links,
				"block_reason": block or "",
			}
		)
	return rows


@frappe.whitelist()
def preview_placeholder_patient_cleanup() -> dict:
	"""Preview remaps + which of the 31 placeholders are safe to delete."""
	_require_admin()
	pmo_repairs = _collect_pmo_repairs()
	appointment_blocks = _collect_appointment_blocks()
	placeholders = _scan_placeholders()
	# After repair, PMO counts would drop — show projected deletable assuming repair runs.
	projected = []
	for row in placeholders:
		if not row["exists"]:
			projected.append(row)
			continue
		links = dict(row["links"])
		pending_pmo = sum(1 for r in pmo_repairs if r["from_patient"] == row["patient"])
		links["medication_orders"] = max(0, cint(links.get("medication_orders")) - pending_pmo)
		links["total_blocking"] = (
			cint(links.get("visits"))
			+ cint(links.get("service_requests"))
			+ cint(links.get("medication_orders"))
			+ cint(links.get("appointments"))
			+ cint(links.get("clinical_notes"))
			+ cint(links.get("lab_tests"))
			+ cint(links.get("invoices"))
		)
		block = None
		if links["appointments"]:
			block = _("Has {0} appointment(s) — keep Patient (Oracle PATIENT_NUM)").format(
				links["appointments"]
			)
		elif links["total_blocking"]:
			block = _("Still has linked clinical/billing documents")
		projected.append(
			{
				**row,
				"links": links,
				"deletable": 0 if block else 1,
				"block_reason": block or "",
			}
		)

	deletable = [r for r in projected if r.get("exists") and r.get("deletable")]
	blocked = [r for r in projected if r.get("exists") and not r.get("deletable")]
	return {
		"placeholder_count": len(PLACEHOLDER_PATIENT_IDS),
		"existing": sum(1 for r in placeholders if r.get("exists")),
		"pmo_repairs": len(pmo_repairs),
		"pmo_repair_sample": pmo_repairs[:SAMPLE_LIMIT],
		"appointment_blocks": len(appointment_blocks),
		"appointment_sample": appointment_blocks[:SAMPLE_LIMIT],
		"deletable_after_repair": len(deletable),
		"blocked_after_repair": len(blocked),
		"deletable_sample": deletable[:SAMPLE_LIMIT],
		"blocked_sample": blocked[:SAMPLE_LIMIT],
		"customers_to_remove": sum(
			1 for r in deletable if cint((r.get("links") or {}).get("customer"))
		),
	}


def _repair_medication_orders(repairs: list[dict]) -> int:
	updated = 0
	for row in repairs:
		patient = row["to_patient"]
		patient_name = row["to_patient_name"]
		sets = ["patient=%s"]
		vals: list = [patient]
		if frappe.db.has_column("Patient Medication Order", "patient_name"):
			sets.append("patient_name=%s")
			vals.append(patient_name)
		vals.append(row["pmo"])
		frappe.db.sql(
			f"update `tabPatient Medication Order` set {', '.join(sets)} where name=%s",
			tuple(vals),
		)
		updated += 1
	return updated


def _delete_placeholder_patient(patient: str) -> dict:
	"""Delete Patient + orphan Customer when no blocking clinical links remain."""
	links = _patient_link_counts(patient)
	if links["total_blocking"]:
		return {
			"patient": patient,
			"status": "blocked",
			"reason": _("Still linked: {0}").format(links),
		}

	customer_deleted = 0
	if frappe.db.exists("Customer", patient):
		# Only if no GL / invoices
		gle = cint(
			frappe.db.count("GL Entry", filters={"party_type": "Customer", "party": patient})
		) if frappe.db.exists("DocType", "GL Entry") else 0
		si = cint(
			frappe.db.count("Sales Invoice", filters={"customer": patient, "docstatus": ("<", 2)})
		) if frappe.db.exists("DocType", "Sales Invoice") else 0
		if gle or si:
			return {
				"patient": patient,
				"status": "blocked",
				"reason": _("Customer has GL/Sales Invoice rows"),
			}
		frappe.delete_doc("Customer", patient, force=True, ignore_permissions=True)
		customer_deleted = 1

	frappe.delete_doc("Patient", patient, force=True, ignore_permissions=True)
	return {
		"patient": patient,
		"status": "deleted",
		"customer_deleted": customer_deleted,
	}


@frappe.whitelist()
def run_placeholder_patient_cleanup(
	dry_run: int | bool = 0,
	delete_empty: int | bool = 0,
) -> dict:
	"""Repair leftover PMO links, then optionally delete empty placeholders.

	Appointments that Oracle filed under the same number (e.g. BRIANT @ 857892) are
	kept — that Patient is not deleted.
	"""
	_require_admin()
	dry_run = cint(dry_run or 0)
	delete_empty = cint(delete_empty or 0)

	preview = preview_placeholder_patient_cleanup()
	if dry_run:
		return {**preview, "dry_run": 1, "pmos_updated": 0, "patients_deleted": 0}

	pmos_updated = _repair_medication_orders(_collect_pmo_repairs())
	frappe.db.commit()

	deleted: list[dict] = []
	blocked: list[dict] = []
	if delete_empty:
		# Re-scan after repair
		for row in _scan_placeholders():
			if not row.get("exists"):
				continue
			if not row.get("deletable"):
				blocked.append(
					{
						"patient": row["patient"],
						"patient_name": row["patient_name"],
						"reason": row.get("block_reason") or _("Not empty"),
					}
				)
				continue
			try:
				result = _delete_placeholder_patient(row["patient"])
				if result.get("status") == "deleted":
					deleted.append(result)
				else:
					blocked.append(
						{
							"patient": row["patient"],
							"reason": result.get("reason") or _("Blocked"),
						}
					)
			except Exception:
				frappe.db.rollback()
				blocked.append({"patient": row["patient"], "reason": _("see Error Log")})
				frappe.log_error(title=f"Placeholder patient delete failed: {row['patient']}")
			else:
				frappe.db.commit()

	return {
		**preview_placeholder_patient_cleanup(),
		"pmos_updated": pmos_updated,
		"patients_deleted": len(deleted),
		"deleted_sample": deleted[:SAMPLE_LIMIT],
		"still_blocked": len(blocked),
		"blocked_sample": blocked[:SAMPLE_LIMIT],
		"message": _(
			"Updated {0} Medication Order(s). Deleted {1} placeholder Patient(s). Still blocked: {2}."
		).format(pmos_updated, len(deleted), len(blocked)),
	}
