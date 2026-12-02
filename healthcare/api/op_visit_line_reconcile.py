"""Oracle -> ERPNext create-missing jobs for visit line tables.

Each button reads one CLINIC2 table and creates only the ERPNext rows that are
still missing. A row is already present when the legacy id matches *or* when
the same visit already carries the same content (service / lab line / complaint
code / report text). Existing documents are never updated or deleted.
"""

from __future__ import annotations

import time
from typing import Any, Callable

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, nowdate

from healthcare.api.ip_admission_discharge_import import _resolve_practitioner_by_doctors_id
from healthcare.api.lab_test_visit_import import (
	_clean_lab_code,
	upsert_lab_test_from_row,
)
from healthcare.api.oracle_excel_source import excel_source, normalize_files, oracle_schema
from healthcare.api.oracle_sync import _fetch_rows, _in_clause, _query
from healthcare.api.patient_info_import import _cell_text, _clean_oracle_num, _require_admin
from healthcare.api.patient_medical_report_import import upsert_patient_medical_report
from healthcare.api.service_request_visit_import import (
	_clean_service_code,
	_format_legacy_datetime,
	upsert_service_request_from_row,
)
from healthcare.api.visit_complain_01_import import upsert_visit_complain_from_row
from healthcare.api.visit_positive_finding_import import upsert_visit_positive_finding_from_row
from healthcare.api.visit_diagnosis_sync import _resolve_patient_visit

PROGRESS_TTL = 60 * 60 * 12
LOCK_TTL = 60 * 60 * 6
IMPORT_CHUNK = 200
TIME_BUDGET = 15 * 60
SAMPLE_LIMIT = 15
ERROR_LIMIT = 5
POLL_JOBS = {}


def _norm(value: Any) -> str:
	return _clean_oracle_num(value) or _cell_text(value)


def _date_key(value: Any) -> str:
	text = _cell_text(value)
	if len(text) >= 10 and text[4] == "-":
		return text[:10]
	try:
		parsed = getdate(value)
	except Exception:
		parsed = None
	return str(parsed)[:10] if parsed else ""


def _text_key(value: Any) -> str:
	return " ".join(_cell_text(value).lower().split())


def _id_key(*parts: Any) -> str:
	return "::".join(_norm(part) for part in parts)


def _content_join(*parts: Any) -> str:
	return "|".join(_text_key(part) if not isinstance(part, str) else part for part in parts)


def _lower_row(raw: dict) -> dict[str, Any]:
	row: dict[str, Any] = {}
	for key, value in (raw or {}).items():
		row[str(key or "").strip().lower()] = value
	return row


def _visit_nums(patient_visit: str, cache: dict[str, str]) -> list[str]:
	if not patient_visit:
		return []
	if patient_visit not in cache:
		case_no = frappe.db.get_value("Patient Visit", patient_visit, "case_no") or ""
		cache[patient_visit] = _norm(case_no) or _norm(patient_visit)
	nums = []
	name = _norm(patient_visit)
	case = cache.get(patient_visit) or ""
	if name:
		nums.append(name)
	if case and case not in nums:
		nums.append(case)
	return nums


# ---------------------------------------------------------------------------
# Row prepare
# ---------------------------------------------------------------------------


def prepare_service_request_row(raw: dict) -> dict | None:
	row = _lower_row(raw)
	visit = _norm(row.get("visit_num"))
	sr = _norm(row.get("sr_num"))
	serv = _clean_service_code(row.get("serv_num"))
	if not visit or not sr or not serv:
		return None
	row["visit_num"] = visit
	row["sr_num"] = sr
	row["serv_num"] = serv
	row["legacy_record_key"] = _id_key(visit, sr)
	row["content_key"] = _content_join(visit, _date_key(row.get("cr_date")), serv.upper())
	return row


