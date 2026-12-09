"""Import Oracle IP_DOCTOR_REQUEST_01 Excel into Doctor Order rows."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr, get_datetime

from healthcare.api.discharge_checklist_import import _resolve_cost_center
from healthcare.api.patient_appointment_old_status_backfill import ensure_healthcare_practitioner
from healthcare.api.patient_info_import import (
	_cell_text,
	_clean_oracle_num,
	_excel_file_path,
	_require_admin,
)
from healthcare.api.patient_visit_import import ensure_patient_for_legacy_import
from healthcare.api.visit_diagnoses_op_import import (
	_legacy_data_datetime,
	_parse_posting_datetime,
	_truncate_data,
)
from healthcare.api.visit_diagnosis_sync import _resolve_inpatient_admission

IP_DOCTOR_REQUEST_IMPORT_BATCH_SIZE = 500
CREATION_BACKFILL_BATCH_SIZE = 1000
CACHE_TTL = 7200
CACHE_KEYS = {
	"file_url": "healthcare:data_migration:ip_doctor_request_import:file_url",
	"row_keys": "healthcare:data_migration:ip_doctor_request_import:row_keys",
	"rows": "healthcare:data_migration:ip_doctor_request_import:rows",
}

# Oracle DOC_NUM values that must map to a different Healthcare Practitioner.
DOCTOR_NUM_REMAP = {
	"337": "98",
}

EXCEL_HEADER_MAP = {
	"TRANS_NUM": "trans_num",
	"TRANS_DATE": "trans_date",
	"DOC_ORDER_DESC": "doc_order_desc",
	"ADMISSION_NUM": "admission_num",
	"PATIENT_NUM": "patient_num",
	"DOC_NUM": "doc_num",
	"DOC_DATE": "doc_date",
	"NURSES_NUM": "nurses_num",
	"NURSES_DATE": "nurses_date",
	"NURSES_REMARKS": "nurses_remarks",
	"JOB_STATUS": "job_status",
	"BRANCH_NUM": "branch_num",
	"CR_ID": "cr_id",
	"CR_DATE": "cr_date",
	"UP_ID": "up_id",
	"UP_DATE": "up_date",
	"REQUEST_TYPE": "request_type",
}


def _normalize_header(cell: Any) -> str:
	if cell is None:
		return ""
	text = str(cell).strip().upper().replace(" ", "_")
	return EXCEL_HEADER_MAP.get(text, text.lower())


def _map_status(value: Any) -> str:
	text = _cell_text(value)
	if not text:
		return "Pending"
	lower = text.lower()
	if lower in ("finished", "complete", "completed"):
		return "Finished"
	if lower in ("canceled", "cancelled"):
		return "Canceled"
	if lower == "pending":
		return "Pending"
	return text


def _apply_patient_fetch_fields(fields: dict[str, Any], patient: str | None) -> None:
	if not patient or not frappe.db.exists("Patient", patient):
		return
	patient_name = frappe.db.get_value("Patient", patient, "patient_name")
	if patient_name:
		fields["patient_name"] = _truncate_data(patient_name)


def _apply_doctor_fetch_fields(fields: dict[str, Any], doctor: str | None) -> None:
	if not doctor or not frappe.db.exists("Healthcare Practitioner", doctor):
		return
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		doctor,
		["practitioner_name", "department"],
		as_dict=True,
	)
	if not row:
		return
	if row.practitioner_name:
		fields["doctor_name"] = _truncate_data(row.practitioner_name)
	if row.department and frappe.db.exists("Medical Department", row.department):
		fields["department"] = row.department


def _resolve_doctor_code(doc_num: Any) -> str | None:
	"""Resolve DOC_NUM to Healthcare Practitioner without creating records (preview-safe)."""
	code = _clean_oracle_num(doc_num)
	if not code:
		return None
	if frappe.db.exists("Healthcare Practitioner", code):
		return code
	return frappe.db.get_value("Healthcare Practitioner", {"doctors_id": code}, "name")


def _order_description(value: Any) -> str:
	text = _cell_text(value)
	return text if text else "-"


def _parse_sheet_rows(ws) -> list[dict]:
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

		trans_num = _clean_oracle_num(row.get("trans_num"))
		if not trans_num:
			continue

		row["trans_num"] = trans_num
		row["admission_num"] = _clean_oracle_num(row.get("admission_num"))
		row["patient_num"] = _clean_oracle_num(row.get("patient_num"))
		row["doc_num"] = _clean_oracle_num(row.get("doc_num"))
		row["doc_order_desc"] = _cell_text(row.get("doc_order_desc"))
		row["job_status"] = _cell_text(row.get("job_status"))
		row["request_type"] = _cell_text(row.get("request_type"))
		row["cr_id"] = _clean_oracle_num(row.get("cr_id"))
		row["up_id"] = _clean_oracle_num(row.get("up_id"))
		row["trans_date"] = row.get("trans_date")
		row["doc_date"] = row.get("doc_date")
		row["cr_date"] = row.get("cr_date")
		row["up_date"] = row.get("up_date")
		row["branch_num"] = row.get("branch_num")
		parsed.append(row)
	return parsed


def _parse_excel_rows(file_url: str) -> tuple[list[dict], dict[str, int]]:
	try:
		import openpyxl
	except ImportError:
		frappe.throw(
			_("openpyxl is required to read Excel files. Install it in the bench environment: pip install openpyxl")
		)

	path = _excel_file_path(file_url)
	wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
	by_key: dict[str, dict] = {}
	sheet_row_counts: dict[str, int] = {}
	try:
		for sheet_name in wb.sheetnames:
			sheet_rows = _parse_sheet_rows(wb[sheet_name])
			sheet_row_counts[sheet_name] = len(sheet_rows)
			for row in sheet_rows:
				by_key[row["trans_num"]] = row
	finally:
		wb.close()
	return list(by_key.values()), sheet_row_counts


def _ensure_doctor_order_legacy_columns() -> None:
	"""Add columns used by legacy IP_DOCTOR_REQUEST_01 import if missing."""
	columns = {
		"oracle_trans_num": "varchar(140) NULL",
		"legacy_nurse_id": "varchar(140) NULL",
		"legacy_nurse_name": "varchar(140) NULL",
	}
	for fieldname, ddl in columns.items():
		try:
			if frappe.db.has_column("Doctor Order", fieldname):
				continue
		except Exception:
			pass
		try:
			frappe.db.sql(
				f"ALTER TABLE `tabDoctor Order` ADD COLUMN `{fieldname}` {ddl}"
			)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()


def _ensure_oracle_trans_num_column() -> None:
	_ensure_doctor_order_legacy_columns()


def _resolve_legacy_nurse(nurses_num: Any) -> tuple[str, str]:
	"""Oracle NURSES_NUM → (legacy_nurse_id, legacy_nurse_name from Oracle User)."""
	from healthcare.api.usr_00_01_import import get_user_name

	code = _clean_oracle_num(nurses_num) or ""
	if not code:
		return "", ""
	return code, _truncate_data(get_user_name(code) or "") or ""


def _remap_doctor_num(doc_num: Any) -> str:
	code = _clean_oracle_num(doc_num) or ""
	return DOCTOR_NUM_REMAP.get(code, code)


def _next_doctor_order_trans_no() -> str:
	"""Next free numeric Doctor Order id after the highest existing number."""
	from healthcare.api.utils.api_utility import get_next_transaction_number

	candidate = str(get_next_transaction_number("Doctor Order", fieldname="trans_no"))
	# Guard collisions on name as well as trans_no.
	while frappe.db.exists("Doctor Order", candidate) or frappe.db.exists(
		"Doctor Order", {"trans_no": candidate}
	):
		try:
			candidate = str(int(candidate) + 1)
		except Exception:
			candidate = get_next_transaction_number("Doctor Order", fieldname="trans_no")
	return candidate


def _find_remapped_doctor_order(oracle_trans_num: str) -> str | None:
	_ensure_oracle_trans_num_column()
	return frappe.db.get_value(
		"Doctor Order", {"oracle_trans_num": oracle_trans_num}, "name"
	)


def _existing_matches_oracle_row(existing_name: str, row: dict) -> bool:
	"""True when the ERPNext Doctor Order is the migrated Oracle row (not a desk clash)."""
	doc = frappe.db.get_value(
		"Doctor Order",
		existing_name,
		["patient", "doctor", "oracle_trans_num"],
		as_dict=True,
	)
	if not doc:
		return False
	if frappe.db.has_column("Doctor Order", "oracle_trans_num") and doc.get(
		"oracle_trans_num"
	) == row.get("trans_num"):
		return True
	oracle_patient = row.get("patient_num") or ""
	oracle_doctor_raw = _clean_oracle_num(row.get("doc_num")) or ""
	oracle_doctor = _remap_doctor_num(row.get("doc_num"))
	erp_patient = cstr(doc.patient or "")
	erp_doctor = cstr(doc.doctor or "")
	if oracle_patient and erp_patient and oracle_patient != erp_patient:
		return False
	# Same Oracle doctor (raw or remapped target) counts as a match — e.g. 337→98.
	if oracle_doctor and erp_doctor:
		if erp_doctor not in {oracle_doctor, oracle_doctor_raw} and oracle_doctor_raw not in {
			erp_doctor,
			DOCTOR_NUM_REMAP.get(erp_doctor, erp_doctor),
		}:
			return False
	return True


def _blank_fill_doctor_order(name: str, fields: dict[str, Any]) -> dict[str, int]:
	"""Fill legacy nurse / status / doctor on an existing Oracle-matched order.

	Legacy nurse uses Oracle User (legacy_nurse_id / legacy_nurse_name). The new-system
	``nurse`` Link is cleared when correcting a prior mistaken HP mapping.
	"""
	stats = {"nurse_filled": 0, "status_updated": 0, "doctor_fixed": 0}
	if not name or not fields:
		return stats
	_ensure_doctor_order_legacy_columns()
	want_fields = [
		"nurse",
		"nurse_name",
		"nurse_entry_date",
		"nurses_remarks",
		"status",
		"doctor",
		"doctor_name",
		"legacy_nurse_id",
		"legacy_nurse_name",
	]
	current = frappe.db.get_value("Doctor Order", name, want_fields, as_dict=True)
	if not current:
		return stats
	updates: dict[str, Any] = {}

	legacy_id = fields.get("legacy_nurse_id")
	if legacy_id:
		need_legacy = (current.legacy_nurse_id or "") != legacy_id or not (
			current.legacy_nurse_name or ""
		).strip()
		# Also correct rows where nurse was wrongly set from Healthcare Practitioner.
		wrong_hp_nurse = bool(current.nurse) and not (current.legacy_nurse_id or "").strip()
		if need_legacy or wrong_hp_nurse:
			updates["legacy_nurse_id"] = legacy_id
			if fields.get("legacy_nurse_name"):
				updates["legacy_nurse_name"] = fields["legacy_nurse_name"]
			# Clear new-system nurse link on legacy rows.
			updates["nurse"] = None
			updates["nurse_name"] = None
			stats["nurse_filled"] = 1
	if fields.get("nurse_entry_date") and not current.nurse_entry_date:
		updates["nurse_entry_date"] = fields["nurse_entry_date"]
		stats["nurse_filled"] = 1
	if fields.get("nurses_remarks") and not (current.nurses_remarks or "").strip():
		updates["nurses_remarks"] = fields["nurses_remarks"]
		stats["nurse_filled"] = 1

	# Status: Oracle Finished should win over Pending on migrated rows.
	if fields.get("status") == "Finished" and (current.status or "Pending") == "Pending":
		updates["status"] = "Finished"
		stats["status_updated"] = 1
	# Doctor remap (337 → 98) when still on the bad code.
	if fields.get("doctor") and current.doctor in DOCTOR_NUM_REMAP:
		updates["doctor"] = fields["doctor"]
		if fields.get("doctor_name"):
			updates["doctor_name"] = fields["doctor_name"]
		stats["doctor_fixed"] = 1
	elif fields.get("doctor") and current.doctor == "337":
		updates["doctor"] = fields["doctor"]
		if fields.get("doctor_name"):
			updates["doctor_name"] = fields["doctor_name"]
		stats["doctor_fixed"] = 1
	if updates:
		# db_set None may need SQL for clearing Link fields.
		clear_nurse = "nurse" in updates and updates.get("nurse") is None
		if clear_nurse:
			updates.pop("nurse", None)
			updates.pop("nurse_name", None)
		if updates:
			frappe.db.set_value("Doctor Order", name, updates, update_modified=False)
		if clear_nurse:
			frappe.db.sql(
				"""
				UPDATE `tabDoctor Order`
				SET nurse = NULL, nurse_name = NULL
				WHERE name = %s
				""",
				(name,),
			)
	return stats


def _build_doctor_order_fields(row: dict) -> tuple[dict, dict]:
	stats = {"patient_created": 0, "practitioner_created": 0}
	patient = row.get("patient_num") or ""
	if patient:
		if not frappe.db.exists("Patient", patient):
			result = ensure_patient_for_legacy_import(patient)
			if result.get("status") == "created":
				stats["patient_created"] = 1
			elif result.get("status") != "existing":
				patient = ""
		if patient and not frappe.db.exists("Patient", patient):
			patient = ""

	admission = None
	if row.get("admission_num"):
		admission = _resolve_inpatient_admission(row["admission_num"], patient or None)

	doctor = ""
	doc_num = _remap_doctor_num(row.get("doc_num"))
	if doc_num:
		doctor, created = ensure_healthcare_practitioner(doc_num)
		if created:
			stats["practitioner_created"] = 1

	# Legacy nurse = Oracle USR_00_01 code/name. Do NOT map to Healthcare Practitioner.
	legacy_nurse_id, legacy_nurse_name = _resolve_legacy_nurse(row.get("nurses_num"))

	trans_date = _parse_posting_datetime(row.get("trans_date"))
	doc_date = _parse_posting_datetime(row.get("doc_date")) or trans_date
	nurse_entry_date = _parse_posting_datetime(row.get("nurses_date"))
	cost_center = _resolve_cost_center(row.get("branch_num"))

	fields: dict[str, Any] = {
		"trans_no": row["trans_num"],
		"trans_date": trans_date,
		"doctor_entry_date": doc_date,
		"doctor_order": _order_description(row.get("doc_order_desc")),
		"inpatient_admission": admission,
		"patient": patient or None,
		"doctor": doctor or None,
		"legacy_nurse_id": legacy_nurse_id or None,
		"legacy_nurse_name": legacy_nurse_name or None,
		"nurse_entry_date": nurse_entry_date,
		"nurses_remarks": _cell_text(row.get("nurses_remarks")) or None,
		"status": _map_status(row.get("job_status")),
		"cost_center": cost_center,
		"request": row.get("request_type") or None,
		"cr_id": row.get("cr_id") or None,
		"up_id": row.get("up_id") or None,
	}
	cr_date = _legacy_data_datetime(row.get("cr_date"))
	if cr_date:
		fields["cr_date"] = cr_date
	up_date = _legacy_data_datetime(row.get("up_date"))
	if up_date:
		fields["up_date"] = up_date

	if patient:
		_apply_patient_fetch_fields(fields, patient)
	if doctor:
		_apply_doctor_fetch_fields(fields, doctor)

	return {key: value for key, value in fields.items() if value not in (None, "")}, stats


def _legacy_creation_datetime(
	*,
	cr_date: Any = None,
	trans_date: Any = None,
	doctor_entry_date: Any = None,
) -> Any | None:
	"""Prefer Oracle CR_DATE, then Trans Date, then Doctor Entry Date."""
	for value in (cr_date, trans_date, doctor_entry_date):
		if value in (None, ""):
			continue
		parsed = _legacy_data_datetime(value) or _parse_posting_datetime(value)
		if not parsed:
			try:
				parsed = get_datetime(value)
			except Exception:
				parsed = None
		if not parsed:
			continue
		try:
			return get_datetime(parsed)
		except Exception:
			continue
	return None


def _set_doctor_order_creation(name: str, target) -> bool:
	"""Rewrite system creation/modified so the audit trail reads like the Oracle date."""
	if not name or not target:
		return False
	try:
		target_dt = get_datetime(target)
	except Exception:
		return False
	current = frappe.db.get_value("Doctor Order", name, ["creation", "modified"], as_dict=True)
	if not current:
		return False
	if current.creation and get_datetime(current.creation) == target_dt:
		if current.modified and get_datetime(current.modified) == target_dt:
			return False
	frappe.db.sql(
		"""
		UPDATE `tabDoctor Order`
		SET creation = %s, modified = %s
		WHERE name = %s
		""",
		(target_dt, target_dt, name),
	)
	return True


def upsert_doctor_order_from_row(row: dict) -> dict:
	"""Create/repair Doctor Order from Oracle TRANS_NUM.

	- Matching existing Oracle row: blank-fill nurse/status/doctor only (no duplicate).
	- ID clash (desk order already owns the number): create under a new ID and store
	  ``oracle_trans_num``.
	- Missing: create with Oracle TRANS_NUM as name.
	"""
	_ensure_oracle_trans_num_column()
	trans_num = row.get("trans_num")
	if not trans_num:
		return {"status": "skip_no_trans_num"}

	fields, side_stats = _build_doctor_order_fields(row)
	used_placeholder = not _cell_text(row.get("doc_order_desc"))

	# Already remapped under a new ERPNext id?
	remapped = _find_remapped_doctor_order(trans_num)
	if remapped:
		fill = _blank_fill_doctor_order(remapped, fields)
		return {
			"status": "exists_skip",
			"trans_num": trans_num,
			"name": remapped,
			"remapped": 1,
			**fill,
			**side_stats,
		}

	if frappe.db.exists("Doctor Order", trans_num):
		if _existing_matches_oracle_row(trans_num, row):
			fill = _blank_fill_doctor_order(trans_num, fields)
			return {
				"status": "exists_skip",
				"trans_num": trans_num,
				"name": trans_num,
				**fill,
				**side_stats,
			}
		# ID clash: keep desk order, migrate Oracle content under a new number.
		new_id = _next_doctor_order_trans_no()
		fields["trans_no"] = new_id
		fields["oracle_trans_num"] = trans_num
		action = "created_remapped"
	else:
		fields["trans_no"] = trans_num
		fields["oracle_trans_num"] = trans_num
		action = "created"
		new_id = trans_num

	doc = frappe.new_doc("Doctor Order")
	# Keep legacy-only columns for db_set — DocType meta may not expose them until migrate.
	oracle_trans_num = fields.pop("oracle_trans_num", trans_num)
	legacy_nurse_id = fields.pop("legacy_nurse_id", None)
	legacy_nurse_name = fields.pop("legacy_nurse_name", None)
	doc.update(fields)
	doc.flags.ignore_validate = True
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.legacy_import = True
	doc.insert(ignore_permissions=True)
	post_insert: dict[str, Any] = {}
	if oracle_trans_num and frappe.db.has_column("Doctor Order", "oracle_trans_num"):
		post_insert["oracle_trans_num"] = oracle_trans_num
	if legacy_nurse_id and frappe.db.has_column("Doctor Order", "legacy_nurse_id"):
		post_insert["legacy_nurse_id"] = legacy_nurse_id
	if legacy_nurse_name and frappe.db.has_column("Doctor Order", "legacy_nurse_name"):
		post_insert["legacy_nurse_name"] = legacy_nurse_name
	# Legacy import must not keep a Healthcare Practitioner on nurse.
	frappe.db.sql(
		"""
		UPDATE `tabDoctor Order`
		SET nurse = NULL, nurse_name = NULL
		WHERE name = %s
		""",
		(doc.name,),
	)
	if post_insert:
		frappe.db.set_value("Doctor Order", doc.name, post_insert, update_modified=False)

	legacy_creation = _legacy_creation_datetime(
		cr_date=row.get("cr_date") or fields.get("cr_date"),
		trans_date=fields.get("trans_date") or row.get("trans_date"),
		doctor_entry_date=fields.get("doctor_entry_date") or row.get("doc_date"),
	)
	creation_backfilled = False
	if legacy_creation:
		creation_backfilled = _set_doctor_order_creation(doc.name, legacy_creation)

	return {
		"status": action,
		"trans_num": trans_num,
		"name": doc.name,
		"new_id": new_id if action == "created_remapped" else doc.name,
		"placeholder_description": used_placeholder,
		"creation_backfilled": creation_backfilled,
		**side_stats,
	}


def preview_doctor_order_creation_backfill() -> dict:
	"""How many Doctor Orders still show import-day creation instead of Oracle dates."""
	_require_admin()
	total = frappe.db.count("Doctor Order")
	needs = frappe.db.sql(
		"""
		SELECT COUNT(*) FROM `tabDoctor Order`
		WHERE COALESCE(trans_date, doctor_entry_date) IS NOT NULL
		  AND (
			creation IS NULL
			OR DATE(creation) <> DATE(COALESCE(trans_date, doctor_entry_date))
			OR modified IS NULL
			OR DATE(modified) <> DATE(COALESCE(trans_date, doctor_entry_date))
		  )
		"""
	)[0][0]
	samples = frappe.db.sql(
		"""
		SELECT name, creation, trans_date, doctor_entry_date, cr_date
		FROM `tabDoctor Order`
		WHERE COALESCE(trans_date, doctor_entry_date) IS NOT NULL
		  AND (
			creation IS NULL
			OR DATE(creation) <> DATE(COALESCE(trans_date, doctor_entry_date))
		  )
		ORDER BY CAST(name AS UNSIGNED)
		LIMIT 10
		""",
		as_dict=True,
	)
	return {
		"total_orders": total,
		"needs_backfill": needs,
		"sample": [
			{
				"name": row.name,
				"creation": str(row.creation) if row.creation else None,
				"trans_date": str(row.trans_date) if row.trans_date else None,
				"cr_date": row.cr_date,
			}
			for row in samples
		],
	}


def backfill_doctor_order_creation_dates(*, limit: int | None = None) -> dict:
	"""
	Set Doctor Order.creation / modified from Oracle dates so list/audit reads as old.
	Priority: cr_date → trans_date → doctor_entry_date.
	"""
	_require_admin()
	limit_sql = f" LIMIT {cint(limit)}" if limit else ""
	rows = frappe.db.sql(
		f"""
		SELECT name, creation, modified, trans_date, doctor_entry_date, cr_date
		FROM `tabDoctor Order`
		WHERE COALESCE(trans_date, doctor_entry_date) IS NOT NULL
		  AND (
			creation IS NULL
			OR DATE(creation) <> DATE(COALESCE(trans_date, doctor_entry_date))
			OR modified IS NULL
			OR DATE(modified) <> DATE(COALESCE(trans_date, doctor_entry_date))
		  )
		ORDER BY CAST(name AS UNSIGNED)
		{limit_sql}
		""",
		as_dict=True,
	)
	updated = skipped = 0
	for row in rows:
		target = _legacy_creation_datetime(
			cr_date=row.cr_date,
			trans_date=row.trans_date,
			doctor_entry_date=row.doctor_entry_date,
		)
		if _set_doctor_order_creation(row.name, target):
			updated += 1
		else:
			skipped += 1
	frappe.db.commit()
	return {
		"scanned": len(rows),
		"updated": updated,
		"skipped": skipped,
		"remaining": preview_doctor_order_creation_backfill().get("needs_backfill"),
	}


@frappe.whitelist()
def run_doctor_order_creation_backfill_preview() -> dict:
	return preview_doctor_order_creation_backfill()


@frappe.whitelist()
def run_doctor_order_creation_backfill() -> dict:
	"""One-shot (or post-import) rewrite of Doctor Order creation/modified to Oracle dates."""
	return backfill_doctor_order_creation_dates()


def _preview_counts(rows: list[dict]) -> dict:
	_ensure_oracle_trans_num_column()
	patient_nums = {row["patient_num"] for row in rows if row.get("patient_num")}
	missing_patients = [pn for pn in patient_nums if not frappe.db.exists("Patient", pn)]
	existing_match = 0
	id_clash = 0
	already_remapped = 0
	missing = 0
	clash_samples: list[str] = []
	resolved_admissions = 0
	unresolved_admissions = 0
	resolved_doctors = 0
	empty_description = 0
	empty_description_samples: list[str] = []
	status_counts: dict[str, int] = {}
	nurse_rows = sum(1 for row in rows if _clean_oracle_num(row.get("nurses_num")))

	for row in rows:
		status = _map_status(row.get("job_status"))
		status_counts[status] = status_counts.get(status, 0) + 1
		if not _cell_text(row.get("doc_order_desc")):
			empty_description += 1
			if len(empty_description_samples) < 20:
				empty_description_samples.append(row["trans_num"])
		if row.get("admission_num"):
			if _resolve_inpatient_admission(row["admission_num"], row.get("patient_num")):
				resolved_admissions += 1
			else:
				unresolved_admissions += 1
		doc_num = _remap_doctor_num(row.get("doc_num"))
		if doc_num and _resolve_doctor_code(doc_num):
			resolved_doctors += 1

		trans_num = row["trans_num"]
		if _find_remapped_doctor_order(trans_num):
			already_remapped += 1
		elif frappe.db.exists("Doctor Order", trans_num):
			if _existing_matches_oracle_row(trans_num, row):
				existing_match += 1
			else:
				id_clash += 1
				if len(clash_samples) < 15:
					clash_samples.append(trans_num)
		else:
			missing += 1

	return {
		"unique_patients": len(patient_nums),
		"patients_to_create": len(missing_patients),
		"sample_patients_to_create": missing_patients[:10],
		"existing_orders": existing_match,
		"already_remapped": already_remapped,
		"id_clash": id_clash,
		"sample_id_clash": clash_samples,
		"missing_orders": missing,
		"new_orders": missing + id_clash,
		"empty_description": empty_description,
		"importable_rows": missing + id_clash,
		"sample_empty_description": empty_description_samples,
		"resolved_admissions": resolved_admissions,
		"unresolved_admissions": unresolved_admissions,
		"resolved_doctors": resolved_doctors,
		"with_admission_num": sum(1 for row in rows if row.get("admission_num")),
		"oracle_rows_with_nurse": nurse_rows,
		"status_counts": status_counts,
		"next_trans_no": _next_doctor_order_trans_no(),
	}


def parse_and_cache_excel(file_url: str) -> dict:
	rows, sheet_row_counts = _parse_excel_rows(file_url)
	row_keys = [row["trans_num"] for row in rows]
	by_key = {row["trans_num"]: row for row in rows}

	frappe.cache().set_value(CACHE_KEYS["file_url"], file_url, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(CACHE_KEYS["row_keys"], row_keys, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(
		CACHE_KEYS["rows"],
		json.dumps(by_key, default=str),
		expires_in_sec=CACHE_TTL,
	)

	preview = _preview_counts(rows)
	raw_row_total = sum(sheet_row_counts.values())
	return {
		"excel_rows": len(rows),
		"raw_excel_rows": raw_row_total,
		"sheets": list(sheet_row_counts.keys()),
		"sheet_row_counts": sheet_row_counts,
		**preview,
		"sample_trans_nums": row_keys[:5],
	}


def _load_cached_rows() -> dict[str, dict]:
	raw = frappe.cache().get_value(CACHE_KEYS["rows"])
	if not raw:
		return {}
	if isinstance(raw, dict):
		return raw
	return json.loads(raw)


@frappe.whitelist()
def preview_ip_doctor_request_import(file_url: str) -> dict:
	_require_admin()
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the IP_DOCTOR_REQUEST_01 Excel file."))
	return parse_and_cache_excel(file_url)


def run_ip_doctor_request_import_batch(*, offset: int = 0) -> dict:
	row_keys = frappe.cache().get_value(CACHE_KEYS["row_keys"]) or []
	rows_by_key = _load_cached_rows()
	if not row_keys or not rows_by_key:
		return {"processed": offset, "done": True, "batch_count": 0}

	batch_keys = row_keys[offset : offset + IP_DOCTOR_REQUEST_IMPORT_BATCH_SIZE]
	if not batch_keys:
		return {"processed": offset, "done": True, "batch_count": 0}

	created = created_remapped = exists_skip = placeholder_description = creation_backfilled = 0
	nurse_filled = status_updated = doctor_fixed = 0
	patients_created = practitioners_created = 0
	errors: list[str] = []
	remap_samples: list[str] = []

	for key in batch_keys:
		row = rows_by_key.get(key) or {}
		try:
			result = upsert_doctor_order_from_row(row)
			status = result.get("status")
			if status == "created":
				created += 1
			elif status == "created_remapped":
				created_remapped += 1
				if len(remap_samples) < 20:
					remap_samples.append(f"{result.get('trans_num')}→{result.get('name')}")
			elif status == "exists_skip":
				exists_skip += 1
			if result.get("placeholder_description"):
				placeholder_description += 1
			if result.get("creation_backfilled"):
				creation_backfilled += 1
			nurse_filled += cint(result.get("nurse_filled"))
			status_updated += cint(result.get("status_updated"))
			doctor_fixed += cint(result.get("doctor_fixed"))
			patients_created += cint(result.get("patient_created"))
			practitioners_created += cint(result.get("practitioner_created"))
		except Exception:
			errors.append(f"{key}: {frappe.get_traceback()}")
			frappe.log_error(title=f"IP_DOCTOR_REQUEST_01 import failed: {key}")

	frappe.db.commit()
	processed = offset + len(batch_keys)
	done = len(batch_keys) < IP_DOCTOR_REQUEST_IMPORT_BATCH_SIZE
	post_import_creation_updated = 0
	if done:
		# Also fix older July imports whose creation still shows import day.
		post = backfill_doctor_order_creation_dates()
		post_import_creation_updated = cint(post.get("updated"))
	return {
		"processed": processed,
		"done": done,
		"batch_count": len(batch_keys),
		"created": created,
		"created_remapped": created_remapped,
		"remap_samples": remap_samples,
		"updated": 0,
		"exists_skip": exists_skip,
		"placeholder_description": placeholder_description,
		"creation_backfilled": creation_backfilled,
		"post_import_creation_updated": post_import_creation_updated,
		"nurse_filled": nurse_filled,
		"status_updated": status_updated,
		"doctor_fixed": doctor_fixed,
		"patients_created": patients_created,
		"practitioners_created": practitioners_created,
		"errors": len(errors),
		"next_trans_no": _next_doctor_order_trans_no(),
	}
