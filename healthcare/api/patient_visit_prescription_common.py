"""Shared helpers for legacy Patient Visit prescription PMO imports."""

from __future__ import annotations

import json
import os
from typing import Any

import frappe
from frappe.utils import cint, now_datetime

from healthcare.api.data_migration_jobs import (
	LEGACY_PMO_SIGNATURE,
	ensure_legacy_pmo_signature_file,
)

PMO_DOCTYPE = "Patient Medication Order"
PMO_LINE_DOCTYPE = "Inpatient Medication Order Entry"
QUEUE_ROOT_DIR = "data_migration_queue"
QUEUE_META_FILE = "meta.json"
QUEUE_KEYS_FILE = "keys.json"
LEGACY_OP_SOURCE_FLAGS = (
	"patient_visit_prescription",
	"patient_visit_prescription_his",
)

# Rows the Oracle export left without a VISIT_CD can never join a visit, but they are still
# real prescriptions. They are imported as legacy PMOs with no patient_encounter / visit_cd:
# one per patient + prescription date, or one per source row when the export also has no
# PATIENT_FILE_NO. The queue key carries the values the idempotency check needs.
NOVISIT_KEY_PREFIX = "novisit::"
NOVISIT_REMARK_NO_VISIT = (
	"Imported from Oracle without VISIT_CD: the export has no visit for this prescription."
)
NOVISIT_REMARK_NO_PATIENT = (
	"Imported from Oracle without VISIT_CD and without PATIENT_FILE_NO: the export has "
	"neither a visit nor a patient for this prescription."
)


def existing_pmo_for_legacy_visit(
	visit_cd: str,
	*,
	patient: str | None,
	patient_visit: str | None,
	source_flag: str,
) -> str | None:
	filters: dict[str, Any] = {
		"care_context": "Patient Visit",
		source_flag: 1,
		"docstatus": ["!=", 2],
	}
	if patient_visit:
		filters["patient_encounter"] = patient_visit
	else:
		filters["visit_cd"] = visit_cd
		if patient:
			filters["patient"] = patient
	return frappe.db.get_value(PMO_DOCTYPE, filters, "name", order_by="modified desc")


# ── Source rows without VISIT_CD ─────────────────────────────────────────────


def is_novisit_key(key: Any) -> bool:
	"""True for queue keys that hold a source row with no VISIT_CD."""
	return str(key or "").startswith(NOVISIT_KEY_PREFIX)


def _key_part(prefix: str, value: Any) -> str:
	text = str(value if value not in (None, "") else "").strip()
	return f"{prefix}{text or '-'}"


def novisit_group_key(
	*,
	patient: Any,
	group_date: Any,
	prescrip_id: Any = None,
	medicine: Any = None,
) -> str:
	"""Stable queue key for source rows that carry no VISIT_CD.

	With a patient the key is ``patient + prescription date`` so every medicine written for
	that patient on that day lands in one prescription. Without a patient nothing ties the
	rows together, so the key also carries ``PRESCRIP_ID`` (or the medicine) to stay unique.
	"""
	patient_text = str(patient or "").strip()
	date_text = "" if group_date in (None, "") else str(group_date)[:10]
	if patient_text:
		return NOVISIT_KEY_PREFIX + "|".join(
			(_key_part("p", patient_text), _key_part("d", date_text))
		)
	return NOVISIT_KEY_PREFIX + "|".join(
		(
			_key_part("p", ""),
			_key_part("d", date_text),
			_key_part("x", prescrip_id),
			_key_part("m", medicine),
		)
	)


def parse_novisit_key(key: Any) -> dict[str, str]:
	"""Split a no-visit queue key back into patient / date / PRESCRIP_ID / medicine."""
	info = {"patient": "", "date": "", "prescrip_id": "", "medicine": ""}
	text = str(key or "")
	if not text.startswith(NOVISIT_KEY_PREFIX):
		return info
	for part in text[len(NOVISIT_KEY_PREFIX) :].split("|"):
		if not part:
			continue
		prefix, value = part[0], part[1:]
		if value == "-":
			value = ""
		if prefix == "p":
			info["patient"] = value
		elif prefix == "d":
			info["date"] = value
		elif prefix == "x":
			info["prescrip_id"] = value
		elif prefix == "m":
			info["medicine"] = value
	return info