def prepare_lab_test_row(raw: dict) -> dict | None:
	row = _lower_row(raw)
	visit = _norm(row.get("visit_num"))
	sr = _norm(row.get("sr_num"))
	group = _clean_lab_code(row.get("lab_group_num"))
	sub = _clean_lab_code(row.get("lab_sub_num"))
	if not visit or not sr or (not group and not sub):
		return None
	row["visit_num"] = visit
	row["sr_num"] = sr
	row["lab_group_num"] = group
	row["lab_sub_num"] = sub
	row["cr_id"] = _norm(row.get("cr_id"))
	row["up_id"] = _norm(row.get("up_id"))
	row["legacy_record_key"] = _id_key(visit, sr)
	row["content_key"] = _content_join(visit, group.upper(), sub.upper())
	return row


def prepare_complain_row(raw: dict) -> dict | None:
	row = _lower_row(raw)
	visit = _norm(row.get("visit_num"))
	code = _norm(row.get("code_num"))
	if not visit or not code:
		return None
	row["visit_num"] = visit
	row["sr_num"] = _norm(row.get("sr_num"))
	row["code_num"] = code
	row["cr_id"] = _norm(row.get("cr_id"))
	row["up_id"] = _norm(row.get("up_id"))
	row["legacy_record_key"] = _id_key(visit, row.get("sr_num"), code)
	row["content_key"] = _content_join(visit, code, _text_key(row.get("code_more_detail")))
	return row


def prepare_finding_row(raw: dict) -> dict | None:
	return prepare_complain_row(raw)


def prepare_patient_report_row(raw: dict) -> dict | None:
	row = _lower_row(raw)
	trans = _norm(row.get("trans_num") or row.get("trans_no"))
	if not trans:
		return None
	row["trans_no"] = trans
	row["trans_num"] = trans
	row["visit_num"] = _norm(row.get("visit_num"))
	row["patient_num"] = _norm(row.get("patient_num"))
	row["cr_id"] = _norm(row.get("cr_id"))
	row["up_id"] = _norm(row.get("up_id"))
	row["legacy_record_key"] = trans
	row["content_key"] = _content_join(
		row["patient_num"],
		row["visit_num"],
		_text_key(row.get("report_data_1_en"))[:120],
	)
	return row


def prepare_ip_report_row(raw: dict) -> dict | None:
	row = _lower_row(raw)
	trans = _norm(row.get("trans_num"))
	if not trans:
		return None
	row["trans_num"] = trans
	row["visit_num"] = _norm(row.get("visit_num"))
	row["patient_num"] = _norm(row.get("patient_num"))
	row["cr_id"] = _norm(row.get("cr_id"))
	row["up_id"] = _norm(row.get("up_id"))
	row["legacy_record_key"] = trans
	row["content_key"] = _content_join(
		row["patient_num"],
		row["visit_num"],
		_text_key(row.get("details_notes"))[:120],
	)
	return row


# ---------------------------------------------------------------------------
# ERPNext already-imported sets
# ---------------------------------------------------------------------------


def _service_request_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	cache: dict[str, str] = {}
	rows = frappe.get_all(
		"Service Request",
		fields=["sr_num", "patient_visit", "order_date", "template_dn", "item_code"],
		limit_page_length=0,
	)
	for row in rows:
		visits = _visit_nums(row.patient_visit, cache)
		sr = _norm(row.sr_num)
		date = _date_key(row.order_date)
		serv = _clean_service_code(row.template_dn) or _clean_service_code(row.item_code)
		for visit in visits:
			if sr:
				ids.add(_id_key(visit, sr))
			if serv:
				contents.add(_content_join(visit, date, serv.upper()))
	return ids, contents, len(rows)


def _lab_test_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	cache: dict[str, str] = {}
	parents = frappe.get_all(
		"Lab Test",
		fields=["name", "sr_num", "patient_visit", "trans_num", "legacy_visit_num"],
		limit_page_length=0,
	)
	parent_visit = {row.name: row for row in parents}
	for row in parents:
		visits = _visit_nums(row.patient_visit, cache)
		if row.legacy_visit_num:
			legacy = _norm(row.legacy_visit_num)
			if legacy and legacy not in visits:
				visits.append(legacy)
		sr = _norm(row.sr_num)
		for visit in visits:
			if sr:
				ids.add(_id_key(visit, sr))
		trans = _cell_text(row.trans_num)
		if trans.startswith("V03/"):
			ids.add(trans)
	lines = frappe.get_all(
		"Lab Test Line",
		fields=["parent", "lab_group_num", "lab_sub_num"],
		limit_page_length=0,
	)
	for line in lines:
		parent = parent_visit.get(line.parent)
		if not parent:
			continue
		visits = _visit_nums(parent.patient_visit, cache)
		group = _clean_lab_code(line.lab_group_num).upper()
		sub = _clean_lab_code(line.lab_sub_num).upper()
		for visit in visits:
			contents.add(_content_join(visit, group, sub))
	return ids, contents, len(parents)


