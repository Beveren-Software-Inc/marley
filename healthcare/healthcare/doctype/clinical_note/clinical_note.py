# Copyright (c) 2023, healthcare and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from healthcare.api.utils.api_utility import get_next_transaction_number

DOCTOR_PROGRESS_NOTE_TYPE = "Doctor Progress Note"
NOTE_LOCK_ROLES = frozenset({"Administrator", "System Manager", "Healthcare Administrator"})


def user_can_lock_clinical_note(user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return bool(set(frappe.get_roles(user)) & NOTE_LOCK_ROLES)


def is_doctor_progress_note(doc):
	return (doc.get("clinical_note_type") or "") == DOCTOR_PROGRESS_NOTE_TYPE


def _clinical_note_field(doc, field: str) -> str:
	val = doc.get(field) if doc else None
	if val is None:
		return ""
	return val.strip() if isinstance(val, str) else str(val)


def clinical_note_care_reference(doc) -> tuple[str | None, str | None]:
	"""Return (doctype, name) for the linked Patient Visit or Inpatient Admission."""
	pairs = (
		(_clinical_note_field(doc, "reference_doctype"), _clinical_note_field(doc, "reference_document")),
		(_clinical_note_field(doc, "reference_doc"), _clinical_note_field(doc, "reference_name")),
	)
	for ref_dt, ref_dn in pairs:
		if ref_dt in ("Patient Visit", "Inpatient Admission") and ref_dn:
			return ref_dt, ref_dn

	admission = _clinical_note_field(doc, "inpatient_admission")
	if admission:
		return "Inpatient Admission", admission
	return None, None


def resolve_clinical_note_branch(doc) -> str | None:
	"""Cost center (branch) from linked Patient Visit, else Inpatient Admission."""
	from healthcare.api.sales_order_cost_center import cost_center_from_visit_or_admission

	ref_dt, ref_dn = clinical_note_care_reference(doc)
	if ref_dt == "Patient Visit" and ref_dn:
		cc = cost_center_from_visit_or_admission("Patient Visit", ref_dn)
		if cc:
			return cc
		admission = frappe.db.get_value("Patient Visit", ref_dn, "inpatient_record")
		if admission:
			return cost_center_from_visit_or_admission("Inpatient Admission", admission)
		return None

	if ref_dt == "Inpatient Admission" and ref_dn:
		return cost_center_from_visit_or_admission("Inpatient Admission", ref_dn)

	admission = _clinical_note_field(doc, "inpatient_admission")
	if admission:
		return cost_center_from_visit_or_admission("Inpatient Admission", admission)
	return None


def fill_branch_from_care_context(doc) -> None:
	"""Copy branch/cost center from Patient Visit or Inpatient Admission onto the note."""
	cc = resolve_clinical_note_branch(doc)
	if cc:
		doc.branch = cc
		doc.cost_center = cc
		return
	existing = _clinical_note_field(doc, "cost_center")
	if existing and not _clinical_note_field(doc, "branch"):
		doc.branch = existing


def fill_patient_from_inpatient_admission(doc):
	"""When patient is empty but inpatient_admission is set, copy patient and patient_name from admission."""
	admission = doc.get("inpatient_admission")
	if admission and not doc.get("patient"):
		row = frappe.db.get_value(
			"Inpatient Admission",
			admission,
			["patient", "patient_name"],
			as_dict=True,
		)
		if row and row.patient:
			doc.patient = row.patient
			if row.patient_name:
				doc.patient_name = row.patient_name
	if doc.get("patient") and not doc.get("patient_name"):
		doc.patient_name = frappe.db.get_value("Patient", doc.patient, "patient_name")


def assign_clinical_note_trans_no(doc) -> None:
	"""Assign trans_no for new Clinical Notes (autoname: field:trans_no). Server-only.

	Prefer a cheap MAX() for pure integer sequences so background migrations and UI
	saves do not scan the whole Clinical Note table on every insert.
	"""
	if (doc.get("trans_no") or "").strip():
		return

	max_int = frappe.db.sql(
		"""
		SELECT MAX(CAST(trans_no AS UNSIGNED))
		FROM `tabClinical Note`
		WHERE trans_no REGEXP '^[0-9]+$'
		"""
	)
	max_val = max_int[0][0] if max_int else None
	if max_val is not None:
		doc.trans_no = str(int(max_val) + 1)
		return

	doc.trans_no = get_next_transaction_number("Clinical Note", fieldname="trans_no")


def one_clinical_note_per_outpatient_visit_enabled() -> bool:
	"""Healthcare Settings → One Clinical Note Per Outpatient Visit.

	Safe when the field is not migrated yet (get_single_value would throw).
	"""
	from frappe.utils import cint

	try:
		if not frappe.get_meta("Healthcare Settings").has_field(
			"one_clinical_note_per_outpatient_visit"
		):
			return False
		return bool(
			cint(
				frappe.db.get_single_value(
					"Healthcare Settings", "one_clinical_note_per_outpatient_visit"
				)
			)
		)
	except Exception:
		return False


def _skip_one_note_per_op_visit_guard(doc) -> bool:
	if getattr(doc.flags, "skip_one_note_per_op_visit", False):
		return True
	if getattr(doc.flags, "legacy_import", False):
		return True
	if getattr(frappe.flags, "healthcare_patient_history_import", False):
		return True
	if getattr(frappe.flags, "in_import", False):
		return True
	return False


def _existing_op_visit_clinical_note(visit_name: str, exclude_name: str | None = None) -> str | None:
	"""Return another Clinical Note already linked to this Patient Visit, if any."""
	visit_name = (visit_name or "").strip()
	if not visit_name:
		return None

	params: list[str] = [visit_name, visit_name]
	exclude_sql = ""
	if exclude_name:
		exclude_sql = " AND name != %s"
		params.append(exclude_name)

	rows = frappe.db.sql(
		f"""
		SELECT name
		FROM `tabClinical Note`
		WHERE docstatus != 2
		  AND (
			(reference_doc = 'Patient Visit' AND reference_name = %s)
			OR (reference_doctype = 'Patient Visit' AND reference_document = %s)
		  )
		  {exclude_sql}
		LIMIT 1
		""",
		tuple(params),
	)
	return rows[0][0] if rows else None


def assert_one_clinical_note_per_outpatient_visit(doc) -> None:
	"""When the setting is on, block a second Clinical Note on the same OP visit.

	Applies only to outpatient (non-IOP) Patient Visits. IP admissions and IOP visits
	may still have multiple notes. Legacy imports/migrations are skipped.
	"""
	if _skip_one_note_per_op_visit_guard(doc):
		return
	if not one_clinical_note_per_outpatient_visit_enabled():
		return

	ref_dt, ref_dn = clinical_note_care_reference(doc)
	if ref_dt != "Patient Visit" or not ref_dn:
		return

	from healthcare.api.care_episode import patient_visit_type_info

	if patient_visit_type_info(ref_dn).get("is_iop_visit"):
		return

	existing = _existing_op_visit_clinical_note(
		ref_dn, exclude_name=None if doc.is_new() else doc.name
	)
	if not existing:
		return

	frappe.throw(
		_(
			"This outpatient visit already has Clinical Note {0}. "
			"Only one note is allowed per outpatient visit "
			"(Healthcare Settings → One Clinical Note Per Outpatient Visit)."
		).format(existing),
		title=_("Note already exists"),
	)


def assert_not_on_daily_auto_visit(doc) -> None:
	"""A daily auto visit is a charge, so no new note is written on it. Imports are skipped."""
	if not doc.is_new() or _skip_one_note_per_op_visit_guard(doc):
		return

	from healthcare.api.daily_patient_visit import DAILY_AUTO_VISIT_DOCTYPE, is_daily_auto_visit

	for type_field, name_field in (
		("reference_doctype", "reference_document"),
		("reference_doc", "reference_name"),
	):
		ref_dt = _clinical_note_field(doc, type_field)
		ref_dn = _clinical_note_field(doc, name_field)
		blocked = ref_dt == DAILY_AUTO_VISIT_DOCTYPE
		if ref_dt == "Patient Visit" and ref_dn:
			visit = frappe.db.get_value(
				"Patient Visit", ref_dn, ["visit_type", "old_visit_type_"], as_dict=True
			)
			blocked = bool(visit) and is_daily_auto_visit(visit)
		if blocked:
			frappe.throw(
				_("This is a daily charge, not a visit. Please select a patient visit first."),
				title=_("Daily Auto Visit"),
			)


class ClinicalNote(Document):
	def before_insert(self):
		assign_clinical_note_trans_no(self)
		fill_patient_from_inpatient_admission(self)

	def before_save(self):
		fill_branch_from_care_context(self)

	def validate(self):
		fill_patient_from_inpatient_admission(self)
		assert_not_on_daily_auto_visit(self)
		assert_one_clinical_note_per_outpatient_visit(self)

		if self.is_new():
			return

		if frappe.db.get_value(self.doctype, self.name, "note_locked"):
			frappe.throw(
				_("This clinical note is locked and cannot be edited."),
				title=_("Note Locked"),
			)

	def on_trash(self):
		if self.note_locked:
			frappe.throw(
				_("This clinical note is locked and cannot be deleted."),
				title=_("Note Locked"),
			)


@frappe.whitelist()
def lock_clinical_note(name):
	"""Permanently lock a Doctor Progress Note so it can no longer be edited."""
	if not user_can_lock_clinical_note():
		frappe.throw(_("You are not permitted to lock clinical notes."), frappe.PermissionError)

	doc = frappe.get_doc("Clinical Note", name)

	if not is_doctor_progress_note(doc):
		frappe.throw(_("Only Doctor Progress Notes can be locked."))

	if doc.note_locked:
		frappe.throw(_("This note is already locked."))

	frappe.db.set_value(
		"Clinical Note",
		name,
		{
			"note_locked": 1,
			"locked_by": frappe.session.user,
			"locked_on": now_datetime(),
		},
		update_modified=False,
	)

	return {"note_locked": 1, "locked_by": frappe.session.user, "locked_on": now_datetime()}
