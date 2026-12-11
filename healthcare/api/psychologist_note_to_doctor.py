# Copyright (c) 2026, Healthcare contributors
# See license.txt
"""Move the 37 doctor notes that were imported as ``Psychologist Note``.

``IP_Notes_Type_Change_37_20261210.xlsx`` lists the Oracle IP notes written by the
doctors with CR IDs ``296``, ``63``, ``172``, ``110``, ``164`` and ``221`` that
ERPNext stored as ``Psychologist Note``. They have to be ``Doctor Progress Note``
so they print under the doctor's section instead of the psychologist's - e.g.
patient 849995.

The older ``IP_Notes_Mapping_Check_20261208.xlsx`` → ``Change Type`` sheet is **not**
used: some of its rows are nurse notes, and CR 88 (MOHAMED BARAKAT) is a doctor
whose notes carry medication orders, doses and the discharge plan - those stay
``Doctor Progress Note`` and are not touched.

Only a note that is still a ``Psychologist Note`` and whose ``cr_id`` is one of the
six doctor CR IDs is changed. Every note is re-read first:

* a note that already is a ``Doctor Progress Note`` is only counted
  (``already_correct``);
* a note whose ``cr_id`` changed, is blank, or belongs to another CR ID is never
  touched - it is listed under ``skipped``;
* a note stored as yet another type (General Note / Nutritionist Note / ...) is
  never touched either - it is listed under ``skipped``;
* a ``Psychologist Note`` carrying one of those six CR IDs but missing from the 37
  note list is skipped and listed too (0 such notes when this was written);
* a note that no longer exists is ``missing`` and is not an error.

``medical_role`` is set to ``Doctor`` together with the section, because the note
list and the printed report group the notes by role.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr

from healthcare.api.patient_info_import import _require_admin

DOCTYPE = "Clinical Note"
SOURCE_FILE = "IP_Notes_Type_Change_37_20261210.xlsx"
SOURCE_LABEL = f"{SOURCE_FILE} (37 notes)"
SAMPLE_LIMIT = 25
QUERY_CHUNK = 300
COMMIT_EVERY = 25

SOURCE_TYPE = "Psychologist Note"
TARGET_TYPE = "Doctor Progress Note"
TARGET_ROLE = "Doctor"

# Oracle CR IDs of the doctors whose notes were imported as Psychologist Note.
DOCTOR_CR_IDS: tuple[str, ...] = ("296", "63", "172", "110", "164", "221")

ROW_FIELDS = (
	"name",
	"patient",
	"patient_name",
	"practitioner",
	"cr_id",
	"clinical_note_type",
	"medical_role",
	"posting_date",
	"inpatient_admission",
	"owner",
	"modified",
)

# Sheet CR ID → the Clinical Note IDs the sheet lists for that CR ID.
NOTE_IDS_BY_CR: dict[str, tuple[str, ...]] = {
	"63": (  # 15 notes
		"2726", "2727", "2728", "2729", "2730", "2731", "2732", "2733", "2734",
		"2735", "2736", "2738", "2739", "2740", "33965",
	),
	"110": ("5715",),  # 1 note
	"164": ("34665",),  # 1 note
	"172": ("37275", "37276"),  # 2 notes
	"221": ("67071",),  # 1 note
	"296": (  # 17 notes
		"129633", "129634", "129635", "129636", "129637", "129638", "129639",
		"129640", "129641", "129642", "129643", "129644", "129645", "129646",
		"129647", "129648", "129649",
	),
}

# Clinical Note ID → the CR ID the sheet lists it under.
NOTE_CR_ID: dict[str, str] = {
	note: cr_id for cr_id, notes in NOTE_IDS_BY_CR.items() for note in notes
}


def _chunks(values: list[str]) -> Iterable[list[str]]:
	for start in range(0, len(values), QUERY_CHUNK):
		yield values[start : start + QUERY_CHUNK]


def _clean_num(value: Any) -> str:
	"""``296``, ``0296`` and 296 are the same Oracle CR ID."""
	text = cstr(value).strip()
	if not text:
		return ""
	if text.isdigit():
		digits = text.lstrip("0")
		return digits or "0"
	return text


def _target_role() -> str | None:
	"""``Doctor`` when this site has that Medical Role, else None."""
	return TARGET_ROLE if frappe.db.exists("Medical Role", TARGET_ROLE) else None


def _load_notes(names: list[str]) -> dict[str, dict]:
	rows: dict[str, dict] = {}
	for chunk in _chunks(names):
		for row in frappe.get_all(
			DOCTYPE,
			filters={"name": ["in", chunk], "docstatus": ["!=", 2]},
			fields=list(ROW_FIELDS),
		):
			rows[row.get("name")] = row
	return rows


def _source_type_rows() -> list[dict]:
	"""Every Clinical Note still stored as Psychologist Note for a doctor CR ID."""
	return frappe.get_all(
		DOCTYPE,
		filters={
			"cr_id": ["in", list(DOCTOR_CR_IDS)],
			"clinical_note_type": SOURCE_TYPE,
			"docstatus": ["!=", 2],
		},
		fields=list(ROW_FIELDS),
		limit_page_length=0,
	)


def _note_summary(row: dict) -> dict:
	return {
		"name": cstr(row.get("name")),
		"patient": cstr(row.get("patient")),
		"patient_name": cstr(row.get("patient_name")),
		"cr_id": cstr(row.get("cr_id")),
		"clinical_note_type": cstr(row.get("clinical_note_type")),
		"medical_role": cstr(row.get("medical_role")),
		"posting_date": cstr(row.get("posting_date")),
		"inpatient_admission": cstr(row.get("inpatient_admission")),
		"owner": cstr(row.get("owner")),
	}


def _plan(row: dict, role: str | None) -> dict:
	"""One note + the section (and role) it must end up in."""
	return {
		"row": row,
		"target": TARGET_TYPE,
		"role": role,
		"from": cstr(row.get("clinical_note_type")).strip(),
	}


def _plan_summary(plan: dict) -> dict:
	return {
		**_note_summary(plan["row"]),
		"from": plan["from"],
		"to": plan["target"],
		"medical_role_to": cstr(plan.get("role")),
	}


def _classify() -> dict[str, Any]:
	"""Split the 37 listed notes into updatable / missing / already correct / skipped."""
	names = list(NOTE_CR_ID)
	rows = _load_notes(names)
	role = _target_role()

	plans: list[dict] = []
	missing: list[str] = []
	skipped: list[dict] = []
	already_correct = 0
	seen: set[str] = set()

	for name in names:
		row = rows.get(name)
		if not row:
			missing.append(name)
			continue
		seen.add(name)
		stored_cr = _clean_num(row.get("cr_id"))
		listed_cr = NOTE_CR_ID[name]
		if not stored_cr:
			skipped.append({"name": name, "reason": _("cr_id is blank")})
			continue
		if stored_cr not in DOCTOR_CR_IDS:
			skipped.append(
				{"name": name, "reason": _("cr_id {0} is not a doctor CR ID").format(stored_cr)}
			)
			continue
		if stored_cr != listed_cr:
			skipped.append(
				{"name": name, "reason": _("cr_id {0} (list {1})").format(stored_cr, listed_cr)}
			)
			continue
		current = cstr(row.get("clinical_note_type")).strip()
		if current == TARGET_TYPE:
			already_correct += 1
			continue
		if current != SOURCE_TYPE:
			skipped.append(
				{
					"name": name,
					"reason": _("stored as {0}, not {1}").format(
						current or _("blank"), SOURCE_TYPE
					),
				}
			)
			continue
		plans.append(_plan(row, role))

	# Psychologist Notes with a doctor CR ID that the sheet does not list: never touched.
	outside_list = [
		_note_summary(row)
		for row in _source_type_rows()
		if cstr(row.get("name")) not in seen
	]

	return {
		"requested": len(names),
		"existing": len(rows),
		"missing": len(missing),
		"missing_sample": missing[:SAMPLE_LIMIT],
		"updatable_count": len(plans),
		"updatable_sample": [_plan_summary(plan) for plan in plans[:SAMPLE_LIMIT]],
		"by_type": {TARGET_TYPE: len(plans)},
		"already_correct": already_correct,
		"medical_role_changes": sum(
			1
			for plan in plans
			if plan.get("role")
			and cstr(plan["row"].get("medical_role")).strip() != plan["role"]
		),
		"skipped_count": len(skipped),
		"skipped": skipped[:SAMPLE_LIMIT],
		"outside_list_count": len(outside_list),
		"outside_list": outside_list[:SAMPLE_LIMIT],
		"doctor_cr_ids": list(DOCTOR_CR_IDS),
		"_plans": plans,
	}


def _update_notes(plans: list[dict]) -> tuple[list[dict], list[dict]]:
	"""Set Doctor Progress Note (+ role); one failing note never stops the rest."""
	updated: list[dict] = []
	errors: list[dict] = []
	for plan in plans:
		name = cstr(plan["row"].get("name"))
		values: dict[str, Any] = {"clinical_note_type": plan["target"]}
		if plan.get("role"):
			values["medical_role"] = plan["role"]
		try:
			frappe.db.set_value(DOCTYPE, name, values, update_modified=False)
			updated.append(plan)
			if len(updated) % COMMIT_EVERY == 0:
				frappe.db.commit()
		except Exception as exc:
			frappe.db.rollback()
			errors.append({"name": name, "error": cstr(exc)})
			frappe.log_error(title=f"Psychologist to doctor note fix failed: {name}")
	frappe.db.commit()
	return updated, errors


def _audit(updated: list[dict]) -> None:
	"""Keep one Error Log row with the full list of notes that were changed."""
	if not updated:
		return
	frappe.log_error(
		title=f"Psychologist to doctor note fix: {len(updated)}",
		message=frappe.as_json(
			{
				"source": SOURCE_LABEL,
				"from": SOURCE_TYPE,
				"to": TARGET_TYPE,
				"updated": [_plan_summary(plan) for plan in updated],
			}
		),
	)


@frappe.whitelist()
def preview_psychologist_note_to_doctor() -> dict:
	"""Dry read of the 37 notes - nothing is written."""
	_require_admin()
	classified = _classify()
	classified.pop("_plans", None)
	return {**classified, "ok": True, "source": SOURCE_LABEL}


@frappe.whitelist()
def run_psychologist_note_to_doctor(dry_run: int | bool = 0) -> dict:
	"""Move the 37 doctor notes from Psychologist Note to Doctor Progress Note."""
	_require_admin()
	dry_run = cint(dry_run or 0)
	classified = _classify()
	plans = classified.pop("_plans")

	if dry_run:
		return {
			**classified,
			"ok": True,
			"source": SOURCE_LABEL,
			"dry_run": 1,
			"updated": 0,
			"updated_sample": [],
			"errors": 0,
			"error_sample": [],
			"message": _(
				"Dry run: would change {0} Psychologist Notes to Doctor Progress Note."
			).format(len(plans)),
		}

	from healthcare.api.clinical_note import _get_or_create_clinical_note_type

	_get_or_create_clinical_note_type(TARGET_TYPE)

	updated, errors = _update_notes(plans)
	_audit(updated)

	return {
		**classified,
		"ok": True,
		"source": SOURCE_LABEL,
		"dry_run": 0,
		"updated": len(updated),
		"updated_sample": [_plan_summary(plan) for plan in updated[:SAMPLE_LIMIT]],
		"errors": len(errors),
		"error_sample": errors[:SAMPLE_LIMIT],
		"message": _(
			"Changed {0} of {1} Clinical Notes from {2} to {3}. "
			"Already correct: {4}. Skipped: {5}. Missing: {6}. Errors: {7}."
		).format(
			len(updated),
			classified["requested"],
			SOURCE_TYPE,
			TARGET_TYPE,
			classified["already_correct"],
			classified["skipped_count"],
			classified["missing"],
			len(errors),
		),
	}


