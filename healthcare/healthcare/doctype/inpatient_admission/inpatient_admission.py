# -*- coding: utf-8 -*-
# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import json

import frappe
from frappe import _
from frappe.desk.reportview import get_match_cond
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import cint, cstr, get_datetime, get_link_to_form, getdate, now_datetime, today

from healthcare.api.utils.api_utility import (
	get_next_inpatient_case_number,
	get_next_transaction_number,
)
from healthcare.healthcare.doctype.nursing_task.nursing_task import NursingTask
from healthcare.healthcare.utils import validate_nursing_tasks


ACTIVE_ADMISSION_STATUSES = ("Admitted", "Admission Scheduled", "Discharge Scheduled")


def resolve_admission_datetime(
	admitted_datetime=None,
	admission_date=None,
	admission_time=None,
):
	"""Prefer admitted_datetime; fall back to Oracle import fields admission_date + admission_time."""
	if admitted_datetime:
		try:
			return get_datetime(admitted_datetime)
		except Exception:
			pass

	if admission_date:
		date_str = str(admission_date).strip()
		time_str = (admission_time or "").strip()
		if time_str:
			for candidate in (f"{date_str} {time_str}", f"{date_str}T{time_str}"):
				try:
					return get_datetime(candidate)
				except Exception:
					continue
		try:
			return get_datetime(date_str)
		except Exception:
			pass

	return None


