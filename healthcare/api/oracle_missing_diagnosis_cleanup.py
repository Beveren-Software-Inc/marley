# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Delete Medical Diagnosis Entries the Oracle checker says no longer exist.

The checker compared ``VISIT_DIAGNOSES_01`` with ERPNext by patient + code +
date/time and returned ``ERP_Diagnoses_Not_In_Oracle_35_20261210.xlsx``: 35
entries created by the migration that the doctors have since deleted or changed
in Oracle. ``VD-61055`` (admission 2290, details "testing the") is the test
entry the checker asked to remove as well.

The default list lives in this module, so the Healthcare Settings button needs
no upload. A newer checker sheet can still be used: any workbook with an ``ID``
column is accepted and then only the names in that column are considered.

Every row is re-read from ERPNext before it is deleted. The checker's patient /
admission (or visit) / code / posting date are compared with what is stored now
and a row that no longer matches is reported as ``drift``. The test entry is
stricter: ``VD-61055`` is blocked unless its details still contain
"testing the" and it still belongs to admission 2290. A row that is already gone
is reported as ``missing`` and is not an error.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr, getdate

from healthcare.api.patient_info_import import _excel_file_path, _require_admin

DOCTYPE = "Medical Diagnosis Entry"
SOURCE_FILE = "ERP_Diagnoses_Not_In_Oracle_35_20261210.xlsx"
SOURCE_LABEL = f"{SOURCE_FILE} (Oracle checker, cutoff 05-11-2026)"
SAMPLE_LIMIT = 25
QUERY_CHUNK = 400
COMMIT_EVERY = 25

ROW_FIELDS = (
	"name",
	"patient",
	"patient_name",
	"diagnosis",
	"details",
	"posting_date",
	"diagnoses_time",
	"visit_num",
	"inpatient_admission",
	"owner",
	"creation",
	"modified",
)