def _novisit_header_filters(source_flag: str | None) -> dict[str, Any]:
	filters: dict[str, Any] = {
		"care_context": "Patient Visit",
		"docstatus": ["!=", 2],
		"legacy": 1,
		"patient_encounter": ["is", "not set"],
		"visit_cd": ["is", "not set"],
	}
	if source_flag:
		filters[source_flag] = 1
	return filters


def _novisit_headers(
	source_flag: str | None,
	*,
	patients: list[str] | None = None,
	dates: list[str] | None = None,
	patientless: bool = False,
) -> list[dict]:
	"""Legacy PMOs that hold a source row with no visit (header + posting date)."""
	base = _novisit_header_filters(source_flag)
	or_filters = (
		{}
		if source_flag
		else {"patient_visit_prescription": 1, "patient_visit_prescription_his": 1}
	)
	queries: list[dict] = []
	if patients:
		queries.append({**base, "patient": ["in", sorted(patients)]})
	if patientless:
		queries.append(base)
	rows: dict[str, dict] = {}
	for filters in queries:
		if dates:
			filters = {**filters, "posting_date": ["in", sorted(dates)]}
		for row in frappe.get_all(
			PMO_DOCTYPE,
			filters=filters,
			or_filters=or_filters,
			fields=["name", "patient", "posting_date"],
			limit_page_length=0,
		):
			rows[row.get("name")] = row
	return list(rows.values())


def _novisit_lines(names: list[str]) -> dict[str, list[dict]]:
	index: dict[str, list[dict]] = {}
	for chunk in _chunked(sorted(names)):
		for row in frappe.get_all(
			PMO_LINE_DOCTYPE,
			filters={"parent": ["in", chunk]},
			fields=["parent", "prescrip_id", "medicine_no"],
			limit_page_length=0,
		):
			index.setdefault(row.get("parent"), []).append(row)
	return index


def _novisit_row_covers(info: dict[str, str], header: dict, lines: list[dict]) -> bool:
	"""Does this legacy PMO already hold the visit-less source row described by ``info``?"""
	patient = info.get("patient") or ""
	if (header.get("patient") or "") != patient:
		return False
	date_text = str(header.get("posting_date") or "")[:10]
	if patient:
		# One prescription per patient + day; a key without a date matches the patient.
		return not info.get("date") or date_text == info.get("date")
	if info.get("prescrip_id"):
		return any(
			str(line.get("prescrip_id") or "") == info["prescrip_id"] for line in lines
		)
	medicine = info.get("medicine") or ""
	return any(
		str(line.get("prescrip_id") or "") == ""
		and (not medicine or str(line.get("medicine_no") or "") == medicine)
		for line in lines
	) and (not info.get("date") or date_text == info.get("date"))


def _novisit_lookup(
	keys: list[str], *, source_flag: str | None
) -> dict[str, str]:
	"""Map each queue key already stored in ERPNext to the PMO that holds it."""
	parsed = {key: parse_novisit_key(key) for key in keys}
	patients = {info["patient"] for info in parsed.values() if info["patient"]}
	dates = {info["date"] for info in parsed.values() if info["date"]}
	if not (patients or dates or any(info["prescrip_id"] for info in parsed.values())):
		return {}
	headers = _novisit_headers(
		source_flag,
		patients=sorted(patients),
		dates=sorted(dates),
		patientless=any(not info["patient"] for info in parsed.values()),
	)
	if not headers:
		return {}
	lines = _novisit_lines([header["name"] for header in headers])
	covered: dict[str, str] = {}
	for key, info in parsed.items():
		for header in headers:
			if _novisit_row_covers(info, header, lines.get(header["name"], [])):
				covered[key] = header["name"]
				break
	return covered