class InpatientAdmission(Document):
	def after_insert(self):
		frappe.db.set_value("Patient", self.patient, "inpatient_record", self.name)
		frappe.db.set_value("Patient", self.patient, "inpatient_status", self.status)

		if self.admission_encounter:  # Update encounter
			frappe.db.set_value(
				"Patient Visit",
				self.admission_encounter,
				{"inpatient_record": self.name, "inpatient_status": self.status},
			)

			filters = {"order_group": self.admission_encounter, "docstatus": 1}
			medication_requests = frappe.get_all("Medication Request", filters, ["name"])
			service_requests = frappe.get_all("Service Request", filters, ["name"])

			for service_request in service_requests:
				frappe.db.set_value(
					"Service Request",
					service_request.name,
					{"inpatient_record": self.name, "inpatient_status": self.status},
				)

			for medication_request in medication_requests:
				frappe.db.set_value(
					"Medication Request",
					medication_request.name,
					{"inpatient_record": self.name, "inpatient_status": self.status},
				)

		if self.admission_nursing_checklist_template:
			NursingTask.create_nursing_tasks_from_template(
				template=self.admission_nursing_checklist_template,
				doc=self,
			)

	def validate(self):
		self.set_missing_practitioner_names()
		self.validate_dates()
		self.validate_already_scheduled_or_admitted()
		self.validate_bed_and_service_units()
		# Generate file number if this is the first encounter/inpatient record for the patient
		if self.patient and self.is_new():
			self.generate_file_number_for_patient()
		if self.status in ["Discharged", "Cancelled"]:
			# Only clear the pointer when it refers to this admission - saving an older
			# discharged stay must not unlink the patient's current active admission.
			current_admission = frappe.db.get_value("Patient", self.patient, "inpatient_record")
			if not current_admission or current_admission == self.name:
				frappe.db.set_value(
					"Patient", self.patient, {"inpatient_status": None, "inpatient_record": None}
				)

	def set_missing_practitioner_names(self):
		"""Fill doctor name fields that ``fetch_from`` left empty on legacy/imported rows.

		Those rows store only the Healthcare Practitioner id, which the UI would
		otherwise show as a number. When the master has a practitioner_name we copy
		it; unknown ids are left untouched so the UI keeps its id fallback.
		"""
		for practitioner_field, name_field in (
			("admission_by_doctor", "admission_doctor_name"),
			("psychologist_doctor", "psychologist_doctor_name"),
			("residents_doctor_no", "resident_doctor_name"),
		):
			if not self.meta.has_field(name_field):
				continue
			if cstr(self.get(name_field)).strip():
				continue
			practitioner = cstr(self.get(practitioner_field)).strip()
			if not practitioner:
				continue
			practitioner_name = frappe.db.get_value(
				"Healthcare Practitioner", practitioner, "practitioner_name"
			)
			if practitioner_name:
				self.set(name_field, practitioner_name)
	
	def generate_file_number_for_patient(self):
		"""Generate sequential file number if this is the first encounter/inpatient record"""
		if not self.patient:
			return
		
		# Check if patient has any existing encounters or inpatient records
		# For new documents, self.name doesn't exist yet, so we just check for any existing records
		filters_encounter = {"patient": self.patient, "docstatus": ["!=", 2]}
		filters_inpatient = {"patient": self.patient, "docstatus": ["!=", 2]}
		
		# If this is not a new document, exclude it from the check
		if not self.is_new() and self.name:
			filters_encounter["name"] = ["!=", self.name]
			filters_inpatient["name"] = ["!=", self.name]
		
		existing_encounters = frappe.db.exists("Patient Visit", filters_encounter)
		existing_inpatient = frappe.db.exists("Inpatient Admission", filters_inpatient)
		
		# If no existing encounters or inpatient records, this is the first time
		if not existing_encounters and not existing_inpatient:
			# Get patient document
			patient_doc = frappe.get_doc("Patient", self.patient)
			
			# Only generate file number if patient doesn't have one
			if not patient_doc.get("file_no"):
				# Get the next sequential file number
				file_number = self.get_next_file_number()
				
				# Update patient's file_no field
				frappe.db.set_value("Patient", self.patient, "file_no", file_number)
	
	def get_next_file_number(self):
		"""Delegate to the shared Patient File No generator for this branch."""
		from healthcare.api.patient import get_next_patient_file_no

		cost_center = self.get("cost_center")
		if not cost_center and self.patient:
			for fieldname in ("custom_cost_center", "cost_center", "custom_branch", "branch"):
				if frappe.db.has_column("Patient", fieldname):
					cost_center = frappe.db.get_value("Patient", self.patient, fieldname)
					if cost_center:
						break

		return get_next_patient_file_no(cost_center=cost_center)

	def validate_dates(self):
		if (getdate(self.expected_discharge) < getdate(self.scheduled_date)) or (
			getdate(self.discharge_ordered_date) < getdate(self.scheduled_date)
		):
			frappe.throw(_("Expected and Discharge dates cannot be less than Admission Schedule date"))

		for entry in self.inpatient_occupancies:
			if (
				entry.check_in
				and entry.check_out
				and get_datetime(entry.check_in) > get_datetime(entry.check_out)
			):
				frappe.throw(
					_("Row #{0}: Check Out datetime cannot be less than Check In datetime").format(entry.idx)
				)

	def validate_bed_and_service_units(self):
		"""If a bed is selected, it must belong to one of the chosen service units when units are set."""
		if not self.bed_no:
			return
		bed_meta = frappe.db.get_value(
			"Bed No", self.bed_no, ["service_unit", "occupancy_status"], as_dict=True
		)
		if not bed_meta:
			frappe.throw(_("Bed No {0} does not exist").format(self.bed_no))
		unit_rows = [r.service_unit for r in (self.service_unit or []) if getattr(r, "service_unit", None)]
		if unit_rows and bed_meta.service_unit and bed_meta.service_unit not in unit_rows:
			frappe.throw(
				_("Bed No {0} is linked to room {1}, which is not in the selected rooms.").format(
					frappe.bold(self.bed_no), frappe.bold(bed_meta.service_unit)
				)
			)

	def validate_already_scheduled_or_admitted(self):
		"""Block a *new* active admission when the patient already has one.

		Only a new record, or a record being moved into an active status, is checked.
		Editing a Discharged/Cancelled admission - or simply re-saving an admission
		that is already active - must never be blocked by another (newer) admission
		of the same patient.
		"""
		if self.status not in ACTIVE_ADMISSION_STATUSES:
			return

		if not self.is_new() and self.name:
			stored_status = frappe.db.get_value("Inpatient Admission", self.name, "status")
			if stored_status == self.status:
				return

		existing = frappe.get_all(
			"Inpatient Admission",
			filters={
				"patient": self.patient,
				"status": ["in", list(ACTIVE_ADMISSION_STATUSES)],
				"name": ["!=", self.name or ""],
			},
			fields=["name", "status"],
			limit=1,
		)
		if not existing:
			return

		row = existing[0]
		patient_label = (
			frappe.db.get_value("Patient", self.patient, "patient_name") or self.patient_name or self.patient
		)
		admission_link = frappe.get_desk_link(
			"Inpatient Admission", row.name, show_title_with_name=True
		)

		if row.status == "Discharge Scheduled":
			detail = _(
				"Discharge is already scheduled on {0}. Complete or cancel that discharge before admitting again."
			).format(admission_link)
		elif row.status == "Admission Scheduled":
			detail = _(
				"An admission is already scheduled ({0}). Open that record to admit the patient, or cancel it first."
			).format(admission_link)
		else:
			detail = _(
				"The patient is already admitted ({0}). Discharge them first before creating a new admission."
			).format(admission_link)

		frappe.throw(
			_("Cannot admit {0}. {1}").format(frappe.bold(patient_label), detail),
			title=_("Active Admission Exists"),
		)

	@frappe.whitelist()
	def admit(self, service_unit=None, check_in=None, expected_discharge=None, hospital_bed=None):
		if hospital_bed:
			self.bed_no = hospital_bed
		admit_patient(self, service_unit, check_in, expected_discharge)

	@frappe.whitelist()
	def discharge(self):
		discharge_patient(self)

	@frappe.whitelist()
	def transfer(self, service_unit, check_in, leave_from):
		if leave_from:
			patient_leave_service_unit(self, check_in, leave_from)
		if service_unit:
			transfer_patient(self, service_unit, check_in)


