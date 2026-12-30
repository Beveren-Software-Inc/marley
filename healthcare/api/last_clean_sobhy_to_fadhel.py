"""Last Clean: replace SOBHY ELHAROUNY as consultation doctor with Fadhel.

Oracle USR_NUM 249 is psychologist FADHEL (EMP_COD 332). Visits still linked to
practitioner 249 (or showing SOBHY / bare ``249`` as the name) need the
consultation doctor, name, department and title refreshed so the UI no longer
shows Sobhy (IT).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint

# Oracle login that was wrongly shown as Sobhy; real clinician is EMP 332.
SOURCE_PRACTITIONER = "249"
TARGET_PRACTITIONER = "332"
SOBHY_NAME_FRAGMENT = "SOBHY"


FADHEL_FULL_NAME = "FADHEL ABBAS KHALIFA ABDULLA ALESBOOL"


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _psychology_department() -> str | None:
	dept = frappe.db.get_value("Healthcare Practitioner", "341", "department") or "Psychology - SPH"
	if dept and frappe.db.exists("Medical Department", dept):
		return dept
	return None


def _ensure_fadhel_practitioner() -> None:
	"""Ensure EMP 332 Fadhel exists — no manual master edit required on go-live."""
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		TARGET_PRACTITIONER,
		["name", "practitioner_name", "designation", "department"],
		as_dict=True,
	)
	if row and "FADHEL" in (row.practitioner_name or "").upper():
		updates = {}
		if (row.designation or "") != "Psychologist":
			updates["designation"] = "Psychologist"
		dept = _psychology_department()
		if dept and (row.department or "") != dept:
			updates["department"] = dept
		if updates:
			frappe.db.set_value("Healthcare Practitioner", TARGET_PRACTITIONER, updates, update_modified=False)
		return

	if row:
		# 332 exists but is the wrong person — do not overwrite; prefer an existing Fadhel HP.
		existing = frappe.db.get_value(
			"Healthcare Practitioner",
			{"practitioner_name": ["like", "%FADHEL%ALESBOOL%"]},
			"name",
		)
		if existing:
			return
		frappe.db.set_value(
			"Healthcare Practitioner",
			TARGET_PRACTITIONER,
			{
				"practitioner_name": FADHEL_FULL_NAME,
				"designation": "Psychologist",
				**({"department": _psychology_department()} if _psychology_department() else {}),
			},
			update_modified=False,
		)
		return

	doc = frappe.new_doc("Healthcare Practitioner")
	doc.practitioner_name = FADHEL_FULL_NAME
	doc.designation = "Psychologist"
	dept = _psychology_department()
	if dept:
		doc.department = dept
	doc.status = "Active"
	if frappe.get_meta("Healthcare Practitioner").has_field("doctors_id"):
		doc.doctors_id = TARGET_PRACTITIONER
	doc.insert(ignore_permissions=True)
	if doc.name != TARGET_PRACTITIONER:
		frappe.rename_doc("Healthcare Practitioner", doc.name, TARGET_PRACTITIONER, force=True, merge=False)


def _target_practitioner() -> dict:
	_ensure_fadhel_practitioner()
	# Prefer canonical 332; fall back to any Fadhel Alesbool HP.
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		TARGET_PRACTITIONER,
		["name", "practitioner_name", "department", "designation", "status"],
		as_dict=True,
	)
	if row and "FADHEL" in (row.practitioner_name or "").upper():
		return row
	alt = frappe.db.get_value(
		"Healthcare Practitioner",
		{"practitioner_name": ["like", "%FADHEL%ALESBOOL%"]},
		["name", "practitioner_name", "department", "designation", "status"],
		as_dict=True,
	)
	if alt:
		return alt
	frappe.throw(_("Could not create or find psychologist Fadhel (EMP {0}).").format(TARGET_PRACTITIONER))


def _candidate_filters_sql() -> tuple[str, tuple]:
	"""Visits that still show Sobhy / bare 249 / wrong name for Oracle doctor 249."""
	return (
		"""
		(
			practitioner = %s
			OR UPPER(IFNULL(practitioner_name, '')) LIKE %s
			OR UPPER(IFNULL(title, '')) LIKE %s
		)
		AND IFNULL(docstatus, 0) < 2
		""",
		(SOURCE_PRACTITIONER, f"%{SOBHY_NAME_FRAGMENT}%", f"%{SOBHY_NAME_FRAGMENT}%"),
	)


def _build_title(patient_name: str | None, patient: str | None, practitioner_name: str) -> str:
	left = (patient_name or patient or "").strip() or "?"
	right = (practitioner_name or "").strip() or TARGET_PRACTITIONER
	return _("{0} with {1}").format(left, right)


@frappe.whitelist()
def preview_sobhy_to_fadhel_visit_fix() -> dict:
	"""Counts and samples for Healthcare Settings → Last Clean."""
	_require_admin()
	target = _target_practitioner()
	where, params = _candidate_filters_sql()
	total = cint(frappe.db.sql(f"SELECT COUNT(*) FROM `tabPatient Visit` WHERE {where}", params)[0][0])
	already_ok = cint(
		frappe.db.sql(
			f"""
			SELECT COUNT(*) FROM `tabPatient Visit`
			WHERE {where}
				AND practitioner = %s
				AND practitioner_name = %s
				AND IFNULL(title, '') LIKE %s
			""",
			params + (TARGET_PRACTITIONER, target.practitioner_name, f"%{target.practitioner_name}%"),
		)[0][0]
	)
	needs_update = total - already_ok
	samples = frappe.db.sql(
		f"""
		SELECT name, practitioner, practitioner_name, title, patient, patient_name, visit_type
		FROM `tabPatient Visit`
		WHERE {where}
		ORDER BY modified DESC
		LIMIT 15
		""",
		params,
		as_dict=True,
	)
	psych_notes_on_candidates = cint(
		frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabClinical Note` cn
			INNER JOIN `tabPatient Visit` pv
				ON cn.reference_doctype = 'Patient Visit' AND cn.reference_document = pv.name
			WHERE IFNULL(pv.docstatus, 0) < 2
				AND (
					pv.practitioner = %s
					OR UPPER(IFNULL(pv.practitioner_name, '')) LIKE %s
					OR UPPER(IFNULL(pv.title, '')) LIKE %s
				)
				AND (
					cn.clinical_note_type LIKE '%%Psych%%'
					OR cn.diagnosis_flag IN ('2', 'PSY')
				)
			""",
			params,
		)[0][0]
	)

	return {
		"source_practitioner": SOURCE_PRACTITIONER,
		"target_practitioner": TARGET_PRACTITIONER,
		"target_name": target.practitioner_name,
		"target_designation": target.designation,
		"target_department": target.department,
		"candidate_visits": total,
		"already_displaying_fadhel": already_ok,
		"needs_update": needs_update,
		"psych_notes_on_candidate_visits": psych_notes_on_candidates,
		"samples": samples,
		"note": _(
			"Sets Consultation Doctor to {0} ({1}), refreshes Consultation Doctor's Name, "
			"Department and Title (“Patient with Fadhel…”). Does not change Clinical Notes."
		).format(TARGET_PRACTITIONER, target.practitioner_name),
	}


