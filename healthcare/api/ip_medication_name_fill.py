"""Fill IP medicine names from the ``Fill Medicine Name`` sheet and ITEM_00_01.

The IP_Medicines_Check workbook's ``Fill Medicine Name`` sheet lists the legacy
``IP_ADMISSION_MEDICINE`` rows whose medicine name was still blank in ERPNext. Each
row is matched to an active Inpatient Medication Order Entry child line by
``reference_no == TRANS_NUM`` (not by the workbook's ``ERP_ORDER``: e.g. ``94149``
belongs to prescription ``772631``). The sheet's Oracle ``ITEM_NAM`` is written into
both ``medication`` and ``old_medicine_name``, the paired fields the importer sets
together.

Lines not listed on the sheet are also filled when they carry a legacy ``medicine_no``
and have a blank name: the name is resolved from the ERP ``ITEM_00_01`` master
(``item_nam``) and, for codes missing from the ERP master, from Oracle
``CLINIC2.ITEM_00_01``. Oracle can be read live or from an uploaded
``SELECT * FROM CLINIC2.ITEM_00_01`` Excel export, so the fallback never depends on
Docker being available. A line whose medicine code has no master record is reported as
unresolved and skipped.

Nothing is created, deleted or migrated, and a non-blank value that differs from the
resolved name is reported as a conflict instead of being overwritten.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from typing import Any

import frappe
from frappe import _

from healthcare.api.patient_info_import import _require_admin

SHEET_NAME = "Fill Medicine Name"
CHILD_DOCTYPE = "Inpatient Medication Order Entry"
PARENT_DOCTYPE = "Patient Medication Order"
ITEM_DOCTYPE = "ITEM_00_01"
ORACLE_ITEM_TABLE = "ITEM_00_01"
SOURCE_ERP_ITEM = "ERP ITEM_00_01"
SOURCE_ORACLE_ITEM = "Oracle ITEM_00_01"
REQUIRED_COLUMNS = ("ERP_ORDER", "TRANS_NUM", "MEDICINE_NUM", "ITEM_NAM")
QUERY_CHUNK_SIZE = 500
SET_VALUE_BATCH_SIZE = 200
SAMPLE_LIMIT = 25


def _chunks(values: list[str], size: int):
	for start in range(0, len(values), size):
		yield values[start : start + size]


def _cell_str(value: Any) -> str:
	if value is None:
		return ""
	if isinstance(value, float) and value.is_integer():
		return str(int(value))
	return str(value).strip()


def _file_path_if_exists(file_url: str | None) -> str | None:
	if not file_url:
		return None
	from frappe.utils.file_manager import get_file_path

	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		return None
	path = get_file_path(file_name)
	return path if path and os.path.exists(path) else None


def _source_file_stem(file_name: str) -> str:
	stem = (file_name or "").rsplit("/", 1)[-1]
	if "." in stem:
		stem = stem.rsplit(".", 1)[0]
	stem = re.sub(r"[0-9a-f]{12}$", "", stem.lower())
	return re.sub(r"[^a-z0-9]", "", stem)


def _is_fill_workbook_name(file_name: str) -> bool:
	stem = _source_file_stem(file_name)
	return "ipmedicinescheck" in stem or "fillmedicinename" in stem


def _resolve_source_file_url(file_url: str | None = None) -> str | None:
	"""Uploaded file first, then the newest IP_Medicines_Check workbook on the server."""
	if file_url:
		return file_url if _file_path_if_exists(file_url) else None

	files: list[dict] = []
	for pattern in ("%IP_Medicines%", "%Fill%Medicine%"):
		files.extend(
			frappe.get_all(
				"File",
				filters={"is_folder": 0, "file_name": ["like", pattern]},
				fields=["file_name", "file_url", "creation"],
				order_by="creation desc",
				limit=50,
			)
		)
	files.sort(key=lambda row: row.get("creation") or "", reverse=True)
	for row in files:
		file_name = row.get("file_name") or row.get("file_url") or ""
		if not _is_fill_workbook_name(file_name):
			continue
		if _file_path_if_exists(row.get("file_url")):
			return row.get("file_url")
	return None


def _file_display_name(file_url: str | None) -> str | None:
	if not file_url:
		return None
	return frappe.db.get_value("File", {"file_url": file_url}, "file_name") or os.path.basename(
		file_url
	)


def _load_fill_rows(path: str) -> list[dict]:
	import openpyxl

	workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
	try:
		if SHEET_NAME not in workbook.sheetnames:
			raise ValueError(
				_("Sheet '{0}' was not found. Sheets in this workbook: {1}.").format(
					SHEET_NAME, ", ".join(workbook.sheetnames) or "-"
				)
			)
		raw = list(workbook[SHEET_NAME].iter_rows(values_only=True))
	finally:
		workbook.close()

	if not raw:
		raise ValueError(_("Sheet '{0}' is empty.").format(SHEET_NAME))

	headers = [_cell_str(value).upper() for value in raw[0]]
	missing_columns = [column for column in REQUIRED_COLUMNS if column not in headers]
	if missing_columns:
		raise ValueError(
			_("Sheet '{0}' is missing required column(s): {1}.").format(
				SHEET_NAME, ", ".join(missing_columns)
			)
		)

	rows: list[dict] = []
	seen: dict[str, int] = {}
	for row_number, raw_row in enumerate(raw[1:], start=2):
		if all(_cell_str(value) == "" for value in raw_row):
			continue
		row = {
			header: _cell_str(value)
			for header, value in zip(headers, raw_row)
			if header
		}
		trans_num = row.get("TRANS_NUM") or ""
		if not trans_num:
			raise ValueError(
				_("Row {0} on sheet '{1}' has a blank TRANS_NUM.").format(row_number, SHEET_NAME)
			)
		if trans_num in seen:
			raise ValueError(
				_("Duplicate TRANS_NUM {0} on sheet '{1}' (rows {2} and {3}).").format(
					trans_num, SHEET_NAME, seen[trans_num], row_number
				)
			)
		seen[trans_num] = row_number
		rows.append(row)

	if not rows:
		raise ValueError(_("Sheet '{0}' has no data rows.").format(SHEET_NAME))
	return rows


def _fetch_erp_rows_by_ref(refs: list[str]) -> dict[str, list[dict]]:
	by_ref: dict[str, list[dict]] = defaultdict(list)
	for chunk in _chunks(refs, QUERY_CHUNK_SIZE):
		rows = frappe.db.sql(
			f"""
			SELECT c.name, c.parent, c.idx, c.reference_no, c.medicine_no,
			       c.old_medicine_code, c.old_medicine_name, c.medication,
			       c.drug, c.drug_name, c.modified, c.modified_by
			FROM `tab{CHILD_DOCTYPE}` c
			INNER JOIN `tab{PARENT_DOCTYPE}` p ON p.name = c.parent
			WHERE p.docstatus = 1
			  AND p.care_context = 'Inpatient Admission'
			  AND c.reference_no IN %(refs)s
			""",
			{"refs": chunk},
			as_dict=True,
		)
		for row in rows:
			by_ref[(row.get("reference_no") or "").strip()].append(row)
	return by_ref


def _classify_rows(fill_rows: list[dict], by_ref: dict[str, list[dict]]) -> dict:
	updates: list[dict] = []
	already_ok: list[dict] = []
	conflicts: list[dict] = []
	missing_refs: list[str] = []
	duplicate_refs: dict[str, int] = {}
	blank_names: list[str] = []
	order_mismatch: list[dict] = []

	for row in fill_rows:
		trans_num = (row.get("TRANS_NUM") or "").strip()
		name = (row.get("ITEM_NAM") or "").strip()
		if not name:
			blank_names.append(trans_num)
			continue

		erp_rows = by_ref.get(trans_num) or []
		if not erp_rows:
			missing_refs.append(trans_num)
			continue
		if len(erp_rows) != 1:
			duplicate_refs[trans_num] = len(erp_rows)
			continue

		erp = erp_rows[0]
		workbook_order = str(row.get("ERP_ORDER") or "").strip()
		erp_order = str(erp.get("parent") or "").strip()
		if workbook_order and workbook_order != erp_order:
			order_mismatch.append(
				{
					"reference_no": trans_num,
					"workbook_order": workbook_order,
					"erp_order": erp_order,
				}
			)

		old_name = (erp.get("old_medicine_name") or "").strip()
		medication = (erp.get("medication") or "").strip()
		if old_name and old_name != name:
			conflicts.append(
				{
					"reference_no": trans_num,
					"row_name": erp.get("name"),
					"field": "old_medicine_name",
					"current": old_name,
					"target": name,
				}
			)
			continue
		if medication and medication != name:
			conflicts.append(
				{
					"reference_no": trans_num,
					"row_name": erp.get("name"),
					"field": "medication",
					"current": medication,
					"target": name,
				}
			)
			continue

		target = {"workbook": row, "erp": erp, "target_name": name}
		if old_name == name and medication == name:
			already_ok.append(target)
		else:
			updates.append(target)

	return {
		"updates": updates,
		"already_ok": already_ok,
		"conflicts": conflicts,
		"missing_refs": missing_refs,
		"duplicate_refs": duplicate_refs,
		"blank_names": blank_names,
		"order_mismatch": order_mismatch,
	}


def _summarize(plan: dict, sheet_rows: int) -> dict:
	updates = plan["updates"]
	conflicts = plan["conflicts"]
	missing_refs = plan["missing_refs"]
	duplicate_refs = plan["duplicate_refs"]
	blank_names = plan["blank_names"]
	order_mismatch = plan["order_mismatch"]
	item_plan = plan.get("item_master") or {}
	item_updates = item_plan.get("updates") or []
	item_conflicts = item_plan.get("conflicts") or []
	item_unresolved = item_plan.get("unresolved") or []
	item_erp_rows = sum(1 for target in item_updates if target.get("source") == SOURCE_ERP_ITEM)
	item_oracle_rows = sum(1 for target in item_updates if target.get("source") == SOURCE_ORACLE_ITEM)
	item_error = item_plan.get("oracle_error")

	summary = {
		"sheet": SHEET_NAME,
		"sheet_rows": sheet_rows,
		"matched_rows": len(updates) + len(plan["already_ok"]) + len(conflicts),
		"rows_to_update": len(updates) + len(item_updates),
		"sheet_rows_to_update": len(updates),
		"already_ok": len(plan["already_ok"]),
		"conflicts": len(conflicts),
		"missing_refs": len(missing_refs),
		"duplicate_refs": len(duplicate_refs),
		"blank_names": len(blank_names),
		"order_mismatches": len(order_mismatch),
		"item_rows_scanned": item_plan.get("scanned_rows", 0),
		"item_rows_to_update": len(item_updates),
		"item_erp_master_rows": item_erp_rows,
		"item_oracle_master_rows": item_oracle_rows,
		"item_unresolved": len(item_unresolved),
		"item_conflicts": len(item_conflicts),
		"item_master_error": item_error,
		"item_oracle_excel_uploaded": bool(item_plan.get("oracle_excel_uploaded")),
		"item_oracle_upload_hint": item_plan.get("oracle_upload_hint") or "",
		"sample_updates": [
			f"{target['erp'].get('reference_no')}: {target['erp'].get('parent')} "
			f"[{(target['erp'].get('old_medicine_name') or target['erp'].get('medication') or '-')}] "
			f"→ {target['target_name']}"
			for target in updates[:SAMPLE_LIMIT]
		],
		"sample_conflicts": [
			f"{conflict['reference_no']} ({conflict['row_name']}): "
			f"{conflict['field']}='{conflict['current']}' ≠ '{conflict['target']}'"
			for conflict in conflicts[:SAMPLE_LIMIT]
		],
		"sample_missing_refs": missing_refs[:SAMPLE_LIMIT],
		"sample_duplicate_refs": [
			f"{ref}: {count} active IP lines"
			for ref, count in list(duplicate_refs.items())[:SAMPLE_LIMIT]
		],
		"sample_blank_names": blank_names[:SAMPLE_LIMIT],
		"sample_order_mismatches": [
			f"{item['reference_no']}: sheet {item['workbook_order']} ≠ ERP {item['erp_order']}"
			for item in order_mismatch[:SAMPLE_LIMIT]
		],
		"sample_item_updates": [
			f"{target['erp'].get('reference_no')}: {target['erp'].get('parent')} "
			f"[{target['erp'].get('medicine_no')}] → {target['target_name']} "
			f"({target.get('source')})"
			for target in item_updates[:SAMPLE_LIMIT]
		],
		"sample_item_conflicts": [
			f"{conflict['reference_no']} ({conflict['row_name']}): "
			f"{conflict['field']}='{conflict['current']}' ≠ '{conflict['target']}'"
			for conflict in item_conflicts[:SAMPLE_LIMIT]
		],
		"sample_item_unresolved": [
			f"{row['erp'].get('reference_no')}: {row['erp'].get('parent')} "
			f"[{row.get('medicine_no')}] has no ITEM_00_01 name"
			for row in item_unresolved[:SAMPLE_LIMIT]
		],
	}

	blockers = len(conflicts) + len(missing_refs) + len(duplicate_refs) + len(blank_names)
	summary["can_run"] = blockers == 0 and bool(updates or item_updates)
	if blockers:
		summary["message"] = _(
			"Nothing was changed. Resolve the blockers first: "
			"{0} conflict(s), {1} missing active IP line(s), {2} duplicate TRANS_NUM(s), "
			"{3} blank ITEM_NAM row(s)."
		).format(
			len(conflicts),
			len(missing_refs),
			len(duplicate_refs),
			len(blank_names),
		)
	elif not updates and not item_updates:
		summary["message"] = _(
			"Nothing to fill. All {0} matched sheet row(s) already carry the sheet name; "
			"{1} row(s) were already complete; {2} active IP line(s) with a medicine number "
			"could not be resolved from ERP or Oracle ITEM_00_01."
		).format(
			summary["matched_rows"],
			summary["already_ok"],
			len(item_unresolved),
		)
	else:
		summary["message"] = _(
			"Ready to fill {0} row(s): {1} from the Excel sheet and {2} from ITEM_00_01 "
			"(ERP master {3}, Oracle master {4}). {5} sheet row(s) already carry the same "
			"name; {6} active IP line(s) could not be resolved from ERP or Oracle "
			"ITEM_00_01 and {7} conflict(s) were left untouched."
		).format(
			len(updates) + len(item_updates),
			len(updates),
			len(item_updates),
			item_erp_rows,
			item_oracle_rows,
			summary["already_ok"],
			len(item_unresolved),
			len(item_conflicts),
		)
	if item_error:
		if summary["item_oracle_excel_uploaded"]:
			summary["message"] += " " + _(
				"The uploaded Oracle ITEM_00_01 Excel could not be used: {0}"
			).format(item_error)
			if item_unresolved:
				summary["message"] += " " + _("{0} active IP line(s) remain unresolved.").format(
					len(item_unresolved)
				)
		elif item_unresolved:
			summary["message"] += " " + _(
				"Live Oracle ITEM_00_01 could not be read (Docker/SQL*Plus is unavailable), "
				"so {0} active IP line(s) missing from the in-system ITEM_00_01 master stay "
				"unresolved. You do not need Docker: {1}"
			).format(len(item_unresolved), summary["item_oracle_upload_hint"])
		else:
			summary["message"] += " " + _(
				"Live Oracle ITEM_00_01 could not be read; the ERP master names were used."
			)
	return summary


def _code_variants(code: str) -> set[str]:
	text = (code or "").strip()
	if not text:
		return set()
	variants = {text, text.lstrip("0") or "0"}
	digits = text.lstrip("+-")
	if digits.isdigit():
		normalized = digits.lstrip("0") or "0"
		variants.update({normalized, f"-{normalized}"})
	return {variant for variant in variants if variant and variant != "-0"}


def _fetch_erp_item_names(codes: list[str]) -> dict[str, str]:
	"""Resolve legacy medicine codes from ERP ``tabITEM_00_01.item_nam``."""
	variants = sorted({variant for code in codes for variant in _code_variants(code)})
	if not variants:
		return {}

	lookup: dict[str, str] = {}
	for chunk in _chunks(variants, QUERY_CHUNK_SIZE):
		rows = frappe.db.sql(
			f"""
			SELECT name, item_num, item_nam, item_name
			FROM `tab{ITEM_DOCTYPE}`
			WHERE name IN %(codes)s OR CAST(item_num AS CHAR) IN %(codes)s
			""",
			{"codes": chunk},
			as_dict=True,
		)
		for row in rows:
			name = (row.get("item_nam") or row.get("item_name") or "").strip()
			if not name:
				continue
			keys = {
				(row.get("name") or "").strip(),
				str(row.get("item_num") or "").strip(),
			}
			keys.update(_code_variants(row.get("name") or ""))
			for key in keys:
				if key and key not in lookup:
					lookup[key] = name

	result: dict[str, str] = {}
	for code in codes:
		for variant in _code_variants(code):
			if variant in lookup:
				result[code] = lookup[variant]
				break
	return result


def _oracle_numeric_variants(code: str) -> list[int]:
	digits = (code or "").strip().lstrip("+-")
	if not digits.isdigit():
		return []
	number = int(digits)
	return [number] if number == 0 else [number, -number]


def _fetch_oracle_item_names(codes: list[str]) -> dict[str, str]:
	"""Resolve codes missing from the ERP master from Oracle ``ITEM_00_01``.

	Legacy prescriptions store codes without the sign that the Oracle master uses
	(e.g. prescription ``55`` is Oracle ``-55``), so both sign variants are queried.
	"""
	numbers = sorted(
		{number for code in codes for number in _oracle_numeric_variants(code)}
	)
	if not numbers:
		return {}

	from healthcare.api.oracle_sync import _oracle_schema, _query

	schema = _oracle_schema()
	lookup: dict[str, str] = {}
	for chunk in _chunks([str(number) for number in numbers], QUERY_CHUNK_SIZE):
		rows = _query(
			"SELECT ITEM_NUM, ITEM_NAM "
			f"FROM {schema}.{ORACLE_ITEM_TABLE} "
			f"WHERE ITEM_NUM IN ({', '.join(chunk)})"
		)
		for row in rows:
			number = str(row.get("ITEM_NUM") or "").strip()
			name = str(row.get("ITEM_NAM") or "").strip()
			if number and name:
				lookup[number] = name

	result: dict[str, str] = {}
	for code in codes:
		for number in _oracle_numeric_variants(code):
			name = lookup.get(str(number))
			if name:
				result[code] = name
				break
	return result


def _fetch_blank_name_rows() -> list[dict]:
	"""Active IP lines with a medicine number but a missing legacy/modern name."""
	return frappe.db.sql(
		f"""
		SELECT c.name, c.parent, c.idx, c.reference_no, c.medicine_no,
		       c.old_medicine_name, c.medication, c.drug_name
		FROM `tab{CHILD_DOCTYPE}` c
		INNER JOIN `tab{PARENT_DOCTYPE}` p ON p.name = c.parent
		WHERE p.docstatus = 1
		  AND p.care_context = 'Inpatient Admission'
		  AND IFNULL(c.medicine_no, '') <> ''
		  AND (
		        IFNULL(c.old_medicine_name, '') = ''
		     OR IFNULL(c.medication, '') = ''
		  )
		ORDER BY c.parent, c.idx
		""",
		as_dict=True,
	)


def _classify_item_master_rows(
	blank_rows: list[dict],
	names: dict[str, str],
	sources: dict[str, str] | None = None,
) -> dict:
	updates: list[dict] = []
	conflicts: list[dict] = []
	unresolved: list[dict] = []
	sources = sources or {}

	for erp in blank_rows:
		code = str(erp.get("medicine_no") or "").strip()
		name = (names.get(code) or "").strip()
		if not name:
			unresolved.append({"erp": erp, "medicine_no": code})
			continue

		old_name = (erp.get("old_medicine_name") or "").strip()
		medication = (erp.get("medication") or "").strip()
		if old_name and old_name != name:
			conflicts.append(
				{
					"reference_no": erp.get("reference_no"),
					"row_name": erp.get("name"),
					"field": "old_medicine_name",
					"current": old_name,
					"target": name,
				}
			)
			continue
		if medication and medication != name:
			conflicts.append(
				{
					"reference_no": erp.get("reference_no"),
					"row_name": erp.get("name"),
					"field": "medication",
					"current": medication,
					"target": name,
				}
			)
			continue

		target = {
			"erp": erp,
			"target_name": name,
			"source": sources.get(code) or SOURCE_ERP_ITEM,
		}
		updates.append(target)

	return {"updates": updates, "conflicts": conflicts, "unresolved": unresolved}


def _oracle_upload_hint() -> str:
	from healthcare.api.oracle_excel_source import oracle_schema

	return _(
		"The in-system ITEM_00_01 master is already checked first. Only for codes missing "
		"there, optionally export {0}.{1} from SQL Developer, save it as .xlsx and upload it "
		"with 'Upload Oracle ITEM_00_01 Excel...'."
	).format(oracle_schema(), ORACLE_ITEM_TABLE)


def _build_item_master_plan(blank_rows: list[dict], oracle_files: Any = None) -> dict:
	codes = sorted(
		{str(row.get("medicine_no") or "").strip() for row in blank_rows if row.get("medicine_no")}
	)
	names: dict[str, str] = {}
	sources: dict[str, str] = {}
	for code, name in _fetch_erp_item_names(codes).items():
		names[code] = name
		sources[code] = SOURCE_ERP_ITEM

	remaining = [code for code in codes if code not in names]
	oracle_error = None
	oracle_entries: list[dict[str, str]] = []
	if remaining:
		try:
			from healthcare.api.oracle_excel_source import excel_source, normalize_files

			oracle_entries = normalize_files(oracle_files)
			with excel_source(
				oracle_entries or None,
				tables=[ORACLE_ITEM_TABLE] if oracle_entries else None,
			):
				oracle_names = _fetch_oracle_item_names(remaining)
			for code, name in oracle_names.items():
				names[code] = name
				sources[code] = SOURCE_ORACLE_ITEM
		except Exception as exc:  # noqa: BLE001 - ERP master matches must still be fillable
			oracle_error = str(exc)[:300]
			frappe.log_error(
				title="IP medication name fill: Oracle ITEM_00_01 lookup failed",
				message=oracle_error,
			)

	plan = _classify_item_master_rows(blank_rows, names, sources)
	plan["scanned_rows"] = len(blank_rows)
	plan["codes_scanned"] = len(codes)
	plan["oracle_error"] = oracle_error
	plan["oracle_excel_uploaded"] = bool(oracle_entries)
	plan["oracle_upload_hint"] = _oracle_upload_hint()
	return plan


def _prepare(file_url: str | None = None, oracle_files: Any = None) -> dict:
	source_url = _resolve_source_file_url(file_url)
	if not source_url:
		return {
			"ok": False,
			"needs_file": True,
			"message": _(
				"Upload the IP_Medicines_Check Excel with the '{0}' sheet."
			).format(SHEET_NAME),
		}
	path = _file_path_if_exists(source_url)
	try:
		fill_rows = _load_fill_rows(path)
	except Exception as exc:  # noqa: BLE001 - report unreadable workbook to the dialog
		return {"ok": False, "message": str(exc)}

	refs = [row["TRANS_NUM"] for row in fill_rows]
	plan = _classify_rows(fill_rows, _fetch_erp_rows_by_ref(refs))

	# Lines handled by the sheet keep the sheet's name; ITEM_00_01 is the fallback for
	# active lines that have a medicine_no but are missing both name fields.
	handled_rows = {
		target["erp"].get("name")
		for target in plan["updates"] + plan["already_ok"]
		if (target.get("erp") or {}).get("name")
	}
	handled_rows.update(
		conflict.get("row_name") for conflict in plan["conflicts"] if conflict.get("row_name")
	)
	blank_rows = [row for row in _fetch_blank_name_rows() if row.get("name") not in handled_rows]
	plan["item_master"] = _build_item_master_plan(blank_rows, oracle_files)
	summary = _summarize(plan, len(fill_rows))
	return {
		"ok": True,
		"file_url": source_url,
		"file_name": _file_display_name(source_url),
		"summary": summary,
		"plan": plan,
	}


@frappe.whitelist()
def preview_ip_medication_name_fill(file_url: str | None = None, oracle_files: Any = None) -> dict:
	"""Report how many active IP lines the sheet and ITEM_00_01 fallback would fill.

	``oracle_files`` may carry an uploaded Oracle ``ITEM_00_01`` Excel export
	(``[{table: 'ITEM_00_01', file_url: ...}]`` or its JSON form) so the Oracle
	lookup never requires Docker.
	"""
	_require_admin()
	result = _prepare(file_url, oracle_files)
	if not result.get("ok"):
		return result
	return {
		"ok": True,
		"file_url": result["file_url"],
		"file_name": result["file_name"],
		**result["summary"],
	}


@frappe.whitelist()
def run_ip_medication_name_fill(file_url: str | None = None, oracle_files: Any = None) -> dict:
	"""Fill medication and old_medicine_name from the sheet and ITEM_00_01."""
	_require_admin()
	result = _prepare(file_url, oracle_files)
	if not result.get("ok"):
		return result

	summary = result["summary"]
	plan = result["plan"]
	if not summary["can_run"]:
		return {
			"ok": bool(
				not summary["conflicts"]
				and not summary["missing_refs"]
				and not summary["duplicate_refs"]
				and not summary["blank_names"]
			),
			"updated": 0,
			"updated_sheet": 0,
			"updated_item": 0,
			"file_url": result["file_url"],
			"file_name": result["file_name"],
			**summary,
			"errors": 0,
			"error_count": 0,
		}

	updated = 0
	updated_sheet = 0
	updated_item = 0
	errors: list[str] = []
	all_updates = list(plan["updates"]) + list(
		(plan.get("item_master") or {}).get("updates") or []
	)
	for index, target in enumerate(all_updates, start=1):
		erp = target["erp"]
		name = target["target_name"]
		is_sheet = "workbook" in target
		savepoint = f"ip_ms_name_fill_{index}"
		try:
			frappe.db.savepoint(savepoint)
			current = (
				frappe.db.get_value(
					CHILD_DOCTYPE,
					erp["name"],
					["old_medicine_name", "medication"],
					as_dict=True,
				)
				or {}
			)
			current_old = (current.get("old_medicine_name") or "").strip()
			current_medication = (current.get("medication") or "").strip()
			if (current_old and current_old != name) or (
				current_medication and current_medication != name
			):
				raise RuntimeError(
					_(
						"values changed since preview (old_medicine_name={0!r}, medication={1!r})"
					).format(current_old, current_medication)
				)
			frappe.db.set_value(
				CHILD_DOCTYPE,
				erp["name"],
				{"old_medicine_name": name, "medication": name},
				update_modified=True,
			)
			updated += 1
			if is_sheet:
				updated_sheet += 1
			else:
				updated_item += 1
			if index % SET_VALUE_BATCH_SIZE == 0:
				frappe.db.commit()
		except Exception as exc:  # noqa: BLE001 - one bad row must not stop the run
			frappe.db.rollback(save_point=savepoint)
			errors.append(f"{erp.get('reference_no')}: {str(exc)[:300]}")
			frappe.log_error(title=f"IP medication name fill failed: {erp.get('name')}")

	frappe.db.commit()
	message = _(
		"Fill IP Medicine Names finished.\n\n"
		"Sheet: {0}\n"
		"Excel rows: {1}\n"
		"Matched active IP lines: {2}\n"
		"Updated rows: {3} (Excel sheet: {4}, ITEM_00_01: {5})\n"
		"Already filled with the same name: {6}\n"
		"Conflicts (not overwritten): {7}\n"
		"Missing active IP lines: {8}\n"
		"Duplicate active lines: {9}\n"
		"Blank ITEM_NAM rows: {10}\n"
		"ITEM_00_01 blank lines scanned: {11}\n"
		"ITEM_00_01 rows resolved: {12} (ERP master: {13}, Oracle master: {14})\n"
		"ITEM_00_01 unresolved: {15}\n"
		"ITEM_00_01 conflicts (not overwritten): {16}\n"
		"Errors: {17}"
	).format(
		result["file_name"] or result["file_url"],
		summary["sheet_rows"],
		summary["matched_rows"],
		updated,
		updated_sheet,
		updated_item,
		summary["already_ok"],
		summary["conflicts"],
		summary["missing_refs"],
		summary["duplicate_refs"],
		summary["blank_names"],
		summary["item_rows_scanned"],
		summary["item_rows_to_update"],
		summary["item_erp_master_rows"],
		summary["item_oracle_master_rows"],
		summary["item_unresolved"],
		summary["item_conflicts"],
		len(errors),
	)
	if errors:
		message += "\n\n" + _("First errors:") + "\n" + "\n".join(errors[:10])

	return {
		"ok": True,
		"file_url": result["file_url"],
		"file_name": result["file_name"],
		"updated": updated,
		"updated_sheet": updated_sheet,
		"updated_item": updated_item,
		"errors": len(errors),
		"error_count": len(errors),
		"error_samples": errors[:SAMPLE_LIMIT],
		**summary,
		"message": message,
	}