@frappe.whitelist()
def schedule_inpatient(args):
	# Handle both JSON string and dict (Frappe API handler may parse JSON automatically)
	if isinstance(args, str):
		admission_order = json.loads(args)  # admission order via Encounter
	else:
		admission_order = args  # Already a dict
	# Validate required fields
	if not admission_order or not admission_order.get("patient"):
		frappe.throw(_("Patient is required"))
	
	# If no admission_encounter, then medical_department and primary_practitioner are required
	if not admission_order.get("admission_encounter"):
		# if not admission_order.get("medical_department"):
		# 	frappe.throw(_("Medical Department is required when creating admission without a Patient Visit"))
		if not admission_order.get("primary_practitioner"):
			frappe.throw(_("Primary Practitioner is required when creating admission without a Patient Visit"))

	inpatient_record = frappe.new_doc("Inpatient Admission")

	# Admission order details (simple scalar fields)
	set_details_from_ip_order(inpatient_record, admission_order)

	# Relatives (child table) – optional payload from frontend
	relatives = admission_order.get("patient_relatives") or []
	if isinstance(relatives, list) and relatives:
		inpatient_record.set("patient_relatives", [])
		for row in relatives:
			child = inpatient_record.append("patient_relatives", {})
			# Map allowed fields from payload
			for key in ("relative_relation", "relative_name", "relative_id_num", "any_remarks"):
				if key in row:
					child.set(key, row.get(key))

	# Set admission doctor from primary practitioner
	if admission_order.get("primary_practitioner"):
		inpatient_record.admission_by_doctor = admission_order["primary_practitioner"]
		# Fetch practitioner name
		practitioner_name = frappe.db.get_value(
			"Healthcare Practitioner",
			admission_order["primary_practitioner"],
			"practitioner_name"
		)
		if practitioner_name:
			inpatient_record.admission_doctor_name = practitioner_name

	# Patient details
	patient = frappe.get_doc("Patient", admission_order["patient"])
	inpatient_record.patient = patient.name
	# Prefer case_no from the UI (user may override); otherwise auto-generate
	if not inpatient_record.case_no:
		inpatient_record.case_no = get_next_inpatient_case_number()
	inpatient_record.patient_name = patient.patient_name
	inpatient_record.gender = patient.sex
	inpatient_record.blood_group = patient.blood_group
	inpatient_record.dob = patient.dob
	inpatient_record.mobile = patient.mobile
	inpatient_record.email = patient.email
	inpatient_record.phone = patient.phone
	inpatient_record.scheduled_date = today()

	# Set encounter details (only if admission_encounter is provided)
	encounter = None
	if admission_order.get("admission_encounter"):
		try:
			encounter = frappe.get_doc("Patient Visit", admission_order["admission_encounter"])
			inpatient_record.admission_encounter = encounter.name
		except frappe.DoesNotExistError:
			# Patient Visit not found, continue without it
			encounter = None
	
	if encounter:
		if encounter.symptoms:  # Symptoms
			set_ip_child_records(inpatient_record, "chief_complaint", encounter.symptoms)

		diagnosis_rows = encounter.get("diagnosis") if encounter.meta.has_field("diagnosis") else []
		if diagnosis_rows:  # Diagnosis
			set_ip_child_records(inpatient_record, "diagnosis", diagnosis_rows)

		drug_rows = encounter.get("drug_prescription") if encounter.meta.has_field("drug_prescription") else []
		if drug_rows:  # Medication
			set_ip_child_records(inpatient_record, "drug_prescription", drug_rows)

		if encounter.lab_test_prescription:  # Lab Tests
			set_ip_child_records(inpatient_record, "lab_test_prescription", encounter.lab_test_prescription)

		if encounter.procedure_prescription:  # Procedure Prescription
			set_ip_child_records(
				inpatient_record, "procedure_prescription", encounter.procedure_prescription
			)

		if encounter.therapies:  # Therapies
			inpatient_record.therapy_plan = encounter.therapy_plan
			set_ip_child_records(inpatient_record, "therapies", encounter.therapies)

	inpatient_record.status = "Admission Scheduled"
	inpatient_record.save(ignore_permissions=True)

	# Return created admission name for API consumers (frontend expects a name)
	return {"name": inpatient_record.name}


@frappe.whitelist()
def schedule_discharge(args):
	# Handle both dict and JSON string
	if isinstance(args, str):
		discharge_order = json.loads(args)
	elif isinstance(args, dict) and "args" in args:
		# Handle case where args is wrapped in another dict
		discharge_order = args["args"]
	else:
		discharge_order = args
	
	# Get inpatient_record_id from the discharge_order if provided, otherwise from patient
	if "inpatient_record" in discharge_order:
		inpatient_record_id = discharge_order["inpatient_record"]
	else:
		inpatient_record_id = frappe.db.get_value(
			"Patient", discharge_order["patient"], "inpatient_record"
		)

	if inpatient_record_id:
		inpatient_record = frappe.get_doc("Inpatient Admission", inpatient_record_id)
		
		# Don't check out yet - that happens on actual discharge
		# check_out_inpatient(inpatient_record)  # Commented out - only check out on actual discharge
		
		set_details_from_ip_order(inpatient_record, discharge_order)
		inpatient_record.status = "Discharge Scheduled"
		inpatient_record.save(ignore_permissions=True)

		frappe.db.set_value(
			"Patient", discharge_order["patient"], "inpatient_status", inpatient_record.status
		)
		if inpatient_record.discharge_encounter:
			frappe.db.set_value(
				"Patient Visit",
				inpatient_record.discharge_encounter,
				"inpatient_status",
				inpatient_record.status,
			)

		if inpatient_record.discharge_nursing_checklist_template:
			NursingTask.create_nursing_tasks_from_template(
				inpatient_record.discharge_nursing_checklist_template,
				inpatient_record,
				start_time=now_datetime(),
			)
		
		return inpatient_record


def set_details_from_ip_order(inpatient_record, ip_order):
	for key in ip_order:
		# Skip empty strings for optional fields like admission_encounter
		if key == "admission_encounter" and not ip_order[key]:
			continue
		# Child table patient_relatives is handled explicitly in schedule_inpatient
		if key == "patient_relatives":
			continue
		inpatient_record.set(key, ip_order[key])


