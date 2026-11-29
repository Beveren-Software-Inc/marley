"""Repair legacy OP PMO header dates that are older than their linked Patient Visit.

The first OP visit prescription import used the first medicine line's ``START_DATE`` for the
PMO header. A continuing medication can legitimately carry an old start date (for example a drug
started in 2020 and re-prescribed on a 2026 visit), but the PMO itself is the prescription
document of the linked visit. This cleanup aligns the submitted PMO header with that visit date.

Only clearly safe rows are touched:

* ``care_context = 'Patient Visit'``
* ``legacy = 1``
* ``patient_visit_prescription = 1`` and not a HIS prescription
* linked ``patient_encounter`` exists as a ``Patient Visit``
* PMO patient matches the linked visit patient
* ``posting_date`` or ``start_date`` is older than the visit ``encounter_date``
"""

from __future__ import annotations

from datetime import date

import frappe
from frappe.utils import cint, getdate

BATCH_SIZE = 200
SAMPLE_LIMIT = 25


def _planned_dates(
	posting_date: date | str | None,
	start_date: date | str | None,
	encounter_date: date | str | None,
) -> tuple[date | None, date | None]:
	"""Return the repaired header dates, or the existing values when no change is needed."""
	posting = getdate(posting_date) if posting_date else None
	start = getdate(start_date) if start_date else None
	encounter = getdate(encounter_date) if encounter_date else None
	if not encounter:
		return posting, start

	new_posting = encounter if (not posting or posting < encounter) else posting
	new_start = encounter if (not start or start < encounter) else start
	return new_posting, new_start


def _candidate_rows(patient: str | None = None) -> list[dict]:
	conditions = [
		"pmo.care_context = 'Patient Visit'",
		"IFNULL(pmo.legacy, 0) = 1",
		"IFNULL(pmo.patient_visit_prescription, 0) = 1",
		"IFNULL(pmo.patient_visit_prescription_his, 0) = 0",
		"pmo.docstatus != 2",
		"IFNULL(pmo.patient_encounter, '') != ''",
	]
	values: dict[str, str] = {}
	patient = (patient or "").strip()
	if patient:
		conditions.append("(pmo.patient = %(patient)s OR pv.patient = %(patient)s)")
		values["patient"] = patient

	return frappe.db.sql(
		f"""
		SELECT
			pmo.name,
			pmo.patient,
			pmo.patient_encounter,
			pmo.posting_date,
			pmo.start_date,
			pv.patient AS visit_patient,
			pv.encounter_date
		FROM `tabPatient Medication Order` pmo
		INNER JOIN `tabPatient Visit` pv
			ON pv.name = pmo.patient_encounter
		WHERE {' AND '.join(conditions)}
		ORDER BY pv.encounter_date, pmo.name
		""",
		values,
		as_dict=True,
	)


def _classify(patient: str | None = None) -> dict:
	rows = _candidate_rows(patient)
	safe: list[dict] = []
	held: list[dict] = []
	already_ok = 0

	for row in rows:
		encounter = getdate(row.get("encounter_date")) if row.get("encounter_date") else None
		if not encounter:
			held.append(
				{
					"name": row.get("name"),
					"reason": "missing encounter date",
				}
			)
			continue

		patient_no = (row.get("patient") or "").strip()
		visit_patient = (row.get("visit_patient") or "").strip()
		if patient_no and visit_patient and patient_no != visit_patient:
			held.append(
				{
					"name": row.get("name"),
					"patient": patient_no,
					"visit_patient": visit_patient,
					"reason": "patient mismatch",
				}
			)
			continue

		new_posting, new_start = _planned_dates(
			row.get("posting_date"), row.get("start_date"), encounter
		)
		if new_posting == row.get("posting_date") and new_start == row.get("start_date"):
			already_ok += 1
			continue

		safe.append(
			{
				"name": row.get("name"),
				"patient": patient_no or visit_patient,
				"patient_encounter": row.get("patient_encounter"),
				"old_posting_date": row.get("posting_date"),
				"old_start_date": row.get("start_date"),
				"encounter_date": encounter,
				"new_posting_date": new_posting,
				"new_start_date": new_start,
			}
		)

	return {
		"rows": rows,
		"safe": safe,
		"held": held,
		"already_ok": already_ok,
	}


@frappe.whitelist()
def preview_op_pmo_header_date_cleanup(patient: str | None = None) -> dict:
	frappe.only_for(("System Manager", "Healthcare Administrator"))
	plan = _classify(patient)
	safe = plan["safe"]
	held = plan["held"]
	return {
		"ok": True,
		"scope_patient": (patient or "").strip() or None,
		"scanned": len(plan["rows"]),
		"safe_to_fix": len(safe),
		"held_back": len(held),
		"already_ok": plan["already_ok"],
		"sample_repairs": [
			"{name}: {old_posting_date} / {old_start_date} -> {new_posting_date}".format(**row)
			for row in safe[:SAMPLE_LIMIT]
		],
		"sample_holds": [
			"{name}: {reason}".format(**row)
			for row in held[:SAMPLE_LIMIT]
		],
	}


@frappe.whitelist()
def run_op_pmo_header_date_cleanup(
	patient: str | None = None,
	limit: int | None = None,
	offset: int = 0,
) -> dict:
	frappe.only_for(("System Manager", "Healthcare Administrator"))
	plan = _classify(patient)
	safe = plan["safe"]
	held = plan["held"]
	offset = max(cint(offset), 0)
	limit_n = max(cint(limit), 0) if limit not in (None, "") else 0
	batch = safe[offset:]
	if limit_n:
		batch = batch[:limit_n]

	fixed: list[str] = []
	errors: list[dict] = []
	for i, row in enumerate(batch):
		try:
			frappe.db.set_value(
				"Patient Medication Order",
				row["name"],
				{
					"posting_date": row["new_posting_date"],
					"start_date": row["new_start_date"],
				},
				update_modified=False,
			)
			fixed.append(row["name"])
			if (i + 1) % BATCH_SIZE == 0:
				frappe.db.commit()
		except Exception as e:
			frappe.db.rollback()
			errors.append({"name": row["name"], "error": str(e)[:300]})
			frappe.log_error(title=f"OP PMO header date cleanup failed: {row['name']}")

	frappe.db.commit()
	return {
		"ok": True,
		"scope_patient": (patient or "").strip() or None,
		"safe_total": len(safe),
		"processed": len(batch),
		"fixed": len(fixed),
		"fixed_names_sample": fixed[:30],
		"held_back": len(held),
		"already_ok": plan["already_ok"],
		"error_count": len(errors),
		"errors": errors[:50],
		"next_offset": offset + len(batch),
		"done": (offset + len(batch)) >= len(safe),
	}