# ``ID``, ``Patient``, ``Inpatient Admission``, ``Patient Visit``, ``Diagnosis``,
# ``Posting Date`` from the checker's sheet. ``oracle_code`` is the code Oracle
# stores at the same time now - informational only, it is never written anywhere.
ORACLE_MISSING_DIAGNOSES: tuple[dict[str, Any], ...] = (
	{"name": "VD-61717", "patient": "283613", "posting_date": "2017-01-01 00:00:00"},
	{"name": "VD-61710", "patient": "273501", "posting_date": "2017-01-01 00:00:00"},
	{
		"name": "VD-61316",
		"patient": "862136",
		"inpatient_admission": "2353",
		"diagnosis": "9-26",
		"posting_date": "2026-09-23 23:46:16",
	},
	{
		"name": "VD-61084",
		"patient": "148667",
		"inpatient_admission": "2385",
		"diagnosis": "50-47",
		"posting_date": "2026-10-29 16:39:59",
		"oracle_code": "12-7",
	},
	{
		"name": "VD-61082",
		"patient": "148667",
		"inpatient_admission": "2385",
		"diagnosis": "9-40",
		"posting_date": "2026-10-21 20:27:16",
	},
	{
		"name": "VD-61081",
		"patient": "148667",
		"inpatient_admission": "2385",
		"diagnosis": "25-11",
		"posting_date": "2026-10-21 11:14:19",
	},
	{
		"name": "VD-61080",
		"patient": "148667",
		"inpatient_admission": "2385",
		"diagnosis": "32-8",
		"posting_date": "2026-10-21 11:12:48",
	},
	{
		"name": "VD-60852",
		"patient": "861832",
		"inpatient_admission": "2321",
		"diagnosis": "8-8",
		"posting_date": "2026-06-18 17:08:14",
	},
	{
		"name": "VD-60771",
		"patient": "861832",
		"inpatient_admission": "2321",
		"diagnosis": "8-3",
		"posting_date": "2026-05-19 14:47:02",
	},
	{
		"name": "VD-60743",
		"patient": "134293",
		"visit_num": "136728",
		"diagnosis": "9-59",
		"posting_date": "2026-07-01 22:56:48",
	},
	{
		"name": "VD-60678",
		"patient": "861930",
		"visit_num": "135362",
		"diagnosis": "9-30",
		"posting_date": "2026-06-09 16:20:26",
		"oracle_code": "23-4",
	},
	{
		"name": "VD-60673",
		"patient": "861928",
		"visit_num": "135355",
		"diagnosis": "17-1",
		"posting_date": "2026-06-09 13:17:21",
	},
	{
		"name": "VD-60672",
		"patient": "861928",
		"visit_num": "135355",
		"diagnosis": "10-6",
		"posting_date": "2026-06-09 13:16:59",
	},
	{
		"name": "VD-60598",
		"patient": "861959",
		"visit_num": "135878",
		"diagnosis": "9-4",
		"posting_date": "2026-06-15 13:30:46",
	},
	{
		"name": "VD-60597",
		"patient": "861959",
		"visit_num": "135878",
		"diagnosis": "9-60",
		"posting_date": "2026-06-15 13:21:11",
	},
	{
		"name": "VD-60543",
		"patient": "857653",
		"inpatient_admission": "2295",
		"diagnosis": "9-16",
		"posting_date": "2026-03-21 23:32:35",
	},
	{
		"name": "VD-60522",
		"patient": "850091",
		"inpatient_admission": "2288",
		"diagnosis": "11-1",
		"posting_date": "2026-03-05 17:22:48",
	},
	{
		"name": "VD-60252",
		"patient": "856797",
		"visit_num": "130405",
		"diagnosis": "3-1",
		"posting_date": "2026-02-12 20:01:39",
	},
	{
		"name": "VD-60178",
		"patient": "857597",
		"visit_num": "126185",
		"diagnosis": "12-7",
		"posting_date": "2025-11-06 18:33:08",
	},
	{
		"name": "VD-59822",
		"patient": "860226",
		"visit_num": "122284",
		"diagnosis": "10-6",
		"posting_date": "2025-07-31 21:18:53",
	},
	{
		"name": "VD-59344",
		"patient": "860515",
		"inpatient_admission": "2107",
		"diagnosis": "9-19",
		"posting_date": "2025-06-30 13:57:49",
	},
	{
		"name": "VD-58902",
		"patient": "857653",
		"inpatient_admission": "2098",
		"diagnosis": "11-1",
		"posting_date": "2025-06-11 03:19:44",
	},
	{
		"name": "VD-58901",
		"patient": "857653",
		"inpatient_admission": "2098",
		"diagnosis": "10-6",
		"posting_date": "2025-06-11 03:19:44",
	},
	{
		"name": "VD-58660",
		"patient": "860515",
		"inpatient_admission": "2107",
		"diagnosis": "8-27",
		"posting_date": "2025-07-16 19:00:57",
	},
	{
		"name": "VD-58552",
		"patient": "850091",
		"visit_num": "105789",
		"diagnosis": "10-6",
		"posting_date": "2024-06-24 18:27:18",
	},
	{
		"name": "VD-58117",
		"patient": "858629",
		"visit_num": "93633",
		"diagnosis": "10-9",
		"posting_date": "2023-09-08 23:35:44",
	},
	{
		"name": "VD-57664",
		"patient": "858957",
		"visit_num": "97094",
		"diagnosis": "50-47",
		"posting_date": "2023-08-27 15:58:03",
	},
	{
		"name": "VD-57300",
		"patient": "855519",
		"inpatient_admission": "1585",
		"diagnosis": "30-11",
		"posting_date": "2023-02-27 03:27:54",
	},
	{
		"name": "VD-57229",
		"patient": "855519",
		"inpatient_admission": "1685",
		"diagnosis": "9-30",
		"posting_date": "2023-07-27 02:10:45",
	},
	{
		"name": "VD-56553",
		"patient": "857597",
		"visit_num": "89686",
		"diagnosis": "50-7",
		"posting_date": "2023-08-26 08:15:33",
	},
	{
		"name": "VD-56243",
		"patient": "857653",
		"visit_num": "83311",
		"diagnosis": "9-4",
		"posting_date": "2022-06-18 15:58:12",
	},
	{
		"name": "VD-55339",
		"patient": "857466",
		"visit_num": "81510",
		"diagnosis": "50-10",
		"posting_date": "2022-05-10 16:27:02",
	},
	{
		"name": "VD-55289",
		"patient": "853728",
		"inpatient_admission": "579",
		"diagnosis": "9-26",
		"posting_date": "2021-02-21 06:59:46",
	},
	{
		"name": "VD-54935",
		"patient": "853981",
		"inpatient_admission": "617",
		"diagnosis": "50-7",
		"posting_date": "2021-01-28 04:07:34",
	},
	{
		"name": "VD-53767",
		"patient": "853292",
		"diagnosis": "9-16",
		"posting_date": "2018-07-11 15:12:08",
	},
)

# ``VD-61055`` - the checker's "testing the" test entry. ``must_match`` keeps a
# real diagnosis safe if the name is ever re-used for something else.
TEST_ENTRIES: tuple[dict[str, Any], ...] = (
	{
		"name": "VD-61055",
		"inpatient_admission": "2290",
		"details_contains": "testing the",
		"must_match": True,
	},
)

DEFAULT_ENTRIES: tuple[dict[str, Any], ...] = ORACLE_MISSING_DIAGNOSES + TEST_ENTRIES



def _chunks(values: list[str]) -> Iterable[list[str]]:
	for start in range(0, len(values), QUERY_CHUNK):
		yield values[start : start + QUERY_CHUNK]


