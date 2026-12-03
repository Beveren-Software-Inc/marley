"""Link the legacy Lab Tests that were imported without a ``patient_visit``.

``lab_test_legacy_import`` (``LAB_00_03`` + ``LAB_00_04``) keeps the Oracle visit
on ``Lab Test.legacy_visit_num`` when the Patient Visit did not exist yet at
import time. Those lab tests never show on a Patient Visit form and the OP visit
line reconcile (which follows ``patient_visit``) cannot see their lines.

Re-running the *Lab Test (Visit)* import is **not** the fix: it rewrites the line
set of every lab test it touches (visit ``85907`` ``LAB/2022/01145`` would lose
two of its three lines). This small button only fills the empty link:

* ``patient_visit``  ← the Patient Visit of ``legacy_visit_num`` (by name,
  ``case_no`` or ``old_trans_num``),
* ``patient`` / ``patient_name`` ← only when the lab test has no patient.

Some Oracle visits never reached ERPNext because the OP import skipped them as a
duplicate of a visit the hospital had already created in the desk for the same
patient and day. Those duplicates carry no ``old_trans_num``, so the number of
the Oracle visit is nowhere on record and the lab test can never find it. For
those the same run falls back to **patient + lab date + the lab visit of that
day**; when that is still ambiguous nothing is touched, the lab test is reported
instead. Such a link also stores ``old_trans_num`` on that visit (only when it is
empty and no other visit claims the number), so later imports resolve exactly.

Nothing else is written: no line, status, amount, cost centre or date is touched,
no lab test is created, cancelled or deleted, and running it twice changes
nothing the second time.

Usage::

    bench --site <site> execute healthcare.api.lab_test_visit_link_fix.preview_lab_tests_without_visit
    bench --site <site> execute healthcare.api.lab_test_visit_link_fix.link_lab_tests_without_visit
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from healthcare.api.visit_diagnosis_sync import (
	_remember_oracle_visit_number,
	_resolve_patient_visit,
)

DOCTYPE = "Lab Test"
SAMPLE_LIMIT = 20

# Oracle OP visit numbers sit below this; the desk visit series (case_no) is
# above it, so a case_no under the limit is an Oracle VISIT_NUM, not a desk case.
ORACLE_SERIES_LIMIT = 1000000
LAB_LEGACY_CODE = "8"
LAB_VISIT_TYPE = "Lab Visit"


def _require_update_roles() -> None:
	user = frappe.session.user
	if user == "Administrator":
		return
	roles = set(frappe.get_roles(user))
	if roles.intersection({"System Manager", "Healthcare Administrator"}):
		return
	frappe.throw(
		_("Only System Manager or Healthcare Administrator can run this update."),
		frappe.PermissionError,
	)


def _candidates() -> list[dict[str, Any]]:
	"""Legacy Lab Tests that hold an Oracle visit number but no Patient Visit link."""
	return frappe.get_all(
		DOCTYPE,
		filters={
			"is_legacy_import": 1,
			"patient_visit": ["is", "not set"],
			"legacy_visit_num": ["!=", ""],
		},
		fields=[
			"name",
			"patient",
			"patient_name",
			"date",
			"legacy_visit_num",
			"sr_num",
			"trans_num",
		],
		order_by="legacy_visit_num asc, name asc",
	)


def _resolve_visit(row: dict[str, Any]) -> str | None:
	"""The Patient Visit of this lab test's Oracle visit number, if it exists."""
	key = str(row.get("legacy_visit_num") or "").strip()
	if not key:
		return None
	visit = _resolve_patient_visit(key, row.get("patient") or None)
	if visit and frappe.db.exists("Patient Visit", visit):
		return visit
	return None


def _is_identity_candidate(key: str, candidate: dict[str, Any]) -> bool:
	"""True when this visit of the same day cannot be *another* Oracle visit."""
	case_no = str(candidate.get("case_no") or "").strip()
	if case_no.isdigit() and int(case_no) < ORACLE_SERIES_LIMIT and case_no != key:
		# An imported visit keeps the Oracle VISIT_NUM as its case number, so a
		# different number means a different Oracle visit.
		return False
	claimed = str(candidate.get("old_trans_num") or "").strip()
	if claimed and claimed != key:
		return False
	return True


def _is_lab_visit(candidate: dict[str, Any]) -> bool:
	if str(candidate.get("visit_type") or "").strip() == LAB_VISIT_TYPE:
		return True
	if str(candidate.get("old_visit_type_") or "").strip() == LAB_LEGACY_CODE:
		return True
	return str(candidate.get("legacy_code") or "").strip() == LAB_LEGACY_CODE


def _resolve_visit_by_identity(row: dict[str, Any]) -> str | None:
	"""The desk visit that took over this Oracle visit, when only one can be it.

	The OP import skips an Oracle visit whose patient already has a visit of the
	same date (and type) in ERPNext — a duplicate by identity. That duplicate
	does not carry ``old_trans_num``, so ``_resolve_visit`` can never reach it.
	This falls back to patient + lab date and answers only when a single visit
	can be meant; the lab visit of that day wins because a Lab Test belongs to
	the lab visit of its day. Anything ambiguous is reported, never guessed.
	"""
	patient = str(row.get("patient") or "").strip()
	date = row.get("date")
	key = str(row.get("legacy_visit_num") or "").strip()
	if not patient or not date or not key:
		return None

	meta = frappe.get_meta("Patient Visit")
	select = ["name", "case_no", "old_trans_num"]
	for field in ("visit_type", "old_visit_type_"):
		select.append(field if meta.has_field(field) else f"null as {field}")
	rows = frappe.db.sql(
		f"""
		select {", ".join(select)}
		from `tabPatient Visit`
		where patient = %s and encounter_date = %s and docstatus < 2
		order by creation asc
		""",
		(patient, date),
		as_dict=True,
	)

	visits = [cand for cand in rows if _is_identity_candidate(key, cand)]
	lab_visits = [cand for cand in visits if _is_lab_visit(cand)]
	if len(lab_visits) == 1:
		return lab_visits[0]["name"]
	if len(visits) == 1:
		return visits[0]["name"]
	return None