def existing_pmo_for_novisit_group(key: str, *, source_flag: str) -> str | None:
	"""The legacy PMO already holding this visit-less source row, if any."""
	info = parse_novisit_key(key)
	if not (info["patient"] or info["date"] or info["prescrip_id"]):
		return None
	return _novisit_lookup([key], source_flag=source_flag).get(key)


def submit_and_complete_legacy_visit_pmo(doc) -> None:
	"""Submit legacy OP visit PMO and set status Completed on upload."""
	total = len(doc.get("medication_orders") or [])
	for child in doc.get("medication_orders") or []:
		child.is_completed = 1
	doc.total_orders = total
	doc.completed_orders = total
	doc.new_system = 0
	ensure_legacy_pmo_signature_file()
	doc.doctors_signature = LEGACY_PMO_SIGNATURE
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.ignore_validate = True
	frappe.flags.in_import = True
	doc.save(ignore_permissions=True)
	if doc.docstatus == 0:
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_validate = True
		doc.submit()
	doc.reload()
	frappe.db.set_value(
		doc.doctype,
		doc.name,
		{
			"status": "Completed",
			"completed_orders": total,
			"total_orders": total,
			"new_system": 0,
			"doctors_signature": LEGACY_PMO_SIGNATURE,
		},
		update_modified=False,
	)
	doc.status = "Completed"
	doc.completed_orders = total
	doc.total_orders = total


def _chunked(values: list[str], size: int = 1000):
	for offset in range(0, len(values), size):
		yield values[offset : offset + size]


def _bulk_existing_patient_ids(patient_ids: set[str]) -> set[str]:
	found: set[str] = set()
	if not patient_ids:
		return found
	for chunk in _chunked(sorted(patient_ids)):
		found.update(frappe.get_all("Patient", filters={"name": ["in", chunk]}, pluck="name"))
	return found


def _bulk_visit_links(visit_cds: list[str]) -> dict[str, str | None]:
	by_visit_cd: dict[str, str] = {}
	visit_cds = [visit_cd for visit_cd in visit_cds if not is_novisit_key(visit_cd)]
	if not visit_cds:
		return {}
	for chunk in _chunked(visit_cds):
		for row in frappe.get_all(
			"Patient Visit",
			filters={"case_no": ["in", chunk]},
			fields=["name", "case_no"],
		):
			by_visit_cd[row.case_no] = row.name
		for row in frappe.get_all(
			"Patient Visit",
			filters={"name": ["in", chunk]},
			fields=["name", "case_no"],
		):
			by_visit_cd.setdefault(row.name, row.name)
	return {visit_cd: by_visit_cd.get(visit_cd) for visit_cd in visit_cds}


def _bulk_existing_legacy_visit_cds(
	grouped: dict[str, dict],
	visit_links: dict[str, str | None],
	*,
	source_flag: str | None,
) -> set[str]:
	"""Visit CDs that already have a legacy OP Patient Medication Order.

	``source_flag=None`` matches any legacy OP prescription source (either the
	PATIENT_VISIT_PRESCRIPTION or the PATIENT_VISIT_PRESCRIPTION_HIS flag) so a repair
	run can never create a second prescription for a visit.

	Keys of the form ``novisit::…`` are source rows without a VISIT_CD: they are matched
	against the legacy PMOs imported without a visit instead.
	"""
	existing: set[str] = set()
	novisit_keys = [key for key in grouped if is_novisit_key(key)]
	visit_cds = [key for key in grouped if not is_novisit_key(key)]
	base_filters = {
		"care_context": "Patient Visit",
		"docstatus": ["!=", 2],
	}
	if source_flag:
		base_filters["legacy"] = 1
		base_filters[source_flag] = 1

	for chunk in _chunked(visit_cds):
		rows = frappe.get_all(
			PMO_DOCTYPE,
			filters={**base_filters, "visit_cd": ["in", chunk]},
			pluck="visit_cd",
		)
		existing.update(row for row in rows if row)

	if novisit_keys:
		existing.update(_novisit_lookup(novisit_keys, source_flag=source_flag))

	encounter_to_visit_cd = {
		visit_name: visit_cd for visit_cd, visit_name in visit_links.items() if visit_name
	}
	for chunk in _chunked(sorted(encounter_to_visit_cd.keys())):
		rows = frappe.get_all(
			PMO_DOCTYPE,
			filters={**base_filters, "patient_encounter": ["in", chunk]},
			pluck="patient_encounter",
		)
		for encounter in rows:
			visit_cd = encounter_to_visit_cd.get(encounter)
			if visit_cd:
				existing.add(visit_cd)

	return existing


