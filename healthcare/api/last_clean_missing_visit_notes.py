# Copyright (c) 2026, Healthcare and contributors
# For license information, please see license.txt
"""Last Clean: create Clinical Notes for clinical Patient Visits that have none.

Legacy migration skipped blank Oracle notes, so many Patient Visits have no
linked Clinical Note. Every clinical visit must have a note (even empty).

Source text = Patient Visit.encounter_comment (Review Details), blank allowed.
Default type = Doctor Progress Note.
Psychologist Note when:
  • visit_type is Psychology / Psychologist, or
  • legacy old_visit_type_ is 7 (Oracle psychology visit type), or
  • visit practitioner / cr_id resolves to a psychologist.

Skips non-clinical visit types — Pharmacy, Medical Report, Payment Only,
Discharge and Daily Auto Visits — matched by Patient Visit Type link/label and by
legacy Oracle ``old_visit_type_`` code (5 Medical Report, 6 Pharmacy, 9 Payment
Only, 10 Discharge, 11 Daily Auto Visit). Legacy visits usually have an empty
``visit_type`` and only the code, so the code filter is what keeps them out.
Rejected in SQL (never selected) *and* re-checked per visit.
Never creates a second note for a visit that already has any linked note
(Patient Visit ref or VISIT_00_01_HISTORY key match).
"""

from __future__ import annotations

import re
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from healthcare.api.clinical_note import _get_or_create_clinical_note_type
from healthcare.api.daily_patient_visit import DAILY_AUTO_VISIT_TYPE
from healthcare.api.op_notes_section_cleanup import NOTE_TYPE_TO_MEDICAL_ROLE
from healthcare.api.patient_visit_encounter_comment_clinical_note import (
	_note_html,
	_posting_datetime_from_visit,
	_resolve_medical_role,
	_username_from_visit,
)
from healthcare.api.patient_visit_type_legacy import (
	_clean_legacy_code,
	resolve_visit_type_label,
)
from healthcare.healthcare.doctype.clinical_note.clinical_note import assign_clinical_note_trans_no

JOB = "missing_visit_notes_backfill"
PREVIEW_JOB = "missing_visit_notes_preview"
BATCH = 200
DOCTOR_PROGRESS_NOTE_TYPE = "Doctor Progress Note"
PSYCHOLOGIST_NOTE_TYPE = "Psychologist Note"
PSYCH_VISIT_TYPE_LABELS = frozenset({"psychology", "psychologist"})
PSYCH_LEGACY_CODES = frozenset({"7"})
EXCLUDED_VISIT_TYPE_LABELS = frozenset(
	{
		"pharmacy",
		"pharmacy visit",
		"medical report",
		"medical report visit",
		"daily auto visit",
		"daily auto visits",
		"auto visit",
		"payment",
		"payment only",
		"payment note",
		"payment notes",
		"payment visit",
		"discharge",
		"discharge visit",
		"discharge visits",
	}
)
# Oracle VISIT_TYPE_NUM values that never get a Clinical Note.
# 5 Medical Report, 6 Pharmacy, 9 Payment Only, 10 Discharge, 11 Daily Auto Visit.
EXCLUDED_VISIT_TYPE_LEGACY_CODES = frozenset({"5", "6", "9", "10", "11"})


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _names_cache_key(job: str = JOB) -> str:
	return f"healthcare:data_migration:{job}:names"


def _names_patient_cache_key(job: str = JOB) -> str:
	return f"healthcare:data_migration:{job}:names_patient"


def _preview_result_cache_key() -> str:
	return f"healthcare:data_migration:{PREVIEW_JOB}:result"


