"""Migrate the IP notes that ``IP_Notes_Mapping_Check_20261208.xlsx`` lists as missing.

Why this exists
---------------
The 2026-12-08 check compared every Oracle ``IP_ADMISSION_DIAGNOSES`` note with
``Clinical Note.trans_no``. 265 Oracle notes had no Clinical Note; the sheet
``Missing`` marks 83 of them ``migrate`` and 182 ``skip (1-3 chars)`` (one to
three characters - a dot, "ok", a dash - not worth a note).

The sheet is a snapshot, so every run matches ``TRANS_NUM`` again: a note that
was created since (by the Clinical Note reconciliation or a re-import of
``IP_ADMISSION_DIAGNOSES``) is only counted, never written twice.

What one run does
-----------------
1. Re-reads the 83 ``TRANS_NUM`` of the sheet (embedded below, no upload).
2. Looks each one up in ``Clinical Note`` - the ones that are there are counted
   as *already present*.
3. Reads the rest from Oracle ``IP_ADMISSION_DIAGNOSES`` - live, or out of an
   uploaded export of that table when the server cannot reach Oracle - and
   creates the note exactly like ``ip_admission_clinical_note_import`` does:
   ``trans_no`` = ``TRANS_NUM``, Clinical Note Type from ``DIAGNOSES_FLAG``,
   Medical Role from the type, admission / patient / cost center from the
   Oracle admission.
4. Oracle rows whose text is blank (only spaces, tabs or newlines) are reported
   as *blank* and never created - part of the 83 were only ever line breaks,
   which is why the sheet's ``LEN`` counted them as real notes.

Usage::

    bench --site <site> execute \\
        healthcare.api.ip_note_missing_import.preview_ip_note_missing_import
    bench --site <site> execute \\
        healthcare.api.ip_note_missing_import.run_ip_note_missing_import \\
        --kwargs '{"dry_run": 1}'
    # Oracle not reachable from this server: answer from an uploaded export
    bench --site <site> execute \\
        healthcare.api.ip_note_missing_import.run_ip_note_missing_import \\
        --kwargs '{"file_url": "/private/files/IP_ADMISSION_DIAGNOSES.xlsx", "dry_run": 1}'
"""

from __future__ import annotations

import contextlib
from typing import Any, Iterator

import frappe
from frappe import _
from frappe.utils import cint

from healthcare.api.clinical_note_reconcile import (
	IP_DIAGNOSES_TABLE,
	_ip_row_from_oracle,
	_series_note_name,
	_table_rows,
)
from healthcare.api.ip_admission_clinical_note_import import (
	upsert_clinical_note_from_row,
)
from healthcare.api.oracle_excel_source import excel_source, normalize_files
from healthcare.api.oracle_sync import _norm_key
from healthcare.api.patient_info_import import _cell_text, _require_admin
from healthcare.api.visit_diagnosis_sync import _resolve_inpatient_admission

SOURCE_FILE = "IP_Notes_Mapping_Check_20261208.xlsx"
SOURCE_SHEET = "Missing"