def _clean_num(value: Any) -> str:
	"""``0283613`` and ``283613`` are the same Oracle number."""
	text = cstr(value).strip()
	if not text:
		return ""
	if text.isdigit():
		digits = text.lstrip("0")
		return digits or "0"
	return text


def _date_only(value: Any) -> str:
	"""Date part of a stored posting date, so a time drift does not hide a match."""
	text = cstr(value).strip()
	if not text:
		return ""
	try:
		return cstr(getdate(text))
	except (TypeError, ValueError):
		return text[:10]


def _parse_entry_names_from_excel(file_url: str) -> list[str]:
	"""Read the ``ID`` column of a checker sheet (all sheets, first match wins)."""
	try:
		from openpyxl import load_workbook
	except ImportError:
		frappe.throw(
			_("openpyxl is required to read Excel files. Install it in the bench environment.")
		)

	path = _excel_file_path(file_url)
	if path.lower().endswith(".xls"):
		frappe.throw(_("Please save the list as .xlsx - .xls files are not supported."))
	workbook = load_workbook(path, read_only=True, data_only=True)
	names: list[str] = []
	seen: set[str] = set()
	try:
		for sheet in workbook.sheetnames:
			rows = workbook[sheet].iter_rows(values_only=True)
			try:
				header = next(rows)
			except StopIteration:
				continue
			headers = [cstr(h or "").strip().upper().replace(" ", "_") for h in header]
			name_col = None
			for candidate in (
				"ID",
				"NAME",
				"MEDICAL_DIAGNOSIS_ENTRY",
				"DIAGNOSIS_ENTRY",
				"VD",
			):
				if candidate in headers:
					name_col = headers.index(candidate)
					break
			if name_col is None:
				continue
			for raw in rows:
				if not raw or name_col >= len(raw) or raw[name_col] in (None, ""):
					continue
				name = cstr(raw[name_col]).strip()
				if not name or name in seen:
					continue
				seen.add(name)
				names.append(name)
	finally:
		workbook.close()
	return names


def _resolve_entries(file_url: str | None = None) -> tuple[list[dict[str, Any]], str]:
	file_url = cstr(file_url).strip()
	if file_url:
		names = _parse_entry_names_from_excel(file_url)
		if not names:
			frappe.throw(
				_(
					"No Medical Diagnosis Entry IDs found in the uploaded file. "
					"Expected a column named ID."
				)
			)
		return ([{"name": name} for name in names], file_url)
	return ([dict(entry) for entry in DEFAULT_ENTRIES], SOURCE_LABEL)


def _load_entries(names: list[str]) -> dict[str, dict]:
	rows: dict[str, dict] = {}
	for chunk in _chunks(names):
		for row in frappe.get_all(
			DOCTYPE,
			filters={"name": ["in", chunk]},
			fields=list(ROW_FIELDS),
		):
			rows[row.get("name")] = row
	return rows


def _row_summary(row: dict) -> dict:
	return {
		"name": cstr(row.get("name")),
		"patient": cstr(row.get("patient")),
		"patient_name": cstr(row.get("patient_name")),
		"diagnosis": cstr(row.get("diagnosis")),
		"details": cstr(row.get("details")),
		"posting_date": cstr(row.get("posting_date")),
		"inpatient_admission": cstr(row.get("inpatient_admission")),
		"visit_num": cstr(row.get("visit_num")),
		"owner": cstr(row.get("owner")),
	}


def _differences(entry: dict, row: dict) -> list[str]:
	"""Compare the checker's row with what ERPNext stores now."""
	differences: list[str] = []

	expected_patient = entry.get("patient")
	if expected_patient and _clean_num(expected_patient) != _clean_num(row.get("patient")):
		differences.append(
			_("patient {0} (sheet {1})").format(cstr(row.get("patient")), expected_patient)
		)

	expected_admission = entry.get("inpatient_admission")
	if expected_admission and _clean_num(expected_admission) != _clean_num(
		row.get("inpatient_admission")
	):
		differences.append(
			_("admission {0} (sheet {1})").format(
				cstr(row.get("inpatient_admission")), expected_admission
			)
		)

	expected_visit = entry.get("visit_num")
	if expected_visit and _clean_num(expected_visit) != _clean_num(row.get("visit_num")):
		differences.append(
			_("visit {0} (sheet {1})").format(cstr(row.get("visit_num")), expected_visit)
		)

	expected_diagnosis = entry.get("diagnosis")
	if expected_diagnosis and cstr(expected_diagnosis).strip() != cstr(row.get("diagnosis")).strip():
		differences.append(
			_("diagnosis {0} (sheet {1})").format(
				cstr(row.get("diagnosis")), expected_diagnosis
			)
		)

	expected_date = entry.get("posting_date")
	if expected_date:
		stored_date = _date_only(row.get("posting_date"))
		sheet_date = _date_only(expected_date)
		if stored_date != sheet_date:
			differences.append(
				_("posting date {0} (sheet {1})").format(stored_date, sheet_date)
			)

	details_contains = entry.get("details_contains")
	if details_contains and cstr(details_contains).lower() not in cstr(row.get("details")).lower():
		differences.append(
			_("details do not contain {0}").format(cstr(details_contains))
		)

	return differences