def _normalize_label(value: str | None) -> str:
	return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def _visit_type_maps() -> tuple[dict[str, str], dict[str, str]]:
	"""name→label and legacy_code→name, loaded once (not per visit)."""
	cache = frappe.flags.setdefault("_missing_visit_notes_type_maps", {})
	if cache.get("ready"):
		return cache["labels"], cache["legacy"]
	labels: dict[str, str] = {}
	legacy: dict[str, str] = {}
	for row in frappe.get_all(
		"Patient Visit Type",
		fields=["name", "visit_type", "legacy_code"],
		limit_page_length=0,
	):
		name = (row.name or "").strip()
		if not name:
			continue
		labels[name] = (row.visit_type or name).strip()
		code = _clean_legacy_code(row.legacy_code)
		if code and code not in legacy:
			legacy[code] = name
	cache["labels"] = labels
	cache["legacy"] = legacy
	cache["ready"] = True
	return labels, legacy


def _excluded_visit_type_names() -> list[str]:
	"""Patient Visit Type link names to skip in SQL.

	Pharmacy / Medical Report / Payment Only / Discharge / Daily Auto Visit.
	"""
	cache = frappe.flags.setdefault("_missing_visit_notes_type_maps", {})
	if cache.get("excluded_names") is not None:
		return cache["excluded_names"]
	labels, _legacy = _visit_type_maps()
	names = {DAILY_AUTO_VISIT_TYPE}
	for name, label in labels.items():
		if _normalize_label(name) in EXCLUDED_VISIT_TYPE_LABELS:
			names.add(name)
		if _normalize_label(label) in EXCLUDED_VISIT_TYPE_LABELS:
			names.add(name)
	# Also exclude when visit_type text itself was stored without a master link.
	for label in EXCLUDED_VISIT_TYPE_LABELS:
		names.add(label)
		# Title-ish variants used as link names
		names.add(" ".join(part.capitalize() for part in label.split()))
	out = sorted(n for n in names if n)
	cache["excluded_names"] = out
	return out


def _excluded_visit_type_legacy_codes() -> list[str]:
	"""Legacy ``old_visit_type_`` codes to skip in SQL.

	Most imported visits have no ``visit_type`` link at all, only the Oracle
	number, so the label/link filter alone lets them through.
	"""
	cache = frappe.flags.setdefault("_missing_visit_notes_type_maps", {})
	if cache.get("excluded_codes") is not None:
		return cache["excluded_codes"]
	labels, legacy = _visit_type_maps()
	codes = set(EXCLUDED_VISIT_TYPE_LEGACY_CODES)
	for code, name in legacy.items():
		label = labels.get(name) or name
		if _normalize_label(label) in EXCLUDED_VISIT_TYPE_LABELS:
			codes.add(code)
	out = sorted(c for c in codes if c)
	cache["excluded_codes"] = out
	return out


def _excluded_visit_type_sql() -> tuple[str, list[Any]]:
	"""WHERE fragment + params that drop non-clinical visit types.

	Three guards so SQL selection and the per-visit guard agree (a mismatch makes
	the batch skip a visit it will re-select forever):
	  • visit_type link name (``Patient Visit Type``)
	  • visit_type free text — lower/trimmed, commas stripped ("Medical Report,")
	  • legacy ``old_visit_type_`` Oracle code (decimal suffix tolerated)
	"""
	names = _excluded_visit_type_names()
	codes = _excluded_visit_type_legacy_codes()
	labels = sorted(EXCLUDED_VISIT_TYPE_LABELS)
	name_ph = ", ".join(["%s"] * len(names)) if names else "%s"
	label_ph = ", ".join(["%s"] * len(labels)) if labels else "%s"
	code_ph = ", ".join(["%s"] * len(codes)) if codes else "%s"
	fragment = (
		f"  AND IFNULL(pv.visit_type, '') NOT IN ({name_ph})\n"
		"  AND REPLACE(LOWER(TRIM(IFNULL(pv.visit_type, ''))), ',', '')"
		f" NOT IN ({label_ph})\n"
		"  AND SUBSTRING_INDEX(IFNULL(pv.old_visit_type_, ''), '.', 1)"
		f" NOT IN ({code_ph})\n"
	)
	params: list[Any] = [
		*(names or [DAILY_AUTO_VISIT_TYPE]),
		*(labels or ["\x00"]),
		*(codes or ["0"]),
	]
	return fragment, params