def _complain_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	rows = frappe.get_all(
		"VISIT_COMPLAIN_01",
		fields=["visit_num", "sr_num", "code_num", "code_more_detail"],
		limit_page_length=0,
	)
	for row in rows:
		visit = _norm(row.visit_num)
		code = _norm(row.code_num)
		ids.add(_id_key(visit, _norm(row.sr_num), code))
		contents.add(_content_join(visit, code, _text_key(row.code_more_detail)))
	return ids, contents, len(rows)


def _finding_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	rows = frappe.get_all(
		"Visit Positive Finding",
		fields=["visit_num", "sr_num", "code_num", "code_more_detail"],
		limit_page_length=0,
	)
	for row in rows:
		visit = _norm(row.visit_num)
		code = _norm(row.code_num)
		ids.add(_id_key(visit, _norm(row.sr_num), code))
		contents.add(_content_join(visit, code, _text_key(row.code_more_detail)))
	return ids, contents, len(rows)


def _patient_report_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	rows = frappe.get_all(
		"Patient Medical Report",
		fields=["trans_no", "patient", "patient_visit", "report_data_1_en"],
		limit_page_length=0,
	)
	cache: dict[str, str] = {}
	for row in rows:
		trans = _norm(row.trans_no)
		if trans:
			ids.add(trans)
		visits = _visit_nums(row.patient_visit, cache)
		patient = _norm(row.patient)
		text = _text_key(row.report_data_1_en)[:120]
		if not visits:
			contents.add(_content_join(patient, "", text))
		for visit in visits:
			contents.add(_content_join(patient, visit, text))
	return ids, contents, len(rows)


def _ip_report_sets() -> tuple[set[str], set[str], int]:
	ids: set[str] = set()
	contents: set[str] = set()
	rows = frappe.get_all(
		"IP Medical Report",
		fields=["transaction_no", "patient", "visit_no", "details_notes"],
		limit_page_length=0,
	)
	for row in rows:
		trans = _norm(row.transaction_no)
		if trans:
			ids.add(trans)
		contents.add(
			_content_join(
				_norm(row.patient),
				_norm(row.visit_no),
				_text_key(row.details_notes)[:120],
			)
		)
	return ids, contents, len(rows)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def _create_service_request(row: dict) -> str:
	result = upsert_service_request_from_row(row)
	return str(result.get("status") or "skip")


def _create_lab_test(row: dict) -> str:
	result = upsert_lab_test_from_row(row)
	return str(result.get("status") or "skip")


def _create_complain(row: dict) -> str:
	return str(upsert_visit_complain_from_row(row).get("status") or "skip")


def _create_finding(row: dict) -> str:
	return str(upsert_visit_positive_finding_from_row(row).get("status") or "skip")


def _create_patient_report(row: dict) -> str:
	return str(upsert_patient_medical_report(row).get("status") or "skip")


