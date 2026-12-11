"""Re-import the IOP notes of Oracle ``VISIT_00_05``: one note per service row.

The first IOP import collapsed every service row (``SR_NUM``) of a visit into a
single Clinical Note per visit, written by the visit doctor.  A visit can carry
up to 8 services (group therapy, CBT, occupational therapy, nutrition…) written
by different people at different times, so that import lost the note text of all
but one service and gave the note to the wrong author.

``IOP_Notes_Split_3233_20261210.xlsx`` splits those visits back into their
services.  This module applies it:

* ``Rows 3233`` - one Clinical Note per row (3,232 service rows; the one
  ``CHECK - do not migrate`` row is skipped):
  ``trans_no`` = ``IOP-<VISIT_NUM>-<SR_NUM>`` (so a re-run is idempotent),
  ``clinical_note_type`` from ``TARGET_SECTION``, ``practitioner`` from Oracle
  ``UP_ID`` (see ``_resolve_author``), ``posting_date`` = ``UP_DATE`` and the
  note text from ``VISIT_00_05.DOC_REMARKS`` of that service row.  The
  VISIT_00_05 import already copied those remarks to the visit's Session
  Schedule row, which is used when Oracle is not reachable.  When the site has
  no Oracle connection at all, upload the Excel export of
  ``VISIT_00_05`` (``SELECT * FROM CLINIC2.VISIT_00_05`` saved as .xlsx) in the
  dialog: every Oracle read then answers from that workbook (see
  ``oracle_source``).
* ``Delete Merged`` - the 667 merged per-visit notes the first import created.
  Only the notes listed on this sheet are deleted; the 11 visits of the
  ``Keep`` sheet (visits without a VISIT_00_05 note of their own) are never
  touched.

Oracle ``UP_ID`` is an Oracle ``USR_NUM``; it is *not* the same numbering as
``Healthcare Practitioner.doctors_id`` on this site, which is a copy of the
practitioner serial (UP_ID 239 is SARA TOORANI while ``doctors_id`` 239 is
MARYAM HASSOUNA; Oracle user 238 is BAYAN SAYED while practitioner 238 is
HUSSAIN REDHA).  ``_resolve_author`` therefore tries, in order:

1. ``UP_ID_PRACTITIONER_OVERRIDES`` - pinned by hand (257 → 341 FATHIMA
   RINOOZA MOHAMED SAHABDEEN).  Add a line here when a mapping is wrong.
2. the Oracle user name (``LOG_NAM`` / ``Oracle User.display_name``) against
   ``Healthcare Practitioner.practitioner_name``: exact match, then the closest
   name-part match, then a single unique name part,
3. ``doctors_id`` = ``UP_ID``, but only when that practitioner's name still
   overlaps the Oracle name - otherwise the collision is a coincidence and the
   note would be filed under someone who never wrote it,
4. no practitioner - the Oracle name is only stored in ``username``, so the
   note keeps the Medical Role of its Clinical Note Type and the author can be
   set afterwards with the ``IOP Note Authors`` button (it re-attributes the
   notes of a ``UP_ID``).

The preview lists every UP_ID with the practitioner it resolves to, flags the
ones whose name does not match the Oracle name, and shows the ignored
``doctors_id`` candidate, so a wrong author is visible before anything is
written.

The ``IOP Note Authors`` button re-attributes the notes of one Oracle user
(``up_id`` → ``practitioner``, ``healthcare.api.iop_note_reimport.author_repair_plan``).
It finds them by ``up_id``; notes that carry no ``up_id`` and are only
recognisable by the practitioner whose number collides with the Oracle USR_NUM
are counted separately and are only repaired when the dialog's checkbox is
ticked.

Usage::

    bench --site <site> execute \\
        healthcare.api.iop_note_reimport.preview_iop_note_reimport \\
        --kwargs '{"file_url": "/private/files/IOP_Notes_Split_3233_20261210.xlsx"}'
"""

from __future__ import annotations

import contextlib
import os
from typing import Any, Iterable

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from healthcare.api.clinical_note import _get_or_create_clinical_note_type
from healthcare.api.clinical_note_reconcile import (
	_apply_legacy_flags,
	_visit_posting_datetime,
	_table_rows,
)
from healthcare.api.op_notes_section_cleanup import (
	NOTE_TYPE_TO_MEDICAL_ROLE,
	SECTION_TO_NOTE_TYPE as _SECTION_TO_NOTE_TYPE,
	_iter_sheet_dicts,
)
from healthcare.api.patient_info_import import (
	_cell_text,
	_clean_oracle_num,
	_excel_file_path,
	_parse_datetime_value,
	_require_admin,
)
from healthcare.api.patient_visit_encounter_comment_clinical_note import (
	DOCTOR_PROGRESS_NOTE_TYPE,
	_note_html,
	_resolve_medical_role,
)
from healthcare.api.usr_00_01_import import get_user_name
from healthcare.api.visit_diagnosis_sync import _resolve_patient_visit

SOURCE_TABLE = "VISIT_00_05"
PLAN_SHEET = "Rows 3233"
DELETE_SHEET = "Delete Merged"
KEEP_SHEET = "Keep"
CHECK_SECTION = "CHECK - do not migrate"

# One note per service row of VISIT_00_05: visit + SR_NUM is unique there.
TRANS_PREFIX = "IOP-"

# Oracle VISIT_00_05 rows are NOT stored on Session Schedule when DOC_REMARKS is
# empty, so the sheet reports them as blank unless Oracle can still answer.
TEXT_SOURCE_VISIT = "VISIT_00_05"
TEXT_SOURCE_SESSION = "Session Schedule"
TEXT_SOURCE_LABELS = {
	TEXT_SOURCE_VISIT: _("Oracle VISIT_00_05.DOC_REMARKS"),
	TEXT_SOURCE_SESSION: _("ERPNext Session Schedule.doc_remarks"),
}

# TARGET_SECTION → Clinical Note Type.  "Patient Progress Note" is the sheet's
# spelling of the OP import's "Patient Progress Note (Doctor)".
SECTION_TO_NOTE_TYPE = {
	**_SECTION_TO_NOTE_TYPE,
	"Patient Progress Note": DOCTOR_PROGRESS_NOTE_TYPE,
}

