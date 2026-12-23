# -*- coding: utf-8 -*-
# Copyright (c) 2026, Healthcare and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, cstr

DOCTYPE = "Discharge Day Removal"
ALLOWED_ROLES = {"Service Price Editor", "System Manager"}


def _assert_can_manage_discharge_day_removal() -> None:
	if frappe.session.user == "Administrator":
		return
	if set(frappe.get_roles()) & ALLOWED_ROLES:
		return
	frappe.throw(
		_("Only Service Price Editor or System Manager can update discharge day removal."),
		frappe.PermissionError,
	)


def _serialize(doc) -> dict:
	return {
		"name": doc.name,
		"admission": doc.admission,
		"remove_day": cint(doc.remove_day),
		"reason": doc.reason or "",
		"applied": cint(doc.applied),
		"result": doc.result or "",
	}


@frappe.whitelist()
def get_discharge_day_removal(admission: str | None = None):
	"""Return the Discharge Day Removal record for an admission, if one exists."""
	_assert_can_manage_discharge_day_removal()
	admission = cstr(admission or "").strip()
	if not admission:
		frappe.throw(_("Inpatient Admission is required"))
	if not frappe.db.exists("Inpatient Admission", admission):
		frappe.throw(_("Inpatient Admission not found"))
	if not frappe.db.exists(DOCTYPE, admission):
		return {
			"name": None,
			"admission": admission,
			"remove_day": 0,
			"reason": "",
			"applied": 0,
			"result": "",
		}
	return _serialize(frappe.get_doc(DOCTYPE, admission))


@frappe.whitelist()
def save_discharge_day_removal(admission: str | None = None, remove_day=0, reason: str | None = None):
	"""Create or update the admission's Discharge Day Removal record.

	Package recalculation stays in the site Server Script. This method only
	writes admission, remove_day, and reason.
	"""
	_assert_can_manage_discharge_day_removal()
	admission = cstr(admission or "").strip()
	reason = cstr(reason or "").strip()
	if not admission:
		frappe.throw(_("Inpatient Admission is required"))
	if not frappe.db.exists("Inpatient Admission", admission):
		frappe.throw(_("Inpatient Admission not found"))
	if not reason:
		frappe.throw(_("Reason is required"))

	if frappe.db.exists(DOCTYPE, admission):
		doc = frappe.get_doc(DOCTYPE, admission)
		doc.remove_day = cint(remove_day)
		doc.reason = reason
		doc.save()
	else:
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"admission": admission,
				"remove_day": cint(remove_day),
				"reason": reason,
			}
		)
		doc.insert()

	doc.reload()
	return _serialize(doc)
