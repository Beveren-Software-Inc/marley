"""Cleanup OP Clinical Notes from the OP Notes Section Mapping Excel.

Only three sheets / actions:

* ``Move Section`` — set Clinical Note Type (+ medical role)
* ``Unlinked`` — set Reference Doc/Name to Patient Visit
* ``Set Practitioner`` — fill blank practitioner from ORACLE_DOCTOR / CR ID;
  if no Healthcare Practitioner, set ``username`` from Oracle User

Source for note content elsewhere remains ``VISIT_00_01`` (not HISTORY).
Section map:

* Patient Progress Note (Doctor) → Doctor Progress Note
* Psychology Notes → Psychologist Note
* Nutrition Notes → Nutritionist Note
* Occupational Therapy Notes → Therapist Note
"""

from __future__ import annotations

import os
from collections import Counter
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from healthcare.api.clinical_note import _get_or_create_clinical_note_type
from healthcare.api.patient_info_import import _cell_text, _clean_oracle_num, _excel_file_path
from healthcare.api.patient_visit_import import _resolve_practitioner_by_doctors_id
from healthcare.api.usr_00_01_import import get_user_name
from healthcare.api.visit_diagnosis_sync import (
	_remember_oracle_visit_number,
	_resolve_patient_visit,
)

BATCH_SIZE = 400
CACHE_TTL = 7200
CACHE_KEYS = {
	"file_url": "healthcare:data_migration:op_notes_section_cleanup:file_url",
	"work": "healthcare:data_migration:op_notes_section_cleanup:work",
	"summary": "healthcare:data_migration:op_notes_section_cleanup:summary",
}

SECTION_TO_NOTE_TYPE = {
	"Patient Progress Note (Doctor)": "Doctor Progress Note",
	"Psychology Notes": "Psychologist Note",
	"Nutrition Notes": "Nutritionist Note",
	"Occupational Therapy Notes": "Therapist Note",
}

NOTE_TYPE_TO_MEDICAL_ROLE = {
	"Doctor Progress Note": "Doctor",
	"Psychologist Note": "Psychologist",
	"Nutritionist Note": "Nutritionist",
	"Therapist Note": "Therapist",
	"General Note": "Doctor",
}

# Excel sheet name (normalized) → action key
SHEET_ACTIONS = {
	"move section": "move",
	"unlinked": "unlink",
	"set practitioner": "set_practitioner",
}


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _section_note_type(section: str | None) -> str | None:
	return SECTION_TO_NOTE_TYPE.get((section or "").strip())


def _medical_role_for(note_type: str | None) -> str | None:
	if not note_type:
		return None
	role = NOTE_TYPE_TO_MEDICAL_ROLE.get(note_type)
	if role and frappe.db.exists("Medical Role", role):
		return role
	return role


def _resolve_author(oracle_doctor: Any) -> dict[str, str | None]:
	"""Practitioner from CR ID / doctors id; else Oracle User name for username."""
	code = _clean_oracle_num(oracle_doctor)
	out: dict[str, str | None] = {
		"practitioner": None,
		"username": None,
		"cr_id": code or None,
	}
	if not code:
		return out
	practitioner = _resolve_practitioner_by_doctors_id(code)
	if practitioner:
		out["practitioner"] = practitioner
		return out
	name = get_user_name(code)
	out["username"] = name or code
	return out


def _sheet_action(sheet_name: str) -> str | None:
	norm = " ".join((sheet_name or "").strip().lower().split())
	# e.g. "Move Section (5445)" → "move section"
	base = norm.split("(")[0].strip()
	return SHEET_ACTIONS.get(base)


def _iter_sheet_dicts(ws) -> list[dict]:
	it = ws.iter_rows(values_only=True)
	try:
		header_row = next(it)
	except StopIteration:
		return []
	headers = [_cell_text(h).upper() for h in header_row]
	rows: list[dict] = []
	for raw in it:
		if not raw or all(c is None or str(c).strip() == "" for c in raw):
			continue
		rows.append(dict(zip(headers, raw)))
	return rows


