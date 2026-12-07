"""Import Oracle VISIT_00_01 Excel into Patient Visit records (all sheets)."""

from __future__ import annotations

import json
from datetime import date, datetime, time
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from healthcare.api.patient_info_import import (
	_cell_text,
	_clean_oracle_num,
	_excel_file_path,
	_parse_date_value,
	_parse_datetime_value,
	_require_admin,
	_yn_to_check,
)
from healthcare.api.patient_visit_practitioner import (
	consultant_name_from_admission,
	practitioner_name_from_link,
)
from healthcare.api.visit_diagnosis_sync import _resolve_inpatient_admission

PATIENT_VISIT_IMPORT_BATCH_SIZE = 500
CACHE_TTL = 7200
CACHE_KEYS = {
	"file_url": "healthcare:data_migration:patient_visit_import:file_url",
	"case_nos": "healthcare:data_migration:patient_visit_import:case_nos",
	"rows": "healthcare:data_migration:patient_visit_import:rows",
}

EXCEL_HEADER_MAP = {
	"VISIT_NUM": "case_no",
	"VISIT_DATE": "encounter_date",
	"VISIT_TYPE_NUM": "old_visit_type_",
	"VISIT_DOCTOR_NUM": "visit_doctor_num",
	"VISIT_PATIENT_NUM": "patient",
	"VISIT_DIAGNOSIS_DETAIL": "encounter_comment",
	"VISIT_DOCTOR_CHECKED_YN": "visit_doctor_checked",
	"VISIT_ALLERGIES_HISTORY": "visit_allergies_history",
	"VISIT_MEDICAL_HISTORY": "medical_history",
	"VISIT_PATIENT_SERIAL": "patient_serial",
	"SRV_TRANS_NUM": "srv_trans_no",
	"LAB_TRANS_NUM": "lab_trans_no",
	"IP_ADMISSION_NUM": "ip_admission_no",
	"RV_NUM": "rv_no",
	"BRANCH_NUM": "cost_center",
	"OP_VAT_NUM": "op_vat_no",
	"PATIENT_WEIGHT": "patient_weight",
	"VISIT_BP_1": "visit_bp_1",
	"VISIT_BP_2": "visit_bp2",
	"PRINT_COUNT": "print_count",
	"DAILY_TRANS_NUM": "daily_transfer_no",
}


def _normalize_header(cell: Any) -> str:
	if cell is None:
		return ""
	text = str(cell).strip().upper().replace(" ", "_")
	return EXCEL_HEADER_MAP.get(text, text.lower())


def _resolve_cost_center(branch_label: Any) -> str | None:
	from healthcare.api.discharge_checklist_import import _resolve_cost_center as resolve_cc

	return resolve_cc(branch_label)


def _resolve_practitioner_by_doctors_id(value: Any) -> str | None:
	code = _clean_oracle_num(value)
	if not code:
		return None
	if frappe.db.exists("Healthcare Practitioner", code):
		return code
	return frappe.db.get_value("Healthcare Practitioner", {"doctors_id": code}, "name")


def _default_company() -> str | None:
	company = frappe.defaults.get_global_default("company")
	if company and frappe.db.exists("Company", company):
		return company
	rows = frappe.get_all("Company", pluck="name", limit=1)
	return rows[0] if rows else None


def _parse_sheet_rows(ws, *, datemode: int = 0) -> list[dict]:
	rows_iter = ws.iter_rows(values_only=True)
	try:
		header_row = next(rows_iter)
	except StopIteration:
		return []

	headers = [_normalize_header(h) for h in header_row]
	parsed: list[dict] = []
	for raw in rows_iter:
		if not raw or all(cell is None or str(cell).strip() == "" for cell in raw):
			continue
		row: dict[str, Any] = {}
		for idx, key in enumerate(headers):
			if not key or idx >= len(raw):
				continue
			row[key] = raw[idx]
		case_no = _clean_oracle_num(row.get("case_no"))
		if not case_no:
			continue
		row["case_no"] = case_no
		row["patient"] = _clean_oracle_num(row.get("patient"))
		enc_date = _parse_date_value(row.get("encounter_date"), datemode=datemode)
		if enc_date:
			row["encounter_date"] = enc_date
		parsed.append(row)
	return parsed