def _visit_type_label(visit: dict) -> str:
	labels, legacy = _visit_type_maps()
	link = (visit.get("visit_type") or "").strip()
	if not link and visit.get("old_visit_type_"):
		link = legacy.get(_clean_legacy_code(visit.get("old_visit_type_"))) or ""
	if link and link in labels:
		return labels[link]
	if link:
		return resolve_visit_type_label(link) or link
	return (visit.get("visit_type") or "").strip()


def _is_excluded_visit_type(visit: dict) -> bool:
	visit_type = (visit.get("visit_type") or "").strip()
	if visit_type == DAILY_AUTO_VISIT_TYPE:
		return True
	legacy_code = _clean_legacy_code(visit.get("old_visit_type_"))
	if legacy_code and legacy_code in set(_excluded_visit_type_legacy_codes()):
		return True
	excluded = set(_excluded_visit_type_names())
	if visit_type in excluded:
		return True
	label = _normalize_label(_visit_type_label(visit))
	if label in EXCLUDED_VISIT_TYPE_LABELS:
		return True
	if _normalize_label(visit_type) in EXCLUDED_VISIT_TYPE_LABELS:
		return True
	return False


def _is_psychology_visit(visit: dict) -> bool:
	legacy_code = _clean_legacy_code(visit.get("old_visit_type_"))
	if legacy_code in PSYCH_LEGACY_CODES:
		return True
	label = _normalize_label(_visit_type_label(visit))
	if label in PSYCH_VISIT_TYPE_LABELS:
		return True
	if _normalize_label(visit.get("visit_type")) in PSYCH_VISIT_TYPE_LABELS:
		return True
	return False


def _clean_cr_id(value) -> str:
	text = str(value or "").strip()
	if not text:
		return ""
	if text.isdigit() or re.fullmatch(r"\d+(?:\.0+)?", text):
		digits = text.split(".", 1)[0].lstrip("0")
		return digits or "0"
	return text


def _practitioner_is_psychologist(practitioner: str | None, cr_id: str | None = None) -> bool:
	"""True when the visit doctor / CR ID belongs to a psychologist master."""
	candidates = []
	for raw in (practitioner, cr_id):
		code = (raw or "").strip()
		if code and code not in candidates:
			candidates.append(code)
	if not candidates:
		return False

	for name in candidates:
		row = frappe.db.get_value(
			"Healthcare Practitioner",
			name,
			["medical_role", "designation", "department"],
			as_dict=True,
		)
		if not row:
			continue
		for field in (row.medical_role, row.designation, row.department):
			text = (field or "").strip().lower()
			if text and "psych" in text:
				return True
	return False


def _resolve_note_type(visit: dict, cr_id: str | None = None) -> str:
	practitioner = (visit.get("practitioner") or "").strip() or None
	if _is_psychology_visit(visit) or _practitioner_is_psychologist(practitioner, cr_id):
		return PSYCHOLOGIST_NOTE_TYPE
	return DOCTOR_PROGRESS_NOTE_TYPE


def _medical_role_for_note_type(note_type: str, practitioner: str | None) -> str:
	preferred = NOTE_TYPE_TO_MEDICAL_ROLE.get(note_type)
	if preferred and frappe.db.exists("Medical Role", preferred):
		return preferred
	if preferred:
		return preferred
	return _resolve_medical_role(practitioner)


def _visit_has_linked_note(visit: dict) -> bool:
	"""Any Clinical Note already belonging to this visit (any type / empty ok)."""
	patient = (visit.get("patient") or "").strip()
	visit_name = (visit.get("name") or "").strip()
	if not patient or not visit_name:
		return True  # unsafe — skip create

	keys = {visit_name}
	for field in ("old_trans_num", "case_no"):
		val = str(visit.get(field) or "").strip()
		if val:
			keys.add(val)
	key_list = list(keys)
	placeholders = ", ".join(["%s"] * len(key_list))

	exists = frappe.db.sql(
		f"""
		SELECT 1
		FROM `tabClinical Note` cn
		WHERE cn.docstatus != 2
		  AND cn.patient = %s
		  AND (
			(cn.reference_doc = 'Patient Visit' AND cn.reference_name IN ({placeholders}))
			OR (cn.reference_doctype = 'Patient Visit' AND cn.reference_document IN ({placeholders}))
			OR (
				cn.reference_doctype = 'VISIT_00_01_HISTORY'
				AND SUBSTRING_INDEX(cn.reference_document, '-', 1) IN ({placeholders})
			)
			OR (
				cn.reference_doc = 'VISIT_00_01_HISTORY'
				AND SUBSTRING_INDEX(cn.reference_name, '-', 1) IN ({placeholders})
			)
		  )
		LIMIT 1
		""",
		(patient, *key_list, *key_list, *key_list, *key_list),
	)
	return bool(exists)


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


