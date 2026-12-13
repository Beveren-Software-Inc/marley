# -*- coding: utf-8 -*-
# Copyright (c) 2015, ESS LLP and contributors
# For license information, please see license.txt


import dateutil

import frappe
from frappe import _
from frappe.contacts.address_and_contact import load_address_and_contact
from frappe.contacts.doctype.contact.contact import get_default_contact
from frappe.model.document import Document
from frappe.model.naming import set_name_by_naming_series, set_name_from_naming_options
from frappe.utils import cint, cstr, getdate
from frappe.utils.nestedset import get_root_of

from erpnext import get_default_currency
from erpnext.accounts.party import get_dashboard_info
from erpnext.selling.doctype.customer.customer import make_address
from frappe.utils import validate_email_address

from healthcare.healthcare.doctype.healthcare_settings.healthcare_settings import (
	get_income_account,
	get_receivable_account,
	send_registration_sms,
)


class Patient(Document):
	def onload(self):
		"""Load address and contacts in `__onload`"""
		load_address_and_contact(self)
		self.load_dashboard_info()

	def validate(self):
		# self.set_full_name()
		self.flags.is_new_doc = self.is_new()
		self.flags.existing_customer = self.is_new() and bool(self.customer)
		self._sync_primary_insurance_from_coverages()

		if not getattr(self.flags, "from_legacy_import", False):
			from healthcare.healthcare.doctype.patient.patient_duplicate import throw_if_duplicate_patient

			throw_if_duplicate_patient(
				self.patient_name,
				mobile=self.mobile,
				phone=self.phone,
				exclude_name=self.name,
			)

	def before_insert(self):
		self.set_missing_customer_details()
		# Reception flow: new patients get their file no automatically.
		if not self.get("file_no"):
			try:
				from healthcare.api.patient import get_next_patient_file_no

				cost_center = ""
				for fieldname in ("custom_cost_center", "cost_center", "custom_branch", "branch"):
					if self.meta.has_field(fieldname) and self.get(fieldname):
						cost_center = self.get(fieldname)
						break

				self.file_no = get_next_patient_file_no(cost_center=cost_center)
			except Exception:
				frappe.log_error(
					message=frappe.get_traceback(), title="Auto file_no assignment failed"
				)

	def after_insert(self):
		if frappe.db.get_single_value("Healthcare Settings", "collect_registration_fee"):
			frappe.db.set_value("Patient", self.name, "status", "Disabled")
		else:
			send_registration_sms(self)
		self.reload()

	def on_update(self):
		self._activate_insurance_register()

		if frappe.db.get_single_value("Healthcare Settings", "link_customer_to_patient"):
			if self.customer:
				if self.flags.existing_customer or frappe.db.exists(
					{"doctype": "Patient", "name": ["!=", self.name], "customer": self.customer}
				):
					self.update_patient_based_on_existing_customer()
				elif self._should_sync_linked_customer():
					# Run after commit so Patient row locks are released before
					# Customer/global_search work (avoids lock wait timeouts).
					frappe.db.after_commit.add(
						lambda name=self.name: _sync_linked_customer_after_commit(name)
					)

			else:
				frappe.db.after_commit.add(
					lambda name=self.name: _ensure_patient_customer_after_commit(name)
				)

		# self.set_contact()  # add or update contact

		if self.flags.is_new_doc and self.get("address_line1"):
			make_address(self)

		# if not self.user_id and self.email and self.invite_user:
		# 	self.create_website_user()

	def _activate_insurance_register(self):
		"""When insurance_register is set on a patient, mark that register as Active."""
		reg = self.get("insurance_register")
		if not reg:
			return
		current = frappe.db.get_value(
			"Insurance Patient Register", reg, ["patient", "status"], as_dict=True
		)
		if not current:
			return
		updates = {}
		if current.patient != self.name:
			updates["patient"] = self.name
		if current.status != "Active":
			updates["status"] = "Active"
		if updates:
			frappe.db.set_value("Insurance Patient Register", reg, updates)

	def _sync_primary_insurance_from_coverages(self):
		"""Keep main insurance fields and child table in sync.

		- If child rows exist: copy the primary/active row onto the main fields.
		- If main fields are filled but child table is empty: create one child row
		  from the main fields (do not wipe values entered on the parent form).
		- Only clear insurance when Is Insurance is off and no child/main data remains.
		- Insurance Register follows `resolve_insurance_register`: a register picked
		  on the patient form is never blanked by a coverage row that predates it.
		"""
		rows = [
			row
			for row in (self.get("patient_insurance_coverage") or [])
			if row.get("health_insurance")
			or row.get("insurance_register")
			or row.get("insurance_policy_no")
		]
		active_rows = [row for row in rows if cint(row.get("is_active"))]
		primary = (active_rows or rows or [None])[0]

		if not primary:
			# User filled parent insurance fields without adding a child row yet.
			if cint(self.is_insurance) or self.get("insurance") or self.get("insurance_register"):
				self.append(
					"patient_insurance_coverage",
					{
						"health_insurance": self.get("insurance") or None,
						"insurance_register": self.get("insurance_register") or None,
						"insurance_type": self.get("insurance_type") or None,
						"insurance_company_no": self.get("insurance_company_no") or None,
						"insurance_policy_no": self.get("insurance_policy_no") or None,
						"ref_no": self.get("ref_no") or None,
						"insurance_valid_till": self.get("insurance_valid_till") or None,
						"insurance_expiry_date": self.get("insurance_expiry_date") or None,
						"insurance_work_place": self.get("insurance_work_place") or None,
						"insurance_isdn_no": self.get("insurance_isdn_no") or None,
						"insurance_deduction_amount": self.get("insurance_deduction_amount") or None,
						"insurance_special_note": self.get("insurance_special_note") or None,
						"employee_code": self.get("employee_code") or None,
						"is_active": 1,
					},
				)
				self.is_insurance = 1
				return

			# No insurance data at all — leave fields alone unless explicitly unchecked.
			if not cint(self.is_insurance):
				return
			self.is_insurance = 0
			return

		self.is_insurance = 1
		self.insurance = primary.get("health_insurance") or None
		self.insurance_type = primary.get("insurance_type") or None
		self.insurance_company_no = primary.get("insurance_company_no") or None
		self.insurance_policy_no = primary.get("insurance_policy_no") or None
		self.ref_no = primary.get("ref_no") or None
		self.insurance_register = resolve_insurance_register(self, primary)
		self.insurance_valid_till = primary.get("insurance_valid_till") or None
		self.insurance_expiry_date = primary.get("insurance_expiry_date") or None
		self.insurance_work_place = primary.get("insurance_work_place") or None
		self.insurance_isdn_no = primary.get("insurance_isdn_no") or None
		self.insurance_deduction_amount = primary.get("insurance_deduction_amount") or None
		self.insurance_special_note = primary.get("insurance_special_note") or None
		self.employee_code = primary.get("employee_code") or None

	def load_dashboard_info(self):
		if self.customer:
			info = get_dashboard_info("Customer", self.customer, None)
			self.set_onload("dashboard_info", info)

	# def set_full_name(self):
	# 	self.patient_name = " ".join(
	# 		[name for name in [self.first_name, self.middle_name, self.last_name] if name]
	# 	)

	def set_missing_customer_details(self):
		self.customer_group = resolve_patient_customer_group(self.category, self.customer_group)
		if not self.territory:
			self.territory = frappe.db.get_single_value("Selling Settings", "territory") or get_root_of(
				"Territory"
			)
		if not self.default_price_list:
			self.default_price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")

		if not self.customer_group or not self.territory or not self.default_price_list:
			frappe.msgprint(
				_(
					"Please set defaults for Customer Group, Territory and Selling Price List in Selling Settings"
				),
				alert=True,
			)

		if not self.default_currency:
			self.default_currency = get_default_currency()
		if not self.language:
			self.language = frappe.db.get_single_value("System Settings", "language")

	# def create_website_user(self):
	# 	users = frappe.db.get_all(
	# 		"User",
	# 		fields=["email", "mobile_no"],
	# 		or_filters={"email": self.email, "mobile_no": self.mobile},
	# 	)
	# 	if users and users[0]:
	# 		frappe.throw(
	# 			_(
	# 				"User exists with Email {}, Mobile {}<br>Please check email / mobile or disable 'Invite as User' to skip creating User"
	# 			).format(frappe.bold(users[0].email), frappe.bold(users[0].mobile_no)),
	# 			frappe.DuplicateEntryError,
	# 		)

	# 	user = frappe.get_doc(
	# 		{
	# 			"doctype": "User",
	# 			"first_name": self.first_name,
	# 			"last_name": self.last_name,
	# 			"email": self.email,
	# 			"user_type": "Website User",
	# 			"gender": self.sex,
	# 			"phone": self.phone,
	# 			"mobile_no": self.mobile,
	# 			"birth_date": self.dob,
	# 		}
	# 	)
	# 	user.flags.ignore_permissions = True
	# 	user.enabled = True
	# 	user.send_welcome_email = True
	# 	user.add_roles("Patient")
	# 	self.db_set("user_id", user.name)
	def get_valid_email(self):
		if not self.email:
			return None

		valid = validate_email_address(self.email, throw=False)
		return valid if valid else None

	def autoname(self):
		patient_name_by = frappe.db.get_single_value("Healthcare Settings", "patient_name_by")
		if patient_name_by == "Patient Name":
			self.name = self.get_patient_name()
		elif patient_name_by == "Naming Series":
			set_name_by_naming_series(self)
		else:
			set_name_from_naming_options(frappe.get_meta(self.doctype).autoname, self)

	def get_patient_name(self):
		# self.set_full_name()
		name = self.patient_name
		if frappe.db.get_value("Patient", name):
			count = frappe.db.sql(
				"""select ifnull(MAX(CAST(SUBSTRING_INDEX(name, ' ', -1) AS UNSIGNED)), 0) from tabPatient
				 where name like %s""",
				"%{0} - %".format(name),
				as_list=1,
			)[0][0]
			count = cint(count) + 1
			return "{0} - {1}".format(name, cstr(count))

		return name

	@property
	def age(self):
		if not self.dob:
			return
		dob = getdate(self.dob)
		age = dateutil.relativedelta.relativedelta(getdate(), dob)
		return age

	def get_age(self):
		age = self.age
		if not age:
			return
		age_str = f'{str(age.years)} {_("Year(s)")} {str(age.months)} {_("Month(s)")} {str(age.days)} {_("Day(s)")}'
		return age_str

	@frappe.whitelist()
	def invoice_patient_registration(self):
		registration_fee = frappe.db.get_single_value("Healthcare Settings", "registration_fee")
		if not registration_fee:
			return

		# Check if registration invoice already exists
		existing_item = frappe.db.exists(
			"Sales Invoice Item",
			{
				"reference_dt": "Patient",
				"reference_dn": self.name,
				"item_name": "Registration Fee",
				"docstatus": 0,
			},
		)

		if existing_item:
			invoice_name = frappe.db.get_value("Sales Invoice Item", existing_item, "parent")
			sales_invoice = frappe.get_doc("Sales Invoice", invoice_name)
			return sales_invoice.as_dict()

		company = frappe.defaults.get_user_default("company") or frappe.db.get_single_value(
			"Global Defaults", "default_company"
		)

		sales_invoice = make_invoice(self.name, company)
		sales_invoice.insert(ignore_permissions=True)

		send_registration_sms(self)

		return sales_invoice.as_dict()

	# def set_contact(self):
	# 	contact = get_default_contact(self.doctype, self.name)

	# 	if contact:
	# 		old_doc = self.get_doc_before_save()
	# 		if not old_doc:
	# 			return

	# 		if old_doc.email != self.email or old_doc.mobile != self.mobile or old_doc.phone != self.phone:
	# 			self.update_contact(contact)
	# 	else:
	# 		if self.customer:
	# 			# customer contact exists, link patient
	# 			contact = get_default_contact("Customer", self.customer)

	# 		if contact:
	# 			self.update_contact(contact)
	# 		else:
	# 			self.reload()
	# 			email = self.get_valid_email()

	# 			if email or self.mobile or self.phone:
	# 				contact = frappe.get_doc(
	# 					{
	# 						"doctype": "Contact",
	# 						"first_name": self.first_name,
	# 						"middle_name": self.middle_name,
	# 						"last_name": self.last_name,
	# 						"gender": self.sex,
	# 						"is_primary_contact": 1,
	# 					}
	# 				)
	# 				contact.append("links", dict(link_doctype="Patient", link_name=self.name))
	# 				if self.customer:
	# 					contact.append("links", dict(link_doctype="Customer", link_name=self.customer))

	# 				contact.insert(ignore_permissions=True)
	# 				self.update_contact(contact.name)

	# def update_contact(self, contact):
	# 	contact = frappe.get_doc("Contact", contact)

	# 	if not contact.has_link(self.doctype, self.name):
	# 		contact.append("links", dict(link_doctype=self.doctype, link_name=self.name))

	# 	if self.email and self.email != contact.email_id:
	# 		for email in contact.email_ids:
	# 			email.is_primary = True if email.email_id == self.email else False
	# 		contact.add_email(self.email, is_primary=True)
	# 		contact.set_primary_email()

	# 	if self.mobile and self.mobile != contact.mobile_no:
	# 		for mobile in contact.phone_nos:
	# 			mobile.is_primary_mobile_no = True if mobile.phone == self.mobile else False
	# 		contact.add_phone(self.mobile, is_primary_mobile_no=True)
	# 		contact.set_primary("mobile_no")

	# 	if self.phone and self.phone != contact.phone:
	# 		for phone in contact.phone_nos:
	# 			phone.is_primary_phone = True if phone.phone == self.phone else False
	# 		contact.add_phone(self.phone, is_primary_phone=True)
	# 		contact.set_primary("phone")

	# 	contact.flags.skip_patient_update = True
	# 	contact.save(ignore_permissions=True)

	def calculate_age(self, ref_date=None):
		if self.dob:
			if not ref_date:
				ref_date = frappe.utils.nowdate()
			diff = frappe.utils.date_diff(ref_date, self.dob)
			years = diff // 365
			months = (diff - (years * 365)) // 30
			days = (diff - (years * 365)) - (months * 30)
			return {
				"age_in_string": f'{str(years)} {_("Year(s)")} {str(months)} {_("Month(s)")} {str(days)} {_("Day(s)")}',
				"age_in_days": diff,
			}

	def _should_sync_linked_customer(self) -> bool:
		"""Only push Patient → Customer when relevant fields actually changed."""
		if self.flags.get("is_new_doc"):
			return True
		watch = (
			"patient_name",
			"customer_group",
			"category",
			"territory",
			"default_price_list",
			"default_currency",
			"language",
			"image",
		)
		return any(self.has_value_changed(field) for field in watch)

	def update_linked_customer(self):
		if not self.customer or not frappe.db.exists("Customer", self.customer):
			return

		customer = frappe.get_doc("Customer", self.customer)
		cg = self.customer_group
		if cg and not _is_group_customer_group(cg):
			customer.customer_group = cg
		elif not customer.customer_group or _is_group_customer_group(customer.customer_group):
			customer.customer_group = resolve_patient_customer_group(
				self.category, self.customer_group
			)
		if self.territory:
			customer.territory = self.territory
		customer.customer_name = self.patient_name
		customer.default_price_list = self.default_price_list
		customer.default_currency = self.default_currency
		customer.language = self.language
		customer.image = self.image
		if frappe.db.has_column("Customer", "custom_patient_file_no"):
			file_no = cstr(self.get("file_no") or self.name or "").strip()
			if file_no:
				customer.custom_patient_file_no = file_no
		customer.flags.ignore_mandatory = True
		customer.save(ignore_permissions=True)

		frappe.msgprint(_("Customer {0} updated").format(customer.name), alert=True)

	def update_patient_based_on_existing_customer(self):
		customer = frappe.get_doc("Customer", self.customer)
		self.db_set(
			{
				"customer_group": customer.customer_group,
				"territory": customer.territory,
				"default_price_list": customer.default_price_list,
				"default_currency": customer.default_currency,
				"language": customer.language,
			}
		)
		self.notify_update()


