# Copyright (c) 2026, Healthcare and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from healthcare.api.utils.api_utility import get_next_transaction_number

DAILY_AUTO_VISIT_TYPE = "Daily Auto Visit"


class DailyAutoVisit(Document):
	def before_insert(self):
		self.visit_type = DAILY_AUTO_VISIT_TYPE
		if not (self.case_no or "").strip():
			self.case_no = get_next_transaction_number("Daily Auto Visit", fieldname="case_no")

	def validate(self):
		self.visit_type = DAILY_AUTO_VISIT_TYPE
		if not self.patient:
			frappe.throw("Patient is required")
		if not self.charge_date:
			frappe.throw("Charge Date is required")