def _rebuild_noted_visits_temp_table() -> None:
	"""Rebuild session temp table of visit ids that already have a linked Clinical Note.

	MariaDB treats CREATE TEMPORARY TABLE as an implicit commit. Frappe refuses that
	DDL while ``transaction_writes > 0`` (e.g. after a prior INSERT into the same
	temp table in this RQ job). Commit first so count → create batches can re-run.
	"""
	if getattr(frappe.db, "transaction_writes", 0):
		frappe.db.commit()

	frappe.db.sql(
		"""
		CREATE TEMPORARY TABLE IF NOT EXISTS `tmp_hc_noted_visits` (
			visit_id varchar(140) PRIMARY KEY
		) ENGINE=InnoDB
		"""
	)
	frappe.db.sql("DELETE FROM `tmp_hc_noted_visits`")
	frappe.db.sql(
		"""
		INSERT IGNORE INTO `tmp_hc_noted_visits` (visit_id)
		SELECT cn.reference_name
		FROM `tabClinical Note` cn
		WHERE cn.docstatus != 2
		  AND cn.reference_doc = 'Patient Visit'
		  AND IFNULL(cn.reference_name, '') != ''
		"""
	)
	frappe.db.sql(
		"""
		INSERT IGNORE INTO `tmp_hc_noted_visits` (visit_id)
		SELECT cn.reference_document
		FROM `tabClinical Note` cn
		WHERE cn.docstatus != 2
		  AND cn.reference_doctype = 'Patient Visit'
		  AND IFNULL(cn.reference_document, '') != ''
		"""
	)


def _iter_missing_visit_names(patient: str | None = None, limit: int = 0) -> list[str]:
	"""Patient Visits with no Patient Visit-linked Clinical Note (clinical types).

	Uses a temp table of noted visit ids + LEFT JOIN (NOT EXISTS was multi-hour).
	"""
	type_sql, params = _excluded_visit_type_sql()
	patient_sql = ""
	if patient:
		patient_sql = " AND pv.patient = %s"
		params.append(patient)
	limit_sql = f" LIMIT {cint(limit)}" if cint(limit) > 0 else ""

	_rebuild_noted_visits_temp_table()

	rows = frappe.db.sql(
		f"""
		SELECT pv.name
		FROM `tabPatient Visit` pv
		LEFT JOIN `tmp_hc_noted_visits` n ON n.visit_id = pv.name
		WHERE IFNULL(pv.docstatus, 0) < 2
		  AND IFNULL(pv.status, '') != 'Cancelled'
		  AND IFNULL(pv.patient, '') != ''
{type_sql}		  AND n.visit_id IS NULL
		  {patient_sql}
		ORDER BY pv.encounter_date ASC, pv.name ASC
		{limit_sql}
		""",
		tuple(params),
	)
	return [r[0] for r in rows]