def upsert_ip_medical_report_from_row(row: dict) -> dict:
	"""MEDICAL_REPORT → IP Medical Report (create or update by transaction_no)."""
	trans = _norm(row.get("trans_num"))
	if not trans:
		return {"status": "skip", "trans_num": trans}

	patient = _norm(row.get("patient_num"))
	if patient and not frappe.db.exists("Patient", patient):
		patient = None
	visit = _norm(row.get("visit_num"))
	practitioner = _resolve_practitioner_by_doctors_id(row.get("psy_dr_id") or row.get("prepared_by_id"))
	fields = {
		"medical_report": 1,
		"transaction_no": trans,
		"letter_issue_date": _date_key(row.get("trans_date")) or None,
		"visit_no": visit or None,
		"patient": patient,
		"age": _cell_text(row.get("age")) or None,
		"visit_regularity": _cell_text(row.get("visit_regularity")) or None,
		"given": _cell_text(row.get("given")) or None,
		"prepared_by_id": _norm(row.get("prepared_by_id")) or None,
		"psy_dr_id": _norm(row.get("psy_dr_id")) or None,
		"branch_num": _norm(row.get("branch_num")) or None,
		"details_notes": _cell_text(row.get("details_notes")) or None,
		"reason_for_admission": _cell_text(row.get("details_notes")) or None,
		"practitioner": practitioner,
		"cr_id": _norm(row.get("cr_id")) or None,
		"cr_date": _format_legacy_datetime(row.get("cr_date")),
		"up_id": _norm(row.get("up_id")) or None,
		"up_date": _format_legacy_datetime(row.get("up_date")),
		"report_status": "Issued",
	}
	fields = {key: value for key, value in fields.items() if value not in (None, "")}

	existing = frappe.db.get_value("IP Medical Report", {"transaction_no": trans}, "name")
	if existing:
		return {"status": "updated", "name": existing, "trans_num": trans}

	doc = frappe.get_doc({"doctype": "IP Medical Report", **fields})
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	return {"status": "created", "name": doc.name, "trans_num": trans}


def _create_ip_report(row: dict) -> str:
	return str(upsert_ip_medical_report_from_row(row).get("status") or "skip")


ENTITIES: dict[str, dict[str, Any]] = {
	"service_request": {
		"oracle_table": "VISIT_00_02",
		"doctype": "Service Request",
		"job_key": "service_request_reconcile",
		"label": "Service Request",
		"index_sql": "VISIT_NUM, SR_NUM, SERV_NUM, CR_DATE",
		"prepare": prepare_service_request_row,
		"erp_sets": _service_request_sets,
		"create": _create_service_request,
		"where": "VISIT_NUM is not null and SR_NUM is not null and SERV_NUM is not null",
	},
	"lab_test_visit": {
		"oracle_table": "VISIT_00_03",
		"doctype": "Lab Test",
		"job_key": "lab_test_visit_reconcile",
		"label": "Lab Test (Visit)",
		"index_sql": "VISIT_NUM, SR_NUM, LAB_GROUP_NUM, LAB_SUB_NUM, CR_DATE",
		"prepare": prepare_lab_test_row,
		"erp_sets": _lab_test_sets,
		"create": _create_lab_test,
		"where": "VISIT_NUM is not null and SR_NUM is not null",
	},
	"visit_complain": {
		"oracle_table": "VISIT_COMPLAIN_01",
		"doctype": "VISIT_COMPLAIN_01",
		"job_key": "visit_complain_reconcile",
		"label": "Visit Complain",
		"index_sql": "VISIT_NUM, SR_NUM, CODE_NUM, CODE_MORE_DETAIL, CR_DATE",
		"prepare": prepare_complain_row,
		"erp_sets": _complain_sets,
		"create": _create_complain,
		"where": "VISIT_NUM is not null and CODE_NUM is not null",
	},
	"visit_positive_finding": {
		"oracle_table": "VISIT_POSITIVE_FINDING_01",
		"doctype": "Visit Positive Finding",
		"job_key": "visit_positive_finding_reconcile",
		"label": "Visit Positive Finding",
		"index_sql": "VISIT_NUM, SR_NUM, CODE_NUM, CODE_MORE_DETAIL, CR_DATE",
		"prepare": prepare_finding_row,
		"erp_sets": _finding_sets,
		"create": _create_finding,
		"where": "VISIT_NUM is not null and CODE_NUM is not null",
	},
	"patient_medical_report": {
		"oracle_table": "PATIENT_MEDICAL_REPORT_01",
		"doctype": "Patient Medical Report",
		"job_key": "patient_medical_report_reconcile",
		"label": "Patient Medical Report",
		"index_sql": "TRANS_NUM, PATIENT_NUM, VISIT_NUM, REPORT_DATA_1_EN, TRANS_DATE",
		"prepare": prepare_patient_report_row,
		"erp_sets": _patient_report_sets,
		"create": _create_patient_report,
		"where": "TRANS_NUM is not null",
	},
	"ip_medical_report": {
		"oracle_table": "MEDICAL_REPORT",
		"doctype": "IP Medical Report",
		"job_key": "ip_medical_report_reconcile",
		"label": "IP Medical Report",
		"index_sql": "TRANS_NUM, PATIENT_NUM, VISIT_NUM, DETAILS_NOTES, TRANS_DATE",
		"prepare": prepare_ip_report_row,
		"erp_sets": _ip_report_sets,
		"create": _create_ip_report,
		"where": "TRANS_NUM is not null",
	},
}