# Sheet "Missing", the 83 rows whose ACTION is "migrate". The 182 rows that are
# one to three characters long are deliberately not here.
# (TRANS_NUM, ADMISSION_NUM, PATIENT_NUM, DDATE, CR_ID, LEN)
MISSING_ROWS: tuple[tuple[str, str, str, str, str, int], ...] = (
	("14222", "794", "854801", "2019-11-15", "31", 41),
	("22155", "915", "854245", "2020-06-09", "118", 46),
	("17041", "866", "853931", "2020-02-10", "134", 18),
	("22814", "915", "854245", "2020-06-28", "118", 49),
	("23059", "915", "854245", "2020-07-07", "93", 4),
	("23004", "915", "854245", "2020-07-05", "93", 43),
	("22549", "939", "851959", "2020-06-20", "27", 5),
	("22388", "915", "854245", "2020-06-15", "113", 27),
	("30641", "1069", "260965", "2021-01-26", "36", 4),
	("38762", "1179", "853701", "2021-07-20", "167", 312),
	("25720", "983", "855570", "2020-09-24", "59", 172),
	("41719", "1234", "123766", "2021-09-08", "93", 10),
	("57716", "1339", "857295", "2022-07-03", "188", 82),
	("45752", "1264", "855724", "2021-11-21", "113", 7),
	("60582", "1454", "857830", "2022-08-25", "167", 38),
	("108520", "2077", "860627", "2025-05-02", "281", 4),
	("108911", "2089", "855393", "2025-05-08", "264", 4),
	("62198", "1479", "855263", "2022-10-01", "188", 115),
	("109317", "2091", "852384", "2025-05-15", "281", 1265),
	("85918", "1853", "857899", "2024-04-14", "226", 7),
	("141086", "2389", "857653", "2026-11-05", "299", 674),
	("141338", "2389", "857653", "2026-11-01", "229", 1781),
	("141339", "2390", "862389", "2026-11-03", "229", 1781),
	("141322", "2290", "298756", "2026-11-01", "229", 1781),
	("141323", "2318", "860389", "2026-11-01", "229", 1781),
	("141324", "2344", "862047", "2026-11-01", "229", 1781),
	("141325", "2353", "862136", "2026-11-01", "229", 1781),
	("141326", "2355", "861116", "2026-11-01", "229", 1781),
	("141327", "2356", "862145", "2026-11-01", "229", 1781),
	("141328", "2363", "855780", "2026-11-01", "229", 1781),
	("141329", "2370", "862243", "2026-11-01", "229", 1781),
	("141330", "2371", "862249", "2026-11-01", "229", 1781),
	("141331", "2374", "862265", "2026-11-01", "229", 1781),
	("141332", "2377", "862296", "2026-11-01", "229", 1781),
	("141333", "2380", "862306", "2026-11-01", "229", 1781),
	("141334", "2381", "862312", "2026-11-01", "229", 1781),
	("141335", "2383", "862320", "2026-11-01", "229", 1781),
	("141336", "2385", "148667", "2026-11-01", "229", 1781),
	("141337", "2387", "855558", "2026-11-01", "229", 1781),
	("141236", "2387", "855558", "2026-10-26", "309", 857),
	("141283", "2390", "862389", "2026-11-03", "257", 293),
	("141285", "2390", "862389", "2026-11-04", "257", 135),
	("141281", "2390", "862389", "2026-11-02", "257", 216),
	("116811", "2147", "861008", "2025-09-06", "276", 4),
	("136690", "2352", "862114", "2026-08-10", "226", 5),
	("117413", "2108", "860815", "2025-09-16", "236", 5),
	("141072", "2387", "855558", "2026-11-05", "302", 676),
	("141066", "2390", "862389", "2026-11-05", "299", 1113),
	("141074", "2385", "148667", "2026-11-05", "302", 781),
	("141077", "2383", "862320", "2026-11-05", "299", 496),
	("141080", "2381", "862312", "2026-11-05", "299", 91),
	("141082", "2380", "862306", "2026-11-05", "299", 602),
	("141084", "2389", "857653", "2026-11-05", "274", 172),
	("142352", "2290", "298756", "2026-11-02", "315", 197),
	("141073", "2355", "861116", "2026-11-05", "299", 583),
	("141078", "2370", "862243", "2026-11-05", "299", 184),
	("141081", "2374", "862265", "2026-11-05", "274", 641),
	("141083", "2377", "862296", "2026-11-05", "299", 211),
	("141087", "2377", "862296", "2026-11-05", "299", 53),
	("141092", "2380", "862306", "2026-11-05", "299", 5),
	("141079", "2371", "862249", "2026-11-05", "299", 934),
	("141094", "2370", "862243", "2026-11-05", "302", 185),
	("141076", "2363", "855780", "2026-11-05", "299", 589),
	("141075", "2356", "862145", "2026-11-05", "299", 604),
	("141071", "2353", "862136", "2026-11-05", "299", 532),
	("141098", "2353", "862136", "2026-11-05", "299", 849),
	("141070", "2344", "862047", "2026-11-05", "299", 603),
	("141069", "2318", "860389", "2026-11-05", "299", 573),
	("141101", "2377", "862296", "2026-11-05", "299", 206),
	("141067", "2290", "298756", "2026-11-05", "302", 1223),
	("141313", "2390", "862389", "2026-11-05", "257", 173),
	("141106", "2353", "862136", "2026-11-05", "309", 116),
	("141107", "2390", "862389", "2026-11-05", "309", 2624),
	("141108", "2389", "857653", "2026-11-05", "309", 632),
	("141109", "2385", "148667", "2026-11-05", "309", 632),
	("141110", "2374", "862265", "2026-11-05", "309", 680),
	("141111", "2355", "861116", "2026-11-05", "309", 680),
	("141112", "2344", "862047", "2026-11-05", "309", 680),
	("141085", "2374", "862265", "2026-11-05", "299", 368),
	("141392", "2353", "862136", "2026-11-04", "239", 39),
	("141105", "2377", "862296", "2026-11-05", "302", 89),
	("125965", "2256", "861473", "2026-01-13", "281", 82),
	("123668", "2239", "851514", "2025-12-15", "219", 18),
)