def _parse_excel_rows(file_url: str) -> list[dict]:
	try:
		import openpyxl
	except ImportError:
		frappe.throw(
			_("openpyxl is required to read Excel files. Install it in the bench environment: pip install openpyxl")
		)

	path = _excel_file_path(file_url)
	wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
	seen: set[str] = set()
	parsed: list[dict] = []
	try:
		for sheet_name in wb.sheetnames:
			rows = _parse_sheet_rows(wb[sheet_name])
			for row in rows:
				case_no = row.get("case_no")
				if not case_no or case_no in seen:
					continue
				seen.add(case_no)
				parsed.append(row)
	finally:
		wb.close()
	return parsed


def _encounter_time_from_row(row: dict) -> str:
	raw = row.get("encounter_date")
	if isinstance(raw, datetime):
		return raw.strftime("%H:%M:%S")
	dt = _parse_datetime_value(raw)
	if dt:
		return dt.strftime("%H:%M:%S")
	return "00:00:00"


def _build_patient_visit_fields(row: dict) -> dict[str, Any]:
	patient = row.get("patient")
	# Excel / Oracle text dates like "03-JUL-26" must be parsed — MySQL rejects them raw.
	raw_encounter = row.get("encounter_date")
	if isinstance(raw_encounter, datetime):
		encounter_date = getdate(raw_encounter)
	elif isinstance(raw_encounter, date):
		encounter_date = raw_encounter
	else:
		encounter_date = _parse_date_value(raw_encounter)

	fields: dict[str, Any] = {
		"case_no": row.get("case_no"),
		"patient": patient,
		"encounter_date": encounter_date,
		"encounter_time": _encounter_time_from_row(row),
		"status": "Completed",
		"old_visit_type_": _cell_text(row.get("old_visit_type_")),
		"encounter_comment": _cell_text(row.get("encounter_comment")),
		"visit_doctor_checked": _yn_to_check(row.get("visit_doctor_checked")),
		"visit_allergies_history": _cell_text(row.get("visit_allergies_history")),
		"medical_history": _cell_text(row.get("medical_history")),
		"patient_serial": _clean_oracle_num(row.get("patient_serial")),
		"srv_trans_no": _clean_oracle_num(row.get("srv_trans_no")),
		"lab_trans_no": _clean_oracle_num(row.get("lab_trans_no")),
		"ip_admission_no": _clean_oracle_num(row.get("ip_admission_no")),
		"rv_no": _clean_oracle_num(row.get("rv_no")),
		"op_vat_no": _clean_oracle_num(row.get("op_vat_no")),
		"patient_weight": _cell_text(row.get("patient_weight")),
		"visit_bp_1": _cell_text(row.get("visit_bp_1")),
		"visit_bp2": _cell_text(row.get("visit_bp2")),
		"print_count": _clean_oracle_num(row.get("print_count")),
		"daily_transfer_no": _clean_oracle_num(row.get("daily_transfer_no")),
	}

	# Always keep Oracle VISIT_DOCTOR_NUM. Practitioner link is best-effort — if the
	# Healthcare Practitioner did not exist at import time (or is missing), UI falls
	# back to Oracle User via old_visit_doctor.
	doctor_num = _clean_oracle_num(row.get("visit_doctor_num"))
	if doctor_num:
		fields["old_visit_doctor"] = doctor_num

	practitioner = _resolve_practitioner_by_doctors_id(doctor_num)
	if practitioner:
		fields["practitioner"] = practitioner
		practitioner_name = practitioner_name_from_link(practitioner)
		if practitioner_name:
			fields["practitioner_name"] = practitioner_name

	cc = _resolve_cost_center(row.get("cost_center"))
	if cc:
		fields["cost_center"] = cc

	admission_num = fields.get("ip_admission_no")
	admission_name = None
	if admission_num:
		admission_name = _resolve_inpatient_admission(admission_num, patient)
		if admission_name:
			fields["inpatient_record"] = admission_name

	if not fields.get("practitioner_name") and admission_name:
		consultant_name = consultant_name_from_admission(admission_name)
		if consultant_name:
			fields["practitioner_name"] = consultant_name

	company = _default_company()
	if company:
		fields["company"] = company

	return {key: value for key, value in fields.items() if value not in (None, "")}