def _entity(name: str) -> dict[str, Any]:
	spec = ENTITIES.get(name)
	if not spec:
		frappe.throw(_("Unknown Oracle reconcile {0}").format(name))
	return spec


# ---------------------------------------------------------------------------
# Cache / lock
# ---------------------------------------------------------------------------


def _progress_key(entity: str) -> str:
	return f"healthcare:{ENTITIES[entity]['job_key']}:progress"


def _work_key(entity: str) -> str:
	return f"healthcare:{ENTITIES[entity]['job_key']}:work"


def _lock_name(entity: str) -> str:
	db_name = (frappe.local.conf or {}).get("db_name") or frappe.local.site
	return f"{db_name}|healthcare:{ENTITIES[entity]['job_key']}:lock"


def _set_progress(entity: str, progress: dict) -> None:
	progress["updated_at"] = str(now_datetime())
	frappe.cache().set_value(_progress_key(entity), progress, expires_in_sec=PROGRESS_TTL)


def _load_progress(entity: str) -> dict:
	return frappe.cache().get_value(_progress_key(entity)) or {}


def _set_work(entity: str, work: dict) -> None:
	frappe.cache().set_value(_work_key(entity), work, expires_in_sec=PROGRESS_TTL)


def _load_work(entity: str) -> dict:
	return frappe.cache().get_value(_work_key(entity)) or {}


def _acquire_lock(entity: str) -> str | None:
	token = frappe.generate_hash(length=12)
	if not frappe.cache().set(_lock_name(entity), token.encode(), nx=True, ex=LOCK_TTL):
		return None
	return token


def _owns_lock(entity: str, token: str | None) -> bool:
	if not token:
		return False
	return (frappe.cache().get(_lock_name(entity)) or b"").decode() == token


def _refresh_lock(entity: str, token: str) -> None:
	frappe.cache().set(_lock_name(entity), token.encode(), ex=LOCK_TTL)


def _release_lock(entity: str, token: str | None) -> None:
	if _owns_lock(entity, token):
		frappe.cache().delete(_lock_name(entity))


def _lock_held(entity: str) -> bool:
	return bool(frappe.cache().get(_lock_name(entity)))


def _record_error(progress: dict, error: str) -> None:
	progress["failed"] = cint(progress.get("failed")) + 1
	errors = progress.setdefault("errors", [])
	if len(errors) < ERROR_LIMIT:
		errors.append(str(error)[:800])


# ---------------------------------------------------------------------------
# Scan / import
# ---------------------------------------------------------------------------


def _oracle_index_rows(spec: dict) -> list[dict]:
	table = spec["oracle_table"]
	return _query(
		f"select {spec['index_sql']} from {oracle_schema()}.{table} where {spec['where']}"
	)


def scan_entity(entity: str) -> dict[str, Any]:
	spec = _entity(entity)
	prepare: Callable = spec["prepare"]
	ids, contents, erp_count = spec["erp_sets"]()
	missing: list[dict] = []
	matched = skipped_content = 0
	oracle_rows = 0
	for raw in _oracle_index_rows(spec):
		row = prepare(raw)
		if not row:
			continue
		oracle_rows += 1
		if row["legacy_record_key"] in ids:
			matched += 1
			continue
		if row.get("content_key") and row["content_key"] in contents:
			skipped_content += 1
			continue
		missing.append(
			{
				"key": row["legacy_record_key"],
				"content_key": row.get("content_key") or "",
				"visit_num": row.get("visit_num") or "",
				"patient_num": row.get("patient_num") or "",
			}
		)
		ids.add(row["legacy_record_key"])
		if row.get("content_key"):
			contents.add(row["content_key"])
	return {
		"oracle_rows": oracle_rows,
		"erpnext_rows": erp_count,
		"matched": matched,
		"skipped_content": skipped_content,
		"missing": missing,
		"missing_total": len(missing),
	}


