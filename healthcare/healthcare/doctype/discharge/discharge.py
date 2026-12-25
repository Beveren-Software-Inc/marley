# Copyright (c) 2025, earthians Health Informatics Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from healthcare.healthcare.doctype.nursing_task.nursing_task import NursingTask
from healthcare.healthcare.utils import validate_nursing_tasks
from healthcare.healthcare.doctype.inpatient_admission.inpatient_admission import (
	validate_inpatient_invoicing,
	validate_incompleted_service_requests,
	check_out_inpatient,
)


def _get_stopped_medication_entries_for_admission(admission: str) -> list[dict]:
	"""Return PMO child rows for this admission that have reason_stopped set."""
	if not admission:
		return []

	order_names = frappe.get_all(
		"Patient Medication Order",
		filters={"inpatient_record": admission, "docstatus": ["!=", 2]},
		pluck="name",
	)
	if not order_names:
		return []

	return frappe.get_all(
		"Inpatient Medication Order Entry",
		filters={
			"parent": ["in", order_names],
			"reason_stopped": ["!=", ""],
		},
		fields=[
			"name",
			"parent",
			"drug",
			"drug_name",
			"dosage",
			"instructions",
			"patient_frequency",
			"written_frequency",
			"date",
			"reason_stopped",
		],
		order_by="parent asc, idx asc",
	)


def get_stopped_medications_for_admission(admission: str) -> list[dict]:
	"""Structured stopped medications for portal discharge detail."""
	from healthcare.api.medicine_given import _format_discharge_prescription_entry

	rows = []
	for entry in _get_stopped_medication_entries_for_admission(admission):
		reason = (entry.get("reason_stopped") or "").strip()
		if not reason:
			continue
		formatted = _format_discharge_prescription_entry(entry)
		formatted["reason_stopped"] = reason
		rows.append(formatted)
	return rows


def get_discharge_stopped_medication_reasons_for_admission(admission: str) -> str:
	"""Build discharge stopped-medication text from PMO line items with reason_stopped."""
	lines = []
	for entry in _get_stopped_medication_entries_for_admission(admission):
		reason = (entry.get("reason_stopped") or "").strip()
		if not reason:
			continue
		drug = (entry.get("drug_name") or entry.get("drug") or _("Medication")).strip()
		order = entry.get("parent") or ""
		if order:
			lines.append(f"{order} — {drug}: {reason}")
		else:
			lines.append(f"{drug}: {reason}")

	return "\n".join(lines)


class Discharge(Document):
	def validate(self):
		if self.admission:
			self.discharge_medic_stopped_reason = get_discharge_stopped_medication_reasons_for_admission(
				self.admission
			)
			# Block a second (non-cancelled) Discharge for the same admission.
			existing_discharge = frappe.db.exists(
				"Discharge",
				{
					"admission": self.admission,
					"name": ["!=", self.name or ""],
					"docstatus": ["!=", 2],  # not cancelled
				},
			)
			if existing_discharge:
				frappe.throw(
					_("A Discharge already exists for this Inpatient Admission: {0}").format(
						frappe.get_desk_link("Discharge", existing_discharge)
					),
					title=_("Duplicate Discharge"),
				)

	def on_submit(self):
		"""Update Inpatient Admission status to Discharged when Discharge is submitted"""
		if self.admission:
			admission = frappe.get_doc("Inpatient Admission", self.admission)
			legacy_import = getattr(self.flags, "from_legacy_import", False)
			# Admission is already Discharged when the forced "Discharge Without Finance"
			# action freed the bed earlier: its pending orders / unbilled services /
			# nursing tasks were bypassed there, so do not block finance again here.
			already_discharged = (admission.status or "").strip() == "Discharged"

			if not legacy_import and not already_discharged:
				# Validate before discharge
				validate_nursing_tasks(admission)
				validate_inpatient_invoicing(admission)
				validate_incompleted_service_requests(admission)
			
			# Update Inpatient Admission
			admission.discharge_datetime = self.discharge_date or now_datetime()
			admission.status = "Discharged"
			admission.save(ignore_permissions=True)
			
			# Update Patient status
			frappe.db.set_value("Patient", admission.patient, "inpatient_status", "Discharged")
			
			# Update Patient Visit if exists
			if admission.discharge_encounter:
				frappe.db.set_value(
					"Patient Visit",
					admission.discharge_encounter,
					"inpatient_status",
					"Discharged"
				)
			
			# Check out from service unit
			if legacy_import:
				try:
					check_out_inpatient(admission)
				except Exception:
					pass
			else:
				check_out_inpatient(admission)

			# Create Patient Follow Up (IP) for CRM if Follow Up Date is set
			from healthcare.healthcare.doctype.patient_follow_up.patient_follow_up import (
				create_patient_follow_up_from_discharge,
			)
			create_patient_follow_up_from_discharge(self.admission, discharge_doc=self)

	def on_cancel(self):
		"""Revert Inpatient Admission status when Discharge is cancelled"""
		if self.admission:
			admission = frappe.get_doc("Inpatient Admission", self.admission)
			# Revert to previous status (usually "Discharge Scheduled" or "Admitted")
			if admission.status == "Discharged":
				# Check if there was a discharge scheduled status before
				admission.status = "Admitted"  # or get from history
				admission.discharge_datetime = None
				admission.save(ignore_permissions=True)
				
				frappe.db.set_value("Patient", admission.patient, "inpatient_status", "Admitted")


