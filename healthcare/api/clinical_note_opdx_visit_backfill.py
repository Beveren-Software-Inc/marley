"""Backfill Patient Visit links on orphan OPDX Clinical Notes.

When Clinical Note reconcile ran before visit identity-matching existed, OP
notes from ``VISIT_00_01`` were created with ``trans_no`` ``OPDX-<VISIT_NUM>``
but no ``reference_document`` whenever that Oracle visit header was skipped as
a duplicate of an ERPNext Patient Visit (same patient + date + type).

This job:

1. Links notes with exactly one Patient Visit on the same patient + posting date
   (safe duplicate — no Oracle needed).
2. For several visits that day, re-reads Oracle ``VISIT_00_01`` (live or Excel)
   for ``VISIT_TYPE_NUM`` / ``VISIT_DATE`` and links via identity match.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, getdate

from healthcare.api.oracle_excel_source import excel_source, normalize_files
from healthcare.api.oracle_sync import _fetch_rows, _in_clause
from healthcare.api.patient_info_import import _clean_oracle_num
from healthcare.api.visit_diagnosis_sync import (
	_remember_oracle_visit_number,
	_resolve_patient_visit,
	_strip,
)

OPDX_VISIT_BACKFILL_BATCH_SIZE = 500
CACHE_NAMES = "healthcare:data_migration:clinical_note_opdx_visit_backfill:names"
CACHE_ORACLE = "healthcare:data_migration:clinical_note_opdx_visit_backfill:oracle"
CACHE_TTL = 7200
OP_TRANS_PREFIX = "OPDX-"
OP_TABLE = "VISIT_00_01"
ORACLE_TABLES = [OP_TABLE]
ORACLE_CHUNK = 200


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _oracle_visit_num(trans_no: str | None) -> str | None:
	text = (trans_no or "").strip()
	if not text.upper().startswith(OP_TRANS_PREFIX):
		return None
	visit_num = text[len(OP_TRANS_PREFIX) :].strip()
	return visit_num or None


def _same_day_visits(patient: str, posting_date) -> list[str]:
	if not patient or not posting_date:
		return []
	try:
		day = getdate(posting_date)
	except Exception:
		return []
	rows = frappe.get_all(
		"Patient Visit",
		filters={
			"patient": patient,
			"encounter_date": day,
			"docstatus": ["<", 2],
		},
		fields=["name"],
		order_by="creation asc",
		pluck="name",
	)
	return list(rows or [])


def _resolve_by_identifier(patient: str | None, visit_num: str | None) -> str | None:
	"""Exact-identifier link that needs no Oracle round-trip.

	OP notes carry ``trans_no`` ``OPDX-<VISIT_NUM>``, so a Patient Visit named
	after the Oracle visit number *is* that visit even when the patient has other
	visits on the same day. Falls back to ``case_no`` / ``old_trans_num`` of the
	same patient. A name held by another patient is never used.
	"""
	key = _strip(visit_num)
	if not key:
		return None
	patient_key = _strip(patient)
	if frappe.db.exists("Patient Visit", key):
		visit_patient = frappe.db.get_value("Patient Visit", key, "patient")
		visit_patient = visit_patient.strip() if isinstance(visit_patient, str) else ""
		if patient_key and visit_patient and visit_patient != patient_key:
			return None
		return key
	if not patient_key:
		return None
	for field in ("case_no", "old_trans_num"):
		if not frappe.db.has_column("Patient Visit", field):
			continue
		name = frappe.db.exists("Patient Visit", {"patient": patient_key, field: key})
		if name:
			return name
	return None


def _orphan_opdx_rows() -> list[dict]:
	return frappe.db.sql(
		"""
		SELECT name, patient, posting_date, trans_no
		FROM `tabClinical Note`
		WHERE trans_no LIKE 'OPDX-%%'
		  AND IFNULL(reference_document, '') = ''
		  AND IFNULL(inpatient_admission, '') = ''
		ORDER BY name
		""",
		as_dict=True,
	)


def classify_orphan_opdx() -> dict:
	"""Counts for preview: unique / identifier / ambiguous / no visit that day."""
	unique = identified = ambiguous = none = 0
	unique_sample: list[dict] = []
	identified_sample: list[dict] = []
	ambiguous_sample: list[dict] = []
	ambiguous_visit_nums: list[str] = []

	for row in _orphan_opdx_rows():
		visits = _same_day_visits(row.patient, row.posting_date)
		visit_num = _oracle_visit_num(row.trans_no)
		payload = {
			"name": row.name,
			"trans_no": row.trans_no,
			"patient": row.patient,
			"posting_date": str(row.posting_date or "")[:10],
			"visit_count": len(visits),
			"matched_visit": visits[0] if len(visits) == 1 else None,
		}
		if len(visits) == 1:
			unique += 1
			if len(unique_sample) < 8:
				unique_sample.append(payload)
		elif len(visits) > 1:
			identified_visit = _resolve_by_identifier(row.patient, visit_num)
			if identified_visit:
				identified += 1
				payload["matched_visit"] = identified_visit
				if len(identified_sample) < 8:
					identified_sample.append(payload)
				continue
			ambiguous += 1
			if visit_num:
				ambiguous_visit_nums.append(visit_num)
			if len(ambiguous_sample) < 8:
				payload["visits"] = visits[:5]
				ambiguous_sample.append(payload)
		else:
			none += 1

	return {
		"blank_opdx_total": unique + identified + ambiguous + none,
		"unique_same_day": unique,
		"identifier_same_day": identified,
		"ambiguous_same_day": ambiguous,
		"no_visit_same_day": none,
		"ambiguous_oracle_visit_nums": len(set(ambiguous_visit_nums)),
		"unique_sample": unique_sample,
		"identified_sample": identified_sample,
		"ambiguous_sample": ambiguous_sample,
	}


def _candidate_rows() -> tuple[list[str], list[str]]:
	"""Return (all linkable note names, Oracle VISIT_NUMs needed for ambiguous)."""
	names: list[str] = []
	oracle_nums: list[str] = []
	for row in _orphan_opdx_rows():
		visits = _same_day_visits(row.patient, row.posting_date)
		if len(visits) == 1:
			names.append(row.name)
		elif len(visits) > 1:
			names.append(row.name)
			visit_num = _oracle_visit_num(row.trans_no)
			if not visit_num or _resolve_by_identifier(row.patient, visit_num):
				# Linkable by exact identifier: Oracle rows not needed.
				continue
			oracle_nums.append(visit_num)
	# Preserve order, unique visit nums for Oracle fetch.
	seen: set[str] = set()
	unique_nums: list[str] = []
	for num in oracle_nums:
		if num not in seen:
			seen.add(num)
			unique_nums.append(num)
	return names, unique_nums


def _fetch_oracle_visit_rows(visit_nums: list[str]) -> dict[str, dict]:
	"""VISIT_NUM -> Oracle VISIT_00_01 row (date + type for identity)."""
	by_num: dict[str, dict] = {}
	if not visit_nums:
		return by_num

	for offset in range(0, len(visit_nums), ORACLE_CHUNK):
		chunk = visit_nums[offset : offset + ORACLE_CHUNK]
		try:
			rows = _fetch_rows(
				OP_TABLE,
				where=f"VISIT_NUM in ({_in_clause(chunk)})",
				order_by="VISIT_NUM",
			)
		except Exception:
			frappe.log_error(
				title=_("OPDX visit backfill: Oracle VISIT_00_01 read failed"),
				message=frappe.get_traceback(),
			)
			# Fall back key-by-key so one bad key does not drop the chunk.
			rows = []
			for key in chunk:
				try:
					rows.extend(
						_fetch_rows(
							OP_TABLE,
							where=f"VISIT_NUM = '{_clean_oracle_num(key)}'",
						)
					)
				except Exception:
					frappe.log_error(
						title=_("OPDX visit backfill: Oracle VISIT_NUM={0} failed").format(
							key
						),
						message=frappe.get_traceback(),
					)

		for row in rows:
			key = _clean_oracle_num(row.get("VISIT_NUM"))
			if key:
				by_num[key] = {
					"VISIT_NUM": key,
					"VISIT_PATIENT_NUM": _clean_oracle_num(row.get("VISIT_PATIENT_NUM")),
					"VISIT_DATE": row.get("VISIT_DATE") or row.get("VISIT_DAY"),
					"VISIT_TYPE_NUM": row.get("VISIT_TYPE_NUM"),
					"VISIT_DOCTOR_NUM": row.get("VISIT_DOCTOR_NUM"),
					"BRANCH_NUM": row.get("BRANCH_NUM"),
					"IP_ADMISSION_NUM": row.get("IP_ADMISSION_NUM"),
				}
	return by_num


def _apply_visit_link(name: str, visit: str, oracle_visit_num: str | None) -> dict:
	updates = {
		"reference_doctype": "Patient Visit",
		"reference_document": visit,
		"reference_doc": "Patient Visit",
		"reference_name": visit,
	}
	admission = (
		frappe.db.get_value("Patient Visit", visit, "inpatient_record") or ""
	).strip()
	if admission and frappe.db.exists("Inpatient Admission", admission):
		updates["inpatient_admission"] = admission

	frappe.db.set_value("Clinical Note", name, updates, update_modified=False)
	_remember_oracle_visit_number(visit, oracle_visit_num)
	return {
		"status": "ok",
		"name": name,
		"visit": visit,
		"inpatient_admission": updates.get("inpatient_admission"),
	}


def backfill_opdx_visit_link(
	name: str, *, oracle_by_visit: dict[str, dict] | None = None
) -> dict:
	"""Link one orphan OPDX note (unique same-day, or Oracle identity for ambiguous)."""
	row = frappe.db.get_value(
		"Clinical Note",
		name,
		[
			"name",
			"patient",
			"posting_date",
			"trans_no",
			"reference_doctype",
			"reference_document",
			"reference_doc",
			"reference_name",
			"inpatient_admission",
		],
		as_dict=True,
	)
	if not row:
		return {"status": "missing", "name": name}

	if (row.reference_document or "").strip() or (row.inpatient_admission or "").strip():
		return {"status": "skip_already_linked", "name": name}

	visit_num = _oracle_visit_num(row.trans_no)
	if not visit_num:
		return {"status": "skip_not_opdx", "name": name}

	visits = _same_day_visits(row.patient, row.posting_date)
	if not visits:
		return {"status": "skip_no_visit", "name": name}

	if len(visits) == 1:
		return _apply_visit_link(name, visits[0], visit_num)

	# Several visits that day: an exact identifier (visit name / case_no /
	# old_trans_num) still names the right one, Oracle or not.
	identified = _resolve_by_identifier(row.patient, visit_num)
	if identified:
		result = _apply_visit_link(name, identified, visit_num)
		result["via"] = "identifier"
		return result

	# Remaining ambiguity: need Oracle visit type (+ date) for identity match.
	oracle_row = (oracle_by_visit or {}).get(visit_num)
	if not oracle_row:
		return {"status": "skip_no_oracle_row", "name": name, "visit_num": visit_num}

	matched = _resolve_patient_visit(
		visit_num,
		row.patient,
		oracle_row=oracle_row,
		link_duplicate=True,
	)
	if not matched:
		return {
			"status": "skip_identity_unresolved",
			"name": name,
			"visit_num": visit_num,
			"visit_count": len(visits),
		}

	result = _apply_visit_link(name, matched, visit_num)
	result["via"] = "oracle_identity"
	return result


@frappe.whitelist()
def preview_clinical_note_opdx_visit_backfill() -> dict:
	_require_admin()
	return classify_orphan_opdx()


def run_clinical_note_opdx_visit_backfill_batch(names: list[str]) -> dict:
	oracle_by_visit = load_cached_oracle_visit_rows()
	ok = skip = errors = 0
	ok_unique = ok_identifier = ok_identity = 0
	error_samples: list[str] = []
	skip_reasons: dict[str, int] = {}

	for idx, name in enumerate(names):
		# MariaDB savepoint ids must be plain identifiers (no hyphens from CN-…).
		savepoint = f"cn_opdx_{idx}"
		try:
			frappe.db.savepoint(savepoint)
			result = backfill_opdx_visit_link(name, oracle_by_visit=oracle_by_visit)
			status = result.get("status")
			if status == "ok":
				ok += 1
				via = result.get("via")
				if via == "oracle_identity":
					ok_identity += 1
				elif via == "identifier":
					ok_identifier += 1
				else:
					ok_unique += 1
			elif status and status.startswith("skip_"):
				skip += 1
				skip_reasons[status] = cint(skip_reasons.get(status)) + 1
			else:
				errors += 1
				error_samples.append(f"{name}: {status}")
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			errors += 1
			error_samples.append(f"{name}: {frappe.get_traceback()}")

	frappe.db.commit()
	return {
		"batch_count": len(names),
		"ok": ok,
		"ok_unique": ok_unique,
		"ok_identifier": ok_identifier,
		"ok_identity": ok_identity,
		"skip": skip,
		"skip_reasons": skip_reasons,
		"errors": errors,
		"error_samples": error_samples[:5],
	}


def cache_clinical_note_opdx_visit_backfill_work(*, files: Any = None) -> dict:
	"""Cache candidate note names and Oracle VISIT_00_01 rows for ambiguous ones."""
	names, oracle_nums = _candidate_rows()
	files = normalize_files(files)
	oracle_by_visit: dict[str, dict] = {}
	with excel_source(files, tables=ORACLE_TABLES):
		oracle_by_visit = _fetch_oracle_visit_rows(oracle_nums)

	frappe.cache().set_value(CACHE_NAMES, names, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(
		CACHE_ORACLE,
		json.dumps(oracle_by_visit, default=str),
		expires_in_sec=CACHE_TTL,
	)
	return {
		"candidates": len(names),
		"oracle_visit_nums_requested": len(oracle_nums),
		"oracle_visit_rows_loaded": len(oracle_by_visit),
	}


def cache_clinical_note_opdx_visit_backfill_names(*, files: Any = None) -> int:
	return cint(cache_clinical_note_opdx_visit_backfill_work(files=files).get("candidates"))


def load_cached_clinical_note_opdx_visit_backfill_names() -> list[str]:
	raw = frappe.cache().get_value(CACHE_NAMES)
	return list(raw) if raw else []


def load_cached_oracle_visit_rows() -> dict[str, dict]:
	raw = frappe.cache().get_value(CACHE_ORACLE)
	if not raw:
		return {}
	if isinstance(raw, dict):
		return raw
	try:
		return json.loads(raw)
	except Exception:
		return {}