# def create_customer(doc):
# 	customer = frappe.get_doc(
# 		{
# 			"doctype": "Customer",
# 			"customer_name": doc.patient_name,
# 			"customer_group": doc.customer_group
# 			or frappe.db.get_single_value("Selling Settings", "customer_group"),
# 			"territory": doc.territory or frappe.db.get_single_value("Selling Settings", "territory"),
# 			"customer_type": "Individual",
# 			"default_currency": doc.default_currency,
# 			"default_price_list": doc.default_price_list,
# 			"language": doc.language,
# 			"image": doc.image,
# 		}
# 	).insert(ignore_permissions=True, ignore_mandatory=True)

# 	frappe.db.set_value("Patient", doc.name, "customer", customer.name)
# 	frappe.msgprint(_("Customer {0} created and linked to Patient").format(customer.name), alert=True)


def resolve_insurance_register(patient, primary):
	"""Insurance Register to store on the patient, mirrored onto its coverage row.

	The register is picked on the Patient form (or linked from the register side,
	which only writes `Patient.insurance_register`), while the child coverage row
	can predate registers and have none. Copying the row over the parent blanked
	the register on every save — the patient silently lost its Insurance Patient
	Register — so the patient-level value wins whenever the row has nothing to
	contribute:

	- register changed in this save (including cleared): it wins and is mirrored
	  onto the row, so the two cannot drift apart again;
	- row has a register and the patient field was untouched: the row wins
	  (legacy behaviour, keeps desk edits made in the child grid);
	- row blank, patient has one: keep it and mirror it onto the row.

	Returns the value to assign to `Patient.insurance_register`.
	"""
	selected = cstr(patient.get("insurance_register")).strip() or None
	current = cstr(primary.get("insurance_register")).strip() or None

	if patient.has_value_changed("insurance_register") and current != selected:
		primary.insurance_register = selected
		return selected

	if current or not selected:
		return current

	primary.insurance_register = selected
	return selected