def _build_preview_payload(patient: str | None = None, limit: int = 0) -> dict:
	"""List missing visits (worker-side). Caches names for the create job."""
	frappe.flags.pop("_missing_visit_notes_type_maps", None)
	names = _iter_missing_visit_names(patient=patient, limit=limit)
	frappe.cache().set_value(_names_cache_key(JOB), names, expires_in_sec=7200)
	frappe.cache().set_value(_names_patient_cache_key(JOB), patient or "", expires_in_sec=7200)

	sample_names = names[:12] if names else []
	rows_by_name: dict[str, dict] = {}
	if sample_names:
		for row in frappe.get_all(
			"Patient Visit",
			filters={"name": ["in", sample_names]},
			fields=[
				"name",
				"patient",
				"patient_name",
				"encounter_date",
				"visit_type",
				"old_visit_type_",
				"old_trans_num",
				"case_no",
				"practitioner",
				"practitioner_name",
				"encounter_comment",
			],
		):
			rows_by_name[row.name] = row

	samples = []
	for name in sample_names:
		row = rows_by_name.get(name) or {"name": name}
		cr_id = _clean_cr_id(row.get("practitioner"))
		note_type = _resolve_note_type(row, cr_id)
		comment = (row.get("encounter_comment") or "").strip()
		samples.append(
			{
				"name": row.get("name"),
				"patient": row.get("patient"),
				"patient_name": row.get("patient_name"),
				"encounter_date": str(row.get("encounter_date") or ""),
				"visit_type": _visit_type_label(row) or row.get("visit_type"),
				"old_visit_type_": row.get("old_visit_type_"),
				"practitioner": row.get("practitioner_name") or row.get("practitioner"),
				"note_type": note_type,
				"has_comment": bool(comment),
				"comment_len": len(comment),
			}
		)

	psych = sum(1 for s in samples if s.get("note_type") == PSYCHOLOGIST_NOTE_TYPE)
	blank = sum(1 for s in samples if not s.get("has_comment"))
	payload = {
		"patient": patient,
		"missing": len(names),
		"samples": samples,
		"sample_psychologist": psych,
		"sample_blank_comment": blank,
		"note": _(
			"Creates one Clinical Note per missing clinical Patient Visit from "
			"encounter_comment (blank allowed). Default Doctor Progress Note; "
			"Psychology visit type / legacy code 7 / psychologist practitioner → "
			"Psychologist Note. Skips Pharmacy (6), Medical Report (5), Payment "
			"Only (9), Discharge (10), Daily Auto Visit (11) — by visit type or "
			"legacy code — and any visit that already has a linked note."
		),
	}
	frappe.cache().set_value(_preview_result_cache_key(), payload, expires_in_sec=7200)
	return payload


@frappe.whitelist()
def start_preview_missing_visit_notes_backfill(patient=None, file_no=None) -> dict:
	"""Enqueue background count/list — UI polls then shows the confirm dialog."""
	from healthcare.api.data_migration_jobs import (
		_acquire_lock,
		_set_progress,
	)

	_require_admin()
	patient = _resolve_patient(patient, file_no)
	_acquire_lock(PREVIEW_JOB)
	frappe.cache().delete_value(_preview_result_cache_key())
	_set_progress(
		PREVIEW_JOB,
		0,
		patient=patient or "",
		listing=True,
		message=_("Counting Patient Visits without a Clinical Note…"),
	)
	frappe.enqueue(
		"healthcare.api.last_clean_missing_visit_notes.process_preview_missing_visit_notes_backfill",
		patient=patient,
		queue="long",
		timeout=3600,
		job_name="healthcare_missing_visit_notes_preview",
	)
	return {
		"ok": True,
		"patient": patient,
		"message": _("Counting in the background — results will pop up when ready."),
	}


def process_preview_missing_visit_notes_backfill(patient=None) -> None:
	"""Worker: list missing visits and store preview payload."""
	from healthcare.api.data_migration_jobs import _release_lock, _set_progress

	try:
		payload = _build_preview_payload(patient=patient or None, limit=0)
		_set_progress(
			PREVIEW_JOB,
			payload.get("missing") or 0,
			done=True,
			listing=False,
			patient=payload.get("patient") or "",
			missing=payload.get("missing") or 0,
			sample_psychologist=payload.get("sample_psychologist") or 0,
			sample_blank_comment=payload.get("sample_blank_comment") or 0,
			samples=payload.get("samples") or [],
			note=payload.get("note") or "",
			message=_("Preview ready: {0} missing visits.").format(payload.get("missing") or 0),
		)
	except Exception:
		_set_progress(
			PREVIEW_JOB,
			0,
			done=True,
			error=True,
			message=frappe.get_traceback(),
		)
		frappe.log_error(
			title="Missing visit notes preview failed",
			message=frappe.get_traceback(),
		)
	finally:
		_release_lock(PREVIEW_JOB)