# Oracle USR_NUM → Healthcare Practitioner, pinned by hand.  Oracle 257 is
# FATHIMA RINOOZA (rinooza@serenehospital.com); practitioner 257 is KAMRAN
# MALIK, a record that never wrote a note.
UP_ID_PRACTITIONER_OVERRIDES: dict[str, str] = {
	"257": "341",
}

# The repair button fixes the same mapping on the notes that already exist.
RINOOZA_UP_ID = "257"
RINOOZA_PRACTITIONER = "341"

SAMPLE_LIMIT = 25
ERROR_LIMIT = 20
CHUNK = 400

AUTHOR_SOURCE_LABELS = {
	"override": _("Pinned mapping (UP_ID_PRACTITIONER_OVERRIDES)"),
	"name": _("Oracle user name = Healthcare Practitioner name"),
	"doctors_id": _("Healthcare Practitioner.doctors_id = UP_ID"),
	"none": _("No Healthcare Practitioner found"),
}

# Words that carry no identity in an Oracle user name ("DR. RAWAH", "EMAN D").
_NAME_NOISE = {"dr", "d", "doctor", "prof", "mr", "mrs", "ms", "eng"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _strip(value: Any) -> str:
	return str(value).strip() if value not in (None, "") else ""


def _norm_sr(value: Any) -> str:
	"""``SR_NUM`` as a plain number string (``5`` / ``5.0`` / ``'05'`` → ``5``)."""
	code = _clean_oracle_num(value)
	return code or ""


def _norm_name(value: Any) -> str:
	"""Upper-case, punctuation- and honorific-free name for matching."""
	text = _strip(value).upper()
	cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in text)
	tokens = [token for token in cleaned.split() if token.lower() not in _NAME_NOISE]
	return " ".join(tokens)


def _name_tokens(value: Any) -> set[str]:
	return {token for token in _norm_name(value).split() if len(token) >= 3}


def _one_edit_apart(left: str, right: str) -> bool:
	"""``FATMA``/``FATIMA`` and ``ABDELSAME``/``ABDELSAMIE`` are one typo apart."""
	if left == right:
		return True
	if abs(len(left) - len(right)) > 1:
		return False
	short, long_ = (left, right) if len(left) <= len(right) else (right, left)
	index = 0
	while index < len(short) and short[index] == long_[index]:
		index += 1
	if len(short) == len(long_):
		return short[index + 1 :] == long_[index + 1 :]
	return short[index:] == long_[index + 1 :]


def _names_overlap(left: set[str], right: set[str]) -> bool:
	"""True when the two name-token sets share a name part.

	``ABDUL`` counts as part of ``ABDULKARIM`` so "DR. ABDUL KARIM" is not
	reported as a mismatch against ``ABDULKARIM MOSTAFA EBRAHIM AWAD``, and
	``FATIMA``/``FATMA`` are one typo apart, so a truncated Oracle name still
	belongs to its practitioner.
	"""
	if left & right:
		return True
	for token in left:
		for other in right:
			if len(token) >= 4 and token in other:
				return True
			if len(other) >= 4 and other in token:
				return True
			if len(token) >= 5 and len(other) >= 5 and _one_edit_apart(token, other):
				return True
	return False


def _chunks(values: list[str], size: int = CHUNK) -> Iterable[list[str]]:
	for start in range(0, len(values), size):
		yield values[start : start + size]


# ---------------------------------------------------------------------------
# Workbook
# ---------------------------------------------------------------------------


def _sheet_rows(file_url: str, sheet_name: str) -> list[dict[str, Any]]:
	"""Rows of one sheet, header-cased to upper case (``VISIT_NUM`` …)."""
	path = _excel_file_path(file_url)
	ext = os.path.splitext(path)[1].lower()
	wanted = sheet_name.strip().lower()

	if ext == ".xls":
		try:
			import xlrd
		except ImportError:
			frappe.throw(_("xlrd is required to read .xls files. Install it in the bench environment: pip install xlrd"))
		book = xlrd.open_workbook(path)
		for name in book.sheet_names():
			if name.strip().lower() != wanted:
				continue
			sheet = book.sheet_by_name(name)
			headers = [_cell_text(sheet.cell_value(0, col)).upper() for col in range(sheet.ncols)]
			rows = []
			for idx in range(1, sheet.nrows):
				raw = [sheet.cell_value(idx, col) for col in range(sheet.ncols)]
				if all(value in (None, "") for value in raw):
					continue
				rows.append(dict(zip(headers, raw)))
			return rows
		frappe.throw(_("Sheet “{0}” was not found in {1}.").format(sheet_name, os.path.basename(path)))

	from openpyxl import load_workbook

	book = load_workbook(path, read_only=True, data_only=True)
	try:
		for name in book.sheetnames:
			if name.strip().lower() == wanted:
				return _iter_sheet_dicts(book[name])
	finally:
		book.close()
	frappe.throw(_("Sheet “{0}” was not found in {1}.").format(sheet_name, os.path.basename(path)))


def _plan_sheet_rows(file_url: str) -> list[dict[str, Any]]:
	"""``Rows 3233`` → one dict per row, ``CHECK - do not migrate`` included."""
	rows: list[dict[str, Any]] = []
	for raw in _sheet_rows(file_url, PLAN_SHEET):
		visit_num = _clean_oracle_num(raw.get("VISIT_NUM") or raw.get("visit_num"))
		if not visit_num:
			continue
		section = _cell_text(raw.get("TARGET_SECTION") or raw.get("target_section"))
		rows.append(
			{
				"visit_num": visit_num,
				"patient_num": _clean_oracle_num(raw.get("PATIENT_NUM") or raw.get("patient_num")),
				"visit_date": _parse_datetime_value(raw.get("VISIT_DATE") or raw.get("visit_date")),
				"sr_num": _norm_sr(raw.get("SR_NUM") or raw.get("sr_num")),
				"serv_num": _cell_text(raw.get("SERV_NUM") or raw.get("serv_num")),
				"up_id": _clean_oracle_num(raw.get("UP_ID") or raw.get("up_id")),
				"log_nam": _cell_text(raw.get("LOG_NAM") or raw.get("log_nam")),
				"up_date": _parse_datetime_value(raw.get("UP_DATE") or raw.get("up_date")),
				"section": section,
				"note_type": SECTION_TO_NOTE_TYPE.get(section),
				"check_row": section.strip().upper() == CHECK_SECTION.upper(),
			}
		)
	return rows