def preview_counts_for_legacy_visit_pmo(
	grouped: dict[str, dict],
	raw_line_count: int,
	*,
	source_flag: str,
) -> dict:
	visit_cds = list(grouped.keys())
	patient_ids = {
		payload.get("patient_file_no")
		for payload in grouped.values()
		if payload.get("patient_file_no")
	}
	existing_patients = _bulk_existing_patient_ids(patient_ids)
	visit_links = _bulk_visit_links(visit_cds)
	existing_visit_cds = _bulk_existing_legacy_visit_cds(
		grouped,
		visit_links,
		source_flag=source_flag,
	)

	resolvable_patients = sum(
		1
		for payload in grouped.values()
		if payload.get("patient_file_no") in existing_patients
	)
	novisit_keys = [key for key in visit_cds if is_novisit_key(key)]
	resolvable_visits = sum(
		1 for visit_cd in visit_cds if visit_links.get(visit_cd)
	) + sum(1 for key in novisit_keys if parse_novisit_key(key)["patient"])

	return {
		"visits": len(grouped),
		"medicine_lines": raw_line_count,
		"existing_records": len(existing_visit_cds),
		"resolvable_patients": resolvable_patients,
		"resolvable_visits": resolvable_visits,
		# Source rows without a VISIT_CD are imported as prescriptions that hold no visit.
		"prescriptions_without_visit": len(novisit_keys),
		"prescriptions_without_visit_and_patient": sum(
			1 for key in novisit_keys if not parse_novisit_key(key)["patient"]
		),
		"sample_visit_cds": visit_cds[:5],
	}


def missing_visits_for_legacy_source(
	grouped: dict[str, dict],
	*,
	source_flag: str | None,
	exclude_visit_cds: set[str] | None = None,
) -> set[str]:
	"""Source visits that still have no legacy OP Patient Medication Order."""
	visit_links = _bulk_visit_links(list(grouped.keys()))
	existing = _bulk_existing_legacy_visit_cds(grouped, visit_links, source_flag=source_flag)
	missing = {visit_cd for visit_cd in grouped.keys() if visit_cd not in existing}
	if exclude_visit_cds:
		missing -= exclude_visit_cds
	return missing


def verify_legacy_visit_coverage(
	grouped: dict[str, dict],
	*,
	source_flag: str | None,
	sample_size: int = 20,
) -> dict:
	"""How much of a source workbook is present in Patient Medication Order."""
	missing = missing_visits_for_legacy_source(grouped, source_flag=source_flag)
	sample = sorted(missing, key=_visit_sort_key)
	return {
		"source_visits": len(grouped),
		"covered": len(grouped) - len(missing),
		"missing": len(missing),
		"sample_missing": sample[:sample_size],
	}


def duplicate_legacy_visit_pmos(sample_size: int = 20) -> dict:
	"""Visits that carry both a PATIENT_VISIT_PRESCRIPTION and a HIS PMO."""
	rows = frappe.db.sql(
		"""
		SELECT patient_encounter, visit_cd,
			SUM(IF(patient_visit_prescription = 1, 1, 0)) AS normal_count,
			SUM(IF(patient_visit_prescription_his = 1, 1, 0)) AS his_count
		FROM `tabPatient Medication Order`
		WHERE care_context = 'Patient Visit'
			AND legacy = 1
			AND docstatus != 2
			AND (patient_visit_prescription = 1 OR patient_visit_prescription_his = 1)
		GROUP BY COALESCE(NULLIF(patient_encounter, ''), NULLIF(visit_cd, ''), name)
		HAVING normal_count > 0 AND his_count > 0
		""",
		as_dict=True,
	)
	return {
		"duplicate_groups": len(rows),
		"sample": [row.get("patient_encounter") or row.get("visit_cd") for row in rows[:sample_size]],
	}