def set_ip_child_records(inpatient_record, inpatient_record_child, encounter_child):
	for item in encounter_child:
		table = inpatient_record.append(inpatient_record_child)
		for df in table.meta.get("fields"):
			table.set(df.fieldname, item.get(df.fieldname))


def _resolve_bed_no_name(bed_name):
	"""Resolve a Bed No document name from Link value or bed_no field."""
	bed_name = cstr(bed_name).strip()
	if not bed_name:
		return None
	if frappe.db.exists("Bed No", bed_name):
		return bed_name
	# Fallback: UI / imports sometimes pass the bed_no field instead of the doc name
	matched = frappe.db.get_value("Bed No", {"bed_no": bed_name}, "name")
	return matched or None


def vacate_hospital_bed(bed_name):
	"""Set Bed No occupancy to Vacant (kept name for existing callers)."""
	resolved = _resolve_bed_no_name(bed_name)
	if resolved:
		frappe.db.set_value("Bed No", resolved, "occupancy_status", "Vacant")


def occupy_hospital_bed(bed_name):
	"""Set Bed No occupancy to Occupied (kept name for existing callers)."""
	resolved = _resolve_bed_no_name(bed_name)
	if resolved:
		frappe.db.set_value("Bed No", resolved, "occupancy_status", "Occupied")


def validate_hospital_bed_for_admission(bed_name):
	"""Validate Bed No is vacant before admission (kept name for existing callers)."""
	resolved = _resolve_bed_no_name(bed_name)
	if not bed_name:
		return
	if not resolved:
		frappe.throw(_("Bed No {0} does not exist").format(bed_name))
	row = frappe.db.get_value("Bed No", resolved, ["occupancy_status"], as_dict=True)
	if row and row.occupancy_status == "Occupied":
		frappe.throw(_("Bed No {0} is already occupied.").format(resolved))


def check_out_inpatient(inpatient_record):
	if inpatient_record.inpatient_occupancies:
		for inpatient_occupancy in inpatient_record.inpatient_occupancies:
			if inpatient_occupancy.left != 1:
				inpatient_occupancy.left = True
				inpatient_occupancy.check_out = now_datetime()
				if inpatient_occupancy.service_unit:
					frappe.db.set_value(
						"Healthcare Service Unit",
						inpatient_occupancy.service_unit,
						"occupancy_status",
						"Vacant",
					)
	vacate_hospital_bed(getattr(inpatient_record, "bed_no", None))


def discharge_patient(inpatient_record):
	validate_nursing_tasks(inpatient_record)

	validate_inpatient_invoicing(inpatient_record)

	validate_incompleted_service_requests(inpatient_record)

	check_out_inpatient(inpatient_record)

	inpatient_record.discharge_datetime = now_datetime()
	inpatient_record.status = "Discharged"

	inpatient_record.save(ignore_permissions=True)


def validate_inpatient_invoicing(inpatient_record):
	if frappe.db.get_single_value("Healthcare Settings", "allow_discharge_despite_unbilled_services"):
		return

	pending_invoices = get_pending_invoices(inpatient_record)

	if pending_invoices:
		message = _("Cannot mark Inpatient Admission as Discharged since there are unbilled services. ")

		formatted_doc_rows = ""

		for doctype, docnames in pending_invoices.items():
			formatted_doc_rows += """
				<td>{0}</td>
				<td>{1}</td>
			</tr>""".format(
				doctype, docnames
			)

		message += """
			<table class='table'>
				<thead>
					<th>{0}</th>
					<th>{1}</th>
				</thead>
				{2}
			</table>
		""".format(
			_("Healthcare Service"), _("Documents"), formatted_doc_rows
		)

		frappe.throw(message, title=_("Unbilled Services"), is_minimizable=True, wide=True)


def get_pending_invoices(inpatient_record):
	pending_invoices = {}
	if inpatient_record.inpatient_occupancies:
		service_unit_names = False
		for inpatient_occupancy in inpatient_record.inpatient_occupancies:
			if not inpatient_occupancy.invoiced:
				if is_service_unit_billable(inpatient_occupancy.service_unit):
					if service_unit_names:
						service_unit_names += ", " + inpatient_occupancy.service_unit
					else:
						service_unit_names = inpatient_occupancy.service_unit
		if service_unit_names:
			pending_invoices["Inpatient Occupancy"] = service_unit_names

	docs = ["Patient Appointment", "Patient Visit", "Lab Test", "Clinical Procedure"]

	for doc in docs:
		doc_name_list = get_unbilled_inpatient_docs(doc, inpatient_record)
		if doc_name_list:
			pending_invoices = get_pending_doc(doc, doc_name_list, pending_invoices)

	return pending_invoices


def get_pending_doc(doc, doc_name_list, pending_invoices):
	if doc_name_list:
		doc_ids = False
		for doc_name in doc_name_list:
			doc_link = get_link_to_form(doc, doc_name.name)
			if doc_ids:
				doc_ids += ", " + doc_link
			else:
				doc_ids = doc_link
		if doc_ids:
			pending_invoices[doc] = doc_ids

	return pending_invoices


