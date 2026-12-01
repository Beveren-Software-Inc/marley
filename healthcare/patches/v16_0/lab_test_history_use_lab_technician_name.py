"""Point Patient History Settings Lab Test tech field at lab_technician_name.

Legacy ``employee`` / ``employee_name`` / ``employee_designation`` were removed
from Lab Test; create/result entry already use ``lab_technician``.
"""

from __future__ import annotations

import json

import frappe


def execute():
	if not frappe.db.exists("DocType", "Patient History Settings"):
		return

	# Update child rows directly — full Single save fails when other history
	# rows still link to DocTypes that are not installed on this site
	# (Patient Encounter, Inpatient Medication Order, Discharge Summary, …).
	rows = frappe.get_all(
		"Patient History Standard Document Type",
		filters={"parent": "Patient History Settings", "document_type": "Lab Test"},
		fields=["name", "selected_fields"],
	)
	for row in rows:
		if not row.selected_fields:
			continue
		try:
			fields = json.loads(row.selected_fields)
		except Exception:
			continue
		if not isinstance(fields, list):
			continue
		updated = False
		for field in fields:
			if not isinstance(field, dict):
				continue
			if field.get("fieldname") == "employee_name":
				field["fieldname"] = "lab_technician_name"
				field["label"] = field.get("label") or "Lab Technician Name"
				field["fieldtype"] = "Data"
				updated = True
		if updated:
			frappe.db.set_value(
				"Patient History Standard Document Type",
				row.name,
				"selected_fields",
				json.dumps(fields),
				update_modified=False,
			)
