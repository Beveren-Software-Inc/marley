"""Last Clean: remap remaining non-medical consultation doctors to psychologists.

Same pattern as Sobhy→Fadhel: Oracle USR_NUM was stored as Healthcare Practitioner,
but the real clinician is EMP_COD / the Oracle User display name.

Residual psych-notes-on-non-medical break down to three USR_NUMs:
  189 Receptionist → Oracle FATIMA ABDELSAME (EMP 248, no HP 248) → HP 113 by name
  138 Driver/Cleaner → Oracle FATEMA OSAMA… (EMP 174) → HP 174 (created)
  257 Cleaner Supervisor → Oracle RINOOZA (EMP 341) → HP 341

Also rewrites Clinical Note.practitioner when it still points at the old USR_NUM.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint

# source USR_NUM practitioner on visit → target Healthcare Practitioner
SAFE_REMAPS: tuple[tuple[str, str, str], ...] = (
	("257", "341", "RINOOZA → FATHIMA RINOOZA (Psychologist)"),
	("189", "113", "FATIMA ABDELSAME (USR 189) → FATMA ABDELSAMIE HP 113"),
	("138", "174", "JAHED / USR 138 → FATEMA OSAMA SALMAN MAJED ALDALLAL HP 174"),
)

BLOCKED_SOURCES: tuple[tuple[str, str], ...] = ()

NON_MEDICAL_DESIGNATIONS = (
	"it",
	"driver and cleaner",
	"security",
	"receptionist",
	"cleaner supervisor",
	"cleaner",
	"nurse",
	"lab technician",
	"administrative assistant",
	"pharmacist",
)


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _build_title(patient_name: str | None, patient: str | None, practitioner_name: str) -> str:
	left = (patient_name or patient or "").strip() or "?"
	right = (practitioner_name or "").strip()
	return _("{0} with {1}").format(left, right)


def _psychology_department() -> str | None:
	dept = frappe.db.get_value("Healthcare Practitioner", "341", "department") or "Psychology - SPH"
	if dept and frappe.db.exists("Medical Department", dept):
		return dept
	return None


def _ensure_practitioner(name: str, practitioner_name: str, designation: str = "Psychologist") -> None:
	"""Create or correct a psychologist master so go-live is click-only."""
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		name,
		["name", "practitioner_name", "designation", "department"],
		as_dict=True,
	)
	dept = _psychology_department()
	if row:
		updates = {}
		# Only overwrite name when blank or clearly a numeric placeholder
		current = (row.practitioner_name or "").strip()
		if not current or current == name:
			updates["practitioner_name"] = practitioner_name
		elif practitioner_name.upper() not in current.upper() and current.upper() not in practitioner_name.upper():
			# Keep existing real name if it already looks like the target person
			if any(part in current.upper() for part in practitioner_name.upper().split()[:2]):
				pass
			else:
				updates["practitioner_name"] = practitioner_name
		if designation and (row.designation or "") != designation:
			# Don't demote a real clinical designation to blank; do set Psychologist when empty/non-clinical
			if not row.designation or row.designation.lower() in (
				"driver and cleaner",
				"cleaner",
				"cleaner supervisor",
				"receptionist",
				"it",
				"security",
				"nurse",
			):
				updates["designation"] = designation
		if dept and not row.department:
			updates["department"] = dept
		if updates:
			frappe.db.set_value("Healthcare Practitioner", name, updates, update_modified=False)
		return

	doc = frappe.new_doc("Healthcare Practitioner")
	doc.practitioner_name = practitioner_name
	doc.designation = designation
	if dept:
		doc.department = dept
	doc.status = "Active"
	if frappe.get_meta("Healthcare Practitioner").has_field("doctors_id"):
		doc.doctors_id = name
	doc.insert(ignore_permissions=True)
	if doc.name != name:
		frappe.rename_doc("Healthcare Practitioner", doc.name, name, force=True, merge=False)


def _ensure_all_remap_targets() -> None:
	_ensure_practitioner("174", "FATEMA OSAMA SALMAN MAJED ALDALLAL")
	_ensure_practitioner("341", "FATHIMA RINOOZA MOHAMED SAHABDEEN")
	_ensure_practitioner("113", "FATMA ABDELSAMIE....")


def _target_row(practitioner: str) -> dict:
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		practitioner,
		["name", "practitioner_name", "department", "designation", "status"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Healthcare Practitioner {0} not found.").format(practitioner))
	return row


@frappe.whitelist()
def preview_nonmedical_psych_remap() -> dict:
	"""Explain remaining ~333 and what the button will / will not fix."""
	_require_admin()
	_ensure_all_remap_targets()
	frappe.db.commit()

	remaining = frappe.db.sql(
		"""
		SELECT pv.practitioner, hp.practitioner_name, hp.designation,
			COUNT(*) AS note_count, COUNT(DISTINCT pv.name) AS visit_count
		FROM `tabClinical Note` cn
		INNER JOIN `tabPatient Visit` pv
			ON cn.reference_doctype = 'Patient Visit' AND cn.reference_document = pv.name
		INNER JOIN `tabHealthcare Practitioner` hp ON hp.name = pv.practitioner
		WHERE (
			cn.clinical_note_type LIKE '%%Psych%%'
			OR cn.diagnosis_flag IN ('2', 'PSY')
		)
			AND LOWER(IFNULL(hp.designation, '')) IN %(desigs)s
		GROUP BY pv.practitioner, hp.practitioner_name, hp.designation
		ORDER BY note_count DESC
		""",
		{"desigs": NON_MEDICAL_DESIGNATIONS},
		as_dict=True,
	)

	plans = []
	for source, target, label in SAFE_REMAPS:
		tgt = _target_row(target)
		visit_count = cint(frappe.db.count("Patient Visit", {"practitioner": source}))
		note_count = cint(
			frappe.db.sql(
				"""
				SELECT COUNT(*) FROM `tabClinical Note` cn
				INNER JOIN `tabPatient Visit` pv
					ON cn.reference_doctype='Patient Visit' AND cn.reference_document=pv.name
				WHERE pv.practitioner=%s
					AND (cn.clinical_note_type LIKE '%%Psych%%' OR cn.diagnosis_flag IN ('2','PSY'))
				""",
				(source,),
			)[0][0]
		)
		ou = frappe.db.get_value(
			"Oracle User",
			{"user_num": cint(source)},
			["display_name", "user_group", "employee_code"],
			as_dict=True,
		)
		plans.append(
			{
				"source": source,
				"source_hp_name": frappe.db.get_value("Healthcare Practitioner", source, "practitioner_name"),
				"source_designation": frappe.db.get_value("Healthcare Practitioner", source, "designation"),
				"oracle_user": ou,
				"target": target,
				"target_name": tgt.practitioner_name,
				"target_designation": tgt.designation,
				"target_department": tgt.department,
				"label": label,
				"visits": visit_count,
				"psych_notes": note_count,
				"action": "remap",
			}
		)

	blocked = []
	for source, reason in BLOCKED_SOURCES:
		ou = frappe.db.get_value(
			"Oracle User",
			{"user_num": cint(source)},
			["display_name", "user_group", "employee_code"],
			as_dict=True,
		)
		blocked.append(
			{
				"source": source,
				"source_hp_name": frappe.db.get_value("Healthcare Practitioner", source, "practitioner_name"),
				"oracle_user": ou,
				"visits": cint(frappe.db.count("Patient Visit", {"practitioner": source})),
				"psych_notes": cint(
					frappe.db.sql(
						"""
						SELECT COUNT(*) FROM `tabClinical Note` cn
						INNER JOIN `tabPatient Visit` pv
							ON cn.reference_doctype='Patient Visit' AND cn.reference_document=pv.name
						WHERE pv.practitioner=%s
							AND (cn.clinical_note_type LIKE '%%Psych%%' OR cn.diagnosis_flag IN ('2','PSY'))
						""",
						(source,),
					)[0][0]
				),
				"reason": reason,
				"action": "blocked",
			}
		)

	return {
		"remaining_breakdown": remaining,
		"remaining_total_notes": sum(cint(r.note_count) for r in remaining),
		"plans": plans,
		"blocked": blocked,
		"will_update_visits": sum(cint(p["visits"]) for p in plans),
		"will_cover_psych_notes": sum(cint(p["psych_notes"]) for p in plans),
		"note": _(
			"Same fix as Sobhy→Fadhel: update Consultation Doctor, Name, Department and Title, "
			"and Clinical Note.practitioner. Missing psychologist masters are created automatically."
		),
	}


@frappe.whitelist()
def run_nonmedical_psych_remap() -> dict:
	"""Apply SAFE_REMAPS: visits + Clinical Note.practitioner."""
	_require_admin()
	_ensure_all_remap_targets()
	frappe.db.commit()
	updated = 0
	notes_updated = 0
	skipped = 0
	errors = 0
	by_source: dict[str, int] = {}
	sample_updated = []
	sample_errors = []

	for source, target, _label in SAFE_REMAPS:
		tgt = _target_row(target)
		rows = frappe.db.sql(
			"""
			SELECT name, practitioner, practitioner_name, title, patient, patient_name,
				medical_department, old_visit_doctor
			FROM `tabPatient Visit`
			WHERE practitioner = %s AND IFNULL(docstatus, 0) < 2
			ORDER BY name
			""",
			(source,),
			as_dict=True,
		)
		by_source[source] = 0
		for row in rows:
			new_title = _build_title(row.patient_name, row.patient, tgt.practitioner_name)
			if (
				row.practitioner == target
				and (row.practitioner_name or "") == tgt.practitioner_name
				and (row.title or "") == new_title
			):
				skipped += 1
				continue
			try:
				updates = {
					"practitioner": target,
					"practitioner_name": tgt.practitioner_name,
					"title": new_title,
				}
				if tgt.department:
					updates["medical_department"] = tgt.department
				if not (row.old_visit_doctor or "").strip():
					updates["old_visit_doctor"] = source
				frappe.db.set_value("Patient Visit", row.name, updates, update_modified=False)
				updated += 1
				by_source[source] = by_source.get(source, 0) + 1
				if len(sample_updated) < 25:
					sample_updated.append(
						{
							"name": row.name,
							"from": source,
							"from_name": row.practitioner_name,
							"to": target,
							"to_name": tgt.practitioner_name,
							"to_title": new_title,
						}
					)
			except Exception as e:
				errors += 1
				if len(sample_errors) < 10:
					sample_errors.append({"name": row.name, "error": str(e)})
				frappe.log_error(frappe.get_traceback(), "last_clean_nonmedical_psych_remap")

		# Move notes that still name the old USR_NUM as practitioner
		note_names = frappe.db.sql(
			"""
			SELECT name FROM `tabClinical Note`
			WHERE practitioner = %s AND IFNULL(docstatus, 0) < 2
			""",
			(source,),
			pluck="name",
		)
		for note_name in note_names or []:
			try:
				frappe.db.set_value(
					"Clinical Note",
					note_name,
					"practitioner",
					target,
					update_modified=False,
				)
				notes_updated += 1
			except Exception as e:
				errors += 1
				if len(sample_errors) < 15:
					sample_errors.append({"name": note_name, "error": str(e)})
				frappe.log_error(frappe.get_traceback(), "last_clean_nonmedical_psych_remap_note")

	frappe.db.commit()

	# Residual non-medical psych notes after remap
	remaining = cint(
		frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabClinical Note` cn
			INNER JOIN `tabPatient Visit` pv
				ON cn.reference_doctype='Patient Visit' AND cn.reference_document=pv.name
			INNER JOIN `tabHealthcare Practitioner` hp ON hp.name=pv.practitioner
			WHERE (cn.clinical_note_type LIKE '%%Psych%%' OR cn.diagnosis_flag IN ('2','PSY'))
				AND LOWER(IFNULL(hp.designation,'')) IN %(desigs)s
			""",
			{"desigs": NON_MEDICAL_DESIGNATIONS},
		)[0][0]
	)

	return {
		"ok": True,
		"updated": updated,
		"notes_updated": notes_updated,
		"skipped_already_ok": skipped,
		"errors": errors,
		"by_source": by_source,
		"sample_updated": sample_updated,
		"sample_errors": sample_errors,
		"remaining_nonmedical_psych_notes": remaining,
		"message": _(
			"Updated {0} visit(s) and {1} note practitioner(s). Skipped {2}. Errors: {3}. "
			"Remaining psych notes still on non-medical visit doctors: {4}."
		).format(updated, notes_updated, skipped, errors, remaining),
	}