def _work_items(scan: dict, *, patient: str = "", limit: int = 0) -> list[dict]:
	items = list(scan.get("missing") or [])
	if patient:
		items = [item for item in items if _patient_matches(item, patient)]
	if cint(limit):
		items = items[: cint(limit)]
	return items


def _patient_matches(item: dict, patient: str) -> bool:
	if item.get("patient_num") == patient:
		return True
	visit = item.get("visit_num")
	if not visit:
		return False
	resolved = _resolve_patient_visit(visit, patient) or _resolve_patient_visit(visit)
	if not resolved:
		return False
	return frappe.db.get_value("Patient Visit", resolved, "patient") == patient


def _fetch_prepare_map(entity: str, chunk: list[dict]) -> dict[str, dict]:
	spec = _entity(entity)
	prepare: Callable = spec["prepare"]
	keys = [item["key"] for item in chunk if item.get("key")]
	if not keys:
		return {}
	wanted = set(keys)
	if entity in {"patient_medical_report", "ip_medical_report"}:
		where = f"TRANS_NUM in ({_in_clause(keys)})"
	else:
		visits = sorted({item.get("visit_num") for item in chunk if item.get("visit_num")})
		if not visits:
			return {}
		where = f"VISIT_NUM in ({_in_clause(visits)})"
	found: dict[str, dict] = {}
	for raw in _fetch_rows(spec["oracle_table"], where=where):
		row = prepare(raw)
		if row and row["legacy_record_key"] in wanted:
			found[row["legacy_record_key"]] = row
	return found


def _process_chunk(entity: str, chunk: list[dict], progress: dict, *, dry_run: int) -> None:
	spec = _entity(entity)
	create: Callable = spec["create"]
	if cint(dry_run):
		progress["created"] = cint(progress.get("created")) + len(chunk)
		return
	prepared = _fetch_prepare_map(entity, chunk)
	for item in chunk:
		row = prepared.get(item["key"])
		if not row:
			progress["skipped"] = cint(progress.get("skipped")) + 1
			continue
		try:
			status = create(row)
			if status == "created":
				progress["created"] = cint(progress.get("created")) + 1
			elif status in {"updated", "skip_existing_non_legacy"}:
				progress["skipped_existing"] = cint(progress.get("skipped_existing")) + 1
			else:
				progress["skipped"] = cint(progress.get("skipped")) + 1
		except Exception:
			_record_error(progress, f"{item['key']}: {frappe.get_traceback()}")


def _summary(entity: str, progress: dict) -> str:
	spec = _entity(entity)
	dry = cint(progress.get("dry_run"))
	lines = [
		_("Reconcile {0} finished.").format(spec["label"]),
		"",
		_("Oracle {0}").format(spec["oracle_table"]),
		_("Rows in Oracle: {0}").format(cint(progress.get("oracle_rows"))),
		_("{0} in ERPNext: {1}").format(spec["doctype"], cint(progress.get("erpnext_rows"))),
		_("Matched by id: {0}").format(cint(progress.get("matched"))),
		_("Skipped (same content already on the visit): {0}").format(
			cint(progress.get("skipped_content"))
		),
		_("Missing: {0}").format(cint(progress.get("missing_total"))),
		_("Created: {0}").format(cint(progress.get("created"))),
	]
	if dry:
		lines.insert(1, _("DRY RUN - nothing was changed."))
	if progress.get("failed"):
		lines.extend(["", _("Failed: {0}").format(cint(progress.get("failed")))])
		for error in progress.get("errors") or []:
			lines.append(f"• {error}")
	return "\n".join(lines)