ALL_CUSTOMER_GROUP_NAMES = frozenset({"All Customer Groups", "All Customer Group"})


def _is_group_customer_group(name):
	if not name:
		return True
	if name in ALL_CUSTOMER_GROUP_NAMES:
		return True
	return cint(frappe.db.get_value("Customer Group", name, "is_group"))


def _default_customer_group_parent():
	parent = frappe.db.get_single_value("Selling Settings", "customer_group") or "All Customer Groups"
	if not frappe.db.exists("Customer Group", parent) or _is_group_customer_group(parent):
		parent = "All Customer Groups"
	return parent


def ensure_patient_customer_group_exists():
	if frappe.db.exists("Customer Group", "Patient"):
		return
	frappe.get_doc(
		{
			"doctype": "Customer Group",
			"customer_group_name": "Patient",
			"is_group": 0,
			"parent_customer_group": _default_customer_group_parent(),
		}
	).insert(ignore_permissions=True)


def ensure_customer_group_for_category(category):
	"""Create a leaf Customer Group matching the patient category when missing."""
	category = cstr(category).strip()
	if not category:
		return None

	if frappe.db.exists("Customer Group", category):
		if _is_group_customer_group(category):
			frappe.throw(
				_("Customer Group {0} is a group node and cannot be assigned to patients").format(
					frappe.bold(category)
				)
			)
		return category

	frappe.get_doc(
		{
			"doctype": "Customer Group",
			"customer_group_name": category,
			"is_group": 0,
			"parent_customer_group": _default_customer_group_parent(),
		}
	).insert(ignore_permissions=True)
	return category


