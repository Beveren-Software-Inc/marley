"""Attach the OP clinical notes that ``OP_Notes_Section_Mapping_20261208.xlsx`` lists as missing.

Why this exists
---------------
The 2026-12-08 OP notes check compared every Oracle ``VISIT_00_01`` visit with
``Clinical Note`` and split what it could not match into two sheets:

* ``Missing - Visit+Note (37)`` - Oracle visits the check did not find in
  ERPNext, so neither the visit nor its note was migrated;
* ``Missing - Add Note (76)`` - Oracle visits that do exist in ERPNext, without
  a note.

The OP visit import skipped a number of Oracle visits on purpose: when an
ERPNext visit for the same patient, day and visit type already existed, the
Oracle visit counted as a duplicate and was not created a second time.  Those
visits are in ERPNext under another number and only their note is missing -
which is why the ``Visit+Note`` sheet has to be treated exactly like the
``Add Note`` one.  Two of the rows the user checked by hand:

=======  ===========  ==============  ==========================================
visit    patient       ERPNext         outcome
=======  ===========  ==============  ==========================================
854015   862043       1000020         note CN-222836 (also CN-223942, restored)
856569   858432       1002932         note CN-126923
=======  ===========  ==============  ==========================================

The sheet is a snapshot as well: ``clinical_note_reconcile`` keeps creating the
``OPDX-<VISIT_NUM>`` notes, so a visit flagged in December can carry its note
today.  Every run therefore re-checks each visit instead of trusting the sheet.

What one run does
-----------------
1. Re-reads the 113 ``VISIT_NUM`` of both sheets (embedded below, no upload).
2. Resolves each one to its ERPNext ``Patient Visit`` - by number, ``case_no``
   / ``old_trans_num``, or else by the patient + day + visit type identity the
   OP import used when it skipped the Oracle visit as a duplicate.
3. Counts the visit as done when a Clinical Note already belongs to it:
   ``trans_no`` ``OPDX-<VISIT_NUM>`` (what the reconciliation writes) or any
   note whose Reference Doc is that Patient Visit.
4. Reads the text of the remaining notes from Oracle ``VISIT_00_01`` - live, or
   out of an uploaded export of that table - and, when that version is empty,
   from the earlier versions in ``VISIT_00_01_HISTORY``.  A visit whose ERPNext
   ``Review Details`` already holds the text is served from there, so the
   button also works while Oracle is unreachable.
5. Creates only the notes of visits that exist and have text, exactly like the
   OP visit import does: ``trans_no`` = ``OPDX-<VISIT_NUM>``, note type from the
   workbook's ``CORRECT_SECTION`` (Doctor Progress Note / Psychologist Note /
   Nutritionist Note / Therapist Note), its Medical Role, and the visit's
   practitioner, branch and encounter date.  A Patient Visit is never created
   here.

Usage::

    bench --site <site> execute \\
        healthcare.api.op_note_missing_import.preview_op_note_missing_import
    bench --site <site> execute \\
        healthcare.api.op_note_missing_import.run_op_note_missing_import \\
        --kwargs '{"dry_run": 1}'
    # Oracle not reachable from this server: answer from the exports
    bench --site <site> execute \\
        healthcare.api.op_note_missing_import.run_op_note_missing_import \\
        --kwargs '{"file_url": "/private/files/VISIT_00_01.xlsx", "dry_run": 1}'
"""

from __future__ import annotations

import contextlib
from typing import Any, Iterator

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from healthcare.api.clinical_note import _get_or_create_clinical_note_type
from healthcare.api.clinical_note_reconcile import (
	OP_DIAGNOSIS_FIELD,
	OP_HISTORY_TABLE,
	OP_TABLE,
	OP_TRANS_PREFIX,
	_apply_legacy_flags,
	_table_rows,
	_visit_posting_datetime,
	_visit_username,
)
from healthcare.api.op_notes_section_cleanup import (
	NOTE_TYPE_TO_MEDICAL_ROLE,
	SECTION_TO_NOTE_TYPE,
	_resolve_author,
)
from healthcare.api.oracle_excel_source import (
	current_source,
	excel_source,
	normalize_files,
)
from healthcare.api.oracle_sync import _norm_key
from healthcare.api.patient_info_import import (
	_cell_text,
	_clean_oracle_num,
	_parse_datetime_value,
	_require_admin,
)
from healthcare.api.patient_visit_encounter_comment_clinical_note import (
	DOCTOR_PROGRESS_NOTE_TYPE,
	_note_html,
	_resolve_medical_role,
)
from healthcare.api.visit_diagnosis_sync import (
	_remember_oracle_visit_number,
	_resolve_patient_visit,
)