def _run(entity: str, token: str, resume: int, dry_run: int, patient: str, files, limit: int) -> dict:
	started = time.monotonic()
	spec = _entity(entity)
	progress = (_load_progress(entity) if cint(resume) else {}) or {}
	items = (_load_work(entity).get("items") or []) if cint(resume) else []
	if not items:
		progress.update(
			{
				"job_key": spec["job_key"],
				"state": "scanning",
				"dry_run": cint(dry_run),
				"patient": patient or "",
				"files": files or [],
				"limit": cint(limit),
				"index": 0,
				"processed": 0,
				"created": 0,
				"skipped": 0,
				"skipped_existing": 0,
				"failed": 0,
				"errors": [],
				"message": _("Comparing {0} with Oracle…").format(spec["label"]),
			}
		)
		_set_progress(entity, progress)
		scan = scan_entity(entity)
		items = _work_items(scan, patient=patient, limit=limit)
		_set_work(entity, {"items": items})
		progress.update(
			{
				"oracle_rows": scan["oracle_rows"],
				"erpnext_rows": scan["erpnext_rows"],
				"matched": scan["matched"],
				"skipped_content": scan["skipped_content"],
				"missing_total": len(items),
				"total": len(items),
				"state": "running",
			}
		)
		frappe.db.commit()
		_set_progress(entity, progress)

	if not items:
		progress.update(
			{
				"state": "finished",
				"finished_at": str(now_datetime()),
				"message": _("ERPNext already has every {0} row Oracle recorded.").format(
					spec["label"]
				),
			}
		)
		_set_progress(entity, progress)
		return {"state": "finished", "progress": progress}

	while True:
		offset = cint(progress.get("index"))
		chunk = items[offset : offset + IMPORT_CHUNK]
		if not chunk:
			break
		_process_chunk(entity, chunk, progress, dry_run=cint(progress.get("dry_run")))
		progress["index"] = offset + len(chunk)
		progress["processed"] = cint(progress["index"])
		frappe.db.commit()
		_set_progress(entity, progress)
		_refresh_lock(entity, token)
		if time.monotonic() - started > TIME_BUDGET:
			progress["state"] = "queued"
			progress["message"] = _("Still running in the background ({0} of {1}).").format(
				cint(progress.get("processed")), cint(progress.get("total"))
			)
			_set_progress(entity, progress)
			frappe.enqueue(
				"healthcare.api.op_visit_line_reconcile.run_entity_reconcile",
				queue="long",
				timeout=7200,
				entity=entity,
				resume=1,
				token=token,
				dry_run=cint(progress.get("dry_run")),
				patient=progress.get("patient") or "",
				files=files,
				limit=cint(progress.get("limit")),
			)
			return {"state": "queued", "handed_over": True, "progress": progress}

	progress["state"] = "finished"
	progress["finished_at"] = str(now_datetime())
	progress["message"] = _summary(entity, progress)
	_set_progress(entity, progress)
	return {"state": "finished", "progress": progress}


def preview_entity(entity: str, patient: str = "", limit: int = 0, files=None) -> dict[str, Any]:
	_require_admin()
	spec = _entity(entity)
	files = normalize_files(files)
	with excel_source(files, tables=[spec["oracle_table"]]):
		scan = scan_entity(entity)
		items = _work_items(scan, patient=patient, limit=limit)
		result = {
			"ok": True,
			"as_of": str(nowdate()),
			"oracle_table": f"{oracle_schema()}.{spec['oracle_table']}",
			"oracle_rows": scan["oracle_rows"],
			"erpnext_rows": scan["erpnext_rows"],
			"matched": scan["matched"],
			"skipped_content": scan["skipped_content"],
			"missing_total": len(items),
			"in_sync": not items,
			"samples": [
				{"key": item["key"], "visit": item.get("visit_num")}
				for item in items[:SAMPLE_LIMIT]
			],
		}
	return result


