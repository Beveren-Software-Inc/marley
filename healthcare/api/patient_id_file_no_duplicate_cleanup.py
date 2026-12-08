"""Review / merge Patients created with an ID number (CPR) as their file number.

Example: Patient ``920408923`` is a duplicate of ``857648`` because ``920408923``
is that patient's ``id_number``. Linked docs are moved to the real file number,
then the wrong Patient is deleted so numbering can continue from the Oracle
series (after ``862500``).
"""

from __future__ import annotations

import re
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr

from healthcare.api.patient_info_import import _require_admin
from healthcare.api.service_request_visit_import import _patient_display_name

# Verified: wrong file_no (often CPR / ID) → real Oracle Patient file_no.
VERIFIED_MERGES: tuple[tuple[str, str, str], ...] = (
	("920408923", "857648", "id_number"),
	("761100180", "848978", "id_number"),
	("59375", "859375", "exact_patient_name"),
	("8553903", "855393", "exact_patient_name"),
	("36102117", "860050", "exact_patient_name"),
	("853580", "255460", "exact_patient_name"),
	# Stub created for DO on admission 2252; admission patient is the real file.
	("861451", "861194", "admission_patient_on_doctor_order"),
)

# Listed by ops but not auto-merged (no safe keeper found / system placeholder).
MANUAL_REVIEW: tuple[tuple[str, str], ...] = (
	("18646", "No other Patient shares this ID or an exact name match for MHMD JASIM"),
	("Default Cash Patient", "System placeholder — keep; not an ID-as-file duplicate"),
)

# Created after 920408923 became max(name); renumber into Oracle sequence.
BAD_SEQUENCE_MIN = 920408924
BAD_SEQUENCE_MAX = 920408936
ORACLE_SEQUENCE_START = 862501

# Pseudo / test patients: delete with linked docs (do not renumber).
DELETE_SUDO_PATIENTS: tuple[tuple[str, str], ...] = (
	# Was 920408933 — not a real patient ("Mo Salah The Egyption King").
	("920408933", "Mo Salah The Egyption King"),
)

PATIENT_LINK_DOCTYPES: tuple[str, ...] = (
	"Patient Visit",
	"Patient Appointment",
	"Inpatient Admission",
	"Patient Medication Order",
	"Sales Invoice",
	"Sales Order",
	"Lab Test",
	"Service Request",
	"Clinical Note",
	"Doctor Order",
	"Vital Signs",
	"Observation",
	"Patient Assessment",
	"Physical Examination",
	"Morse Fall Scale",
	"Main Nursing Note",
	"IP Medical Report",
	"Patient Medical Report",
	"Long Acting Medicine",
	"Medicine Given",
	"Warning Message",
	"Discharge",
	"ECT Details",
	"Session Schedule",
	"Transfer Admission Event",
	"IP Grooming Chart",
	"Mental State",
	"Legacy Visit Document",
	"Legacy Sales Transactions",
)


def _link_counts(patient: str) -> dict[str, int]:
	out: dict[str, int] = {}
	total = 0
	for dt in PATIENT_LINK_DOCTYPES:
		if not frappe.db.exists("DocType", dt) or not frappe.db.has_column(dt, "patient"):
			continue
		n = cint(frappe.db.count(dt, {"patient": patient}))
		if n:
			out[dt] = n
			total += n
	out["Customer"] = 1 if frappe.db.exists("Customer", patient) else 0
	out["total"] = total
	return out


def _patient_row(name: str) -> dict[str, Any] | None:
	if not name or not frappe.db.exists("Patient", name):
		return None
	row = frappe.db.get_value(
		"Patient",
		name,
		["name", "patient_name", "file_no", "id_number", "uid", "national_id", "creation"],
		as_dict=True,
	)
	if not row:
		return None
	return {
		"name": row.name,
		"patient_name": row.patient_name,
		"file_no": row.file_no,
		"id_number": row.id_number,
		"uid": row.uid,
		"national_id": row.national_id,
		"creation": cstr(row.creation) if row.creation else None,
		"links": _link_counts(row.name),
	}