def _delete_sheet_rows(file_url: str) -> list[dict[str, Any]]:
	rows: list[dict[str, Any]] = []
	for raw in _sheet_rows(file_url, DELETE_SHEET):
		visit_num = _clean_oracle_num(raw.get("VISIT_NUM") or raw.get("visit_num"))
		note = _cell_text(raw.get("ERP_NOTE_ID") or raw.get("erp_note_id"))
		if not visit_num and not note:
			continue
		rows.append(
			{
				"visit_num": visit_num,
				"patient_num": _clean_oracle_num(raw.get("PATIENT_NUM") or raw.get("patient_num")),
				"note": note,
			}
		)
	return rows


def _keep_sheet_rows(file_url: str) -> list[dict[str, Any]]:
	"""Visits whose note is kept as it is - they have no ``VISIT_00_05`` rows."""
	rows: list[dict[str, Any]] = []
	for raw in _sheet_rows(file_url, KEEP_SHEET):
		visit_num = _clean_oracle_num(raw.get("VISIT_NUM") or raw.get("visit_num"))
		if not visit_num:
			continue
		rows.append(
			{
				"visit_num": visit_num,
				"patient_num": _clean_oracle_num(raw.get("PATIENT_NUM") or raw.get("patient_num")),
				"note": _cell_text(raw.get("ERP_NOTE_ID") or raw.get("erp_note_id")),
			}
		)
	return rows


# ---------------------------------------------------------------------------
# Author resolution: Oracle USR_NUM (UP_ID) → Healthcare Practitioner
# ---------------------------------------------------------------------------


def _practitioner_index() -> dict[str, Any]:
	"""All practitioners by normalized name / doctors id (one small table scan)."""
	rows = frappe.get_all(
		"Healthcare Practitioner",
		fields=["name", "practitioner_name", "doctors_id"],
		limit_page_length=0,
	)
	names: dict[str, str] = {}
	by_name: dict[str, list[str]] = {}
	by_doctors_id: dict[str, str] = {}
	for row in rows:
		name = row.get("name")
		if not name:
			continue
		label = _cell_text(row.get("practitioner_name"))
		names[name] = label
		norm = _norm_name(label)
		if norm:
			by_name.setdefault(norm, []).append(name)
		code = _clean_oracle_num(row.get("doctors_id"))
		if code and code not in by_doctors_id:
			by_doctors_id[code] = name
	return {"names": names, "by_name": by_name, "by_doctors_id": by_doctors_id}


def _tokens_match(oracle_tokens: set[str], label_tokens: set[str]) -> bool:
	"""Every name part of the Oracle user is a name part of the practitioner.

	Strict on purpose: ``ABDELREHMAN SAAD`` must not match ``AYSHA ALSAAD``, and
	``ABDUL KARIM`` must not match ``ABDULLA ABDULKARIM`` - those notes belong to
	``ABDULKARIM MOSTAFA EBRAHIM AWAD`` and reach him through ``doctors_id``.
	"""
	return bool(oracle_tokens) and oracle_tokens <= label_tokens


def _practitioner_by_name(
	oracle_name: str, index: dict[str, Any], prefer: str | None = None
) -> str | None:
	"""Practitioner whose name is the Oracle user name - exact, closest, single.

	``prefer`` is the ``doctors_id`` candidate: when several practitioners carry
	the same (or a containing) name, the one the Oracle number points to wins, so
	``EMAN D`` stays ``EMAN ALDALLAL`` and is not moved to a bare ``EMAN``.
	"""
	norm = _norm_name(oracle_name)
	if not norm:
		return None
	tokens = _name_tokens(oracle_name)

	exact = index["by_name"].get(norm) or []
	if exact:
		if prefer and prefer in exact:
			return prefer
		if prefer and _tokens_match(tokens, _name_tokens(index["names"].get(prefer) or "")):
			# "EMAN D" also matches a bare duplicate record called "EMAN"; the
			# Oracle number points at EMAN ALDALLAL, who is the one who writes.
			return prefer
		# Two practitioners share the name (e.g. SALMAN BUCHEERI).
		return exact[0] if len(exact) == 1 else None

	if not tokens:
		return None

	candidates: list[tuple[int, str]] = []
	for name, label in index["names"].items():
		label_tokens = _name_tokens(label)
		if not label_tokens or not _tokens_match(tokens, label_tokens):
			continue
		# Fewest extra name parts first: "DR. FATMA ABDELSAMIE" is
		# "FATMA ABDELSAMIE...." before "FATMA ABDELSAMIE ABOZEED FARGHALY".
		candidates.append((len(label_tokens) - len(tokens), name))

	if candidates:
		if prefer and any(name == prefer for _score, name in candidates):
			# The Oracle number points at one of the name candidates: the two
			# agree, so take the one the historic mapping used.
			return prefer
		best = min(score for score, _name in candidates)
		names = sorted(str(name) for score, name in candidates if score == best)
		return names[0] if len(names) == 1 else None

	# A single name part ("MARYAM", "O.HAJAJ", "DR. RAWAH") is enough when it
	# belongs to exactly one practitioner.  Two part logins ("WAFAA.SALEH") are
	# not: their parts are matched strictly above.
	if len(tokens) != 1:
		return None
	longest = max(tokens, key=len)
	if len(longest) < 4:
		return None
	matches = [name for name, label in index["names"].items() if longest in _name_tokens(label)]
	if prefer and prefer in matches:
		return prefer
	return matches[0] if len(matches) == 1 else None