@frappe.whitelist()
def preview_missing_visit_notes_backfill(patient=None, file_no=None) -> dict:
	"""Return cached preview result (after background count), or start one if idle."""
	_require_admin()
	patient = _resolve_patient(patient, file_no)
	cached = frappe.cache().get_value(_preview_result_cache_key()) or {}
	cached_patient = cached.get("patient") or ""
	if cached and (cached_patient or "") == (patient or ""):
		return cached
	# Prefer background start so Desk never blocks on the count.
	return start_preview_missing_visit_notes_backfill(patient=patient, file_no=file_no)


def _create_note_for_visit(visit_name: str) -> dict:
	visit = frappe.db.get_value(
		"Patient Visit",
		visit_name,
		[
			"name",
			"patient",
			"patient_name",
			"encounter_date",
			"encounter_time",
			"encounter_comment",
			"practitioner",
			"cost_center",
			"inpatient_record",
			"visit_type",
			"old_visit_type_",
			"old_trans_num",
			"case_no",
			"status",
			"docstatus",
		],
		as_dict=True,
	)
	if not visit:
		return {"created": 0, "skipped": 1, "note_type": "", "reason": "missing"}
	if cint(visit.docstatus) == 2 or (visit.status or "") == "Cancelled":
		return {"created": 0, "skipped": 1, "note_type": "", "reason": "cancelled"}
	if _is_excluded_visit_type(visit):
		return {"created": 0, "skipped": 1, "note_type": "", "reason": "excluded"}
	patient = (visit.patient or "").strip()
	if not patient:
		return {"created": 0, "skipped": 1, "note_type": "", "reason": "no_patient"}
	if _visit_has_linked_note(visit):
		return {"created": 0, "skipped": 1, "note_type": "", "reason": "existing"}

	practitioner = (visit.practitioner or "").strip() or None
	cr_id = _clean_cr_id(practitioner)
	note_type = _resolve_note_type(visit, cr_id)
	_get_or_create_clinical_note_type(note_type)

	posting_dt = _posting_datetime_from_visit(visit)
	note_body = _note_html(visit.encounter_comment)
	fields: dict[str, Any] = {
		"doctype": "Clinical Note",
		"patient": patient,
		"patient_name": visit.patient_name,
		"clinical_note_type": note_type,
		"medical_role": _medical_role_for_note_type(note_type, practitioner),
		"practitioner": practitioner,
		"posting_date": posting_dt,
		"note": note_body,
		"reference_doc": "Patient Visit",
		"reference_name": visit.name,
		"reference_doctype": "Patient Visit",
		"reference_document": visit.name,
		"cost_center": (visit.cost_center or "").strip() or None,
	}
	if cr_id:
		fields["cr_id"] = cr_id
	username = _username_from_visit(visit)
	if username:
		fields["username"] = username
	inpatient = (visit.inpatient_record or "").strip()
	if inpatient and frappe.db.exists("Inpatient Admission", inpatient):
		fields["inpatient_admission"] = inpatient

	doc = frappe.get_doc({k: v for k, v in fields.items() if v not in (None, "")})
	doc.posting_date = posting_dt
	# Allow empty note body (legacy blank visits).
	if "note" not in doc.as_dict() or doc.note is None:
		doc.note = note_body or ""
	assign_clinical_note_trans_no(doc)
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = True
	doc.flags.legacy_import = True
	doc.flags.skip_one_note_per_op_visit = True
	doc.insert()

	# Keep posting on encounter date even if default raced.
	frappe.db.set_value(
		"Clinical Note",
		doc.name,
		"posting_date",
		posting_dt,
		update_modified=False,
	)
	return {
		"created": 1,
		"skipped": 0,
		"note_type": note_type,
		"note": doc.name,
		"reason": "created",
	}