# ── Disk backed work queue (survives Redis expiry / worker restarts) ──────────


def _queue_dir(job: str) -> str:
	path = frappe.get_site_path("private", "files", QUEUE_ROOT_DIR, job)
	os.makedirs(path, exist_ok=True)
	return path


def _queue_file(job: str, name: str) -> str:
	return os.path.join(_queue_dir(job), name)


def _write_json(path: str, payload) -> None:
	"""Write atomically so an interrupted write never leaves a half queue behind."""
	tmp_path = f"{path}.tmp"
	with open(tmp_path, "w", encoding="utf-8") as handle:
		json.dump(payload, handle, default=str)
	os.replace(tmp_path, path)


def _read_json(path: str, default=None):
	if not os.path.exists(path):
		return default
	try:
		with open(path, encoding="utf-8") as handle:
			return json.load(handle)
	except (OSError, ValueError):
		return default


def _visit_sort_key(key: Any):
	return (0, cint(key)) if str(key).isdigit() else (1, str(key))


def queue_path(job: str) -> str:
	return os.path.join(frappe.get_site_path("private", "files", QUEUE_ROOT_DIR), job)


def clear_import_queue(job: str) -> None:
	path = queue_path(job)
	if not os.path.isdir(path):
		return
	for name in os.listdir(path):
		if name.startswith("batch-") or name in (QUEUE_META_FILE, QUEUE_KEYS_FILE):
			try:
				os.remove(os.path.join(path, name))
			except OSError:
				pass


def save_import_queue(
	job: str,
	*,
	file_url: str | None,
	grouped: dict[str, dict],
	medicine_lines: int,
	batch_size: int,
	extra_meta: dict | None = None,
) -> dict:
	"""Persist the parsed workbook to disk, one shard per import batch.

	Batches read their payload from these files, so a Redis flush or a cache TTL expiry
	can never mark the job complete before every visit was processed.
	"""
	clear_import_queue(job)
	batch_size = max(cint(batch_size), 1)
	visit_keys = sorted(grouped.keys(), key=_visit_sort_key)
	shard_count = 0
	for offset in range(0, len(visit_keys), batch_size):
		keys = visit_keys[offset : offset + batch_size]
		_write_json(
			_queue_file(job, f"batch-{shard_count:05d}.json"),
			{key: grouped[key] for key in keys},
		)
		shard_count += 1

	_write_json(_queue_file(job, QUEUE_KEYS_FILE), visit_keys)
	meta = {
		"job": job,
		"file_url": file_url,
		"total_visits": len(visit_keys),
		"medicine_lines": cint(medicine_lines),
		"batch_size": batch_size,
		"batch_count": shard_count,
		"created_at": str(now_datetime()),
	}
	if extra_meta:
		meta.update(extra_meta)
	_write_json(_queue_file(job, QUEUE_META_FILE), meta)
	return meta


def load_import_queue_meta(job: str) -> dict:
	return _read_json(_queue_file(job, QUEUE_META_FILE), {}) or {}


def load_import_queue_keys(job: str) -> list:
	return _read_json(_queue_file(job, QUEUE_KEYS_FILE), []) or []


def load_import_queue_batch(job: str, offset: int, *, batch_size: int) -> dict[str, dict]:
	batch_size = max(cint(batch_size), 1)
	offset = cint(offset)
	if offset % batch_size:
		return {}
	return _read_json(_queue_file(job, f"batch-{offset // batch_size:05d}.json"), {}) or {}


def save_queue_list(job: str, name: str, rows: list) -> str:
	path = _queue_file(job, name)
	_write_json(path, rows)
	return path


def load_queue_list(job: str, name: str) -> list:
	return _read_json(_queue_file(job, name), []) or []