def _resolve_author(up_id: Any, log_nam: Any = None, *, index: dict | None = None) -> dict[str, Any]:
	"""``UP_ID`` (Oracle USR_NUM) → ``{practitioner, username, source, name_mismatch}``.

	``LOG_NAM`` of the workbook is the Oracle login's short name ("TOORANI",
	"BAYAN"), which matches no practitioner name, so the full name of the
	``Oracle User`` record (``display_name``) is the first thing compared.
	"""
	code = _clean_oracle_num(up_id)
	index = index or _practitioner_index()
	display_name = _strip(get_user_name(code)) if code else ""
	short_name = _strip(log_nam)
	oracle_name = display_name or short_name or code
	out: dict[str, Any] = {
		"up_id": code,
		"oracle_name": oracle_name,
		"oracle_short_name": short_name,
		"practitioner": None,
		"practitioner_name": None,
		"source": "none",
		"name_mismatch": 0,
		"doctors_id_name": None,
	}

	practitioner = None
	source = "none"
	# ``doctors_id`` on this site is a copy of the practitioner serial, so it
	# only collides with an Oracle USR_NUM by accident (doctors_id 238 is
	# HUSSAIN REDHA while Oracle user 238 is BAYAN SAYED).  It is used to break
	# a name tie, and on its own only when the practitioner name still overlaps
	# the Oracle name.
	by_doctors_id = index["by_doctors_id"].get(code) if code else None
	if by_doctors_id:
		out["doctors_id_name"] = index["names"].get(by_doctors_id)

	pinned = UP_ID_PRACTITIONER_OVERRIDES.get(code) if code else None
	if pinned and pinned in index["names"]:
		practitioner, source = pinned, "override"
	for name in (display_name, short_name):
		if practitioner or not name:
			continue
		by_name = _practitioner_by_name(name, index, prefer=by_doctors_id)
		if by_name:
			practitioner, source = by_name, "name"
	if not practitioner and by_doctors_id:
		if _names_overlap(_name_tokens(oracle_name), _name_tokens(out["doctors_id_name"] or "")):
			practitioner, source = by_doctors_id, "doctors_id"

	out["practitioner"] = practitioner
	out["source"] = source if practitioner else "none"
	out["practitioner_name"] = index["names"].get(practitioner) if practitioner else None
	out["username"] = out["practitioner_name"] or oracle_name or code or None
	if practitioner and oracle_name:
		out["name_mismatch"] = (
			0
			if _names_overlap(_name_tokens(oracle_name), _name_tokens(out["practitioner_name"] or ""))
			else 1
		)
	return out


# ---------------------------------------------------------------------------
# Reads: visits, note text, what already exists
# ---------------------------------------------------------------------------


def _resolve_visits(visit_nums: list[str]) -> dict[str, str | None]:
	"""Oracle ``VISIT_NUM`` → Patient Visit (case number / old trans number)."""
	return {visit_num: _resolve_patient_visit(visit_num, link_duplicate=False) for visit_num in visit_nums}


def _visit_rows(visits: list[str]) -> dict[str, dict[str, Any]]:
	fields = [
		"name",
		"patient",
		"patient_name",
		"practitioner",
		"encounter_date",
		"encounter_time",
		"inpatient_record",
		"cost_center",
	]
	rows: dict[str, dict[str, Any]] = {}
	for chunk in _chunks(visits):
		for row in frappe.get_all(
			"Patient Visit", filters={"name": ("in", chunk)}, fields=fields, limit_page_length=0
		):
			rows[row["name"]] = row
	return rows


def _session_texts(visits: list[str]) -> dict[tuple[str, str], str]:
	"""``VISIT_00_05.DOC_REMARKS`` the earlier import stored on the visit's sessions."""
	if not frappe.db.has_column("Session Schedule", "visit_00_05"):
		return {}
	texts: dict[tuple[str, str], str] = {}
	for chunk in _chunks(visits):
		rows = frappe.db.sql(
			"""
			select patient_visit, sr_num, doc_remarks
			from `tabSession Schedule`
			where visit_00_05 = 1 and patient_visit in %(visits)s
			""",
			{"visits": chunk},
			as_dict=True,
		)
		for row in rows:
			text = _strip(row.get("doc_remarks"))
			visit = _strip(row.get("patient_visit"))
			sr_num = _norm_sr(row.get("sr_num"))
			if text and visit and sr_num:
				texts[(visit, sr_num)] = text
	return texts


@contextlib.contextmanager
def oracle_source(oracle_files: Any = None):
	"""Answer every Oracle query of this block from the uploaded Excel export.

	The live site has no Oracle container to read: ``VISIT_00_05`` arrives as an
	Excel export (``SELECT * FROM CLINIC2.VISIT_00_05`` saved as .xlsx).  When
	the dialog uploads it, every ``_query`` returns rows from that workbook and
	no docker / SQL*Plus access is needed at all.
	"""
	from healthcare.api.oracle_excel_source import excel_source

	with excel_source(oracle_files or None, tables=[SOURCE_TABLE]) as source:
		yield source


def _oracle_reachable() -> bool:
	"""True only when Oracle (or its uploaded Excel export) can answer.

	The client is built from ``docker`` / the local ``sqlplus`` binary, so a
	stopped Docker daemon or container still looks "reachable" until the first
	statement comes back empty - the docker error never carries an ``ORA-``
	code.  A ``dual`` probe is the only honest answer.
	"""
	from healthcare.api import oracle_sync
	from healthcare.api.oracle_excel_source import current_source

	source = current_source()
	if source is not None:
		try:
			return bool(source.has_table(SOURCE_TABLE))
		except Exception:
			return False

	try:
		return bool(oracle_sync._query("select 1 as DUMMY from dual"))
	except Exception:
		return False