def _default_gender() -> str:
	for name in ("Male", "Female"):
		if frappe.db.exists("Gender", name):
			return name
	rows = frappe.get_all("Gender", pluck="name", limit=1)
	return rows[0] if rows else "Male"


def ensure_patient_for_legacy_import(file_no: str) -> dict:
	"""Create a minimal Patient when legacy import references an unknown file number."""
	file_no = _clean_oracle_num(file_no)
	if not file_no:
		return {"status": "skip", "file_no": ""}
	if frappe.db.sql("select name from `tabPatient` where name=%s limit 1", file_no):
		return {"status": "existing", "file_no": file_no, "patient": file_no}

	doc = frappe.new_doc("Patient")
	doc.file_no = file_no
	doc.patient_name = _("Patient {0}").format(file_no)
	doc.sex = _default_gender()
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.from_legacy_import = True
	doc.insert(ignore_permissions=True)
	return {"status": "created", "file_no": file_no, "patient": file_no}


def _is_sr_stub_patient_visit(doc_or_row) -> bool:
	"""True for Service Request auto-created stubs (safe to patch patient too).

	Normal July/Nov VISIT_00_01 imports also have a blank visit_type, so creation
	day + patient=visit collision are required — never treat the bulk import as stubs.
	"""
	patient = (getattr(doc_or_row, "patient", None) or "").strip()
	name = (getattr(doc_or_row, "name", None) or "").strip()
	case_no = (getattr(doc_or_row, "case_no", None) or "").strip()
	if patient and patient in {name, case_no}:
		return True
	creation = getattr(doc_or_row, "creation", None)
	created_day = str(creation)[:10] if creation else ""
	visit_type = (getattr(doc_or_row, "visit_type", None) or "").strip()
	return created_day == "2026-12-02" and not visit_type


# Never overwrite these on an existing / identity-matched visit.
_EXISTING_VISIT_LOCK_KEYS = frozenset(
	{
		"name",
		"case_no",
		"patient",
		"patient_name",
		"encounter_date",
		"encounter_time",
		"status",
		"docstatus",
		"naming_series",
		"company",
		"visit_type",  # desk visit type link stays; old_visit_type_ can still blank-fill
	}
)