def _parse_action_sheets(file_url: str) -> dict[str, list[dict]]:
	"""Read only Move Section / Unlinked / Set Practitioner sheets."""
	path = _excel_file_path(file_url)
	ext = os.path.splitext(path)[1].lower()
	by_action: dict[str, list[dict]] = {
		"move": [],
		"unlink": [],
		"set_practitioner": [],
	}

	if ext == ".xls":
		import xlrd

		book = xlrd.open_workbook(path)
		for name in book.sheet_names():
			action = _sheet_action(name)
			if not action:
				continue
			sheet = book.sheet_by_name(name)
			headers = [_cell_text(sheet.cell_value(0, c)).upper() for c in range(sheet.ncols)]
			for r in range(1, sheet.nrows):
				raw = [sheet.cell_value(r, c) for c in range(sheet.ncols)]
				by_action[action].append(dict(zip(headers, raw)))
		return by_action

	from openpyxl import load_workbook

	wb = load_workbook(path, read_only=True, data_only=True)
	for name in wb.sheetnames:
		action = _sheet_action(name)
		if not action:
			continue
		by_action[action].extend(_iter_sheet_dicts(wb[name]))
	wb.close()
	return by_action


def _normalize_row(raw: dict, action: str) -> dict | None:
	visit_num = _clean_oracle_num(raw.get("VISIT_NUM") or raw.get("visit_num"))
	erp_note_id = _cell_text(raw.get("ERP_NOTE_ID") or raw.get("erp_note_id")) or None
	if not erp_note_id and not visit_num:
		return None
	section = _cell_text(raw.get("CORRECT_SECTION") or raw.get("correct_section"))
	return {
		"visit_num": visit_num,
		"patient_num": _clean_oracle_num(raw.get("PATIENT_NUM") or raw.get("patient_num")),
		"visit_date": raw.get("VISIT_DATE") or raw.get("visit_date"),
		"visit_type_num": _clean_oracle_num(raw.get("VISIT_TYPE_NUM") or raw.get("visit_type_num")),
		"oracle_doctor": _clean_oracle_num(raw.get("ORACLE_DOCTOR") or raw.get("oracle_doctor")),
		"correct_section": section,
		"note_type": _section_note_type(section),
		"erp_note_id": erp_note_id,
		"actions": [action],
	}


def _build_work_items(by_action: dict[str, list[dict]]) -> tuple[list[dict], dict]:
	"""Merge rows that appear on more than one sheet into one work item."""
	merged: dict[str, dict] = {}
	sheet_counts = {k: len(v) for k, v in by_action.items()}
	counts: Counter = Counter()

	for action, rows in by_action.items():
		for raw in rows:
			row = _normalize_row(raw, action)
			if not row:
				counts["skip_bad_row"] += 1
				continue
			key = row["erp_note_id"] or f"visit:{row['visit_num']}"
			if key not in merged:
				merged[key] = row
				merged[key]["actions"] = [action]
			else:
				existing = merged[key]
				if action not in existing["actions"]:
					existing["actions"].append(action)
				# Prefer filled fields from later sheets
				for field in (
					"visit_num",
					"patient_num",
					"visit_date",
					"visit_type_num",
					"oracle_doctor",
					"correct_section",
					"note_type",
					"erp_note_id",
				):
					if not existing.get(field) and row.get(field):
						existing[field] = row[field]
			counts[action] += 1

	work = list(merged.values())
	for item in work:
		item["actions"] = sorted(set(item["actions"]))

	summary = {
		"excel_rows": sum(sheet_counts.values()),
		"work_items": len(work),
		"sheet_counts": sheet_counts,
		"counts": dict(counts),
		"section_map": SECTION_TO_NOTE_TYPE,
	}
	return work, summary


@frappe.whitelist()
def preview_op_notes_section_cleanup(file_url: str) -> dict:
	_require_admin()
	if not (file_url or "").strip():
		frappe.throw(_("Please upload the OP Notes Section Mapping Excel."))
	by_action = _parse_action_sheets(file_url)
	_work, summary = _build_work_items(by_action)
	return summary