def _count_missing_visits(patient: str | None = None) -> int:
	"""Fast COUNT via the same temp-table anti-join as listing."""
	type_sql, params = _excluded_visit_type_sql()
	patient_sql = ""
	if patient:
		patient_sql = " AND pv.patient = %s"
		params.append(patient)

	_rebuild_noted_visits_temp_table()
	return cint(
		frappe.db.sql(
			f"""
			SELECT COUNT(*)
			FROM `tabPatient Visit` pv
			LEFT JOIN `tmp_hc_noted_visits` n ON n.visit_id = pv.name
			WHERE IFNULL(pv.docstatus, 0) < 2
			  AND IFNULL(pv.status, '') != 'Cancelled'
			  AND IFNULL(pv.patient, '') != ''
{type_sql}			  AND n.visit_id IS NULL
			  {patient_sql}
			""",
			tuple(params),
		)[0][0]
	)


@frappe.whitelist()
def start_missing_visit_notes_backfill(patient=None, file_no=None, limit=0) -> dict:
	"""Enqueue background create — each batch re-queries missing visits (no Redis name list)."""
	from healthcare.api.data_migration_jobs import (
		_acquire_lock,
		_set_progress,
	)

	_require_admin()
	patient = _resolve_patient(patient, file_no)
	limit = cint(limit) or 0
	_acquire_lock(JOB)
	# Drop any stale giant name list — Redis LRU was evicting it mid-run.
	frappe.cache().delete_value(_names_cache_key(JOB))
	frappe.cache().delete_value(_names_patient_cache_key(JOB))
	_set_progress(
		JOB,
		0,
		total=0,
		patient=patient or "",
		listing=True,
		limit=limit,
		created=0,
		skipped=0,
		created_doctor=0,
		created_psychologist=0,
		errors=0,
		message=_("Counting Patient Visits without a Clinical Note…"),
	)
	frappe.enqueue(
		"healthcare.api.last_clean_missing_visit_notes.process_missing_visit_notes_backfill_batch",
		offset=0,
		queue="long",
		timeout=3600,
		job_name="healthcare_missing_visit_notes_backfill",
	)
	return {
		"ok": True,
		"total": 0,
		"patient": patient,
		"message": _(
			"Missing visit notes backfill started in the background "
			"(counts, then creates in batches until none remain)."
		),
	}


@frappe.whitelist()
def stop_missing_visit_notes_backfill() -> dict:
	"""Request stop of the Last Clean missing-visit-notes backfill job.

	The batch worker checks ``_stop_requested(JOB)`` at the top of every batch, so
	the batch that is currently running finishes its 200 visits and then no
	further batch is queued.
	"""
	from healthcare.api.data_migration_jobs import (
		_job_appears_active,
		_job_progress_key,
		_request_stop,
		_set_progress,
	)

	_require_admin()
	job = JOB
	# Always set the stop flag. The Redis lock can disappear (worker recycle / expiry)
	# while RQ is still creating notes — refusing here left the job unstoppable.
	_request_stop(job)
	prev = frappe.cache().get_value(_job_progress_key(job)) or {}
	_set_progress(
		job,
		cint(prev.get("processed") or 0),
		stop_requested=True,
		done=False,
		**{
			k: prev.get(k)
			for k in prev
			if k
			not in (
				"processed",
				"done",
				"error",
				"stop_requested",
				"stopped",
				"updated_at",
			)
		},
	)
	if not _job_appears_active(job) and not prev:
		return {
			"ok": True,
			"message": _(
				"Stop signal sent. No active job lock was found — if a worker is still "
				"creating Clinical Notes, it will halt after the current batch."
			),
		}
	return {
		"ok": True,
		"message": _(
			"Stop requested. The missing visit notes job will halt after the current "
			"batch (no further batches will be queued)."
		),
	}


