# Copyright (c) 2026, Healthcare contributors
# See license.txt

"""Practitioner "Hide From Branch": a practitioner hidden from the branch in use
must not be offered by any practitioner picker, and a blank value must keep the
picker exactly as it is today."""

import frappe
from frappe.tests import IntegrationTestCase

from healthcare.api.common import (
	_get_doctor_medical_roles,
	apply_hide_from_branch_filter,
	get_discharge_doctor_practitioners,
	get_doctor_practitioners,
	get_healthcare_practitioners,
	practitioners_hidden_in_branch,
)

SEARCH = "ZZTEST HFB"
HIDDEN_ID = "ZZTEST-HFB-1"
OPEN_ID = "ZZTEST-HFB-2"
MULTI_ID = "ZZTEST-HFB-3"


class TestPractitionerHideFromBranch(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		branches = frappe.get_all(
			"Cost Center", filters={"is_group": 0}, pluck="name", limit=3, order_by="name"
		)
		if len(branches) < 2:
			self.skipTest("Two leaf Cost Centers are required")
		self.branch_a, self.branch_b = branches[0], branches[1]
		self.branch_c = branches[2] if len(branches) > 2 else None

		doctor_roles = list(_get_doctor_medical_roles())
		self.medical_role = doctor_roles[0] if doctor_roles else None

		self.hidden = self.make_practitioner(
			HIDDEN_ID, "ZZTEST HFB Hidden", hide_from_branch=[{"branch": self.branch_a}]
		)
		self.multi = self.make_practitioner(
			MULTI_ID,
			"ZZTEST HFB Multi",
			hide_from_branch=[{"branch": self.branch_a}, {"branch": self.branch_b}],
		)
		self.open = self.make_practitioner(OPEN_ID, "ZZTEST HFB Open")

	def tearDown(self):
		for name in (HIDDEN_ID, OPEN_ID, MULTI_ID):
			if frappe.db.exists("Healthcare Practitioner", name):
				frappe.delete_doc("Healthcare Practitioner", name, force=1, ignore_permissions=True)
		frappe.db.rollback()
		super().tearDown()

	def make_practitioner(self, name, full_name, **kwargs):
		doc = frappe.get_doc(
			{
				"doctype": "Healthcare Practitioner",
				"doctors_id": name,
				"first_name": full_name,
				"status": "Active",
				"medical_role": self.medical_role,
				**kwargs,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def test_practitioner_hidden_in_branch_is_left_out(self):
		self.assertIn(self.hidden.name, practitioners_hidden_in_branch(self.branch_a))
		self.assertNotIn(self.hidden.name, practitioners_hidden_in_branch(self.branch_b))

	def test_practitioner_hidden_from_several_branches(self):
		self.assertIn(self.multi.name, practitioners_hidden_in_branch(self.branch_a))
		self.assertIn(self.multi.name, practitioners_hidden_in_branch(self.branch_b))
		if self.branch_c:
			self.assertNotIn(self.multi.name, practitioners_hidden_in_branch(self.branch_c))

	def test_blank_hide_from_branch_hides_nobody(self):
		self.assertNotIn(self.open.name, practitioners_hidden_in_branch(self.branch_a))

	def test_no_branch_chosen_hides_nobody(self):
		self.assertEqual(practitioners_hidden_in_branch(None), [])
		self.assertEqual(practitioners_hidden_in_branch(""), [])

	def test_include_keeps_the_practitioner_the_form_already_holds(self):
		hidden = practitioners_hidden_in_branch(self.branch_a, include=self.hidden.name)
		self.assertNotIn(self.hidden.name, hidden)

	def test_filter_only_touches_name_when_something_is_hidden(self):
		filters = {"status": "Active"}
		apply_hide_from_branch_filter(filters, self.branch_c or "ZZTEST No Such Branch")
		self.assertNotIn("name", filters)

		apply_hide_from_branch_filter(filters, self.branch_a)
		self.assertEqual(filters["name"][0], "not in")
		self.assertIn(self.hidden.name, filters["name"][1])
		self.assertIn(self.multi.name, filters["name"][1])

	def test_practitioner_picker_leaves_out_hidden_practitioner(self):
		names_in_a = {
			row["name"]
			for row in get_healthcare_practitioners(search=SEARCH, cost_center=self.branch_a)
		}
		self.assertIn(self.open.name, names_in_a)
		self.assertNotIn(self.hidden.name, names_in_a)
		self.assertNotIn(self.multi.name, names_in_a)

		names_in_b = {
			row["name"]
			for row in get_healthcare_practitioners(search=SEARCH, cost_center=self.branch_b)
		}
		self.assertIn(self.open.name, names_in_b)
		self.assertIn(self.hidden.name, names_in_b)
		self.assertNotIn(self.multi.name, names_in_b)

		names_without_branch = {
			row["name"] for row in get_healthcare_practitioners(search=SEARCH)
		}
		self.assertIn(self.hidden.name, names_without_branch)
		self.assertIn(self.multi.name, names_without_branch)

	def test_include_returns_the_hidden_practitioner(self):
		names = {
			row["name"]
			for row in get_healthcare_practitioners(
				search=SEARCH, cost_center=self.branch_a, include=self.hidden.name
			)
		}
		self.assertIn(self.hidden.name, names)
		self.assertIn(self.open.name, names)

	def test_doctor_and_discharge_doctor_pickers_leave_out_hidden_practitioner(self):
		if not self.medical_role:
			self.skipTest("No Medical Role under the 'Doctor' group")

		for picker in (get_doctor_practitioners, get_discharge_doctor_practitioners):
			names_in_a = {row["name"] for row in picker(cost_center=self.branch_a)}
			self.assertIn(self.open.name, names_in_a)
			self.assertNotIn(self.hidden.name, names_in_a)

			names_in_b = {row["name"] for row in picker(cost_center=self.branch_b)}
			self.assertIn(self.hidden.name, names_in_b)