def resolve_patient_customer_group(category=None, customer_group=None):
	"""Map Patient Category to Customer Group; legacy fallback when category is blank."""
	category = cstr(category).strip() if category else ""
	if category:
		return ensure_customer_group_for_category(category)

	cg = cstr(customer_group).strip() if customer_group else ""
	if cg and not _is_group_customer_group(cg):
		return cg

	ensure_patient_customer_group_exists()
	return "Patient"


def _ensure_patient_customer_after_commit(patient_name: str) -> None:
	"""Create Customer after Patient transaction has committed."""

	# Anything written from an `after_commit` callback lands in a brand new
	# transaction that Frappe never commits, so it is rolled back when the
	# request connection closes.  Commit explicitly here, otherwise the new
	# Customer and the Patient -> Customer link are silently discarded.
	try:
		if not patient_name or not frappe.db.exists("Patient", patient_name):
			return
		patient = frappe.get_doc("Patient", patient_name)
		if patient.customer:
			return
		create_customer(patient)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(
			message=frappe.get_traceback(),
			title=f"Create Customer for Patient {patient_name} failed",
		)
		# Persist the error log as well, it lives in its own transaction.
		frappe.db.commit()


def _sync_linked_customer_after_commit(patient_name: str) -> None:
	"""Sync Customer details after Patient transaction has committed."""
	# See `_ensure_patient_customer_after_commit` for why this commit is needed.
	try:
		if not patient_name or not frappe.db.exists("Patient", patient_name):
			return
		patient = frappe.get_doc("Patient", patient_name)
		if not patient.customer:
			create_customer(patient)
			frappe.db.commit()
			return
		patient.update_linked_customer()
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(
			message=frappe.get_traceback(),
			title=f"Sync Customer for Patient {patient_name} failed",
		)
		frappe.db.commit()