@frappe.whitelist()
def run_sobhy_to_fadhel_visit_fix() -> dict:
	"""Apply Sobhy → Fadhel consultation doctor display fix on matching visits."""
	_require_admin()
	target = _target_practitioner()
	target_name = target.name  # may be 332 or another Fadhel HP
	where, params = _candidate_filters_sql()
	rows = frappe.db.sql(
		f"""
		SELECT name, practitioner, practitioner_name, title, patient, patient_name,
			medical_department, old_visit_doctor
		FROM `tabPatient Visit`
		WHERE {where}
		ORDER BY name
		""",
		params,
		as_dict=True,
	)

	updated = 0
	notes_updated = 0
	skipped = 0
	errors = 0
	sample_updated = []
	sample_errors = []

	for row in rows:
		new_title = _build_title(row.patient_name, row.patient, target.practitioner_name)
		already = (
			row.practitioner == target_name
			and (row.practitioner_name or "") == target.practitioner_name
			and (row.title or "") == new_title
			and (row.medical_department or "") == (target.department or row.medical_department or "")
		)
		if already:
			skipped += 1
			continue
		try:
			updates = {
				"practitioner": target_name,
				"practitioner_name": target.practitioner_name,
				"title": new_title,
			}
			if target.department:
				updates["medical_department"] = target.department
			# Keep Oracle login on old_visit_doctor when blank
			if not (row.old_visit_doctor or "").strip():
				updates["old_visit_doctor"] = SOURCE_PRACTITIONER
			elif (row.old_visit_doctor or "").strip() == SOURCE_PRACTITIONER:
				pass

			frappe.db.set_value("Patient Visit", row.name, updates, update_modified=False)
			updated += 1
			if len(sample_updated) < 20:
				sample_updated.append(
					{
						"name": row.name,
						"from_practitioner": row.practitioner,
						"from_name": row.practitioner_name,
						"from_title": row.title,
						"to_practitioner": target_name,
						"to_name": target.practitioner_name,
						"to_title": new_title,
					}
				)
		except Exception as e:
			errors += 1
			if len(sample_errors) < 10:
				sample_errors.append({"name": row.name, "error": str(e)})
			frappe.log_error(frappe.get_traceback(), "last_clean_sobhy_to_fadhel")

	# Notes that still point at 249 (or any visit we remapped from Sobhy label)
	note_names = frappe.db.sql(
		"""
		SELECT name FROM `tabClinical Note`
		WHERE practitioner = %s AND IFNULL(docstatus, 0) < 2
		""",
		(SOURCE_PRACTITIONER,),
		pluck="name",
	)
	for note_name in note_names or []:
		try:
			frappe.db.set_value(
				"Clinical Note", note_name, "practitioner", target_name, update_modified=False
			)
			notes_updated += 1
		except Exception as e:
			errors += 1
			if len(sample_errors) < 15:
				sample_errors.append({"name": note_name, "error": str(e)})

	frappe.db.commit()

	# Post-check: psych notes still on visits that look like Sobhy
	remaining_sobhy_name = cint(
		frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabPatient Visit`
			WHERE IFNULL(docstatus,0) < 2
				AND (
					UPPER(IFNULL(practitioner_name,'')) LIKE %s
					OR UPPER(IFNULL(title,'')) LIKE %s
				)
			""",
			(f"%{SOBHY_NAME_FRAGMENT}%", f"%{SOBHY_NAME_FRAGMENT}%"),
		)[0][0]
	)
	psych_on_249 = cint(
		frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabClinical Note` cn
			INNER JOIN `tabPatient Visit` pv
				ON cn.reference_doctype='Patient Visit' AND cn.reference_document=pv.name
			WHERE pv.practitioner=%s
				AND (cn.clinical_note_type LIKE '%%Psych%%' OR cn.diagnosis_flag IN ('2','PSY'))
			""",
			(SOURCE_PRACTITIONER,),
		)[0][0]
	)
	psych_on_332 = cint(
		frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabClinical Note` cn
			INNER JOIN `tabPatient Visit` pv
				ON cn.reference_doctype='Patient Visit' AND cn.reference_document=pv.name
			WHERE pv.practitioner=%s
				AND (cn.clinical_note_type LIKE '%%Psych%%' OR cn.diagnosis_flag IN ('2','PSY'))
			""",
			(target_name,),
		)[0][0]
	)

	return {
		"ok": True,
		"updated": updated,
		"notes_updated": notes_updated,
		"skipped_already_ok": skipped,
		"errors": errors,
		"target_practitioner": target_name,
		"target_name": target.practitioner_name,
		"sample_updated": sample_updated,
		"sample_errors": sample_errors,
		"remaining_visits_with_sobhy_in_name_or_title": remaining_sobhy_name,
		"psych_notes_still_on_practitioner_249": psych_on_249,
		"psych_notes_on_practitioner_332": psych_on_332,
		"message": _(
			"Updated {0} visit(s) and {1} note(s) to consultation doctor {2} ({3}). "
			"Skipped {4} already correct. Errors: {5}. "
			"Psych notes on visits still under 249: {6}; under Fadhel: {7}."
		).format(
			updated,
			notes_updated,
			target_name,
			target.practitioner_name,
			skipped,
			errors,
			psych_on_249,
			psych_on_332,
		),
	}
