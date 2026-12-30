"""Last Clean: Doctor Progress Note → Psychologist Note when visit type is Psychology.

Only touches Clinical Notes linked to a Patient Visit whose visit_type is
Psychology or Psychologist. Does not use diagnosis_flag (those flags are blank
on the reported cases).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint

TARGET_NOTE_TYPE = "Psychologist Note"
SOURCE_NOTE_TYPE = "Doctor Progress Note"
PSYCH_VISIT_TYPES = ("Psychology", "Psychologist")


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _ensure_note_type() -> None:
	if frappe.db.exists("Clinical Note Type", TARGET_NOTE_TYPE):
		return
	frappe.get_doc(
		{"doctype": "Clinical Note Type", "clinical_note_type": TARGET_NOTE_TYPE}
	).insert(ignore_permissions=True)


def _candidate_sql() -> tuple[str, tuple]:
	placeholders = ", ".join(["%s"] * len(PSYCH_VISIT_TYPES))
	return (
		f"""
		cn.clinical_note_type = %s
		AND cn.reference_doctype = 'Patient Visit'
		AND LOWER(TRIM(IFNULL(pv.visit_type, ''))) IN ({placeholders})
		AND IFNULL(cn.docstatus, 0) < 2
		""",
		(SOURCE_NOTE_TYPE,) + tuple(t.lower() for t in PSYCH_VISIT_TYPES),
	)


@frappe.whitelist()
def preview_dpn_psychology_visit_fix() -> dict:
	_require_admin()
	where, params = _candidate_sql()
	rows = frappe.db.sql(
		f"""
		SELECT cn.name, cn.clinical_note_type, cn.diagnosis_flag, cn.medical_role,
			cn.practitioner, cn.cr_id, cn.username,
			pv.name AS visit, pv.visit_type, pv.practitioner AS visit_pract,
			pv.practitioner_name
		FROM `tabClinical Note` cn
		INNER JOIN `tabPatient Visit` pv ON cn.reference_document = pv.name
		WHERE {where}
		ORDER BY cn.name
		""",
		params,
		as_dict=True,
	)
	flag_counts: dict[str, int] = {}
	role_counts: dict[str, int] = {}
	for r in rows:
		fk = r.diagnosis_flag or "(blank)"
		flag_counts[fk] = flag_counts.get(fk, 0) + 1
		rk = r.medical_role or "(blank)"
		role_counts[rk] = role_counts.get(rk, 0) + 1

	return {
		"count": len(rows),
		"source_note_type": SOURCE_NOTE_TYPE,
		"target_note_type": TARGET_NOTE_TYPE,
		"visit_types": list(PSYCH_VISIT_TYPES),
		"diagnosis_flag_counts": flag_counts,
		"medical_role_counts": role_counts,
		"samples": rows[:20],
		"note": _(
			"Only notes with type “{0}” on visits typed Psychology / Psychologist. "
			"Sets clinical_note_type to “{1}” and medical_role to Psychologist when blank "
			"or still “Doctor”. diagnosis_flag is left unchanged (currently blank)."
		).format(SOURCE_NOTE_TYPE, TARGET_NOTE_TYPE),
	}


@frappe.whitelist()
def run_dpn_psychology_visit_fix() -> dict:
	_require_admin()
	_ensure_note_type()
	where, params = _candidate_sql()
	rows = frappe.db.sql(
		f"""
		SELECT cn.name, cn.medical_role
		FROM `tabClinical Note` cn
		INNER JOIN `tabPatient Visit` pv ON cn.reference_document = pv.name
		WHERE {where}
		ORDER BY cn.name
		""",
		params,
		as_dict=True,
	)

	updated = 0
	errors = 0
	sample_updated = []
	sample_errors = []

	for row in rows:
		try:
			updates = {"clinical_note_type": TARGET_NOTE_TYPE}
			role = (row.medical_role or "").strip()
			if not role or role.lower() in ("doctor", "gp doctor"):
				updates["medical_role"] = "Psychologist"
			frappe.db.set_value("Clinical Note", row.name, updates, update_modified=False)
			updated += 1
			if len(sample_updated) < 20:
				sample_updated.append({"name": row.name, **updates})
		except Exception as e:
			errors += 1
			if len(sample_errors) < 10:
				sample_errors.append({"name": row.name, "error": str(e)})
			frappe.log_error(frappe.get_traceback(), "last_clean_dpn_psychology_visit")

	frappe.db.commit()
	remaining = cint(preview_dpn_psychology_visit_fix().get("count") or 0)

	return {
		"ok": True,
		"updated": updated,
		"errors": errors,
		"remaining": remaining,
		"sample_updated": sample_updated,
		"sample_errors": sample_errors,
		"message": _(
			"Changed {0} note(s) from Doctor Progress Note to Psychologist Note "
			"(Psychology / Psychologist visits). Remaining: {1}. Errors: {2}."
		).format(updated, remaining, errors),
	}