SOURCE_FILE = "OP_Notes_Section_Mapping_20261208.xlsx"
SHEET_VISIT_AND_NOTE = "Missing - Visit+Note (37)"
SHEET_ADD_NOTE = "Missing - Add Note (76)"

# Where the text of a note came from - shown in the preview so a note that was
# attached from an earlier Oracle version is never a surprise.
SOURCE_VISIT = "visit"
SOURCE_HISTORY = "history"
SOURCE_COMMENT = "comment"
SOURCE_LABELS = {
	SOURCE_VISIT: "Oracle VISIT_00_01 note",
	SOURCE_HISTORY: "Oracle VISIT_00_01_HISTORY (earlier version)",
	SOURCE_COMMENT: "ERPNext Patient Visit Review Details",
}

# The 113 rows of the two sheets, in sheet order.
# (VISIT_NUM, PATIENT_NUM, VISIT_DATE, VISIT_TYPE_NUM, ORACLE_DOCTOR, CORRECT_SECTION)
MISSING_ROWS: tuple[tuple[str, str, str, str, str, str], ...] = (
	("854015", "862043", "2026-07-14", "1", "1", "Patient Progress Note (Doctor)"),
	("854225", "862055", "2026-07-19", "1", "1", "Patient Progress Note (Doctor)"),
	("854339", "855519", "2026-07-21", "8", "299", "Patient Progress Note (Doctor)"),
	("854967", "858432", "2026-08-02", "8", "301", "Patient Progress Note (Doctor)"),
	("856129", "855519", "2026-08-22", "8", "299", "Patient Progress Note (Doctor)"),
	("856214", "862159", "2026-08-23", "7", "268", "Psychology Notes"),
	("856219", "372335", "2026-08-23", "7", "249", "Psychology Notes"),
	("856513", "372335", "2026-08-29", "8", "289", "Patient Progress Note (Doctor)"),
	("856565", "858432", "2026-08-30", "8", "301", "Patient Progress Note (Doctor)"),
	("856568", "856345", "2026-08-30", "8", "302", "Patient Progress Note (Doctor)"),
	("856569", "858432", "2026-08-30", "2", "296", "Patient Progress Note (Doctor)"),
	("856583", "862159", "2026-08-30", "7", "268", "Psychology Notes"),
	("856656", "857303", "2026-08-31", "7", "268", "Psychology Notes"),
	("856678", "856345", "2026-09-01", "2", "296", "Patient Progress Note (Doctor)"),
	("856728", "856345", "2026-09-01", "7", "283", "Psychology Notes"),
	("856891", "862202", "2026-09-05", "8", "302", "Patient Progress Note (Doctor)"),
	("856907", "862208", "2026-09-05", "1", "235", "Patient Progress Note (Doctor)"),
	("856914", "855519", "2026-09-05", "2", "235", "Patient Progress Note (Doctor)"),
	("856921", "862209", "2026-09-05", "1", "272", "Patient Progress Note (Doctor)"),
	("857020", "372335", "2026-09-07", "7", "249", "Psychology Notes"),
	("857022", "372335", "2026-09-07", "2", "1", "Patient Progress Note (Doctor)"),
	("857023", "856345", "2026-09-07", "2", "1", "Patient Progress Note (Doctor)"),
	("857134", "856345", "2026-09-09", "8", "289", "Patient Progress Note (Doctor)"),
	("857507", "860357", "2026-09-17", "7", "118", "Psychology Notes"),
	("857961", "856345", "2026-09-27", "8", "274", "Patient Progress Note (Doctor)"),
	("858256", "862294", "2026-10-02", "8", "274", "Patient Progress Note (Doctor)"),
	("858605", "862316", "2026-10-10", "8", "302", "Patient Progress Note (Doctor)"),
	("858916", "862341", "2026-10-17", "7", "118", "Psychology Notes"),
	("859052", "862349", "2026-10-20", "1", "1", "Patient Progress Note (Doctor)"),
	("859105", "862352", "2026-10-21", "1", "296", "Patient Progress Note (Doctor)"),
	("859158", "862337", "2026-10-22", "7", "118", "Psychology Notes"),
	("859285", "862368", "2026-10-26", "8", "299", "Patient Progress Note (Doctor)"),
	("859435", "862361", "2026-10-29", "2", "296", "Patient Progress Note (Doctor)"),
	("859452", "862337", "2026-10-29", "7", "118", "Psychology Notes"),
	("859464", "862382", "2026-10-29", "7", "118", "Psychology Notes"),
	("859639", "862391", "2026-11-02", "1", "21", "Patient Progress Note (Doctor)"),
	("859799", "861283", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("5495", "105663", "2010-10-09", "1", "1", "Patient Progress Note (Doctor)"),
	("31197", "851577", "2017-01-31", "4", "44", "Patient Progress Note (Doctor)"),
	("33309", "852050", "2017-05-13", "1", "21", "Patient Progress Note (Doctor)"),
	("33501", "852088", "2017-05-22", "1", "1", "Patient Progress Note (Doctor)"),
	("35937", "851762", "2017-09-07", "2", "93", "Psychology Notes"),
	("36268", "852331", "2017-09-24", "2", "1", "Patient Progress Note (Doctor)"),
	("41642", "851352", "2018-05-08", "7", "88", "Psychology Notes"),
	("48789", "853784", "2019-02-18", "7", "93", "Psychology Notes"),
	("50546", "853387", "2019-04-07", "2", "1", "Patient Progress Note (Doctor)"),
	("50835", "221552", "2019-04-16", "2", "1", "Patient Progress Note (Doctor)"),
	("50882", "853872", "2019-04-17", "7", "69", "Psychology Notes"),
	("50958", "854168", "2019-04-20", "10", "21", "Patient Progress Note (Doctor)"),
	("52299", "853872", "2019-06-09", "7", "69", "Psychology Notes"),
	("54133", "277004", "2019-08-15", "2", "1", "Patient Progress Note (Doctor)"),
	("56076", "854624", "2019-10-24", "7", "138", "Psychology Notes"),
	("61258", "854371", "2020-05-11", "2", "119", "Patient Progress Note (Doctor)"),
	("61303", "849582", "2020-05-12", "18", "1", "Patient Progress Note (Doctor)"),
	("62164", "855373", "2020-06-15", "1", "1", "Patient Progress Note (Doctor)"),
	("63619", "855446", "2020-08-06", "2", "149", "Patient Progress Note (Doctor)"),
	("63645", "855373", "2020-08-06", "2", "1", "Patient Progress Note (Doctor)"),
	("63668", "855373", "2020-08-06", "2", "119", "Patient Progress Note (Doctor)"),
	("72284", "856211", "2021-06-15", "2", "1", "Patient Progress Note (Doctor)"),
	("78475", "855373", "2022-01-09", "2", "1", "Patient Progress Note (Doctor)"),
	("90280", "857543", "2023-01-17", "7", "93", "Psychology Notes"),
	("90510", "858310", "2023-01-25", "5", "162", "Patient Progress Note (Doctor)"),
	("90604", "858187", "2023-01-29", "7", "189", "Psychology Notes"),
	("90716", "857904", "2023-02-02", "2", "1", "Patient Progress Note (Doctor)"),
	("93962", "855519", "2023-05-24", "8", "213", "Patient Progress Note (Doctor)"),
	("95648", "858164", "2023-07-12", "2", "235", "Patient Progress Note (Doctor)"),
	("96250", "856742", "2023-08-01", "2", "235", "Patient Progress Note (Doctor)"),
	("97341", "858872", "2023-09-04", "7", "189", "Psychology Notes"),
	("97487", "855832", "2023-09-07", "2", "235", "Patient Progress Note (Doctor)"),
	("97673", "857452", "2023-09-13", "2", "21", "Patient Progress Note (Doctor)"),
	("110578", "849995", "2024-09-16", "7", "93", "Psychology Notes"),
	("120719", "860828", "2025-06-22", "7", "249", "Psychology Notes"),
	("125597", "227245", "2025-10-23", "7", "93", "Psychology Notes"),
	("126590", "857864", "2025-11-16", "2", "1", "Patient Progress Note (Doctor)"),
	("132051", "861439", "2026-03-29", "2", "1", "Patient Progress Note (Doctor)"),
	("132584", "338356", "2026-04-11", "2", "21", "Patient Progress Note (Doctor)"),
	("133594", "152614", "2026-05-03", "2", "1", "Patient Progress Note (Doctor)"),
	("855514", "860856", "2026-08-10", "7", "239", "Psychology Notes"),
	("855850", "860101", "2026-08-16", "2", "21", "Patient Progress Note (Doctor)"),
	("857244", "860562", "2026-09-12", "8", "274", "Patient Progress Note (Doctor)"),
	("857307", "862191", "2026-09-13", "2", "274", "Patient Progress Note (Doctor)"),
	("857687", "862222", "2026-09-21", "7", "239", "Psychology Notes"),
	("859110", "862188", "2026-10-21", "2", "1", "Patient Progress Note (Doctor)"),
	("859305", "862322", "2026-10-26", "7", "239", "Psychology Notes"),
	("859699", "858861", "2026-11-03", "2", "21", "Patient Progress Note (Doctor)"),
	("859706", "861560", "2026-11-03", "2", "21", "Patient Progress Note (Doctor)"),
	("859707", "859383", "2026-11-03", "2", "21", "Patient Progress Note (Doctor)"),
	("859708", "859567", "2026-11-03", "2", "21", "Patient Progress Note (Doctor)"),
	("859709", "850883", "2026-11-03", "2", "21", "Patient Progress Note (Doctor)"),
	("859743", "859737", "2026-11-04", "2", "21", "Patient Progress Note (Doctor)"),
	("859744", "856424", "2026-11-04", "2", "21", "Patient Progress Note (Doctor)"),
	("859748", "862401", "2026-11-04", "7", "239", "Psychology Notes"),
	("859760", "861411", "2026-11-05", "2", "296", "Patient Progress Note (Doctor)"),
	("859761", "860842", "2026-11-05", "2", "296", "Patient Progress Note (Doctor)"),
	("859762", "850193", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859763", "857452", "2026-11-05", "2", "296", "Patient Progress Note (Doctor)"),
	("859764", "860429", "2026-11-05", "2", "296", "Patient Progress Note (Doctor)"),
	("859765", "195169", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859766", "860053", "2026-11-05", "2", "235", "Patient Progress Note (Doctor)"),
	("859768", "856592", "2026-11-05", "2", "235", "Patient Progress Note (Doctor)"),
	("859770", "852476", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859775", "856797", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859782", "238675", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859784", "853179", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859786", "856906", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859787", "856582", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859788", "852104", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859789", "205734", "2026-11-05", "2", "21", "Patient Progress Note (Doctor)"),
	("859791", "861500", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859793", "348391", "2026-11-05", "2", "1", "Patient Progress Note (Doctor)"),
	("859794", "859983", "2026-11-05", "2", "235", "Patient Progress Note (Doctor)"),
	("859796", "857062", "2026-11-05", "2", "235", "Patient Progress Note (Doctor)"),
	("859800", "860475", "2026-11-05", "2", "235", "Patient Progress Note (Doctor)"),
)

CHUNK = 100
SAMPLE_LIMIT = 20
ERROR_LIMIT = 10

# Patient Visit columns the note is built from (only the ones this site has).
VISIT_FIELDS = (
	"patient_name",
	"practitioner",
	"cost_center",
	"inpatient_record",
	"encounter_date",
	"encounter_time",
	"username",
	"user_name",
	"create_user_id",
	"encounter_comment",
)


# ---------------------------------------------------------------------------
# The sheet rows
# ---------------------------------------------------------------------------


def _records() -> list[dict[str, Any]]:
	"""The 113 sheet rows as dicts, one per Oracle visit."""
	seen: set[str] = set()
	records: list[dict[str, Any]] = []
	for visit_num, patient, visit_date, visit_type_num, oracle_doctor, section in MISSING_ROWS:
		visit_num = _norm_key(visit_num)
		if not visit_num or visit_num in seen:
			continue
		seen.add(visit_num)
		section = (section or "").strip()
		records.append(
			{
				"visit_num": visit_num,
				"patient": _norm_key(patient),
				"visit_date": (visit_date or "").strip(),
				"visit_type_num": _norm_key(visit_type_num),
				"oracle_doctor": _norm_key(oracle_doctor),
				"section": section,
				"note_type": SECTION_TO_NOTE_TYPE.get(section),
			}
		)
	return records


def _chunks(values: list[str], size: int = CHUNK) -> Iterator[list[str]]:
	for start in range(0, len(values), size):
		yield values[start : start + size]


# ---------------------------------------------------------------------------
# ERPNext side
# ---------------------------------------------------------------------------


def _resolve_visits(records: list[dict[str, Any]]) -> dict[str, str | None]:
	"""``VISIT_NUM`` -> the Patient Visit the OP import created or matched.

	The lookup is the one the OP visit import and the note reconciliation use:
	case number / ``old_trans_num`` first, then the patient + day + visit type
	identity of a visit ERPNext already had when the Oracle visit was skipped as
	a duplicate.  Nothing is written here - the Oracle number is stamped on the
	visit only when its note is actually created.
	"""
	return {
		record["visit_num"]: _resolve_patient_visit(
			record["visit_num"],
			record["patient"],
			encounter_date=record["visit_date"],
			visit_type_code=record["visit_type_num"],
			link_duplicate=False,
		)
		for record in records
	}


def _present_notes(
	records: list[dict[str, Any]], visits: dict[str, str | None]
) -> dict[str, dict[str, Any]]:
	"""``VISIT_NUM`` -> the Clinical Note that already belongs to its visit.

	A note belongs to the visit when it stores ``trans_no`` ``OPDX-<VISIT_NUM>``
	(the reconciliation's own key) or when its Reference Doc is the Patient
	Visit.  Both lookups stay scoped to the sheet's patient: Clinical Note names
	are a numeric series on this site, so a note of another patient can carry
	the same number the Oracle visit has.
	"""
	found: dict[str, dict[str, Any]] = {}
	by_trans: dict[str, dict[str, Any]] = {}
	for chunk in _chunks([f"{OP_TRANS_PREFIX}{record['visit_num']}" for record in records]):
		for note in frappe.db.sql(
			"""
			SELECT name, patient, IFNULL(trans_no, '') AS trans_no,
				IFNULL(clinical_note_type, '') AS clinical_note_type
			FROM `tabClinical Note`
			WHERE trans_no IN %(trans_nos)s AND docstatus != 2
			""",
			{"trans_nos": chunk},
			as_dict=True,
		):
			by_trans[_norm_key(note.get("trans_no"))] = dict(note)

	by_visit: dict[str, dict[str, Any]] = {}
	visit_names = sorted({visit for visit in visits.values() if visit})
	for chunk in _chunks(visit_names):
		for note in frappe.db.sql(
			"""
			SELECT name, patient, IFNULL(reference_name, '') AS reference_name,
				IFNULL(reference_document, '') AS reference_document,
				IFNULL(clinical_note_type, '') AS clinical_note_type
			FROM `tabClinical Note`
			WHERE docstatus != 2
			  AND (
				(reference_doc = 'Patient Visit' AND reference_name IN %(visits)s)
				OR (reference_doctype = 'Patient Visit' AND reference_document IN %(visits)s)
			  )
			""",
			{"visits": chunk},
			as_dict=True,
		):
			visit = _norm_key(note.get("reference_name") or note.get("reference_document"))
			by_visit.setdefault(visit, dict(note))

	for record in records:
		note = by_trans.get(f"{OP_TRANS_PREFIX}{record['visit_num']}")
		if note and _norm_key(note.get("patient")) == record["patient"]:
			found[record["visit_num"]] = note
			continue
		visit = visits.get(record["visit_num"])
		note = by_visit.get(_norm_key(visit)) if visit else None
		if note and _norm_key(note.get("patient")) == record["patient"]:
			found[record["visit_num"]] = note
	return found


def _visit_rows(visit_names: list[str]) -> dict[str, dict[str, Any]]:
	"""Patient Visit name -> practitioner / branch / encounter date / comment."""
	rows: dict[str, dict[str, Any]] = {}
	meta = frappe.get_meta("Patient Visit")
	columns = [field for field in VISIT_FIELDS if meta.has_field(field)]
	names = sorted({name for name in visit_names if name})
	if not columns or not names:
		return rows
	select = ", ".join(f"`{column}`" for column in columns)
	for chunk in _chunks(names):
		for row in frappe.db.sql(
			f"SELECT name, {select} FROM `tabPatient Visit` WHERE name IN %(names)s",
			{"names": chunk},
			as_dict=True,
		):
			rows[_norm_key(row.get("name"))] = dict(row)
	return rows


# ---------------------------------------------------------------------------
# Oracle side
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _source(
	file_url: str | None = None, history_file_url: str | None = None
) -> Iterator[Any]:
	"""Live Oracle, or the uploaded ``VISIT_00_01`` / ``VISIT_00_01_HISTORY``."""
	entries = []
	if file_url:
		entries.append({"table": OP_TABLE, "file_url": file_url})
	if history_file_url:
		entries.append({"table": OP_HISTORY_TABLE, "file_url": history_file_url})
	with excel_source(normalize_files(entries), tables=[OP_TABLE]) as source:
		yield source


def _source_label() -> str:
	source = current_source()
	if source is None:
		return _("Oracle (live)")
	return _("Uploaded Excel export ({0})").format(
		", ".join(source.loaded_tables()) or _("empty")
	)


def _history_available() -> bool:
	"""Live Oracle always has the history table; an upload only when it was given."""
	source = current_source()
	return source is None or source.has_table(OP_HISTORY_TABLE)


def _text_entry(row: dict[str, Any], *, source: str) -> dict[str, Any]:
	text = _cell_text(row.get(OP_DIAGNOSIS_FIELD))
	return {
		"text": text,
		"source": source,
		"oracle_date": _cell_text(row.get("VISIT_DATE"))[:10],
		"cr_id": _clean_oracle_num(row.get("CR_ID")),
		"cr_date": _cell_text(row.get("CR_DATE")),
		"length": len(text),
	}


def _oracle_texts(visit_nums: list[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
	"""``VISIT_NUM`` -> the Oracle note text: current row, else the longest history.

	``VISIT_00_01`` holds the current note of a visit; a visit whose current note
	was cleared keeps its text only in ``VISIT_00_01_HISTORY``.  Those rows take
	the longest earlier version, because the shorter ones are the same text as
	the doctor had not finished writing it yet.
	"""
	errors: list[str] = []
	texts: dict[str, dict[str, Any]] = {}
	if not visit_nums:
		return texts, errors

	for row in _table_rows(
		OP_TABLE, "VISIT_NUM", visit_nums, order_by="VISIT_NUM", errors=errors
	):
		visit_num = _norm_key(row.get("VISIT_NUM"))
		if visit_num:
			texts[visit_num] = _text_entry(row, source=SOURCE_VISIT)

	missing = [
		visit_num for visit_num in visit_nums if not texts.get(visit_num, {}).get("text")
	]
	if not missing or not _history_available():
		return texts, errors

	best: dict[str, dict[str, Any]] = {}
	for row in _table_rows(
		OP_HISTORY_TABLE, "VISIT_NUM", missing, order_by="VISIT_NUM, CR_DATE", errors=errors
	):
		visit_num = _norm_key(row.get("VISIT_NUM"))
		entry = _text_entry(row, source=SOURCE_HISTORY)
		if not visit_num or not entry["text"]:
			continue
		current = best.get(visit_num)
		if current is None or (entry["length"], entry["cr_date"]) > (
			current["length"],
			current["cr_date"],
		):
			best[visit_num] = entry
	texts.update(best)
	return texts, errors


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def _plan() -> tuple[list[dict[str, Any]], list[str], str]:
	"""One entry per sheet row: what would happen to that Oracle visit's note."""
	records = _records()
	visits = _resolve_visits(records)
	present = _present_notes(records, visits)
	pending = [record for record in records if record["visit_num"] not in present]
	texts, oracle_errors = _oracle_texts([record["visit_num"] for record in pending])
	visit_rows = _visit_rows([visits.get(record["visit_num"]) for record in pending])

	plans: list[dict[str, Any]] = []
	for record in records:
		visit = visits.get(record["visit_num"])
		visit_data = visit_rows.get(_norm_key(visit)) or {}
		text_entry = texts.get(record["visit_num"]) or {}
		text = text_entry.get("text") or ""
		text_source = text_entry.get("source") or ""
		if not text:
			comment = _cell_text(visit_data.get("encounter_comment"))
			if comment:
				text, text_source = comment, SOURCE_COMMENT

		plan: dict[str, Any] = {
			"visit_num": record["visit_num"],
			"patient": record["patient"],
			"visit_date": record["visit_date"]
			or _cell_text(visit_data.get("encounter_date"))[:10],
			"visit_type_num": record["visit_type_num"],
			"oracle_doctor": record["oracle_doctor"],
			"section": record["section"],
			"note_type": record["note_type"] or DOCTOR_PROGRESS_NOTE_TYPE,
			"visit": visit,
			"status": "",
			"note": "",
			"existing_note_type": "",
			"text": text,
			"text_source": text_source,
			"text_length": len(text),
			"cr_id": text_entry.get("cr_id") or "",
			"cr_date": text_entry.get("cr_date") or "",
		}

		note = present.get(record["visit_num"])
		if note:
			plan["status"] = "present"
			plan["note"] = note.get("name") or ""
			plan["existing_note_type"] = note.get("clinical_note_type") or ""
			# A present row is never written, so its text is not carried along.
			plan["text"] = ""
			plan["text_length"] = 0
			plan["text_source"] = ""
		elif not frappe.db.exists("Patient", record["patient"]):
			plan["status"] = "no_patient"
		elif not visit:
			plan["status"] = "no_visit"
		elif text:
			plan["status"] = "creatable"
		elif record["visit_num"] in texts:
			plan["status"] = "blank"
		elif oracle_errors:
			# Oracle did not answer, so whether the note has text is unknown.
			plan["status"] = "unknown"
		else:
			plan["status"] = "not_in_oracle"
		plans.append(plan)

	return plans, oracle_errors, _source_label()


def _sample(plans: list[dict[str, Any]], status: str) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	for plan in plans:
		if plan["status"] != status:
			continue
		source = plan.get("text_source") or ""
		out.append(
			{
				"visit_num": plan["visit_num"],
				"patient": plan["patient"],
				"visit": plan.get("visit") or "",
				"visit_date": plan.get("visit_date") or "",
				"oracle_doctor": plan.get("oracle_doctor") or "",
				"note_type": plan.get("note_type") or "",
				"existing_note_type": plan.get("existing_note_type") or "",
				"note": plan.get("note") or "",
				"text_length": plan.get("text_length") or 0,
				"text_source": SOURCE_LABELS.get(source, "") if source else "",
				"cr_id": plan.get("cr_id") or "",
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


def _no_text_count(summary: dict[str, Any]) -> int:
	return (
		cint(summary.get("blank", 0))
		+ cint(summary.get("not_in_oracle", 0))
		+ cint(summary.get("unknown", 0))
	)


def _summary(
	plans: list[dict[str, Any]], oracle_errors: list[str], source_label: str, dry_run: int
) -> dict[str, Any]:
	counts = _status_counts(plans)
	creatable = counts.get("creatable", 0)
	no_text = _no_text_count(counts)
	if cint(dry_run):
		message = _(
			"Preview: {0} Clinical Note(s) can be attached to Patient Visits that already exist. "
			"Already present: {1}. Visit not in ERPNext: {2}. No note text: {3}. "
			"Patient missing: {4}."
		).format(
			creatable,
			counts.get("present", 0),
			counts.get("no_visit", 0),
			no_text,
			counts.get("no_patient", 0),
		)
	else:
		message = _(
			"Ready: {0} Clinical Note(s) to attach to the existing Patient Visits."
		).format(creatable)
	if counts.get("unknown") or oracle_errors:
		message += " " + _(
			"Oracle could not be read for {0} visit(s), so their text is unknown - upload the "
			"current export of VISIT_00_01 (and VISIT_00_01_HISTORY) to check them."
		).format(counts.get("unknown") or len(oracle_errors))
	if counts.get("not_in_oracle"):
		message += " " + _(
			"{0} visit(s) are not in Oracle or in the uploaded export; an export older than the "
			"visit reports it as missing."
		).format(counts["not_in_oracle"])
	return {
		"ok": True,
		"dry_run": cint(dry_run),
		"source": _("{0} (sheets {1} and {2}, {3} visits)").format(
			SOURCE_FILE, SHEET_VISIT_AND_NOTE, SHEET_ADD_NOTE, len(MISSING_ROWS)
		),
		"oracle_source": source_label,
		"requested": len(plans),
		"already_present": counts.get("present", 0),
		"present_sample": _sample(plans, "present"),
		"creatable_count": creatable,
		"creatable_sample": _sample(plans, "creatable"),
		"blank": counts.get("blank", 0),
		"blank_sample": _sample(plans, "blank"),
		"not_in_oracle": counts.get("not_in_oracle", 0),
		"not_in_oracle_sample": _sample(plans, "not_in_oracle"),
		"unknown": counts.get("unknown", 0),
		"unknown_sample": _sample(plans, "unknown"),
		"no_visit": counts.get("no_visit", 0),
		"no_visit_sample": _sample(plans, "no_visit"),
		"no_patient": counts.get("no_patient", 0),
		"no_patient_sample": _sample(plans, "no_patient"),
		"oracle_errors": len(oracle_errors),
		"oracle_error_sample": oracle_errors[:ERROR_LIMIT],
		"message": message,
	}


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------


def _medical_role_for(note_type: str, practitioner: str | None) -> str:
	role = NOTE_TYPE_TO_MEDICAL_ROLE.get(note_type)
	if role and frappe.db.exists("Medical Role", role):
		return role
	return _resolve_medical_role(practitioner)


def _create_note(plan: dict[str, Any]) -> dict[str, Any]:
	"""One Clinical Note on the Patient Visit of a plan row."""
	visit = plan.get("visit")
	if not visit or not frappe.db.exists("Patient Visit", visit):
		frappe.throw(_("Patient Visit {0} no longer exists.").format(visit))

	visit_data = _visit_rows([visit]).get(_norm_key(visit)) or {}
	author = _resolve_author(plan.get("oracle_doctor"))
	note_type = plan.get("note_type") or DOCTOR_PROGRESS_NOTE_TYPE
	practitioner = _cell_text(visit_data.get("practitioner")) or author.get("practitioner") or ""
	username = _visit_username(visit_data) or author.get("username")

	fields: dict[str, Any] = {
		"doctype": "Clinical Note",
		"trans_no": f"{OP_TRANS_PREFIX}{plan['visit_num']}",
		"patient": plan["patient"],
		"patient_name": _cell_text(visit_data.get("patient_name"))
		or frappe.db.get_value("Patient", plan["patient"], "patient_name"),
		"clinical_note_type": note_type,
		"medical_role": _medical_role_for(note_type, practitioner),
		"practitioner": practitioner,
		"username": username,
		"posting_date": _visit_posting_datetime(visit_data)
		or _parse_datetime_value(plan.get("visit_date"))
		or now_datetime(),
		"note": _note_html(plan.get("text")),
		"cost_center": _cell_text(visit_data.get("cost_center")),
		"cr_id": plan.get("cr_id"),
		"cr_date": plan.get("cr_date"),
		"reference_doc": "Patient Visit",
		"reference_name": visit,
		"reference_doctype": "Patient Visit",
		"reference_document": visit,
		"inpatient_admission": _cell_text(visit_data.get("inpatient_record")),
	}

	_get_or_create_clinical_note_type(note_type)
	doc = frappe.get_doc({key: value for key, value in fields.items() if value not in (None, "")})
	_apply_legacy_flags(doc)
	doc.insert()
	# The visit keeps the Oracle number, so the next run finds it without the
	# patient + day + visit type identity match.
	_remember_oracle_visit_number(visit, plan["visit_num"])
	return {
		"visit_num": plan["visit_num"],
		"visit": visit,
		"name": doc.name,
		"patient": plan["patient"],
		"note_type": note_type,
		"text_source": SOURCE_LABELS.get(plan.get("text_source"), ""),
		"text_length": plan.get("text_length") or 0,
	}


def _update(plans: list[dict[str, Any]]) -> dict[str, Any]:
	"""Create the Clinical Notes of the *creatable* plans, one commit at a time."""
	pending = [
		plan for plan in plans if plan["status"] == "creatable" and (plan.get("text") or "").strip()
	]
	if not pending:
		return {"created": 0, "errors": 0, "created_sample": [], "error_sample": []}

	created: list[dict[str, Any]] = []
	errors: list[dict[str, Any]] = []
	for plan in pending:
		try:
			created.append(_create_note(plan))
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors.append({"visit_num": plan["visit_num"], "error": frappe.get_traceback()})
			frappe.log_error(
				title=_("Missing OP clinical note import failed: {0}").format(plan["visit_num"])
			)

	_log_audit(created, errors)
	return {
		"created": len(created),
		"errors": len(errors),
		"created_sample": created[:SAMPLE_LIMIT],
		"error_sample": [
			{
				"visit_num": item["visit_num"],
				"error": (item["error"].strip().splitlines() or [""])[-1][:300],
			}
			for item in errors[:ERROR_LIMIT]
		],
	}


def _log_audit(created: list[dict[str, Any]], errors: list[dict[str, Any]]) -> None:
	if not created and not errors:
		return
	lines = [
		f"{item.get('visit_num')} -> {item.get('name')} (visit {item.get('visit') or '-'}, "
		f"patient {item.get('patient') or '-'})"
		for item in created
	]
	lines += [f"{item['visit_num']}: {item['error'][:300]}" for item in errors]
	frappe.log_error(
		title=_("Missing OP clinical notes attached ({0} created, {1} failed)").format(
			len(created), len(errors)
		),
		message="\n".join(lines)[:60000],
	)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@frappe.whitelist()
def preview_op_note_missing_import(
	file_url: str | None = None, history_file_url: str | None = None
) -> dict[str, Any]:
	"""What the migration would attach - reads only, writes nothing."""
	_require_admin()
	with _source(file_url, history_file_url):
		plans, oracle_errors, source_label = _plan()
	return _summary(plans, oracle_errors, source_label, dry_run=1)


@frappe.whitelist()
def run_op_note_missing_import(
	file_url: str | None = None, history_file_url: str | None = None, dry_run: int = 0
) -> dict[str, Any]:
	"""Attach the missing Clinical Notes (``dry_run=1`` only counts them)."""
	_require_admin()
	with _source(file_url, history_file_url):
		plans, oracle_errors, source_label = _plan()
		if cint(dry_run):
			return _summary(plans, oracle_errors, source_label, dry_run=1)

		summary = _summary(plans, oracle_errors, source_label, dry_run=0)
		result = _update(plans)

	summary.update(result)
	summary["dry_run"] = 0
	summary["creatable_count"] = result.get("created", 0)
	summary["added_count"] = result.get("created", 0)
	summary["message"] = _(
		"Added {0} Clinical Note(s) to the existing Patient Visits. Already present: {1}. "
		"Visit not in ERPNext: {2}. No note text: {3}. Patient missing: {4}. Failed: {5}."
	).format(
		result.get("created", 0),
		summary.get("already_present", 0),
		summary.get("no_visit", 0),
		_no_text_count(summary),
		summary.get("no_patient", 0),
		result.get("errors", 0),
	)
	return summary