def get_unbilled_inpatient_docs(doc, inpatient_record):
	filters = {
		"patient": inpatient_record.patient,
		"inpatient_record": inpatient_record.name,
		"docstatus": 1,
	}
	if doc in ["Service Request", "Medication Request"]:
		filters.update(
			{
				"billing_status": "Pending",
			}
		)
	else:
		if doc == "Patient Visit":
			filters.update(
				{
					"appointment": "",
				}
			)
		else:
			del filters["docstatus"]
		filters.update(
			{
				"invoiced": 0,
			}
		)
	if doc in ["Lab Test", "Clinical Procedure"]:
		filters.update(
			{
				"service_request": "",
			}
		)

	return frappe.db.get_list(
		doc,
		filters={
			"patient": inpatient_record.patient,
			"inpatient_record": inpatient_record.name,
			"docstatus": 1,
			"invoiced": 0,
		},
	)


def _collect_admission_service_units(inpatient_record, legacy_service_unit=None):
	"""Service units from the multiselect child table, plus the bed's unit and optional legacy link."""
	units = []
	for row in inpatient_record.get("service_unit") or []:
		su = getattr(row, "service_unit", None)
		if su and su not in units:
			units.append(su)
	if getattr(inpatient_record, "bed_no", None):
		bed_su = frappe.db.get_value("Bed No", inpatient_record.bed_no, "service_unit")
		if bed_su and bed_su not in units:
			units.append(bed_su)
	if legacy_service_unit and legacy_service_unit not in units:
		units.append(legacy_service_unit)
	return units


def admit_patient(inpatient_record, service_unit, check_in, expected_discharge=None):
	validate_nursing_tasks(inpatient_record)

	if getattr(inpatient_record, "bed_no", None):
		resolved_bed = _resolve_bed_no_name(inpatient_record.bed_no)
		if resolved_bed:
			inpatient_record.bed_no = resolved_bed
		validate_hospital_bed_for_admission(inpatient_record.bed_no)

	service_units = _collect_admission_service_units(inpatient_record, legacy_service_unit=service_unit)

	inpatient_record.admitted_datetime = check_in
	inpatient_record.status = "Admitted"
	inpatient_record.expected_discharge = expected_discharge

	for su in service_units:
		cc = frappe.db.get_value("Healthcare Service Unit", su, "cost_center")
		if cc:
			inpatient_record.cost_center = cc
			break

	inpatient_record.set("inpatient_occupancies", [])
	for su in service_units:
		row = inpatient_record.append("inpatient_occupancies", {})
		row.service_unit = su
		row.check_in = check_in

	inpatient_record.save(ignore_permissions=True)

	for su in service_units:
		frappe.db.set_value("Healthcare Service Unit", su, "occupancy_status", "Occupied")
	if getattr(inpatient_record, "bed_no", None):
		occupy_hospital_bed(inpatient_record.bed_no)

	frappe.db.set_value(
		"Patient",
		inpatient_record.patient,
		{"inpatient_status": "Admitted", "inpatient_record": inpatient_record.name},
	)
	_create_completed_visit_and_progress_note_on_admit(inpatient_record)


def _admission_auto_visit_practitioner(inpatient_record):
	return (
		inpatient_record.get("admission_by_doctor")
		or inpatient_record.get("primary_practitioner")
		or inpatient_record.get("admission_practitioner")
		or None
	)


def _admission_auto_visit_type():
	for name in ("New Visit", "Follow Up"):
		if frappe.db.exists("Patient Visit Type", name):
			return name
	row = frappe.get_all("Patient Visit Type", pluck="name", limit=1)
	return row[0] if row else None