def create_customer(doc):
	"""Create/link Customer for a Patient.

	Customer ID (document name) = Patient File No
	Customer Name = Patient Name
	"""
	if doc.get("customer") and frappe.db.exists("Customer", doc.customer):
		return

	customer_group = resolve_patient_customer_group(doc.category, doc.customer_group)
	file_no = cstr(doc.get("file_no") or doc.name or "").strip()
	display_name = cstr(doc.patient_name or file_no).strip()
	if not file_no:
		frappe.throw(_("Patient File No is required to create Customer"))

	# Reuse an existing Customer with this File No when it is not linked to another patient.
	if frappe.db.exists("Customer", file_no):
		other = frappe.db.get_value("Patient", {"customer": file_no}, "name")
		if other and other != doc.name:
			frappe.throw(
				_("Customer {0} is already linked to Patient {1}").format(
					frappe.bold(file_no), frappe.bold(other)
				)
			)
		customer = frappe.get_doc("Customer", file_no)
		customer.customer_name = display_name
		customer.customer_group = customer_group
		if doc.territory:
			customer.territory = doc.territory
		if doc.default_currency:
			customer.default_currency = doc.default_currency
		if doc.default_price_list:
			customer.default_price_list = doc.default_price_list
		if doc.language:
			customer.language = doc.language
		if doc.image:
			customer.image = doc.image
		if frappe.db.has_column("Customer", "custom_patient_file_no"):
			customer.custom_patient_file_no = file_no
		customer.flags.ignore_mandatory = True
		customer.save(ignore_permissions=True)
	else:
		customer_payload = {
			"doctype": "Customer",
			"customer_name": display_name,
			"customer_group": customer_group,
			"territory": doc.territory or frappe.db.get_single_value("Selling Settings", "territory"),
			"customer_type": "Individual",
			"default_currency": doc.default_currency,
			"default_price_list": doc.default_price_list,
			"language": doc.language,
			"image": doc.image,
		}
		if frappe.db.has_column("Customer", "custom_patient_file_no"):
			customer_payload["custom_patient_file_no"] = file_no

		customer = frappe.get_doc(customer_payload)
		# Force Customer ID = Patient File No (bypass Customer naming series).
		customer.name = file_no
		customer.flags.name_set = True
		customer.insert(ignore_permissions=True, ignore_mandatory=True)

	frappe.db.set_value("Patient", doc.name, "customer", customer.name)
	doc.customer = customer.name

	frappe.msgprint(
		_("Customer {0} created and linked to Patient").format(customer.name),
		alert=True,
	)