def _oracle_texts(
	visits: list[str], errors: list[str]
) -> tuple[dict[tuple[str, str], str], bool]:
	"""``VISIT_00_05.DOC_REMARKS`` per ``(VISIT_NUM, SR_NUM)``, live from Oracle.

	Returns the texts and whether Oracle had to be skipped for rows that need
	it, so the preview can say so instead of blaming a missing table.
	"""
	if not visits:
		return {}, False
	if not _oracle_reachable():
		return {}, True
	texts: dict[tuple[str, str], str] = {}
	for chunk in _chunks(visits, 200):
		for row in _table_rows(SOURCE_TABLE, "VISIT_NUM", chunk, order_by="VISIT_NUM, SR_NUM", errors=errors):
			text = _strip(row.get("DOC_REMARKS"))
			visit = _clean_oracle_num(row.get("VISIT_NUM"))
			sr_num = _norm_sr(row.get("SR_NUM"))
			if text and visit and sr_num:
				texts[(visit, sr_num)] = text
	return texts, False


def _present_notes(trans_nos: list[str]) -> set[str]:
	"""``trans_no`` of the notes a previous run already created."""
	present: set[str] = set()
	for chunk in _chunks(trans_nos):
		present.update(
			frappe.get_all(
				"Clinical Note",
				filters={"trans_no": ("in", chunk)},
				pluck="trans_no",
				limit_page_length=0,
			)
		)
	return present


def _trans_no(visit_num: str, sr_num: str) -> str:
	return f"{TRANS_PREFIX}{visit_num}-{sr_num}"


# ---------------------------------------------------------------------------
# Plan (read-only)
# ---------------------------------------------------------------------------


def _delete_plan(rows: list[dict[str, Any]], keep_notes: set[str]) -> list[dict[str, Any]]:
	"""Status of every merged note of the ``Delete Merged`` sheet."""
	names = [row["note"] for row in rows if row.get("note")]
	found: dict[str, dict[str, Any]] = {}
	for chunk in _chunks(names):
		for row in frappe.get_all(
			"Clinical Note",
			filters={"name": ("in", chunk)},
			fields=["name", "note_locked", "practitioner", "clinical_note_type", "patient", "posting_date"],
			limit_page_length=0,
		):
			found[row["name"]] = row

	plan: list[dict[str, Any]] = []
	for row in rows:
		note = found.get(row.get("note") or "")
		if not row.get("note"):
			status = "missing"
		elif row["note"] in keep_notes:
			status = "kept"
		elif not note:
			status = "missing"
		elif cint(note.get("note_locked")):
			status = "locked"
		else:
			status = "delete"
		plan.append(
			{
				**row,
				"status": status,
				"note_type": (note or {}).get("clinical_note_type"),
				"practitioner": (note or {}).get("practitioner"),
				"posting_date": (note or {}).get("posting_date"),
			}
		)
	return plan


def _plan(file_url: str) -> dict[str, Any]:
	"""Everything the import would do, without writing: one dict per service row."""
	rows = _plan_sheet_rows(file_url)
	keep_rows = _keep_sheet_rows(file_url)
	delete_rows = _delete_sheet_rows(file_url)
	index = _practitioner_index()
	oracle_errors: list[str] = []

	check_rows = [row for row in rows if row["check_row"]]
	unknown_section = [row for row in rows if not row["check_row"] and not row["note_type"]]
	candidates = [row for row in rows if not row["check_row"] and row["note_type"] and row["sr_num"]]

	resolved = _resolve_visits(sorted({row["visit_num"] for row in candidates}))
	visit_rows = _visit_rows(sorted({visit for visit in resolved.values() if visit}))
	present = _present_notes([_trans_no(row["visit_num"], row["sr_num"]) for row in candidates])
	session_texts = _session_texts([visit for visit in resolved.values() if visit])

	def needs_oracle(row: dict[str, Any]) -> bool:
		visit = resolved.get(row["visit_num"])
		if not visit or _trans_no(row["visit_num"], row["sr_num"]) in present:
			return False
		return (visit, row["sr_num"]) not in session_texts

	oracle_visits = sorted({row["visit_num"] for row in candidates if needs_oracle(row)})
	oracle_texts, oracle_skipped = _oracle_texts(oracle_visits, oracle_errors)

	authors: dict[tuple[str, str], dict[str, Any]] = {}
	plans: list[dict[str, Any]] = []
	for row in candidates:
		visit = resolved.get(row["visit_num"])
		visit_data = visit_rows.get(visit) or {} if visit else {}
		author_key = (row["up_id"], row["log_nam"])
		if author_key not in authors:
			authors[author_key] = _resolve_author(row["up_id"], row["log_nam"], index=index)
		author = authors[author_key]

		trans_no = _trans_no(row["visit_num"], row["sr_num"])
		patient = _strip(visit_data.get("patient")) or row["patient_num"]

		text, text_source = "", ""
		if visit and trans_no not in present:
			text = session_texts.get((visit, row["sr_num"]), "")
			if text:
				text_source = TEXT_SOURCE_SESSION
			else:
				text = oracle_texts.get((row["visit_num"], row["sr_num"]), "")
				if text:
					text_source = TEXT_SOURCE_VISIT

		status = "creatable"
		if not visit:
			status = "no_visit"
		elif trans_no in present:
			status = "present"
		elif not patient:
			status = "no_patient"
		elif not text:
			status = "no_text"

		plans.append(
			{
				**row,
				"trans_no": trans_no,
				"visit": visit,
				"visit_data": visit_data,
				"patient": patient,
				"practitioner": author.get("practitioner"),
				"username": author.get("username"),
				"author": author,
				"text": text,
				"text_source": text_source,
				"text_length": len(text),
				"patient_differs": bool(
					row["patient_num"] and patient and row["patient_num"] != patient
				),
				"status": status,
			}
		)

	return {
		"file_url": file_url,
		"plans": plans,
		"check_rows": check_rows,
		"unknown_section": unknown_section,
		"deletes": _delete_plan(delete_rows, {row["note"] for row in keep_rows if row.get("note")}),
		"keeps": keep_rows,
		"authors": authors,
		"oracle_errors": oracle_errors,
		"oracle_visits": len(oracle_visits),
		"oracle_skipped": 1 if oracle_skipped else 0,
		"sheet_rows": len(rows),
	}



# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _status_counts(items: list[dict[str, Any]]) -> dict[str, int]:
	counts: dict[str, int] = {}
	for item in items:
		counts[item["status"]] = counts.get(item["status"], 0) + 1
	return counts