CHUNK = 100
SAMPLE_LIMIT = 20
ERROR_LIMIT = 10


# ---------------------------------------------------------------------------
# The sheet rows
# ---------------------------------------------------------------------------


def _records() -> list[dict[str, Any]]:
	"""The 83 sheet rows as dicts, one per Oracle note."""
	seen: set[str] = set()
	records: list[dict[str, Any]] = []
	for trans_num, admission_num, patient, note_date, cr_id, length in MISSING_ROWS:
		trans_num = _norm_key(trans_num)
		if not trans_num or trans_num in seen:
			continue
		seen.add(trans_num)
		records.append(
			{
				"trans_num": trans_num,
				"admission_num": _norm_key(admission_num),
				"patient": _norm_key(patient),
				"note_date": note_date,
				"cr_id": _norm_key(cr_id),
				"sheet_length": cint(length),
			}
		)
	return records


def _chunks(values: list[str], size: int = CHUNK) -> Iterator[list[str]]:
	for start in range(0, len(values), size):
		yield values[start : start + size]


# ---------------------------------------------------------------------------
# ERPNext side
# ---------------------------------------------------------------------------


def _present_notes(trans_nums: list[str]) -> dict[str, dict[str, Any]]:
	"""``TRANS_NUM`` -> the Clinical Note that already stores it."""
	found: dict[str, dict[str, Any]] = {}
	for chunk in _chunks(trans_nums):
		for note in frappe.db.sql(
			"""
			SELECT name, patient, IFNULL(trans_no, '') AS trans_no,
				IFNULL(clinical_note_type, '') AS clinical_note_type,
				DATE(posting_date) AS posting_date
			FROM `tabClinical Note`
			WHERE trans_no IN %(trans_nums)s AND docstatus != 2
			""",
			{"trans_nums": chunk},
			as_dict=True,
		):
			found.setdefault(_norm_key(note.get("trans_no")), dict(note))
	return found


# ---------------------------------------------------------------------------
# Oracle side
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _source(file_url: str | None) -> Iterator[Any]:
	"""Live Oracle, or the uploaded ``IP_ADMISSION_DIAGNOSES`` export."""
	files = normalize_files(
		[{"table": IP_DIAGNOSES_TABLE, "file_url": file_url}] if file_url else None
	)
	with excel_source(files or None, tables=[IP_DIAGNOSES_TABLE]) as source:
		yield source


def _source_label() -> str:
	from healthcare.api.oracle_excel_source import current_source

	source = current_source()
	if source is None:
		return _("Oracle (live)")
	return _("Uploaded Excel export ({0})").format(
		", ".join(source.loaded_tables()) or _("empty")
	)