def parse_and_cache_excel(file_url: str) -> dict:
	_require_admin()
	by_action = _parse_action_sheets(file_url)
	work, summary = _build_work_items(by_action)
	frappe.cache().set_value(CACHE_KEYS["file_url"], file_url, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(CACHE_KEYS["work"], work, expires_in_sec=CACHE_TTL)
	frappe.cache().set_value(CACHE_KEYS["summary"], summary, expires_in_sec=CACHE_TTL)
	return summary


def _load_work() -> list[dict]:
	work = frappe.cache().get_value(CACHE_KEYS["work"])
	if work is None:
		frappe.throw(_("OP notes cleanup cache expired. Upload the Excel and start again."))
	return work


def _apply_legacy_flags(doc) -> None:
	doc.flags.ignore_validate = True
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.flags.ignore_permissions = True
	doc.flags.legacy_import = True


def _set_note_type(doc, note_type: str | None) -> bool:
	if not note_type:
		return False
	_get_or_create_clinical_note_type(note_type)
	changed = False
	if (doc.clinical_note_type or "") != note_type:
		doc.clinical_note_type = note_type
		changed = True
	role = _medical_role_for(note_type)
	if role and (doc.medical_role or "") != role:
		doc.medical_role = role
		changed = True
	return changed


def _set_practitioner_if_blank(doc, oracle_doctor: Any) -> bool:
	"""Only fill when practitioner is empty (and username empty if falling back)."""
	author = _resolve_author(oracle_doctor)
	changed = False
	if author.get("cr_id") and not (doc.cr_id or "").strip():
		doc.cr_id = author["cr_id"]
		changed = True

	if (doc.practitioner or "").strip():
		return changed

	if author.get("practitioner"):
		doc.practitioner = author["practitioner"]
		return True

	if author.get("username") and not (doc.username or "").strip():
		doc.username = author["username"]
		return True

	return changed


def _link_to_visit(doc, visit_name: str) -> bool:
	changed = False
	for field, value in (
		("reference_doc", "Patient Visit"),
		("reference_name", visit_name),
		("reference_doctype", "Patient Visit"),
		("reference_document", visit_name),
	):
		if getattr(doc, field, None) != value:
			doc.set(field, value)
			changed = True
	return changed


def _resolve_visit_for_row(row: dict) -> str | None:
	return _resolve_patient_visit(
		row.get("visit_num") or "",
		row.get("patient_num"),
		encounter_date=row.get("visit_date"),
		visit_type_code=row.get("visit_type_num"),
		link_duplicate=True,
	)


def _process_work_item(row: dict) -> dict:
	stats: Counter = Counter()
	actions = set(row.get("actions") or [])
	note_name = row.get("erp_note_id")
	if not note_name or not frappe.db.exists("Clinical Note", note_name):
		stats["note_missing"] += 1
		return dict(stats)

	doc = frappe.get_doc("Clinical Note", note_name)
	changed = False

	if "move" in actions:
		if _set_note_type(doc, row.get("note_type")):
			changed = True
			stats["moved"] += 1
		else:
			stats["move_skipped"] += 1

	if "unlink" in actions:
		visit = _resolve_visit_for_row(row)
		if visit and _link_to_visit(doc, visit):
			changed = True
			stats["unlinked"] += 1
			_remember_oracle_visit_number(visit, row.get("visit_num"))
		else:
			stats["unlink_skipped"] += 1

	if "set_practitioner" in actions:
		if _set_practitioner_if_blank(doc, row.get("oracle_doctor")):
			changed = True
			stats["practitioner_set"] += 1
		else:
			stats["practitioner_skipped"] += 1

	if changed:
		_apply_legacy_flags(doc)
		doc.save(ignore_permissions=True)

	return dict(stats)


def run_op_notes_section_cleanup_batch(offset: int = 0, batch_size: int = BATCH_SIZE) -> dict:
	work = _load_work()
	total = len(work)
	start = cint(offset)
	end = min(start + max(cint(batch_size), 1), total)
	batch = work[start:end]

	agg: Counter = Counter()
	errors = 0
	for row in batch:
		try:
			stats = _process_work_item(row)
			agg.update(stats)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors += 1
			frappe.log_error(
				title="OP notes section cleanup row failed",
				message=frappe.as_json({"row": row, "traceback": frappe.get_traceback()}),
			)

	processed = end
	return {
		"processed": processed,
		"total": total,
		"done": processed >= total,
		"errors": errors,
		"stats": dict(agg),
	}