def _author_rows(plan: dict[str, Any]) -> list[dict[str, Any]]:
	rows: dict[tuple[str, str], dict[str, Any]] = {}
	for item in plan["plans"]:
		key = (item["up_id"], item["log_nam"])
		entry = rows.setdefault(
			key,
			{
				"up_id": item["up_id"],
				"oracle_name": item["author"].get("oracle_name"),
				"log_nam": item["log_nam"],
				"practitioner": item["author"].get("practitioner"),
				"practitioner_name": item["author"].get("practitioner_name"),
				"source": AUTHOR_SOURCE_LABELS.get(item["author"].get("source"), ""),
				"name_mismatch": item["author"].get("name_mismatch") or 0,
				"doctors_id_name": item["author"].get("doctors_id_name"),
				"rows": 0,
				"creatable": 0,
			},
		)
		entry["rows"] += 1
		if item["status"] == "creatable":
			entry["creatable"] += 1
	return sorted(rows.values(), key=lambda row: (-row["rows"], str(row["up_id"])))


def _sample(plans: list[dict[str, Any]], status: str, limit: int = SAMPLE_LIMIT) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	for item in plans:
		if item["status"] != status:
			continue
		out.append(
			{
				"visit_num": item["visit_num"],
				"visit": item["visit"],
				"sr_num": item["sr_num"],
				"serv_num": item["serv_num"],
				"trans_no": item["trans_no"],
				"section": item["section"],
				"up_id": item["up_id"],
				"practitioner": item["practitioner"],
				"posting_date": str(item["up_date"] or "")[:19],
				"text_length": item["text_length"],
			}
		)
		if len(out) >= limit:
			break
	return out