def _discover_id_as_file_duplicates(limit: int = 50) -> list[dict]:
	"""Extra Patients whose name equals another Patient's id_number/uid/national_id.

	Only CPR-like wrong names (7+ digits). Short names like ``1`` / ``123`` often
	collide with test id_numbers and must not be auto-merged.
	"""
	known_wrong = {w for w, _, _ in VERIFIED_MERGES}
	rows = frappe.db.sql(
		"""
		SELECT wrong.name AS wrong_name,
			wrong.patient_name AS wrong_patient_name,
			keeper.name AS keeper_name,
			keeper.patient_name AS keeper_patient_name,
			keeper.id_number AS matched_id
		FROM `tabPatient` wrong
		INNER JOIN `tabPatient` keeper
			ON keeper.name <> wrong.name
			AND (
				keeper.id_number = wrong.name
				OR keeper.uid = wrong.name
				OR keeper.national_id = wrong.name
			)
		WHERE wrong.name REGEXP '^[0-9]{7,}$'
		ORDER BY CAST(wrong.name AS UNSIGNED) DESC
		LIMIT %s
		""",
		(limit,),
		as_dict=True,
	)
	out = []
	seen = set()
	for row in rows:
		if row.wrong_name in known_wrong or row.wrong_name in seen:
			continue
		seen.add(row.wrong_name)
		out.append(
			{
				"wrong": row.wrong_name,
				"keeper": row.keeper_name,
				"match_reason": "id_number",
				"wrong_patient_name": row.wrong_patient_name,
				"keeper_patient_name": row.keeper_patient_name,
				"matched_id": row.matched_id,
				# Preview-only unless added to VERIFIED_MERGES.
				"auto": 0,
			}
		)
	return out


def _delete_patient_cascade(patient: str) -> dict[str, int]:
	"""Cancel/delete docs linked to patient, then delete Patient (+ Customer if unused)."""
	deleted: dict[str, int] = {}
	for dt in PATIENT_LINK_DOCTYPES:
		if not frappe.db.exists("DocType", dt) or not frappe.db.has_column(dt, "patient"):
			continue
		names = frappe.get_all(dt, filters={"patient": patient}, pluck="name")
		if not names:
			continue
		for name in names:
			try:
				doc = frappe.get_doc(dt, name)
				if cint(getattr(doc, "docstatus", 0)) == 1:
					doc.flags.ignore_permissions = True
					doc.cancel()
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
			except Exception:
				frappe.db.sql(f"DELETE FROM `tab{dt}` WHERE name=%s", name)
		deleted[dt] = len(names)
	_delete_patient_and_customer(patient)
	return deleted


def _bad_sequence_patients() -> list[dict]:
	sudo_names = {n for n, _ in DELETE_SUDO_PATIENTS}
	rows = frappe.db.sql(
		"""
		SELECT name, patient_name, id_number, creation, file_no
		FROM `tabPatient`
		WHERE name REGEXP '^[0-9]+$'
			AND CAST(name AS UNSIGNED) BETWEEN %s AND %s
		ORDER BY CAST(name AS UNSIGNED)
		""",
		(BAD_SEQUENCE_MIN, BAD_SEQUENCE_MAX),
		as_dict=True,
	)
	rows = [row for row in rows if row.name not in sudo_names]
	plan = []
	next_no = ORACLE_SEQUENCE_START
	# Skip numbers already taken (other than the bad-sequence names themselves).
	taken = {
		r[0]
		for r in frappe.db.sql(
			"""
			SELECT name FROM `tabPatient`
			WHERE name REGEXP '^[0-9]+$'
				AND CAST(name AS UNSIGNED) >= %s
				AND CAST(name AS UNSIGNED) < %s
			""",
			(ORACLE_SEQUENCE_START, BAD_SEQUENCE_MIN),
		)
	}
	for row in rows:
		while str(next_no) in taken or (
			frappe.db.exists("Patient", str(next_no)) and str(next_no) != row.name
		):
			next_no += 1
		plan.append(
			{
				"from": row.name,
				"to": str(next_no),
				"patient_name": row.patient_name,
				"id_number": row.id_number,
				"creation": cstr(row.creation) if row.creation else None,
			}
		)
		taken.add(str(next_no))
		next_no += 1
	return plan


def _next_oracle_file_no_preview() -> str:
	from healthcare.api.patient import get_next_patient_file_no

	return get_next_patient_file_no()