def _blank_fill_existing_patient_visit(visit_name: str, fields: dict[str, Any]) -> dict:
	"""Fill only blank fields on an existing visit. Never duplicates or overwrites."""
	meta = frappe.get_meta("Patient Visit")
	wanted = ["name", "case_no", "patient", "visit_type", "creation", "docstatus"]
	for key in fields:
		if key in _EXISTING_VISIT_LOCK_KEYS:
			continue
		if meta.has_field(key) and key not in wanted:
			wanted.append(key)
	# Always load the common blank-fill targets even if absent from this row.
	for key in (
		"cost_center",
		"old_visit_doctor",
		"practitioner",
		"practitioner_name",
		"old_visit_type_",
		"encounter_comment",
		"patient_name",
	):
		if key not in wanted and meta.has_field(key):
			wanted.append(key)

	current = frappe.db.get_value("Patient Visit", visit_name, wanted, as_dict=True)
	if not current:
		return {"status": "exists_skip", "case_no": visit_name, "submitted": False}

	sets: list[str] = []
	vals: list = []

	# SR stubs only: correct wrong patient=visit collision.
	if _is_sr_stub_patient_visit(current):
		incoming_patient = fields.get("patient")
		if incoming_patient and (current.patient or "") != incoming_patient:
			sets.append("patient=%s")
			vals.append(incoming_patient)
			if meta.has_field("patient_name"):
				from healthcare.api.service_request_visit_import import _patient_display_name

				pname = _patient_display_name(incoming_patient) or incoming_patient
				sets.append("patient_name=%s")
				vals.append(pname)

	for key, incoming in fields.items():
		if key in _EXISTING_VISIT_LOCK_KEYS or incoming in (None, ""):
			continue
		if not meta.has_field(key):
			continue
		if current.get(key) not in (None, ""):
			continue
		sets.append(f"`{key}`=%s")
		vals.append(incoming)

	if not sets:
		return {
			"status": "exists_skip",
			"case_no": visit_name,
			"submitted": cint(current.docstatus) == 1,
		}

	vals.append(visit_name)
	frappe.db.sql(
		f"update `tabPatient Visit` set {', '.join(sets)} where name=%s",
		tuple(vals),
	)
	return {
		"status": "updated",
		"case_no": visit_name,
		"submitted": cint(current.docstatus) == 1,
	}


def _existing_visit_by_identity(
	patient: str,
	encounter_date,
	visit_type_code: str | None,
	*,
	oracle_case_no: str | None = None,
) -> str | None:
	"""Same patient + date + visit type (legacy code or Patient Visit Type.legacy_code).

	Desk visits often use a new case_no (e.g. 1005174) while Oracle still has 859204.
	Also matches when the original already stores Oracle VISIT_NUM in old_trans_num.
	"""
	oracle_case_no = _clean_oracle_num(oracle_case_no)
	if oracle_case_no and frappe.db.has_column("Patient Visit", "old_trans_num"):
		by_oracle = frappe.db.get_value(
			"Patient Visit",
			{"old_trans_num": oracle_case_no, "docstatus": ("<", 2)},
			"name",
		)
		if by_oracle:
			return by_oracle

	patient = (patient or "").strip()
	day = str(getdate(encounter_date))[:10] if encounter_date else ""
	type_key = _clean_oracle_num(visit_type_code)
	if not patient or not day or not type_key:
		return None
	rows = frappe.db.sql(
		"""
		select pv.name
		from `tabPatient Visit` pv
		left join `tabPatient Visit Type` pvt on pvt.name = pv.visit_type
		where pv.docstatus < 2
			and pv.patient = %s
			and pv.encounter_date = %s
			and (
				ifnull(pv.old_visit_type_, '') = %s
				or ifnull(pvt.legacy_code, '') = %s
			)
		order by pv.creation asc
		limit 1
		""",
		(patient, day, type_key, type_key),
	)
	return rows[0][0] if rows else None


def upsert_patient_visit_from_row(row: dict) -> dict:
	"""Create only when no visit exists for this case_no or identity.

	If a visit already exists (same case_no, or same patient + date + visit type),
	never create another — only blank-fill missing values from Oracle.
	"""
	case_no = row.get("case_no")
	patient = row.get("patient")
	patient_created = False
	if not patient:
		return {"status": "skip_no_patient", "case_no": case_no}
	if not frappe.db.exists("Patient", patient):
		patient_result = ensure_patient_for_legacy_import(patient)
		if patient_result.get("status") == "created":
			patient_created = True
		elif patient_result.get("status") != "existing":
			return {"status": "skip_no_patient", "case_no": case_no}

	fields = _build_patient_visit_fields(row)
	if not fields.get("encounter_date"):
		return {"status": "skip_no_date", "case_no": case_no}

	existing_name = None
	if frappe.db.exists("Patient Visit", case_no):
		existing_name = case_no
	else:
		existing_name = _existing_visit_by_identity(
			patient,
			fields.get("encounter_date"),
			fields.get("old_visit_type_") or row.get("old_visit_type_"),
			oracle_case_no=case_no,
		)

	if existing_name:
		outcome = _blank_fill_existing_patient_visit(existing_name, fields)
		outcome["patient_created"] = False
		outcome["matched_visit"] = existing_name
		if existing_name != case_no:
			try:
				from healthcare.api.visit_diagnosis_sync import _remember_oracle_visit_number

				_remember_oracle_visit_number(existing_name, case_no)
			except Exception:
				pass
			outcome["identity_match"] = 1
		return outcome

	doc = frappe.new_doc("Patient Visit")
	doc.update(fields)
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.from_legacy_import = True
	doc.insert(ignore_permissions=True)
	action = "created"

	submitted = False
	if doc.docstatus == 0:
		doc.flags.ignore_validate = True
		doc.flags.from_legacy_import = True
		try:
			doc.submit()
			submitted = True
		except Exception:
			frappe.log_error(title=f"Legacy patient visit submit failed: {case_no}")

	return {
		"status": action,
		"case_no": case_no,
		"submitted": submitted,
		"patient_created": patient_created,
	}