def _summary(plan: dict[str, Any]) -> dict[str, Any]:
	plans = plan["plans"]
	status_counts = _status_counts(plans)
	creatable = [item for item in plans if item["status"] == "creatable"]
	section_counts: dict[str, int] = {}
	for item in creatable:
		section_counts[item["section"]] = section_counts.get(item["section"], 0) + 1
	text_counts: dict[str, int] = {}
	for item in creatable:
		text_counts[item["text_source"]] = text_counts.get(item["text_source"], 0) + 1
	delete_counts = _status_counts(plan["deletes"])
	author_rows = _author_rows(plan)
	return {
		"file_url": plan["file_url"],
		"sheet_rows": plan["sheet_rows"],
		"check_rows": len(plan["check_rows"]),
		"unknown_section": len(plan["unknown_section"]),
		"rows": len(plans),
		"creatable": len(creatable),
		"already_present": status_counts.get("present", 0),
		"no_visit": status_counts.get("no_visit", 0),
		"no_patient": status_counts.get("no_patient", 0),
		"no_text": status_counts.get("no_text", 0),
		"section_counts": section_counts,
		"text_source_counts": text_counts,
		"text_source_labels": TEXT_SOURCE_LABELS,
		"authors": author_rows,
		"unresolved_rows": sum(row["rows"] for row in author_rows if not row["practitioner"]),
		"mismatch_rows": sum(row["rows"] for row in author_rows if row["name_mismatch"]),
		"patient_differs": len([item for item in creatable if item["patient_differs"]]),
		"delete_rows": len(plan["deletes"]),
		"delete_counts": delete_counts,
		"delete_visits": len({row["visit_num"] for row in plan["deletes"] if row["visit_num"]}),
		"keep_rows": len(plan["keeps"]),
		"keep_visits": sorted({row["visit_num"] for row in plan["keeps"]}),
		"oracle_errors": len(plan["oracle_errors"]),
		"oracle_error_sample": plan["oracle_errors"][:ERROR_LIMIT],
		"oracle_visits": plan.get("oracle_visits", 0),
		"oracle_skipped": plan.get("oracle_skipped", 0),
		"creatable_sample": _sample(plans, "creatable"),
		"no_text_sample": _sample(plans, "no_text"),
		"no_visit_sample": _sample(plans, "no_visit"),
		"present_sample": _sample(plans, "present", 5),
		"delete_sample": plan["deletes"][:5],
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
	"""One Clinical Note for one ``VISIT_00_05`` service row."""
	visit = plan.get("visit")
	if not visit or not frappe.db.exists("Patient Visit", visit):
		frappe.throw(_("Patient Visit {0} no longer exists.").format(visit or "-"))

	visit_data = plan.get("visit_data") or {}
	note_type = plan["note_type"]
	practitioner = plan.get("practitioner")
	posting_date = (
		plan.get("up_date")
		or _visit_posting_datetime(visit_data)
		or plan.get("visit_date")
		or now_datetime()
	)

	fields: dict[str, Any] = {
		"doctype": "Clinical Note",
		"trans_no": plan["trans_no"],
		"patient": plan["patient"],
		"patient_name": _strip(visit_data.get("patient_name"))
		or frappe.db.get_value("Patient", plan["patient"], "patient_name"),
		"clinical_note_type": note_type,
		"medical_role": _medical_role_for(note_type, practitioner),
		"practitioner": practitioner,
		"username": plan.get("username"),
		"posting_date": posting_date,
		"note": _note_html(plan.get("text")),
		"cost_center": _strip(visit_data.get("cost_center")),
		"up_id": plan.get("up_id"),
		"up_date": plan.get("up_date"),
		"reference_doc": "Patient Visit",
		"reference_name": visit,
		"reference_doctype": "Patient Visit",
		"reference_document": visit,
		"inpatient_admission": _strip(visit_data.get("inpatient_record")),
	}

	_get_or_create_clinical_note_type(note_type)
	doc = frappe.get_doc({key: value for key, value in fields.items() if value not in (None, "")})
	_apply_legacy_flags(doc)
	doc.insert()
	return {
		"name": doc.name,
		"trans_no": doc.trans_no,
		"visit_num": plan["visit_num"],
		"visit": visit,
		"sr_num": plan["sr_num"],
		"serv_num": plan.get("serv_num"),
		"section": plan["section"],
		"practitioner": practitioner,
		"posting_date": str(posting_date)[:19],
		"text_source": TEXT_SOURCE_LABELS.get(plan.get("text_source"), ""),
		"text_length": plan.get("text_length") or 0,
	}


def create_notes(plan: dict[str, Any], limit: int = 0) -> dict[str, Any]:
	"""Create the notes of the ``creatable`` rows (``limit`` 0 = all of them)."""
	pending = [item for item in plan["plans"] if item["status"] == "creatable"]
	remaining = len(pending)
	if limit:
		pending = pending[:limit]

	created: list[dict[str, Any]] = []
	errors: list[dict[str, str]] = []
	failed_trans: list[str] = []
	for item in pending:
		try:
			created.append(_create_note(item))
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			failed_trans.append(item["trans_no"])
			errors.append({"trans_no": item["trans_no"], "error": frappe.get_traceback()})
			frappe.log_error(
				title=_("IOP clinical note re-import failed: {0}").format(item["trans_no"]),
				message=frappe.get_traceback(),
			)
	return {
		"created": len(created),
		"errors": len(errors),
		"created_sample": created[:SAMPLE_LIMIT],
		"error_sample": [{"trans_no": item["trans_no"], "error": item["error"][:400]} for item in errors[:ERROR_LIMIT]],
		"failed_trans": failed_trans,
		"remaining": max(remaining - len(created) - len(errors), 0),
	}


def delete_merged_notes(plan: dict[str, Any]) -> dict[str, Any]:
	"""Delete only the merged notes of the ``Delete Merged`` sheet."""
	deleted: list[str] = []
	errors: list[dict[str, str]] = []
	skipped: list[dict[str, str]] = []
	for item in plan["deletes"]:
		if item["status"] != "delete":
			skipped.append({"note": item.get("note"), "visit_num": item.get("visit_num"), "reason": item["status"]})
			continue
		try:
			frappe.delete_doc("Clinical Note", item["note"], ignore_permissions=True, ignore_missing=True)
			frappe.db.commit()
			deleted.append(item["note"])
		except Exception:
			frappe.db.rollback()
			errors.append({"note": item["note"], "error": frappe.get_traceback()})
			frappe.log_error(
				title=_("IOP merged note delete failed: {0}").format(item["note"]),
				message=frappe.get_traceback(),
			)
	return {
		"deleted": len(deleted),
		"errors": len(errors),
		"skipped": len(skipped),
		"skipped_sample": skipped[:ERROR_LIMIT],
		"deleted_sample": deleted[:SAMPLE_LIMIT],
		"error_sample": [{"note": item["note"], "error": item["error"][:400]} for item in errors[:ERROR_LIMIT]],
	}



# ---------------------------------------------------------------------------
# Author repair: Oracle User 257 → FATHIMA RINOOZA
# ---------------------------------------------------------------------------


def _author_repair_target(practitioner: str) -> dict[str, Any]:
	if not frappe.db.exists("Healthcare Practitioner", practitioner):
		frappe.throw(_("Healthcare Practitioner {0} was not found.").format(practitioner))
	row = frappe.db.get_value(
		"Healthcare Practitioner",
		practitioner,
		["name", "practitioner_name", "medical_role", "department", "user_id"],
		as_dict=True,
	)
	return row or {}


NOTE_FIELDS = (
	"name",
	"practitioner",
	"username",
	"clinical_note_type",
	"up_id",
	"note_locked",
	"posting_date",
)


def _author_plan_rows(rows: list[dict[str, Any]], practitioner: str, target_name: str, match: str) -> list[dict[str, Any]]:
	"""``rows`` with the status of the repair (``ok``, ``locked`` or ``update``)."""
	plan: list[dict[str, Any]] = []
	for row in rows:
		already = (row.get("practitioner") or "") == practitioner and (
			row.get("username") or ""
		) == target_name
		plan.append(
			{
				**row,
				"match": match,
				"status": "ok" if already else ("locked" if cint(row.get("note_locked")) else "update"),
			}
		)
	return plan


def author_repair_plan(
	up_id: str = RINOOZA_UP_ID,
	practitioner: str = RINOOZA_PRACTITIONER,
	include_practitioner_only: int = 0,
) -> dict[str, Any]:
	"""Notes that still carry the wrong author of Oracle user ``up_id``.

	The notes of the Oracle user are found by ``up_id``, which is what the imports
	themselves wrote.  Some notes of the first import carry no ``up_id`` at all and
	are only recognisable by the practitioner the ``doctors_id`` collision filed
	them under; those are counted (``practitioner_only``) and left alone unless
	``include_practitioner_only`` is set, because a practitioner can legitimately
	share the number of an Oracle user.
	"""
	from healthcare.api.patient_visit_import import _resolve_practitioner_by_doctors_id

	target = _author_repair_target(practitioner)
	target_name = _cell_text(target.get("practitioner_name")) or practitioner
	wrong = _resolve_practitioner_by_doctors_id(up_id)
	if wrong == practitioner:
		wrong = None

	fields = ", ".join(NOTE_FIELDS)
	by_oracle = frappe.db.sql(
		f"select {fields} from `tabClinical Note` where ifnull(up_id, '') = %s order by name",
		[up_id],
		as_dict=True,
	)

	practitioner_only: list[dict[str, Any]] = []
	if wrong:
		practitioner_only = frappe.db.sql(
			f"""
			select {fields} from `tabClinical Note`
			where practitioner = %s and ifnull(up_id, '') <> %s
			order by name
			""",
			[wrong, up_id],
			as_dict=True,
		)
	practitioner_only_plan = _author_plan_rows(practitioner_only, practitioner, target_name, "practitioner")

	plan = _author_plan_rows(by_oracle, practitioner, target_name, "up_id")
	if cint(include_practitioner_only):
		plan.extend(practitioner_only_plan)

	by_type: dict[str, int] = {}
	for row in plan:
		if row["status"] != "update":
			continue
		note_type = row.get("clinical_note_type") or ""
		by_type[note_type] = by_type.get(note_type, 0) + 1

	return {
		"up_id": up_id,
		"practitioner": practitioner,
		"practitioner_name": target_name,
		"medical_role": _cell_text(target.get("medical_role")),
		"wrong_practitioner": wrong,
		"include_practitioner_only": cint(include_practitioner_only),
		"oracle_rows": len(by_oracle),
		"practitioner_only": len(practitioner_only_plan),
		"practitioner_only_update": len([row for row in practitioner_only_plan if row["status"] == "update"]),
		"by_type": by_type,
		"rows": plan,
	}


def apply_author_repair(plan: dict[str, Any]) -> dict[str, Any]:
	"""Point every note of the plan to the right practitioner (idempotent)."""
	target = plan["practitioner"]
	target_name = plan["practitioner_name"]
	role = plan.get("medical_role") or _medical_role_for("General Note", target)
	updated: list[str] = []
	errors: list[dict[str, str]] = []
	for row in plan["rows"]:
		if row["status"] != "update":
			continue
		try:
			values: dict[str, Any] = {"practitioner": target, "medical_role": role}
			if _norm_name(row.get("username")) != _norm_name(target_name):
				values["username"] = target_name
			frappe.db.set_value("Clinical Note", row["name"], values, update_modified=False)
			updated.append(row["name"])
		except Exception:
			frappe.db.rollback()
			errors.append({"note": row["name"], "error": frappe.get_traceback()})
			frappe.log_error(
				title=_("IOP note author repair failed: {0}").format(row["name"]),
				message=frappe.get_traceback(),
			)
	if updated:
		frappe.db.commit()
	return {
		"updated": len(updated),
		"errors": len(errors),
		"skipped": len(plan["rows"]) - len(updated) - len(errors),
		"updated_sample": updated[:SAMPLE_LIMIT],
		"error_sample": [{"note": item["note"], "error": item["error"][:400]} for item in errors[:ERROR_LIMIT]],
	}



# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@frappe.whitelist()
def preview_iop_note_reimport(file_url: str, oracle_files: Any = None) -> dict[str, Any]:
	"""What the re-import would delete and create - reads only, writes nothing."""
	_require_admin()
	if not _strip(file_url):
		frappe.throw(_("Upload the IOP notes workbook first."))
	with oracle_source(oracle_files):
		summary = _summary(_plan(file_url))
	summary["ok"] = 1
	summary["message"] = _(
		"{0} notes to create, {1} merged notes to delete, {2} rows skipped "
		"(check row: {3}, no visit: {4}, no text: {5})."
	).format(
		summary["creatable"],
		summary["delete_counts"].get("delete", 0),
		summary["check_rows"]
		+ summary["unknown_section"]
		+ summary["no_visit"]
		+ summary["no_patient"]
		+ summary["no_text"],
		summary["check_rows"],
		summary["no_visit"],
		summary["no_text"],
	)
	if summary.get("oracle_skipped") and summary.get("oracle_visits"):
		from healthcare.api.oracle_excel_source import oracle_schema

		summary["message"] += " " + _(
			"The Oracle table VISIT_00_05 could not be read ({0} visit(s) still need it), "
			"so their note text stays empty and those rows are skipped until Oracle answers "
			"again - upload the Excel export of VISIT_00_05 (SELECT * FROM {2}.VISIT_00_05 "
			"saved as .xlsx) to include them on a site without Oracle. Nothing else is "
			"affected: the note text of the other {1} row(s) comes from the Session "
			"Schedule already in ERPNext."
		).format(summary["oracle_visits"], summary["creatable"], oracle_schema())
	return summary


@frappe.whitelist()
def preview_iop_note_author_repair(
	up_id: str = RINOOZA_UP_ID,
	practitioner: str = RINOOZA_PRACTITIONER,
	include_practitioner_only: int = 0,
) -> dict[str, Any]:
	"""Notes still written by the wrong practitioner of Oracle user ``up_id``."""
	_require_admin()
	plan = author_repair_plan(
		_strip(up_id) or RINOOZA_UP_ID,
		_strip(practitioner) or RINOOZA_PRACTITIONER,
		cint(include_practitioner_only),
	)
	counts = _status_counts(plan["rows"])
	return {
		"ok": 1,
		"up_id": plan["up_id"],
		"practitioner": plan["practitioner"],
		"practitioner_name": plan["practitioner_name"],
		"wrong_practitioner": plan["wrong_practitioner"],
		"include_practitioner_only": plan["include_practitioner_only"],
		"oracle_rows": plan["oracle_rows"],
		"practitioner_only": plan["practitioner_only"],
		"practitioner_only_update": plan["practitioner_only_update"],
		"rows": len(plan["rows"]),
		"update": counts.get("update", 0),
		"already_ok": counts.get("ok", 0),
		"locked": counts.get("locked", 0),
		"by_type": plan["by_type"],
		"sample": [
			{
				"name": row["name"],
				"clinical_note_type": row.get("clinical_note_type"),
				"practitioner": row.get("practitioner"),
				"posting_date": str(row.get("posting_date") or "")[:19],
				"match": row.get("match"),
				"status": row["status"],
			}
			for row in plan["rows"][:SAMPLE_LIMIT]
		],
		"message": _("{0} notes to re-attribute to {1}.").format(
			counts.get("update", 0), plan["practitioner_name"]
		),
	}


@frappe.whitelist()
def run_iop_note_author_repair(
	up_id: str = RINOOZA_UP_ID,
	practitioner: str = RINOOZA_PRACTITIONER,
	include_practitioner_only: int = 0,
) -> dict[str, Any]:
	"""Re-attribute the notes of Oracle user ``up_id`` to ``practitioner``."""
	_require_admin()
	plan = author_repair_plan(
		_strip(up_id) or RINOOZA_UP_ID,
		_strip(practitioner) or RINOOZA_PRACTITIONER,
		cint(include_practitioner_only),
	)
	result = apply_author_repair(plan)
	result["ok"] = 1
	result["practitioner"] = plan["practitioner"]
	result["practitioner_name"] = plan["practitioner_name"]
	result["message"] = _("{0} notes re-attributed to {1}.").format(
		result["updated"], plan["practitioner_name"]
	)
	return result