@frappe.whitelist()
def preview_patient_id_file_no_duplicate_cleanup() -> dict:
	"""Review ID-as-file-no duplicates, bad 9204089xx sequence, and next file_no."""
	_require_admin()

	merges = []
	for wrong, keeper, reason in VERIFIED_MERGES:
		merges.append(
			{
				"wrong": wrong,
				"keeper": keeper,
				"match_reason": reason,
				"wrong_row": _patient_row(wrong),
				"keeper_row": _patient_row(keeper),
				"auto": 1 if frappe.db.exists("Patient", wrong) and frappe.db.exists("Patient", keeper) else 0,
				"status": (
					"ready"
					if frappe.db.exists("Patient", wrong) and frappe.db.exists("Patient", keeper)
					else ("wrong_missing" if not frappe.db.exists("Patient", wrong) else "keeper_missing")
				),
			}
		)

	manual = []
	for name, note in MANUAL_REVIEW:
		manual.append({"patient": name, "note": note, "row": _patient_row(name)})

	discovered = _discover_id_as_file_duplicates()
	renumber = _bad_sequence_patients()
	sudo_deletes = []
	for name, expected_label in DELETE_SUDO_PATIENTS:
		row = _patient_row(name)
		# Also match if already renumbered / only name remains.
		if not row:
			found = frappe.db.get_value(
				"Patient",
				{"patient_name": expected_label},
				["name", "patient_name", "file_no", "id_number", "creation"],
				as_dict=True,
			)
			if found:
				row = _patient_row(found.name)
		sudo_deletes.append(
			{
				"patient": name,
				"expected_name": expected_label,
				"row": row,
				"status": "pending_delete" if row else "already_gone",
			}
		)

	return {
		"merges": merges,
		"manual_review": manual,
		"discovered_extra": discovered,
		"sudo_deletes": sudo_deletes,
		"renumber_plan": renumber,
		"renumber_count": len(renumber),
		"merge_ready": sum(1 for m in merges if m.get("status") == "ready"),
		"next_file_no_would_be": _next_oracle_file_no_preview(),
		"oracle_sequence_start": ORACLE_SEQUENCE_START,
		"note": _(
			"Merge moves linked documents from the wrong file number onto the real "
			"Patient, then deletes the wrong Patient. Pseudo patients (e.g. Mo Salah) "
			"are deleted with their links. Remaining 9204089xx patients are renumbered "
			"into 862501+."
		),
	}


def _set_patient_on_doc(doctype: str, name: str, patient: str, patient_name: str | None) -> None:
	updates = {"patient": patient}
	meta = frappe.get_meta(doctype)
	if meta.has_field("patient_name") and patient_name:
		updates["patient_name"] = patient_name
	frappe.db.set_value(doctype, name, updates, update_modified=False)


def _reassign_patient_links(wrong: str, keeper: str) -> dict[str, int]:
	keeper_name = _patient_display_name(keeper) or keeper
	moved: dict[str, int] = {}
	for dt in PATIENT_LINK_DOCTYPES:
		if not frappe.db.exists("DocType", dt) or not frappe.db.has_column(dt, "patient"):
			continue
		names = frappe.get_all(dt, filters={"patient": wrong}, pluck="name")
		if not names:
			continue
		for docname in names:
			_set_patient_on_doc(dt, docname, keeper, keeper_name)
		moved[dt] = len(names)
	return moved


def _delete_patient_and_customer(patient: str) -> None:
	if frappe.db.exists("Customer", patient):
		# Only delete Customer if no other Patient points at it.
		other = frappe.db.get_value("Patient", {"customer": patient, "name": ("!=", patient)}, "name")
		if not other:
			try:
				frappe.delete_doc("Customer", patient, force=True, ignore_permissions=True)
			except Exception:
				frappe.log_error(title=f"Customer delete failed after patient merge: {patient}")
	frappe.delete_doc("Patient", patient, force=True, ignore_permissions=True)