def _scan() -> dict[str, list[dict[str, Any]]]:
	"""Split the candidates into exact / identity / unresolved."""
	result: dict[str, list[dict[str, Any]]] = {"exact": [], "identity": [], "unresolved": []}
	for row in _candidates():
		visit = _resolve_visit(row)
		if visit:
			result["exact"].append({**row, "patient_visit": visit})
			continue
		visit = _resolve_visit_by_identity(row)
		if visit:
			result["identity"].append({**row, "patient_visit": visit})
			continue
		result["unresolved"].append(row)
	return result



@frappe.whitelist()
def preview_lab_tests_without_visit() -> dict[str, Any]:
	"""How many legacy Lab Tests have an Oracle visit number they are not linked to."""
	_require_update_roles()
	scan = _scan()
	exact, identity, unresolved = scan["exact"], scan["identity"], scan["unresolved"]
	linkable = exact + identity
	return {
		"without_visit": len(linkable) + len(unresolved),
		"linkable": len(linkable),
		"linkable_exact": len(exact),
		"linkable_identity": len(identity),
		"unresolved": len(unresolved),
		"linkable_samples": [
			_("{0} (visit {1} -> {2})").format(row["name"], row["legacy_visit_num"], row["patient_visit"])
			for row in exact[:SAMPLE_LIMIT]
		],
		"identity_samples": [
			_("{0} (visit {1} -> {2}, same patient and day)").format(
				row["name"], row["legacy_visit_num"], row["patient_visit"]
			)
			for row in identity[:SAMPLE_LIMIT]
		],
		"unresolved_samples": [
			_("{0} (visit {1}: more than one visit that day)").format(
				row["name"], row["legacy_visit_num"]
			)
			if _has_same_day_visits(row)
			else _("{0} (visit {1} has no Patient Visit)").format(
				row["name"], row["legacy_visit_num"]
			)
			for row in unresolved[:SAMPLE_LIMIT]
		],
	}


def _has_same_day_visits(row: dict[str, Any]) -> bool:
	"""True when the patient does have visits that day, so the visit exists but is ambiguous."""
	patient = str(row.get("patient") or "").strip()
	date = row.get("date")
	if not patient or not date:
		return False
	return bool(
		frappe.db.exists(
			"Patient Visit",
			{"patient": patient, "encounter_date": date, "docstatus": ["<", 2]},
		)
	)



@frappe.whitelist()
def link_lab_tests_without_visit(dry_run: int = 0) -> dict[str, Any]:
	"""Fill ``patient_visit`` on the legacy Lab Tests that have it empty.

	Only lab tests whose Patient Visit can actually be resolved are written;
	``dry_run`` reports the same counts without saving anything. Running it again
	finds nothing to do because every linked test now has a ``patient_visit``.
	"""
	_require_update_roles()
	dry_run = cint(dry_run)
	scan = _scan()
	exact, identity, unresolved = scan["exact"], scan["identity"], scan["unresolved"]
	linkable = exact + identity

	linked: list[str] = []
	linked_identity: list[str] = []
	patients_filled = 0
	visits_stamped = 0
	if not dry_run:
		for row in linkable:
			values: dict[str, Any] = {"patient_visit": row["patient_visit"]}
			if not row.get("patient"):
				patient = frappe.db.get_value("Patient Visit", row["patient_visit"], "patient")
				if patient:
					values["patient"] = patient
					values["patient_name"] = frappe.db.get_value("Patient", patient, "patient_name")
					patients_filled += 1
			frappe.db.set_value(
				DOCTYPE, row["name"], values, update_modified=False
			)
			linked.append(row["name"])
		for row in identity:
			# Teach the desk visit its Oracle number so the next import resolves it
			# exactly instead of falling back to patient + date again.
			visit = row["patient_visit"]
			before = (frappe.db.get_value("Patient Visit", visit, "old_trans_num") or "").strip()
			_remember_oracle_visit_number(visit, row["legacy_visit_num"])
			after = (frappe.db.get_value("Patient Visit", visit, "old_trans_num") or "").strip()
			if after and after != before:
				visits_stamped += 1
			linked_identity.append(row["name"])
		if linked or visits_stamped:
			frappe.db.commit()

	return {
		"ok": True,
		"dry_run": dry_run,
		"without_visit": len(linkable) + len(unresolved),
		"linkable": len(linkable),
		"linkable_exact": len(exact),
		"linkable_identity": len(identity),
		"unresolved": len(unresolved),
		"linked_count": len(linked) if not dry_run else len(linkable),
		"linked_by_identity": len(linked_identity) if not dry_run else len(identity),
		"visits_stamped": visits_stamped,
		"patients_filled": patients_filled,
		"unresolved_samples": [
			_("{0} (visit {1}: more than one visit that day)").format(
				row["name"], row["legacy_visit_num"]
			)
			if _has_same_day_visits(row)
			else _("{0} (visit {1} has no Patient Visit)").format(
				row["name"], row["legacy_visit_num"]
			)
			for row in unresolved[:SAMPLE_LIMIT]
		],
		"message": (
			_("Would link {0} Lab Test(s) to their Patient Visit.").format(len(linkable))
			if dry_run
			else _("Linked {0} Lab Test(s) to their Patient Visit.").format(len(linked))
		),
	}
