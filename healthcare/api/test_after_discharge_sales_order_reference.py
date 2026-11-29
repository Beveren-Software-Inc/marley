# Copyright (c) 2026, Healthcare contributors
# See license.txt

from types import SimpleNamespace

from frappe.tests import UnitTestCase

from healthcare.api.patient_medication_order import (
	_admission_for_after_discharge_pmo,
	_resolve_sales_order_reference,
)


class TestAfterDischargeSalesOrderReference(UnitTestCase):
	def test_after_discharge_prefers_stamped_admission(self):
		pmo = SimpleNamespace(
			after_discharge=1,
			inpatient_record="ADM-1",
			patient_encounter="VISIT-1",
			care_context="Patient Visit",
			discharge_id=None,
		)
		# Avoid DB existence check by stubbing through monkeypatching exists below if needed.
		# For unit isolation, use a namespace that already carries the admission and patch exists.
		import healthcare.api.patient_medication_order as mod

		original = mod.frappe.db.exists
		mod.frappe.db.exists = lambda dt, name: True
		try:
			self.assertEqual(_admission_for_after_discharge_pmo(pmo), "ADM-1")
			self.assertEqual(
				_resolve_sales_order_reference(pmo),
				("Inpatient Admission", "ADM-1"),
			)
		finally:
			mod.frappe.db.exists = original

	def test_normal_op_visit_still_bills_to_visit(self):
		pmo = SimpleNamespace(
			after_discharge=0,
			inpatient_record=None,
			patient_encounter="VISIT-2",
			care_context="Patient Visit",
			discharge_id=None,
		)
		self.assertIsNone(_admission_for_after_discharge_pmo(pmo))
		self.assertEqual(
			_resolve_sales_order_reference(pmo),
			("Patient Visit", "VISIT-2"),
		)