def merge_wrong_patient_into_keeper(wrong: str, keeper: str) -> dict:
	"""Move links from wrong → keeper, then delete wrong."""
	_require_admin()
	wrong = cstr(wrong).strip()
	keeper = cstr(keeper).strip()
	if not wrong or not keeper or wrong == keeper:
		frappe.throw(_("Wrong and keeper Patient must be different."))
	if not frappe.db.exists("Patient", wrong):
		return {"status": "wrong_missing", "wrong": wrong, "keeper": keeper}
	if not frappe.db.exists("Patient", keeper):
		frappe.throw(_("Keeper Patient {0} does not exist").format(keeper))

	moved = _reassign_patient_links(wrong, keeper)
	# Ensure keeper keeps a proper id_number when wrong name was the CPR.
	keeper_id = frappe.db.get_value("Patient", keeper, "id_number")
	if not keeper_id and wrong.isdigit():
		frappe.db.set_value("Patient", keeper, "id_number", wrong, update_modified=False)

	_delete_patient_and_customer(wrong)
	frappe.db.commit()
	return {
		"status": "merged",
		"wrong": wrong,
		"keeper": keeper,
		"moved": moved,
	}


def renumber_bad_sequence_patients() -> dict:
	"""Rename 920408924…936 → 862501… continuing Oracle series."""
	_require_admin()
	plan = _bad_sequence_patients()
	renamed = []
	errors = []
	for row in plan:
		src, dest = row["from"], row["to"]
		if not frappe.db.exists("Patient", src):
			continue
		if src == dest:
			continue
		if frappe.db.exists("Patient", dest):
			errors.append(f"{src}: target {dest} already exists")
			continue
		try:
			frappe.rename_doc("Patient", src, dest, force=True, merge=False)
			if frappe.db.has_column("Patient", "file_no"):
				frappe.db.set_value("Patient", dest, "file_no", dest, update_modified=False)
			renamed.append({"from": src, "to": dest})
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			errors.append(f"{src}: {frappe.get_traceback()}")
			frappe.log_error(title=f"Patient renumber failed: {src} → {dest}")
	return {
		"renamed": renamed,
		"renamed_count": len(renamed),
		"errors": errors,
		"next_file_no_would_be": _next_oracle_file_no_preview(),
	}


@frappe.whitelist()
def run_patient_id_file_no_duplicate_cleanup(
	merge: int | bool = 1,
	renumber: int | bool = 1,
) -> dict:
	"""Merge verified ID-as-file duplicates, then renumber the 13 bad-sequence patients."""
	_require_admin()
	merge = cint(merge)
	renumber = cint(renumber)

	merged = []
	merge_errors = []
	if merge:
		# Only verified pairs — discovered extras stay preview-only until confirmed.
		seen = set()
		for wrong, keeper, reason in VERIFIED_MERGES:
			if wrong in seen:
				continue
			seen.add(wrong)
			try:
				result = merge_wrong_patient_into_keeper(wrong, keeper)
				result["match_reason"] = reason
				merged.append(result)
			except Exception:
				frappe.db.rollback()
				merge_errors.append(f"{wrong}→{keeper}: {frappe.get_traceback()}")
				frappe.log_error(title=f"Patient ID-file merge failed: {wrong}→{keeper}")

	sudo_deleted = []
	for name, expected_label in DELETE_SUDO_PATIENTS:
		targets = []
		if frappe.db.exists("Patient", name):
			targets.append(name)
		other = frappe.db.get_value("Patient", {"patient_name": expected_label}, "name")
		if other and other not in targets:
			targets.append(other)
		for target in targets:
			try:
				links = _delete_patient_cascade(target)
				frappe.db.commit()
				sudo_deleted.append(
					{"patient": target, "expected_name": expected_label, "deleted_links": links}
				)
			except Exception:
				frappe.db.rollback()
				merge_errors.append(f"sudo delete {target}: {frappe.get_traceback()}")
				frappe.log_error(title=f"Sudo patient delete failed: {target}")

	renumber_result = {"renamed_count": 0, "renamed": [], "errors": []}
	if renumber:
		renumber_result = renumber_bad_sequence_patients()

	return {
		"merged": merged,
		"merged_count": sum(1 for r in merged if r.get("status") == "merged"),
		"merge_errors": merge_errors,
		"sudo_deleted": sudo_deleted,
		"renumber": renumber_result,
		"next_file_no_would_be": _next_oracle_file_no_preview(),
		"preview": preview_patient_id_file_no_duplicate_cleanup(),
	}