def _create_completed_visit_and_progress_note_on_admit(inpatient_record):
	"""On admit (not schedule): completed OP visit on admission date + Patient Progress Note."""
	if not inpatient_record or not inpatient_record.patient or not inpatient_record.name:
		return

	try:
		existing = frappe.db.get_value(
			"Patient Visit",
			{"ip_admission_no": inpatient_record.name, "docstatus": ["<", 2]},
			"name",
		)
		visit_name = existing
		if not visit_name:
			practitioner = _admission_auto_visit_practitioner(inpatient_record)
			if not practitioner:
				from healthcare.utils import get_current_user_practitioner

				practitioner = get_current_user_practitioner()
			if not practitioner:
				frappe.log_error(
					title="Admit auto patient visit skipped",
					message=(
						f"Admission {inpatient_record.name}: no admission doctor and "
						f"no Healthcare Practitioner for user {frappe.session.user}."
					),
				)
				return

			visit_type = _admission_auto_visit_type()
			if not visit_type:
				frappe.log_error(
					title="Admit auto patient visit skipped",
					message=f"Admission {inpatient_record.name}: no Patient Visit Type found.",
				)
				return

			admit_dt = inpatient_record.get("admitted_datetime")
			encounter_date = (
				inpatient_record.get("admission_date")
				or (getdate(admit_dt) if admit_dt else None)
				or getdate()
			)
			if admit_dt:
				encounter_time = get_datetime(admit_dt).strftime("%H:%M:%S")
			elif inpatient_record.get("admission_time"):
				encounter_time = str(inpatient_record.admission_time)
			else:
				encounter_time = now_datetime().strftime("%H:%M:%S")

			from healthcare.api.utils.api_utility import get_next_transaction_number

			visit = frappe.get_doc(
				{
					"doctype": "Patient Visit",
					"patient": inpatient_record.patient,
					"case_no": get_next_transaction_number("Patient Visit", fieldname="case_no"),
					"practitioner": practitioner,
					"encounter_date": encounter_date,
					"encounter_time": encounter_time,
					"visit_type": visit_type,
					"status": "Completed",
					"ip_admission_no": inpatient_record.name,
					"cost_center": inpatient_record.get("cost_center"),
					"company": inpatient_record.get("company"),
					"visit_owner": frappe.session.user,
				}
			)
			visit.flags.from_inpatient_admit = True
			visit.flags.ignore_visit_charge = True
			visit.insert(ignore_permissions=True)
			visit_name = visit.name

		if not visit_name:
			return

		note_exists = frappe.db.exists(
			"Clinical Note",
			{
				"reference_doctype": "Patient Visit",
				"reference_document": visit_name,
				"clinical_note_type": "Doctor Progress Note",
				"docstatus": ["<", 2],
			},
		)
		if note_exists:
			return

		visit_row = frappe.db.get_value(
			"Patient Visit",
			visit_name,
			["practitioner", "encounter_date", "cost_center", "patient"],
			as_dict=True,
		)
		from healthcare.api.clinical_note import _get_or_create_clinical_note_type, _resolve_clinical_note_medical_role
		from healthcare.healthcare.doctype.clinical_note.clinical_note import (
			assign_clinical_note_trans_no,
			fill_patient_from_inpatient_admission,
		)

		note_type = _get_or_create_clinical_note_type("Doctor Progress Note")
		practitioner = (visit_row or {}).get("practitioner") or _admission_auto_visit_practitioner(
			inpatient_record
		)
		note = frappe.get_doc(
			{
				"doctype": "Clinical Note",
				"patient": inpatient_record.patient,
				"clinical_note_type": note_type,
				"medical_role": _resolve_clinical_note_medical_role({"practitioner": practitioner}),
				"practitioner": practitioner,
				"posting_date": (visit_row or {}).get("encounter_date") or getdate(),
				"note": _(
					"Automatically created on inpatient admission {0}."
				).format(inpatient_record.name),
				"reference_doctype": "Patient Visit",
				"reference_document": visit_name,
				"inpatient_admission": inpatient_record.name,
				"cost_center": (visit_row or {}).get("cost_center")
				or inpatient_record.get("cost_center"),
				"user": frappe.session.user,
				"username": frappe.db.get_value("User", frappe.session.user, "full_name")
				or frappe.session.user,
			}
		)
		fill_patient_from_inpatient_admission(note)
		assign_clinical_note_trans_no(note)
		note.insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(
			title="Admit auto visit / progress note failed",
			message=frappe.get_traceback(),
		)


def transfer_patient(inpatient_record, service_unit, check_in):
	item_line = inpatient_record.append("inpatient_occupancies", {})
	item_line.service_unit = service_unit
	item_line.check_in = check_in

	inpatient_record.save(ignore_permissions=True)

	frappe.db.set_value("Healthcare Service Unit", service_unit, "occupancy_status", "Occupied")


def patient_leave_service_unit(inpatient_record, check_out, leave_from):
	if inpatient_record.inpatient_occupancies:
		for inpatient_occupancy in inpatient_record.inpatient_occupancies:
			if inpatient_occupancy.left != 1 and inpatient_occupancy.service_unit == leave_from:
				inpatient_occupancy.left = True
				inpatient_occupancy.check_out = check_out
				frappe.db.set_value(
					"Healthcare Service Unit", inpatient_occupancy.service_unit, "occupancy_status", "Vacant"
				)
	inpatient_record.save(ignore_permissions=True)


def _get_current_occupancy_service_unit(inpatient_record):
	"""Return the first non-left service unit (current bed), if any."""
	if not inpatient_record.inpatient_occupancies:
		return None
	for occ in inpatient_record.inpatient_occupancies:
		if occ.left != 1 and occ.service_unit:
			return occ.service_unit
	return None