def start_entity(entity: str, patient: str = "", dry_run: int = 0, files=None, limit: int = 0) -> dict:
	_require_admin()
	spec = _entity(entity)
	files = normalize_files(files)
	if _lock_held(entity):
		return {
			"queued": False,
			"running": True,
			"message": _("A {0} reconciliation is already running.").format(spec["label"]),
			"status": _load_progress(entity),
		}
	token = _acquire_lock(entity)
	if not token:
		return {
			"queued": False,
			"running": True,
			"message": _("A {0} reconciliation is already running.").format(spec["label"]),
			"status": _load_progress(entity),
		}
	progress = {
		"job_key": spec["job_key"],
		"state": "queued",
		"dry_run": cint(dry_run),
		"patient": patient or "",
		"files": files,
		"limit": cint(limit),
		"processed": 0,
		"total": 0,
		"message": _("Queued. Oracle is read in the background."),
	}
	_set_progress(entity, progress)
	frappe.enqueue(
		"healthcare.api.op_visit_line_reconcile.run_entity_reconcile",
		queue="long",
		timeout=7200,
		entity=entity,
		patient=patient or "",
		dry_run=cint(dry_run),
		files=files,
		limit=cint(limit),
		token=token,
	)
	return {"queued": True, "job_key": spec["job_key"], "status": progress}


def run_entity_reconcile(
	entity: str,
	patient: str = "",
	dry_run: int = 0,
	files=None,
	limit: int = 0,
	resume: int = 0,
	token: str | None = None,
) -> dict[str, Any]:
	_entity(entity)
	files = normalize_files(files)
	if cint(resume):
		if not _owns_lock(entity, token):
			return {"state": "skipped", "message": _("This run was replaced by a newer one.")}
	elif token and _owns_lock(entity, token):
		pass
	else:
		token = _acquire_lock(entity)
		if not token:
			return {"state": "running", "message": _("Already running.")}

	outcome: dict[str, Any] = {}
	try:
		with excel_source(files, tables=[ENTITIES[entity]["oracle_table"]]):
			outcome = _run(entity, token, cint(resume), cint(dry_run), patient or "", files, cint(limit))
	except Exception:
		progress = _load_progress(entity) or {}
		progress["state"] = "failed"
		progress["message"] = frappe.get_traceback()
		_record_error(progress, frappe.get_traceback())
		_set_progress(entity, progress)
		frappe.log_error(title=f"{entity} reconciliation failed")
		raise
	finally:
		if not outcome.get("handed_over"):
			_release_lock(entity, token)
	return outcome


def _status(entity: str) -> dict:
	_require_admin()
	return _load_progress(entity) or {
		"job_key": ENTITIES[entity]["job_key"],
		"state": "idle",
		"processed": 0,
		"total": 0,
	}


def _bind(entity: str):
	def preview(patient: str = "", limit: int = 0, files=None):
		return preview_entity(entity, patient=patient, limit=limit, files=files)

	def start(patient: str = "", limit: int = 0, dry_run: int = 0, suffix_conflicts: int = 1, files=None):
		return start_entity(entity, patient=patient, dry_run=dry_run, files=files, limit=limit)

	def status():
		return _status(entity)

	preview.__name__ = f"preview_{ENTITIES[entity]['job_key']}"
	start.__name__ = f"start_{ENTITIES[entity]['job_key']}"
	status.__name__ = f"get_{ENTITIES[entity]['job_key']}_status"
	return preview, start, status


def _export(entity: str):
	preview, start, status = _bind(entity)
	return frappe.whitelist()(preview), frappe.whitelist()(start), frappe.whitelist()(status)


preview_service_request_reconcile, start_service_request_reconcile, get_service_request_reconcile_status = _export(
	"service_request"
)
preview_lab_test_visit_reconcile, start_lab_test_visit_reconcile, get_lab_test_visit_reconcile_status = _export(
	"lab_test_visit"
)
preview_visit_complain_reconcile, start_visit_complain_reconcile, get_visit_complain_reconcile_status = _export(
	"visit_complain"
)
preview_visit_positive_finding_reconcile, start_visit_positive_finding_reconcile, get_visit_positive_finding_reconcile_status = _export(
	"visit_positive_finding"
)
preview_patient_medical_report_reconcile, start_patient_medical_report_reconcile, get_patient_medical_report_reconcile_status = _export(
	"patient_medical_report"
)
preview_ip_medical_report_reconcile, start_ip_medical_report_reconcile, get_ip_medical_report_reconcile_status = _export(
	"ip_medical_report"
)
