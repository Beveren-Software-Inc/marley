# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Fix / enrich Patient Visits auto-created by Service Request import.

SR used to create stubs with ``patient = visit_num`` (wrong) and blank cost center /
practitioner. Correct patient + visit fields come from ``VISIT_00_01_HISTORY`` /
uploaded or Desktop ``VISIT_00_01``.

Only touches SR stubs (patient=visit collision, or Dec 2 blank visit_type). Never
rewrites the bulk July/Nov VISIT_00_01 import.
"""

from __future__ import annotations

import os
from typing import Any

import frappe
from frappe import _
from frappe.utils import cstr

from healthcare.api.patient_info_import import _clean_oracle_num, _require_admin
from healthcare.api.patient_visit_import import (
	EXCEL_HEADER_MAP,
	_build_patient_visit_fields,
)
from healthcare.api.service_request_visit_import import (
	_patient_display_name,
	_patient_from_oracle_visit,
	_service_request_title,
)

SAMPLE_LIMIT = 25
QUERY_CHUNK = 500
SR_STUB_CREATION_DAY = "2026-12-02"

# Blank-fill only on stubs (never overwrite values already set on the visit).
ENRICH_KEYS = (
	"cost_center",
	"practitioner",
	"practitioner_name",
	"old_visit_doctor",
	"old_visit_type_",
	"encounter_comment",
	"visit_allergies_history",
	"medical_history",
	"patient_serial",
	"srv_trans_no",
	"lab_trans_no",
	"ip_admission_no",
	"rv_no",
	"op_vat_no",
	"patient_weight",
	"visit_bp_1",
	"visit_bp2",
	"print_count",
	"daily_transfer_no",
	"inpatient_record",
	"company",
	"visit_doctor_checked",
)

DESKTOP_VISIT_DUMP_CANDIDATES = (
	os.path.expanduser("~/Desktop/Oracle 2/VISIT_00_01.xlsx"),
	os.path.expanduser("~/Desktop/Oracle/VISIT_00_01.xlsx"),
)


def _stub_visit_filters_sql() -> str:
	"""SR stubs: wrong patient=visit, or Dec-2 blank visit_type (even if patient already fixed)."""
	return f"""
		ifnull(visit_type, '') = ''
		and (
			(ifnull(patient, '') != '' and patient = name)
			or (ifnull(case_no, '') != '' and patient = case_no)
			or date(creation) = '{SR_STUB_CREATION_DAY}'
		)
	"""


def _list_stub_visits() -> list[dict]:
	return frappe.db.sql(
		f"""
		select
			name, case_no, patient, encounter_date, creation,
			cost_center, practitioner, old_visit_type_, encounter_comment,
			visit_allergies_history, medical_history
		from `tabPatient Visit`
		where {_stub_visit_filters_sql()}
		order by creation asc
		""",
		as_dict=True,
	)


def _history_patient_map(visit_keys: list[str]) -> dict[str, str]:
	"""visit_num → latest history patient (bulk)."""
	out: dict[str, str] = {}
	if not visit_keys or not frappe.db.exists("DocType", "VISIT_00_01_HISTORY"):
		return out
	for start in range(0, len(visit_keys), QUERY_CHUNK):
		chunk = visit_keys[start : start + QUERY_CHUNK]
		placeholders = ", ".join(["%s"] * len(chunk))
		rows = frappe.db.sql(
			f"""
			select visit_num, patient, cr_date
			from `tabVISIT_00_01_HISTORY`
			where visit_num in ({placeholders}) and ifnull(patient, '') != ''
			order by cr_date desc
			""",
			tuple(chunk),
			as_dict=True,
		)
		for row in rows:
			key = _clean_oracle_num(row.visit_num)
			patient = _clean_oracle_num(row.patient)
			if key and patient and key not in out:
				out[key] = patient
	return out


def _normalize_dump_header(cell: Any) -> str:
	if cell is None:
		return ""
	text = str(cell).strip().upper().replace(" ", "_")
	return EXCEL_HEADER_MAP.get(text, text.lower())


def _load_dump_rows_from_path(path: str) -> dict[str, dict]:
	"""VISIT_NUM → normalized row dict from one Excel file."""
	out: dict[str, dict] = {}
	if not path or not os.path.isfile(path):
		return out
	try:
		from openpyxl import load_workbook
	except Exception:
		return out
	try:
		wb = load_workbook(path, read_only=True, data_only=True)
	except Exception:
		return out
	try:
		for sheet in wb.sheetnames:
			ws = wb[sheet]
			rows = ws.iter_rows(values_only=True)
			try:
				header = next(rows)
			except StopIteration:
				continue
			headers = [_normalize_dump_header(h) for h in header]
			if "case_no" not in headers or "patient" not in headers:
				continue
			for raw in rows:
				if not raw or all(cell is None or str(cell).strip() == "" for cell in raw):
					continue
				row: dict[str, Any] = {}
				for idx, key in enumerate(headers):
					if not key or idx >= len(raw):
						continue
					row[key] = raw[idx]
				case_no = _clean_oracle_num(row.get("case_no"))
				if not case_no or case_no in out:
					continue
				row["case_no"] = case_no
				row["patient"] = _clean_oracle_num(row.get("patient"))
				out[case_no] = row
	finally:
		wb.close()
	return out


def _dump_visit_row_map(needed_keys: set[str]) -> dict[str, dict]:
	"""visit_num → full VISIT_00_01 row (Desktop Oracle 2 preferred, then File uploads)."""
	if not needed_keys:
		return {}
	cache = getattr(frappe.local, "_stub_visit_dump_row_map", None)
	if cache is not None:
		return {k: cache[k] for k in needed_keys if k in cache}

	out: dict[str, dict] = {}

	for path in DESKTOP_VISIT_DUMP_CANDIDATES:
		loaded = _load_dump_rows_from_path(path)
		if loaded:
			out = loaded
			break

	if not out:
		files = frappe.get_all(
			"File",
			filters={
				"file_name": ["like", "VISIT_00_01%"],
				"is_folder": 0,
			},
			fields=["file_url", "file_name", "creation"],
			order_by="creation desc",
			limit=10,
		)
		try:
			from frappe.utils.file_manager import get_file_path
		except Exception:
			get_file_path = None
		if get_file_path:
			for file_row in files:
				name = (file_row.file_name or "").upper()
				if "HISTORY" in name:
					continue
				try:
					path = get_file_path(
						frappe.db.get_value("File", {"file_url": file_row.file_url}, "name")
					)
				except Exception:
					continue
				loaded = _load_dump_rows_from_path(path)
				if loaded:
					out = loaded
					break

	frappe.local._stub_visit_dump_row_map = out
	return {k: out[k] for k in needed_keys if k in out}


def _dump_visit_patient_map(needed_keys: set[str]) -> dict[str, str]:
	rows = _dump_visit_row_map(needed_keys)
	return {k: v["patient"] for k, v in rows.items() if v.get("patient")}


def _sr_count_for_visits(visit_names: list[str]) -> int:
	if not visit_names:
		return 0
	total = 0
	for start in range(0, len(visit_names), QUERY_CHUNK):
		chunk = visit_names[start : start + QUERY_CHUNK]
		placeholders = ", ".join(["%s"] * len(chunk))
		total += frappe.db.sql(
			f"""
			select count(*) from `tabService Request`
			where patient_visit in ({placeholders}) and docstatus < 2
			""",
			tuple(chunk),
		)[0][0]
	return total


def _resolve_correct_patient(
	visit_name: str,
	case_no: str | None,
	history_map: dict[str, str],
	dump_map: dict[str, str],
	*,
	allow_oracle: bool,
) -> str | None:
	keys: list[str] = []
	for key in (case_no, visit_name):
		cleaned = _clean_oracle_num(key)
		if cleaned and cleaned not in keys:
			keys.append(cleaned)
	for key in keys:
		for source in (history_map, dump_map):
			patient = source.get(key)
			if patient and frappe.db.exists("Patient", patient):
				return patient
	if not allow_oracle:
		return None
	for key in keys:
		patient = _patient_from_oracle_visit(key)
		if patient and frappe.db.exists("Patient", patient):
			return patient
	return None


# Only these decide "needs enrich" in preview (SQL stub list has these columns).
# Apply still blank-fills the full ENRICH_KEYS set from the loaded doc.
ENRICH_PREVIEW_KEYS = (
	"cost_center",
	"practitioner",
	"old_visit_type_",
	"encounter_comment",
	"visit_allergies_history",
	"medical_history",
)


def _needs_enrichment(visit: dict, dump_fields: dict[str, Any] | None) -> bool:
	if not dump_fields:
		return False
	for key in ENRICH_PREVIEW_KEYS:
		incoming = dump_fields.get(key)
		if incoming in (None, ""):
			continue
		if visit.get(key) in (None, ""):
			return True
	return False


def _collect_fixable(
	stubs: list[dict],
	*,
	allow_oracle: bool = False,
) -> tuple[list[dict], int, int]:
	keys: list[str] = []
	for row in stubs:
		for key in (row.case_no, row.name):
			cleaned = _clean_oracle_num(key)
			if cleaned and cleaned not in keys:
				keys.append(cleaned)
	history_map = _history_patient_map(keys)
	dump_rows = _dump_visit_row_map(set(keys))
	dump_map = {k: v["patient"] for k, v in dump_rows.items() if v.get("patient")}

	# Prefetch patient existence for candidates
	candidate_patients = set(history_map.values()) | set(dump_map.values())
	existing_patients = set()
	candidate_list = list(candidate_patients)
	for start in range(0, len(candidate_list), QUERY_CHUNK):
		chunk = candidate_list[start : start + QUERY_CHUNK]
		if not chunk:
			continue
		placeholders = ", ".join(["%s"] * len(chunk))
		rows = frappe.db.sql(
			f"select name from `tabPatient` where name in ({placeholders})",
			tuple(chunk),
		)
		existing_patients.update(r[0] for r in rows)

	# Pre-resolve dump fields (cost center / practitioner) once per unique dump row
	dump_fields_by_key: dict[str, dict[str, Any]] = {}
	for key, raw in dump_rows.items():
		try:
			dump_fields_by_key[key] = _build_patient_visit_fields(raw)
		except Exception:
			frappe.log_error(title=f"Stub visit dump field build failed: {key}")

	fixable: list[dict] = []
	already_ok = 0
	unresolved = 0
	for row in stubs:
		correct = None
		dump_fields = None
		for key in (_clean_oracle_num(row.case_no), _clean_oracle_num(row.name)):
			if not key:
				continue
			if dump_fields is None and key in dump_fields_by_key:
				dump_fields = dump_fields_by_key[key]
			for source in (history_map, dump_map):
				patient = source.get(key)
				if patient and patient in existing_patients:
					correct = patient
					break
			if correct:
				break
		if not correct and allow_oracle:
			correct = _resolve_correct_patient(
				row.name, row.case_no, history_map, dump_map, allow_oracle=True
			)

		patient_wrong = bool(correct) and correct != (row.patient or "")
		needs_enrich = _needs_enrichment(row, dump_fields)

		if not correct and not needs_enrich:
			# No patient source and nothing useful to enrich
			if (row.patient or "") in {row.name, row.case_no}:
				unresolved += 1
			else:
				already_ok += 1
			continue

		if not patient_wrong and not needs_enrich:
			already_ok += 1
			continue

		# If patient still wrong but we have no correct patient, still enrich if possible
		if patient_wrong or needs_enrich:
			fixable.append(
				{
					"visit": row.name,
					"case_no": row.case_no,
					"wrong_patient": row.patient,
					"correct_patient": correct if patient_wrong else (row.patient or ""),
					"correct_patient_name": (
						_patient_display_name(correct) or correct
						if patient_wrong and correct
						else _patient_display_name(row.patient) or row.patient
					),
					"wrong_patient_name": _patient_display_name(row.patient) or row.patient,
					"encounter_date": cstr(row.encounter_date),
					"fix_patient": 1 if patient_wrong else 0,
					"enrich": 1 if needs_enrich else 0,
					"dump_fields": dump_fields or {},
				}
			)
		else:
			unresolved += 1
	return fixable, already_ok, unresolved


@frappe.whitelist()
def preview_stub_visit_patient_cleanup(use_oracle: int | bool = 0) -> dict:
	"""Scan SR stub visits needing patient fix and/or VISIT_00_01 field backfill."""
	_require_admin()
	stubs = _list_stub_visits()
	fixable, already_ok, unresolved = _collect_fixable(
		stubs, allow_oracle=int(use_oracle or 0)
	)
	visit_names = [r["visit"] for r in fixable]
	patient_fixes = sum(1 for r in fixable if r.get("fix_patient"))
	enrich_count = sum(1 for r in fixable if r.get("enrich"))
	return {
		"stub_visits": len(stubs),
		"fixable": len(fixable),
		"patient_fixes": patient_fixes,
		"enrich_count": enrich_count,
		"already_ok": already_ok,
		"unresolved": unresolved,
		"linked_service_requests": _sr_count_for_visits(visit_names),
		"sample": [
			{
				"visit": r["visit"],
				"wrong_patient": r["wrong_patient"],
				"wrong_patient_name": r["wrong_patient_name"],
				"correct_patient": r["correct_patient"],
				"correct_patient_name": r["correct_patient_name"],
				"fix_patient": r.get("fix_patient"),
				"enrich": r.get("enrich"),
				"encounter_date": r.get("encounter_date"),
			}
			for r in fixable[:SAMPLE_LIMIT]
		],
	}


def _update_service_requests_for_visit(visit_name: str, patient: str) -> int:
	patient_name = _patient_display_name(patient) or patient
	rows = frappe.db.sql(
		"""
		select name, template_dn from `tabService Request`
		where patient_visit=%s and docstatus < 2
		""",
		visit_name,
		as_dict=True,
	)
	updated = 0
	for row in rows:
		title = _service_request_title(patient_name, row.template_dn)
		frappe.db.sql(
			"""
			update `tabService Request`
			set patient=%s, patient_name=%s, title=%s
			where name=%s
			""",
			(patient, patient_name, title, row.name),
		)
		updated += 1
	return updated


def _link_history_to_visit(visit_name: str, case_no: str | None) -> None:
	if not frappe.db.exists("DocType", "VISIT_00_01_HISTORY"):
		return
	if not frappe.db.has_column("VISIT_00_01_HISTORY", "patient_visit"):
		return
	keys: list[str] = []
	for key in (case_no, visit_name):
		cleaned = _clean_oracle_num(key)
		if cleaned and cleaned not in keys:
			keys.append(cleaned)
	for key in keys:
		frappe.db.sql(
			"""
			update `tabVISIT_00_01_HISTORY`
			set patient_visit=%s
			where visit_num=%s and ifnull(patient_visit, '') = ''
			""",
			(visit_name, key),
		)


def _apply_stub_updates(row: dict) -> tuple[bool, int]:
	"""Apply patient correction + blank-field enrichment via SQL (stubs are submitted)."""
	visit_name = row["visit"]
	current = frappe.db.get_value(
		"Patient Visit",
		visit_name,
		["patient", "patient_name", *ENRICH_KEYS],
		as_dict=True,
	)
	if not current:
		return False, 0

	sets: list[str] = []
	vals: list = []

	if row.get("fix_patient") and row.get("correct_patient"):
		patient = row["correct_patient"]
		patient_name = row.get("correct_patient_name") or _patient_display_name(patient) or patient
		if (current.patient or "") != patient:
			sets.append("patient=%s")
			vals.append(patient)
		if frappe.db.has_column("Patient Visit", "patient_name") and (current.patient_name or "") != patient_name:
			sets.append("patient_name=%s")
			vals.append(patient_name)

	dump_fields = row.get("dump_fields") or {}
	if row.get("enrich") and dump_fields:
		for key in ENRICH_KEYS:
			if not frappe.db.has_column("Patient Visit", key):
				continue
			incoming = dump_fields.get(key)
			if incoming in (None, ""):
				continue
			if current.get(key) not in (None, ""):
				continue
			sets.append(f"`{key}`=%s")
			vals.append(incoming)

	if not sets:
		return False, 0

	vals.append(visit_name)
	frappe.db.sql(
		f"update `tabPatient Visit` set {', '.join(sets)} where name=%s",
		tuple(vals),
	)

	srs_updated = 0
	if row.get("fix_patient") and row.get("correct_patient"):
		srs_updated = _update_service_requests_for_visit(visit_name, row["correct_patient"])
		_link_history_to_visit(visit_name, row.get("case_no"))
	return True, srs_updated


@frappe.whitelist()
def run_stub_visit_patient_cleanup(
	dry_run: int | bool = 0,
	use_oracle: int | bool = 0,
) -> dict:
	"""Correct stub visit patients and backfill cost center / doctor from VISIT_00_01."""
	_require_admin()
	dry_run = int(dry_run or 0)
	stubs = _list_stub_visits()
	fixable, already_ok, unresolved = _collect_fixable(
		stubs, allow_oracle=int(use_oracle or 0)
	)
	patient_fixes = sum(1 for r in fixable if r.get("fix_patient"))
	enrich_count = sum(1 for r in fixable if r.get("enrich"))
	preview = {
		"stub_visits": len(stubs),
		"fixable": len(fixable),
		"patient_fixes": patient_fixes,
		"enrich_count": enrich_count,
		"already_ok": already_ok,
		"unresolved": unresolved,
		"linked_service_requests": _sr_count_for_visits([r["visit"] for r in fixable if r.get("fix_patient")]),
		"sample": [
			{
				"visit": r["visit"],
				"wrong_patient": r["wrong_patient"],
				"correct_patient": r["correct_patient"],
				"correct_patient_name": r["correct_patient_name"],
				"fix_patient": r.get("fix_patient"),
				"enrich": r.get("enrich"),
			}
			for r in fixable[:SAMPLE_LIMIT]
		],
	}
	if dry_run:
		preview["dry_run"] = 1
		preview["visits_updated"] = 0
		preview["service_requests_updated"] = 0
		return preview

	visits_updated = 0
	srs_updated = 0
	errors: list[str] = []
	samples_done: list[dict] = []

	for row in fixable:
		try:
			changed, sr_n = _apply_stub_updates(row)
			srs_updated += sr_n
			if changed:
				visits_updated += 1
				if len(samples_done) < SAMPLE_LIMIT:
					samples_done.append(
						{
							"visit": row["visit"],
							"from_patient": row["wrong_patient"],
							"to_patient": row["correct_patient"],
							"to_patient_name": row["correct_patient_name"],
							"fix_patient": row.get("fix_patient"),
							"enrich": row.get("enrich"),
						}
					)
		except Exception:
			errors.append(f"{row['visit']}: see Error Log")
			frappe.log_error(title=f"Stub visit patient cleanup failed: {row['visit']}")

	frappe.db.commit()
	return {
		**preview,
		"visits_updated": visits_updated,
		"service_requests_updated": srs_updated,
		"errors": len(errors),
		"error_sample": errors[:10],
		"sample": samples_done,
		"message": _(
			"Updated {0} Patient Visits (patient fixes: {1}, field backfills: {2}) "
			"and {3} Service Requests. Unresolved stubs: {4}. Errors: {5}."
		).format(
			visits_updated,
			patient_fixes,
			enrich_count,
			srs_updated,
			unresolved,
			len(errors),
		),
	}