@frappe.whitelist()
def transfer_to_another_cost_center(
	inpatient_admission,
	to_cost_center,
	to_service_unit=None,
	reason=None,
	transfer_datetime=None,
):
    
	"""
	Transfer an inpatient admission from current cost center (hospital) to another.
	Creates a Transfer Admission Event for audit trail, checks out from current bed,
	updates admission cost_center, and optionally checks in to a bed in the new cost center.

	When Healthcare Settings → Close All Cost Before Patient Transfer is enabled,
	pending sales orders on this admission are invoiced first (one invoice per branch).
	"""
	inpatient_record = frappe.get_doc("Inpatient Admission", inpatient_admission)
	if inpatient_record.status != "Admitted":
		frappe.throw(
			_("Only Admitted patients can be transferred to another cost center. Current status: {0}").format(
				inpatient_record.status
			)
		)

	company = inpatient_record.company
	# Resolve current cost center from admission or from current bed
	from_cost_center = inpatient_record.cost_center
	from_service_unit = _get_current_occupancy_service_unit(inpatient_record)
	if not from_cost_center and from_service_unit:
		from_cost_center = frappe.db.get_value("Healthcare Service Unit", from_service_unit, "cost_center")
	if not from_cost_center:
		frappe.throw(_("Current cost center could not be determined for this admission."))

	to_cost_center = to_cost_center.strip()
	if to_cost_center == from_cost_center:
		frappe.throw(_("Target cost center must be different from current cost center."))

	if not frappe.db.exists("Cost Center", to_cost_center):
		frappe.throw(_("Cost Center {0} not found.").format(to_cost_center))
	if frappe.db.has_column("Cost Center", "custom_is_hospital"):
		if not cint(frappe.db.get_value("Cost Center", to_cost_center, "custom_is_hospital")):
			frappe.throw(
				_("Target branch {0} is not a hospital. Only hospital branches can be used for internal transfer.").format(
					to_cost_center
				)
			)

	# Validate to_cost_center belongs to same company
	cc_company = frappe.db.get_value("Cost Center", to_cost_center, "company")
	if cc_company and cc_company != company:
		frappe.throw(
			_("Cost Center {0} belongs to company {1}. Admission is under {2}.").format(
				to_cost_center, cc_company, company
			)
		)

	# If target bed provided, validate it is vacant/inpatient, and branch-matched when linked.
	# Service units with no cost center are branch-agnostic and may be used for any transfer.
	if to_service_unit:
		su_cost_center = (frappe.db.get_value("Healthcare Service Unit", to_service_unit, "cost_center") or "").strip()
		if su_cost_center and su_cost_center != to_cost_center:
			frappe.throw(
				_("Service Unit {0} is linked to branch {1}, not {2}.").format(
					to_service_unit, su_cost_center, to_cost_center
				)
			)
		occupancy_status = frappe.db.get_value("Healthcare Service Unit", to_service_unit, "occupancy_status")
		if occupancy_status == "Occupied":
			frappe.throw(_("Service Unit {0} is already occupied.").format(to_service_unit))
		inpatient_occupancy = frappe.db.get_value(
			"Healthcare Service Unit", to_service_unit, "inpatient_occupancy"
		)
		if not inpatient_occupancy:
			frappe.throw(_("Service Unit {0} is not an inpatient unit.").format(to_service_unit))

	transfer_dt = get_datetime(transfer_datetime) if transfer_datetime else now_datetime()

	from healthcare.api.sales_order import close_pending_costs_for_admission

	billing_result = close_pending_costs_for_admission(inpatient_admission)

	# 1) Check out from current bed(s) – leave all current occupancies
	if inpatient_record.inpatient_occupancies:
		for occ in inpatient_record.inpatient_occupancies:
			if occ.left != 1 and occ.service_unit:
				occ.left = True
				occ.check_out = transfer_dt
				frappe.db.set_value(
					"Healthcare Service Unit", occ.service_unit, "occupancy_status", "Vacant"
				)
	bed_before = getattr(inpatient_record, "bed_no", None)
	vacate_hospital_bed(bed_before)
	if bed_before:
		inpatient_record.bed_no = None

	# 2) Update admission cost center
	inpatient_record.cost_center = to_cost_center
	inpatient_record.save(ignore_permissions=True)

	# 3) If target service unit provided, check in there
	if to_service_unit:
		transfer_patient(inpatient_record, to_service_unit, transfer_dt)
	trans_no = get_next_transaction_number("Transfer Admission Event", fieldname='transfer_num')
	# 4) Create audit trail
	event = frappe.get_doc(
		{
			"doctype": "Transfer Admission Event",
			"inpatient_admission": inpatient_admission,
			"transfer_num": trans_no,
			"patient": inpatient_record.patient,
			"patient_name": inpatient_record.patient_name,
			"transfer_datetime": transfer_dt,
			"from_cost_center": from_cost_center,
			"to_cost_center": to_cost_center,
			"from_service_unit": from_service_unit or None,
			"to_service_unit": to_service_unit or None,
			"transferred_by": frappe.session.user,
			"reason": reason or None,
			"company": company,
		}
	)
	event.insert(ignore_permissions=True)

	frappe.db.commit()
	return {
		"transfer_admission_event": event.name,
		"inpatient_admission": inpatient_admission,
		"cost_center": to_cost_center,
		"to_service_unit": to_service_unit,
		"billing": billing_result,
	}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_leave_from(doctype, txt, searchfield, start, page_len, filters):
	docname = filters["docname"]

	query = """select io.service_unit
		from `tabInpatient Occupancy` io, `tabInpatient Admission` ir
		where io.parent = '{docname}' and io.parentfield = 'inpatient_occupancies'
		and io.left!=1 and io.parent = ir.name"""

	return frappe.db.sql(
		query.format(
			**{"docname": docname, "searchfield": searchfield, "mcond": get_match_cond(doctype)}
		),
		{"txt": "%%%s%%" % txt, "_txt": txt.replace("%", ""), "start": start, "page_len": page_len},
	)


def is_service_unit_billable(service_unit):
	service_unit_doc = frappe.qb.DocType("Healthcare Service Unit")
	service_unit_type = frappe.qb.DocType("Healthcare Service Unit Type")
	result = (
		frappe.qb.from_(service_unit_doc)
		.left_join(service_unit_type)
		.on(service_unit_doc.service_unit_type == service_unit_type.name)
		.select(service_unit_type.is_billable)
		.where(service_unit_doc.name == service_unit)
	).run(as_dict=1)
	return result[0].get("is_billable", 0)