def make_invoice(patient, company):
	uom = frappe.db.exists("UOM", "Nos") or frappe.db.get_single_value("Stock Settings", "stock_uom")
	registration_item = frappe.db.get_single_value("Healthcare Settings", "registration_item") or None
	sales_invoice = frappe.new_doc("Sales Invoice")
	sales_invoice.customer = frappe.db.get_value("Patient", patient, "customer")
	sales_invoice.patient = patient
	sales_invoice.due_date = getdate()
	sales_invoice.company = company
	sales_invoice.is_pos = 0
	sales_invoice.debit_to = get_receivable_account(company)

	sales_invoice.append(
		"items",
		{
			"item_code": registration_item or None,
			"item_name": "Registration Fee",
			"description": "Registration Fee",
			"qty": 1,
			"uom": uom or "Nos",
			"stock_uom": uom or "Nos",
			"rate": frappe.db.get_single_value("Healthcare Settings", "registration_fee"),
			"price_list_rate": frappe.db.get_single_value("Healthcare Settings", "registration_fee"),
			"income_account": get_income_account(None, company),
			"conversion_factor": 1,
			"reference_dt": "Patient",
			"reference_dn": patient,
		},
	)

	sales_invoice.set_missing_values()
	return sales_invoice


@frappe.whitelist()
def get_patient_detail(patient):
	patient_dict = frappe.db.sql("""select * from tabPatient where name=%s""", (patient), as_dict=1)
	if not patient_dict:
		frappe.throw(_("Patient not found"))
	vital_sign = frappe.db.sql(
		"""select * from `tabVital Signs` where patient=%s
		order by signs_date desc limit 1""",
		(patient),
		as_dict=1,
	)

	details = patient_dict[0]
	if vital_sign:
		vital_sign[0].pop("inpatient_record")
		details.update(vital_sign[0])
	return details