def _oracle_rows(trans_nums: list[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
	"""``TRANS_NUM`` -> Oracle row, for the notes that are not in ERPNext yet."""
	errors: list[str] = []
	rows: dict[str, dict[str, Any]] = {}
	for chunk in _chunks(trans_nums):
		for row in _table_rows(
			IP_DIAGNOSES_TABLE, "TRANS_NUM", chunk, order_by="TRANS_NUM", errors=errors
		):
			trans_num = _norm_key(row.get("TRANS_NUM"))
			if trans_num:
				rows[trans_num] = row
	return rows, errors


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def _plan() -> tuple[list[dict[str, Any]], list[str], str]:
	"""One entry per sheet row: what would happen to that Oracle note."""
	records = _records()
	present = _present_notes([record["trans_num"] for record in records])
	pending = [record for record in records if record["trans_num"] not in present]
	oracle, oracle_errors = _oracle_rows([record["trans_num"] for record in pending])
	if pending and oracle_errors and not oracle:
		frappe.throw(
			_(
				"Oracle IP_ADMISSION_DIAGNOSES could not be read: {0}<br><br>Upload the export of "
				"that table (SELECT * FROM &lt;schema&gt;.IP_ADMISSION_DIAGNOSES, saved as .xlsx) "
				"and run the button again with that file."
			).format(oracle_errors[0]),
			title=_("Missing IP clinical notes"),
		)

	plans: list[dict[str, Any]] = []
	for record in records:
		plan: dict[str, Any] = {
			**record,
			"status": "",
			"note": "",
			"note_type": "",
			"fresh_name": None,
			"admission": None,
		}
		note = present.get(record["trans_num"])
		if note:
			plan["status"] = "present"
			plan["note"] = note.get("name") or ""
			plan["note_type"] = note.get("clinical_note_type") or ""
			plans.append(plan)
			continue

		row = oracle.get(record["trans_num"])
		if not row:
			plan["status"] = "not_in_oracle"
			plans.append(plan)
			continue

		mapped = _ip_row_from_oracle(row)
		text = _cell_text(mapped.get("diagnoses_desc"))
		plan["oracle_length"] = len(text)
		plan["oracle_date"] = (mapped.get("diagnoses_date") or "")[:10]
		plan["oracle_flag"] = mapped.get("diagnoses_flag") or ""
		plan["oracle_cr_id"] = mapped.get("cr_id") or ""
		plan["admission"] = _resolve_inpatient_admission(
			mapped.get("admission_num") or record["admission_num"], record["patient"]
		)

		if not text:
			plan["status"] = "blank"
		elif not frappe.db.exists("Patient", record["patient"]):
			plan["status"] = "no_patient"
		elif not plan["admission"]:
			plan["status"] = "no_admission"
		else:
			plan["status"] = "updatable"
			# Clinical Note names are a numeric series here: the TRANS_NUM may
			# already be the name of an unrelated note. Such a row keeps the
			# Oracle number in trans_no and takes a fresh series name.
			if frappe.db.exists("Clinical Note", record["trans_num"]):
				plan["fresh_name"] = _series_note_name()
		plans.append(plan)

	return plans, oracle_errors, _source_label()


def _sample(plans: list[dict[str, Any]], status: str) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	for plan in plans:
		if plan["status"] != status:
			continue
		out.append(
			{
				"trans_num": plan["trans_num"],
				"patient": plan["patient"],
				"admission": plan.get("admission") or plan["admission_num"],
				"note_date": plan.get("oracle_date") or plan.get("note_date") or "",
				"cr_id": plan.get("oracle_cr_id") or plan.get("cr_id") or "",
				"sheet_length": plan.get("sheet_length") or 0,
				"oracle_length": plan.get("oracle_length"),
				"note": plan.get("note") or "",
				"note_type": plan.get("note_type") or "",
				"fresh_name": plan.get("fresh_name") or "",
			}
		)
		if len(out) >= SAMPLE_LIMIT:
			break
	return out


def _status_counts(plans: list[dict[str, Any]]) -> dict[str, int]:
	counts: dict[str, int] = {}
	for plan in plans:
		counts[plan["status"]] = cint(counts.get(plan["status"])) + 1
	return counts


def _summary(
	plans: list[dict[str, Any]], oracle_errors: list[str], source_label: str, dry_run: int
) -> dict[str, Any]:
	counts = _status_counts(plans)
	updatable = counts.get("updatable", 0)
	if cint(dry_run):
		message = _(
			"Dry run: {0} Clinical Note(s) would be created from Oracle. "
			"Already present: {1}. Blank in Oracle: {2}. Not in Oracle: {3}. "
			"Admission unresolved: {4}. Patient missing: {5}."
		).format(
			updatable,
			counts.get("present", 0),
			counts.get("blank", 0),
			counts.get("not_in_oracle", 0),
			counts.get("no_admission", 0),
			counts.get("no_patient", 0),
		)
	else:
		message = _("Ready: {0} Clinical Note(s) to create from Oracle.").format(updatable)
	if counts.get("not_in_oracle"):
		message += " " + _(
			"Notes that Oracle (or the uploaded export) does not have are left alone; "
			"an export older than the note reports it as missing, so upload the "
			"current export of IP_ADMISSION_DIAGNOSES when that happens."
		)
	return {
		"ok": True,
		"dry_run": cint(dry_run),
		"source": f"{SOURCE_FILE} (sheet {SOURCE_SHEET}, {len(MISSING_ROWS)} notes)",
		"oracle_source": source_label,
		"requested": len(plans),
		"already_present": counts.get("present", 0),
		"updatable_count": updatable,
		"updatable_sample": _sample(plans, "updatable"),
		"blank": counts.get("blank", 0),
		"blank_sample": _sample(plans, "blank"),
		"not_in_oracle": counts.get("not_in_oracle", 0),
		"not_in_oracle_sample": _sample(plans, "not_in_oracle"),
		"no_admission": counts.get("no_admission", 0),
		"no_admission_sample": _sample(plans, "no_admission"),
		"no_patient": counts.get("no_patient", 0),
		"present_sample": _sample(plans, "present"),
		"fresh_names": len([plan for plan in plans if plan.get("fresh_name")]),
		"oracle_errors": len(oracle_errors),
		"oracle_error_sample": oracle_errors[:ERROR_LIMIT],
		"message": message,
	}


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------


def _update(plans: list[dict[str, Any]]) -> dict[str, Any]:
	"""Create the Clinical Notes of the *updatable* plans, one commit at a time."""
	pending = [plan for plan in plans if plan["status"] == "updatable"]
	if not pending:
		return {"created": 0, "errors": 0, "oracle_errors": 0, "created_sample": [], "error_sample": []}

	oracle, oracle_errors = _oracle_rows([plan["trans_num"] for plan in pending])
	created: list[dict[str, Any]] = []
	errors: list[dict[str, Any]] = []
	for plan in pending:
		row = oracle.get(plan["trans_num"])
		if not row:
			continue
		try:
			result = upsert_clinical_note_from_row(
				_ip_row_from_oracle(row), create_name=plan.get("fresh_name")
			)
			created.append(
				{
					"trans_num": plan["trans_num"],
					"name": result.get("name") or "",
					"status": result.get("status") or "",
					"patient": plan["patient"],
					"admission": plan.get("admission") or "",
					"note_type": result.get("clinical_note_type") or "",
				}
			)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors.append({"trans_num": plan["trans_num"], "error": frappe.get_traceback()})
			frappe.log_error(
				title=_("Missing IP clinical note import failed: {0}").format(plan["trans_num"])
			)

	_log_audit(created, errors)
	return {
		"created": len(created),
		"errors": len(errors),
		"oracle_errors": len(oracle_errors),
		"created_sample": created[:SAMPLE_LIMIT],
		"error_sample": [
			{
				"trans_num": item["trans_num"],
				"error": (item["error"].strip().splitlines() or [""])[-1][:300],
			}
			for item in errors[:ERROR_LIMIT]
		],
	}


def _log_audit(created: list[dict[str, Any]], errors: list[dict[str, Any]]) -> None:
	if not created and not errors:
		return
	lines = [f"{item['trans_num']} -> {item['name']} ({item['patient']})" for item in created]
	lines += [f"{item['trans_num']}: {item['error'][:300]}" for item in errors]
	frappe.log_error(
		title=_("Missing IP clinical notes imported ({0} created, {1} failed)").format(
			len(created), len(errors)
		),
		message="\n".join(lines)[:60000],
	)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@frappe.whitelist()
def preview_ip_note_missing_import(file_url: str | None = None) -> dict[str, Any]:
	"""What the migration would create - reads only, writes nothing."""
	_require_admin()
	with _source(file_url):
		plans, oracle_errors, source_label = _plan()
	return _summary(plans, oracle_errors, source_label, dry_run=1)


@frappe.whitelist()
def run_ip_note_missing_import(
	file_url: str | None = None, dry_run: int = 0
) -> dict[str, Any]:
	"""Create the missing Clinical Notes (``dry_run=1`` only counts them)."""
	_require_admin()
	with _source(file_url):
		plans, oracle_errors, source_label = _plan()
		if cint(dry_run):
			return _summary(plans, oracle_errors, source_label, dry_run=1)

		summary = _summary(plans, oracle_errors, source_label, dry_run=0)
		result = _update(plans)

	summary.update(result)
	summary["dry_run"] = 0
	summary["updatable_count"] = result.get("created", 0)
	summary["message"] = _(
		"Created {0} Clinical Note(s) from Oracle. Already present: {1}. Blank in Oracle: {2}. "
		"Not in Oracle: {3}. Admission unresolved: {4}. Failed: {5}."
	).format(
		result.get("created", 0),
		summary.get("already_present", 0),
		summary.get("blank", 0),
		summary.get("not_in_oracle", 0),
		summary.get("no_admission", 0),
		result.get("errors", 0),
	)
	return summary