def _classify(entries: list[dict[str, Any]]) -> dict[str, Any]:
	"""Split the list into deletable / missing / drift / blocked rows."""
	names = [entry["name"] for entry in entries]
	rows = _load_entries(names)

	deletable: list[dict] = []
	missing: list[str] = []
	drift: list[dict] = []
	blocked: list[dict] = []

	for entry in entries:
		row = rows.get(entry["name"])
		if not row:
			missing.append(entry["name"])
			continue
		differences = _differences(entry, row)
		if differences and entry.get("must_match"):
			blocked.append({"name": entry["name"], "reason": "; ".join(differences)})
			continue
		if differences:
			drift.append({"name": entry["name"], "differences": differences})
		deletable.append(row)

	return {
		"requested": len(entries),
		"existing": len(rows),
		"missing": len(missing),
		"missing_sample": missing[:SAMPLE_LIMIT],
		"deletable_count": len(deletable),
		"deletable_sample": [_row_summary(row) for row in deletable[:SAMPLE_LIMIT]],
		"drift_count": len(drift),
		"drift": drift[:SAMPLE_LIMIT],
		"blocked_count": len(blocked),
		"blocked": blocked[:SAMPLE_LIMIT],
		"_deletable": deletable,
	}



def _delete_entries(rows: list[dict]) -> tuple[list[dict], list[dict]]:
	"""Force-delete the rows; one failed row never stops the rest."""
	deleted: list[dict] = []
	errors: list[dict] = []
	for row in rows:
		name = cstr(row.get("name"))
		try:
			frappe.delete_doc(DOCTYPE, name, force=True, ignore_permissions=True)
			deleted.append(row)
			if len(deleted) % COMMIT_EVERY == 0:
				frappe.db.commit()
		except Exception as exc:
			frappe.db.rollback()
			errors.append({"name": name, "error": cstr(exc)})
			frappe.log_error(title=f"Oracle-missing diagnosis delete failed: {name}")
	frappe.db.commit()
	return deleted, errors


def _audit(deleted: list[dict], source: str) -> None:
	"""Keep one Error Log row with the full snapshot of what was removed."""
	if not deleted:
		return
	frappe.log_error(
		title=f"Medical Diagnosis Entries deleted (not in Oracle): {len(deleted)}",
		message=frappe.as_json(
			{
				"source": source,
				"deleted": [_row_summary(row) for row in deleted],
			}
		),
	)


@frappe.whitelist()
def preview_oracle_missing_diagnosis_cleanup(file_url: str | None = None) -> dict:
	"""Dry read of the checker's list - nothing is deleted."""
	_require_admin()
	entries, source = _resolve_entries(file_url)
	classified = _classify(entries)
	classified.pop("_deletable", None)
	return {**classified, "ok": True, "source": source}


@frappe.whitelist()
def run_oracle_missing_diagnosis_cleanup(
	file_url: str | None = None, dry_run: int | bool = 0
) -> dict:
	"""Delete the listed Medical Diagnosis Entries that still exist."""
	_require_admin()
	dry_run = cint(dry_run or 0)
	entries, source = _resolve_entries(file_url)
	classified = _classify(entries)
	deletable = classified.pop("_deletable")

	if dry_run:
		return {
			**classified,
			"ok": True,
			"source": source,
			"dry_run": 1,
			"deleted": 0,
			"deleted_sample": [],
			"errors": 0,
			"error_sample": [],
			"message": _("Dry run: would delete {0} Medical Diagnosis Entries.").format(
				len(deletable)
			),
		}

	deleted, errors = _delete_entries(deletable)
	_audit(deleted, source)

	return {
		**classified,
		"ok": True,
		"source": source,
		"dry_run": 0,
		"deleted": len(deleted),
		"deleted_sample": [_row_summary(row) for row in deleted[:SAMPLE_LIMIT]],
		"errors": len(errors),
		"error_sample": errors[:SAMPLE_LIMIT],
		"message": _(
			"Deleted {0} of {1} Medical Diagnosis Entries that no longer exist in Oracle. "
			"Already gone: {2}. Changed since the extract (report only): {3}. "
			"Skipped: {4}. Errors: {5}."
		).format(
			len(deleted),
			classified["requested"],
			classified["missing"],
			classified["drift_count"],
			classified["blocked_count"],
			len(errors),
		),
	}