@frappe.whitelist()
def set_ip_order_cancelled(inpatient_record, reason, encounter=None):
	inpatient_record = frappe.get_doc("Inpatient Admission", inpatient_record)
	if inpatient_record.status == "Admission Scheduled":
		inpatient_record.status = "Cancelled"
		inpatient_record.save(ignore_permissions=True)
		# F028: there is no reason_for_cancellation field on the doctype, so the reason
		# was previously written to a virtual attribute and silently dropped. Persist it
		# as a timeline comment instead (audited, visible on the record).
		if reason:
			inpatient_record.add_comment(
				"Comment", frappe._("Admission cancelled. Reason: {0}").format(reason)
			)
		encounter_name = encounter if encounter else inpatient_record.admission_encounter
		if encounter_name:
			frappe.db.set_value(
				"Patient Visit", encounter_name, {"inpatient_status": None, "inpatient_record": None}
			)


@frappe.whitelist()
def check_and_generate_file_number(patient):
	"""
	Check if this is the first encounter or inpatient record for the patient.
	If yes, generate file number (patient name) and update patient's file_no field.
	Returns the file_number (patient name).
	"""
	if not patient:
		return {"file_number": None}
	
	# Check if patient has any existing encounters or inpatient records
	existing_encounters = frappe.db.exists("Patient Visit", {"patient": patient, "docstatus": ["!=", 2]})
	existing_inpatient = frappe.db.exists("Inpatient Admission", {"patient": patient, "docstatus": ["!=", 2]})
	
	# If no existing encounters or inpatient records, this is the first time
	if not existing_encounters and not existing_inpatient:
		# Get patient document
		patient_doc = frappe.get_doc("Patient", patient)
		
		# File number is the patient's name (which is auto-generated)
		file_number = patient_doc.name
		
		# Update patient's file_no field if it's empty
		if not patient_doc.get("file_no"):
			frappe.db.set_value("Patient", patient, "file_no", file_number)
		
		return {"file_number": file_number}
	else:
		# Patient already has encounters or inpatient records, return existing file number
		patient_doc = frappe.get_doc("Patient", patient)
		return {"file_number": patient_doc.name}


def get_incomplete_service_requests(inpatient_record):
	"""Names of this admission's submitted Service Requests that are not completed yet."""
	filters = {
		"patient": inpatient_record.patient,
		"inpatient_record": inpatient_record.name,
		"docstatus": 1,
		"status": ["not in", ["completed-Request Status"]],
	}

	return frappe.db.get_list("Service Request", filters=filters, pluck="name")


def validate_incompleted_service_requests(inpatient_record):
	service_requests = get_incomplete_service_requests(inpatient_record)
	if service_requests and len(service_requests) > 0:
		service_requests = [
			get_link_to_form("Service Request", service_request) for service_request in service_requests
		]
		message = _("There are Orders yet to be carried out<br> {0}")

		frappe.throw(message.format(", ".join(service_requests)))


@frappe.whitelist()
def create_discharge_from_inpatient_admission(source_name, target_doc=None, ignore_permissions=False):
	"""Create Discharge document from Inpatient Admission"""
 
	def set_missing_values(source, target):
		target.admission = source.name
		target.discharge_date = now_datetime()
		# Copy discharge-related fields from Inpatient Admission if available
		if source.meta.has_field("discharge_instructions") and source.discharge_instructions:
			target.discharge_instructions = source.discharge_instructions
		if source.meta.has_field("discharge_note") and source.discharge_note:
			target.discharge_diagnosis = source.discharge_note
		if source.meta.has_field("followup_date") and source.followup_date:
			target.next_appointment_date = source.followup_date
		# Discharged By should be a User, not a Healthcare Practitioner.
		# Default to the current session user if not already set.
		if not getattr(target, "discharged_by_user", None):
			target.discharged_by_user = frappe.session.user
		# Copy history form details template and attributes when present on admission
		if source.meta.has_field("history_form_details_template") and source.get("history_form_details_template"):
			target.history_form_details_template = source.history_form_details_template
		if source.meta.has_field("history_attributes") and source.get("history_attributes"):
			for attr in source.history_attributes:
				target_row = target.append("history_details")
				target_row.attribute = attr.attribute
				target_row.description_on_admission = attr.description_on_admission or ""
				target_row.description_on_discharge = ""

		from healthcare.healthcare.doctype.discharge.discharge import (
			get_discharge_stopped_medication_reasons_for_admission,
		)

		target.discharge_medic_stopped_reason = get_discharge_stopped_medication_reasons_for_admission(
			source.name
		)

		nursing_tpl = (
			getattr(source, "discharge_nursing_checklist_template", None)
			if source.meta.has_field("discharge_nursing_checklist_template")
			else None
		) or "Default Nursing Discharge Checklist"
		if not getattr(target, "nurse_discharge_template", None):
			target.nurse_discharge_template = nursing_tpl
		if not target.get("nursing_checklist"):
			from healthcare.api.nursing_checklist_import import apply_nursing_template_to_discharge

			apply_nursing_template_to_discharge(target, nursing_tpl)

	doc = get_mapped_doc(
		"Inpatient Admission",
		source_name,
		{
			"Inpatient Admission": {
				"doctype": "Discharge",
				"field_map": {
					"patient": "file_no",
					"patient_name": "patient_name",
					"trans_no":"trans_no"
				},
			}
		},
		target_doc,
		set_missing_values,
		ignore_permissions=ignore_permissions,
	)

	return doc