def _collect_patients_to_create(rows: list[dict], *, sample_limit: int = 20) -> dict:
	sample: list[dict] = []
	seen_cases: set[str] = set()
	unique_file_nos: set[str] = set()
	missing_count = 0

	for row in rows:
		patient = (row.get("patient") or "").strip()
		case_no = (row.get("case_no") or "").strip()
		if not patient:
			continue
		if frappe.db.exists("Patient", patient):
			continue
		missing_count += 1
		unique_file_nos.add(patient)
		if case_no not in seen_cases and len(seen_cases) < sample_limit:
			seen_cases.add(case_no)
			sample.append({"case_no": case_no, "patient": patient})

	return {
		"patients_to_create": missing_count,
		"unique_patients_to_create": len(unique_file_nos),
		"sample_patients_to_create": sample,
	}


def parse_and_cache_excel(file_url: str) -> dict:
	rows = _parse_excel_rows(file_url)
	by_case_no = {row["case_no"]: row for row in rows}
	case_nos = sorted(by_case_no.keys())

	frappe.cache().set_value(CACHE_KEYS["file_url"], file_url, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(CACHE_KEYS["case_nos"], case_nos, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(
		CACHE_KEYS["rows"],
		json.dumps(by_case_no, default=str),
		expires_in_sec=CACHE_TTL,
	)

	existing = sum(1 for case_no in case_nos if frappe.db.exists("Patient Visit", case_no))
	patients_detail = _collect_patients_to_create(rows)

	return {
		"excel_rows": len(rows),
		"visits": len(case_nos),
		"existing_visits": existing,
		"patients_to_create": patients_detail["patients_to_create"],
		"unique_patients_to_create": patients_detail["unique_patients_to_create"],
		"sample_patients_to_create": patients_detail["sample_patients_to_create"],
		"sample_case_nos": case_nos[:5],
	}


def _load_cached_rows() -> dict[str, dict]:
	raw = frappe.cache().get_value(CACHE_KEYS["rows"])
	if not raw:
		return {}
	if isinstance(raw, dict):
		return raw
	return json.loads(raw)


@frappe.whitelist()
def preview_patient_visit_import(file_url: str) -> dict:
	_require_admin()
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the VISIT_00_01 Excel file."))
	return parse_and_cache_excel(file_url)


def run_patient_visit_import_batch(offset: int = 0) -> dict:
	case_nos = frappe.cache().get_value(CACHE_KEYS["case_nos"]) or []
	rows_by_case = _load_cached_rows()
	if not case_nos or not rows_by_case:
		return {"processed": offset, "done": True, "batch_count": 0}

	batch_keys = case_nos[offset : offset + PATIENT_VISIT_IMPORT_BATCH_SIZE]
	if not batch_keys:
		return {"processed": offset, "done": True, "batch_count": 0}

	created = updated = exists_skip = skip_no_patient = skip_no_date = submitted = patients_created = 0
	errors: list[str] = []

	for case_no in batch_keys:
		row = rows_by_case.get(case_no) or {}
		try:
			result = upsert_patient_visit_from_row(row)
			status = result.get("status")
			if status == "created":
				created += 1
			elif status == "updated":
				updated += 1
			elif status == "exists_skip":
				exists_skip += 1
			elif status == "skip_no_patient":
				skip_no_patient += 1
			elif status == "skip_no_date":
				skip_no_date += 1
			if result.get("submitted"):
				submitted += 1
			if result.get("patient_created"):
				patients_created += 1
		except Exception:
			errors.append(f"{case_no}: {frappe.get_traceback()}")
			frappe.log_error(title=f"Patient visit import failed: {case_no}")

	frappe.db.commit()
	processed = offset + len(batch_keys)
	return {
		"processed": processed,
		"done": len(batch_keys) < PATIENT_VISIT_IMPORT_BATCH_SIZE,
		"batch_count": len(batch_keys),
		"created": created,
		"updated": updated,
		"exists_skip": exists_skip,
		"skip_no_patient": skip_no_patient,
		"skip_no_date": skip_no_date,
		"submitted": submitted,
		"patients_created": patients_created,
		"errors": len(errors),
	}


@frappe.whitelist()
def backfill_old_visit_doctor_from_dump(dry_run: int | bool = 0) -> dict:
	"""Fill ``old_visit_doctor`` on visits that have no Consultation Doctor.

	Only updates rows where ``practitioner`` is blank and ``old_visit_doctor`` is
	blank. Source is Desktop / uploaded VISIT_00_01 (VISIT_DOCTOR_NUM). Does not
	rewrite practitioner or other fields.
	"""
	_require_admin()
	dry_run = int(dry_run or 0)

	from healthcare.api.stub_visit_patient_cleanup import _dump_visit_row_map

	targets = frappe.db.sql(
		"""
		select name, case_no
		from `tabPatient Visit`
		where ifnull(practitioner, '') = ''
			and ifnull(old_visit_doctor, '') = ''
		""",
		as_dict=True,
	)
	keys: set[str] = set()
	for row in targets:
		for key in (row.case_no, row.name):
			cleaned = _clean_oracle_num(key)
			if cleaned:
				keys.add(cleaned)

	dump_rows = _dump_visit_row_map(keys)
	updates: list[tuple[str, str]] = []
	missing_dump = 0
	for row in targets:
		doctor = None
		for key in (_clean_oracle_num(row.case_no), _clean_oracle_num(row.name)):
			if not key:
				continue
			raw = dump_rows.get(key) or {}
			doctor = _clean_oracle_num(raw.get("visit_doctor_num"))
			if doctor:
				break
		if not doctor:
			missing_dump += 1
			continue
		updates.append((doctor, row.name))

	if dry_run:
		return {
			"dry_run": 1,
			"blank_practitioner": len(targets),
			"will_update": len(updates),
			"missing_dump_doctor": missing_dump,
			"sample": [{"visit": v, "old_visit_doctor": d} for d, v in updates[:20]],
		}

	updated = 0
	for start in range(0, len(updates), 500):
		chunk = updates[start : start + 500]
		for doctor, visit_name in chunk:
			frappe.db.sql(
				"""
				update `tabPatient Visit`
				set old_visit_doctor=%s
				where name=%s
					and ifnull(practitioner, '') = ''
					and ifnull(old_visit_doctor, '') = ''
				""",
				(doctor, visit_name),
			)
			updated += 1
		frappe.db.commit()

	return {
		"blank_practitioner": len(targets),
		"updated": updated,
		"missing_dump_doctor": missing_dump,
		"sample": [{"visit": v, "old_visit_doctor": d} for d, v in updates[:20]],
		"message": _("Updated old_visit_doctor on {0} Patient Visits (blank Consultation Doctor only).").format(
			updated
		),
	}