def process_missing_visit_notes_backfill_batch(offset: int = 0) -> None:
	"""Create notes in batches by re-querying currently-missing visits each time.

	Does not keep a 46k name list in Redis (LRU was dropping it and stopping the job).
	Each batch takes up to BATCH still-missing visits; when a batch is empty, we are done.
	"""
	from healthcare.api.data_migration_jobs import (
		_release_lock,
		_renew_lock,
		_set_progress,
		_stop_requested,
	)

	job = JOB
	offset = cint(offset) or 0
	progress = frappe.cache().get_value(f"healthcare:data_migration:{job}:progress") or {}
	patient = (progress.get("patient") or "") or None
	limit = cint(progress.get("limit")) or 0
	created = cint(progress.get("created"))
	skipped = cint(progress.get("skipped"))
	created_doctor = cint(progress.get("created_doctor"))
	created_psychologist = cint(progress.get("created_psychologist"))
	errors = cint(progress.get("errors"))
	total = cint(progress.get("total"))

	if _stop_requested(job):
		_set_progress(
			job,
			offset,
			done=True,
			stopped=True,
			total=total,
			patient=patient or "",
			created=created,
			skipped=skipped,
			created_doctor=created_doctor,
			created_psychologist=created_psychologist,
			errors=errors,
		)
		_release_lock(job)
		return

	frappe.flags.pop("_missing_visit_notes_type_maps", None)

	if total <= 0 and offset == 0:
		_set_progress(
			job,
			0,
			total=0,
			patient=patient or "",
			listing=True,
			limit=limit,
			created=created,
			skipped=skipped,
			created_doctor=created_doctor,
			created_psychologist=created_psychologist,
			errors=errors,
			message=_("Counting Patient Visits without a Clinical Note…"),
		)
		total = _count_missing_visits(patient=patient)
		if limit > 0:
			total = min(total, limit)
		_set_progress(
			job,
			0,
			total=total,
			patient=patient or "",
			listing=False,
			created=created,
			skipped=skipped,
			created_doctor=created_doctor,
			created_psychologist=created_psychologist,
			errors=errors,
			message=_("Creating notes…"),
		)

	# Always pull the next still-missing visits (creates shrink the set).
	batch_limit = BATCH
	if limit > 0:
		remaining_cap = max(limit - offset, 0)
		batch_limit = min(BATCH, remaining_cap)
	batch_names = (
		_iter_missing_visit_names(patient=patient, limit=batch_limit) if batch_limit else []
	)

	if not batch_names:
		_set_progress(
			job,
			offset,
			done=True,
			total=total or offset,
			patient=patient or "",
			created=created,
			skipped=skipped,
			created_doctor=created_doctor,
			created_psychologist=created_psychologist,
			errors=errors,
			message=_("Done — no missing clinical visit notes left."),
		)
		_release_lock(job)
		frappe.cache().delete_value(_preview_result_cache_key())
		return

	for visit_name in batch_names:
		try:
			result = _create_note_for_visit(visit_name)
			created += result["created"]
			skipped += result["skipped"]
			if result.get("note_type") == PSYCHOLOGIST_NOTE_TYPE and result["created"]:
				created_psychologist += 1
			elif result.get("note_type") == DOCTOR_PROGRESS_NOTE_TYPE and result["created"]:
				created_doctor += 1
			if result["created"]:
				frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors += 1
			frappe.log_error(
				title=f"Missing visit note backfill failed: {visit_name}",
				message=frappe.get_traceback(),
			)

	next_offset = offset + len(batch_names)
	_renew_lock(job)
	_set_progress(
		job,
		next_offset,
		total=total or next_offset,
		patient=patient or "",
		created=created,
		skipped=skipped,
		created_doctor=created_doctor,
		created_psychologist=created_psychologist,
		errors=errors,
		message=_("Creating notes…"),
	)

	frappe.enqueue(
		"healthcare.api.last_clean_missing_visit_notes.process_missing_visit_notes_backfill_batch",
		offset=next_offset,
		queue="long",
		timeout=3600,
		# Unique name per batch — a fixed name drops follow-up enqueues in RQ.
		job_name=f"healthcare_missing_visit_notes_backfill_{next_offset}",
	)
