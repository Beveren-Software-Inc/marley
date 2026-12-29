"""Lab Service Request lifecycle actions: delete, cancel, refund/credit, sample handling."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

from healthcare.healthcare.lab_request_guard import allow_sample_collection_override

LAB_TEMPLATE_DT = "Lab Test Template"

# LAB-039 override: only these roles may delete/cancel past sample collection.
LAB_FORCE_OVERRIDE_ROLES = ("System Manager",)

POST_SAMPLE_LAB_STATUSES = frozenset(
	{
		"Partial Result Enter",
		"Testing in Progress",
		"Completed",
		"Pending Review",
		"Reviewed",
		"Approved",
		"Rejected",
	}
)

SAMPLE_COLLECTED_LAB_STATUSES = frozenset(
	{
		"Sample Collected",
		"Sample Collection in Progress",
		"Sample collection in progress",
	}
)


def _require_lab_roles() -> None:
	frappe.only_for(
		(
			"System Manager",
			"Healthcare Administrator",
			"Receptionist",
			"Doctor",
			"Laboratory User",
			"LabTest Approver",
		)
	)


def user_can_force_lab_override(user: str | None = None) -> bool:
	"""True when the user may bypass LAB-039 (Force Delete / Force Cancel)."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	return any(role in roles for role in LAB_FORCE_OVERRIDE_ROLES)


def _require_force_override_roles() -> None:
	"""Force delete / force cancel is restricted to System Managers."""
	if not user_can_force_lab_override():
		frappe.throw(
			_("Only a System Manager can force delete or force cancel a lab request after sample collection."),
			frappe.PermissionError,
		)


@frappe.whitelist()
def can_force_lab_override() -> bool:
	"""Frontend gate for the System Manager Force Delete / Force Cancel actions."""
	return user_can_force_lab_override()


def _get_lab_service_request(name: str):
	sr = frappe.get_doc("Service Request", name)
	if sr.template_dt != LAB_TEMPLATE_DT:
		frappe.throw(_("This action is only available for lab test service requests."))
	if sr.docstatus == 2:
		frappe.throw(_("This lab request is already cancelled."))
	return sr


def _linked_lab_tests(service_request_name: str) -> list[dict]:
	return frappe.get_all(
		"Lab Test",
		filters={"service_request": service_request_name, "docstatus": ["!=", 2]},
		fields=["name", "status", "docstatus"],
		order_by="creation asc",
	)


def _lab_test_has_sample_collected(lab_test_name: str) -> bool:
	if cint(frappe.db.get_value("Lab Test", lab_test_name, "sample_collected")):
		return True
	if frappe.db.exists(
		"Lab Test Sample Instance",
		{"parent": lab_test_name, "parenttype": "Lab Test", "sample_collection": ["is", "set"]},
	):
		return True
	status = (frappe.db.get_value("Lab Test", lab_test_name, "status") or "").strip()
	return status in SAMPLE_COLLECTED_LAB_STATUSES


def _lab_test_past_sample_collection(lab_test: dict) -> bool:
	if cint(lab_test.get("docstatus")) == 1:
		return True
	status = (lab_test.get("status") or "").strip()
	return status in POST_SAMPLE_LAB_STATUSES


def _lab_request_phase(sr, lab_tests: list[dict]) -> str:
	if (sr.status or "").strip() == "revoked-Request Status":
		return "cancelled"

	if any(_lab_test_past_sample_collection(lt) for lt in lab_tests):
		return "post_sample"

	if any(_lab_test_has_sample_collected(lt["name"]) for lt in lab_tests):
		return "sample_collected"

	if cint(sr.booked):
		return "booked_pre_sample"

	if cint(sr.patient_accepted_cost):
		return "paid_not_booked"

	return "draft_unpaid"


def _can_delete_requested_lab_test(lab_test: dict | str) -> bool:
	if isinstance(lab_test, str):
		lab_test = frappe.db.get_value(
			"Lab Test",
			lab_test,
			["name", "status", "docstatus"],
			as_dict=True,
		) or {}
	if not lab_test:
		return False
	if cint(lab_test.get("docstatus")) != 0:
		return False
	if (lab_test.get("status") or "").strip() != "Requested":
		return False
	return not _lab_test_has_sample_collected(lab_test["name"])


def _can_edit_lab_request(phase: str, lab_tests: list[dict]) -> bool:
	"""Edit is allowed only before any linked lab test has sample collection."""
	if phase in ("sample_collected", "post_sample", "cancelled"):
		return False
	for lt in lab_tests or []:
		name = lt.get("name")
		if not name:
			continue
		if _lab_test_has_sample_collected(name) or _lab_test_past_sample_collection(lt):
			return False
	return True


def _lab_request_action_flags(phase: str, lab_tests: list[dict], requires_settlement: bool = False) -> dict:
	cancellable = phase in ("booked_pre_sample", "paid_not_booked")
	return {
		"can_delete": phase == "draft_unpaid",
		# Settlement choices only when SO → paid Sales Invoice.
		"can_cancel_with_settlement": cancellable and requires_settlement,
		"can_cancel_simple": cancellable and not requires_settlement,
		"requires_settlement": requires_settlement,
		"can_cancel_sample_handling": phase == "sample_collected",
		"can_delete_lab_tests": any(_can_delete_requested_lab_test(lt) for lt in lab_tests),
		"can_delete_lab_request": phase in ("draft_unpaid", "booked_pre_sample"),
		"can_edit_lab_request": _can_edit_lab_request(phase, lab_tests),
	}


def _clear_sample_collected_meta(lab_test_doc) -> None:
	"""Reset a Lab Test to "awaiting sample collection" without stale collection meta.

	Undoing sample handling removes/relinks the Sample Collections, so the collected
	date and id recorded earlier have to be cleared as well. Leaving them behind made
	LAB-039 keep treating the test as sampled, which blocked every later delete or
	cancel of the request even though no sample was attached anymore.
	"""
	lab_test_doc.status = "Awaiting sample collection"
	if hasattr(lab_test_doc, "sample_collected"):
		lab_test_doc.sample_collected = 0
	if hasattr(lab_test_doc, "sample_collected_date"):
		lab_test_doc.sample_collected_date = None
	if hasattr(lab_test_doc, "sample_collected_id"):
		lab_test_doc.sample_collected_id = None


def _sync_lab_test_sample_status(lab_test_doc) -> None:
	"""Align Lab Test status + sample_collected check with linked Sample Collections."""
	rows = lab_test_doc.get("sample_instances") or []
	linked = sum(1 for row in rows if (getattr(row, "sample_collection", None) or "").strip())
	if linked <= 0:
		_clear_sample_collected_meta(lab_test_doc)
	elif linked < len(rows):
		lab_test_doc.status = "Sample Collection in Progress"
		if hasattr(lab_test_doc, "sample_collected"):
			lab_test_doc.sample_collected = 1
			_ensure_sample_collected_meta(lab_test_doc)
	else:
		lab_test_doc.status = "Sample Collected"
		if hasattr(lab_test_doc, "sample_collected"):
			lab_test_doc.sample_collected = 1
			_ensure_sample_collected_meta(lab_test_doc)


def _ensure_sample_collected_meta(lab_test_doc) -> None:
	"""Stamp collected date (and id from first linked Sample Collection) for notifications."""
	from frappe.utils import nowdate

	if hasattr(lab_test_doc, "sample_collected_date") and not lab_test_doc.get("sample_collected_date"):
		lab_test_doc.sample_collected_date = nowdate()
	if hasattr(lab_test_doc, "sample_collected_id") and not (lab_test_doc.get("sample_collected_id") or "").strip():
		for row in lab_test_doc.get("sample_instances") or []:
			sc = (getattr(row, "sample_collection", None) or "").strip()
			if sc:
				lab_test_doc.sample_collected_id = sc
				break


def _remove_lab_tests_from_visit(visit_name: str | None, lab_test_names: list[str]) -> None:
	if not visit_name or not lab_test_names:
		return
	if not frappe.db.exists("Patient Visit", visit_name):
		return
	visit = frappe.get_doc("Patient Visit", visit_name)
	keep = [row for row in (visit.get("lab_tests_charges") or []) if row.test_code not in lab_test_names]
	visit.set("lab_tests_charges", keep)
	visit.save(ignore_permissions=True)


def _delete_patient_medical_records_for_reference(reference_doctype: str, reference_name: str) -> list[str]:
	deleted: list[str] = []
	for name in frappe.get_all(
		"Patient Medical Record",
		filters={"reference_doctype": reference_doctype, "reference_name": reference_name},
		pluck="name",
	):
		frappe.delete_doc("Patient Medical Record", name, force=1, ignore_permissions=True)
		deleted.append(name)
	return deleted


def _cancel_or_delete_nursing_tasks_for_reference(reference_doctype: str, reference_name: str) -> list[str]:
	removed: list[str] = []
	for task in frappe.get_all(
		"Nursing Task",
		filters={"reference_doctype": reference_doctype, "reference_name": reference_name},
		fields=["name", "docstatus", "status"],
	):
		if not frappe.db.exists("Nursing Task", task.name):
			continue
		doc = frappe.get_doc("Nursing Task", task.name)
		if doc.docstatus == 1 and doc.status not in ("Cancelled", "Completed"):
			try:
				doc.cancel()
			except Exception:
				pass
		if frappe.db.exists("Nursing Task", task.name):
			frappe.delete_doc("Nursing Task", task.name, force=1, ignore_permissions=True)
		removed.append(task.name)
	return removed


def _delete_lab_test_dependencies(lab_test_name: str) -> dict:
	"""Remove linked records that block Lab Test deletion."""
	return {
		"patient_medical_records": _delete_patient_medical_records_for_reference("Lab Test", lab_test_name),
		"nursing_tasks": _cancel_or_delete_nursing_tasks_for_reference("Lab Test", lab_test_name),
	}


def _sales_order_name_for_sr(sr) -> str | None:
	if (getattr(sr, "reference_document_type", None) or "") != "Sales Order":
		return None
	so_name = (getattr(sr, "reference_document_name", None) or "").strip()
	return so_name or None


def _submitted_sales_invoices_for_sales_order(so_name: str) -> list[dict]:
	"""Submitted Sales Invoices created from this Sales Order."""
	so_name = (so_name or "").strip()
	if not so_name:
		return []
	parents = frappe.get_all(
		"Sales Invoice Item",
		filters={"sales_order": so_name},
		pluck="parent",
	)
	names: list[str] = []
	seen: set[str] = set()
	for parent in parents:
		if not parent or parent in seen:
			continue
		seen.add(parent)
		names.append(parent)
	if not names:
		return []
	return frappe.get_all(
		"Sales Invoice",
		filters={"name": ["in", names], "docstatus": 1},
		fields=["name", "grand_total", "outstanding_amount", "status"],
	)


def _lab_request_requires_settlement(sr) -> bool:
	"""
	Settlement (patient credit / refund) is only needed when the Sales Order was
	converted to a Sales Invoice and that invoice is fully paid.
	"""
	so_name = _sales_order_name_for_sr(sr)
	if not so_name:
		return False
	for si in _submitted_sales_invoices_for_sales_order(so_name):
		grand = flt(si.get("grand_total"))
		outstanding = flt(si.get("outstanding_amount"))
		status = (si.get("status") or "").strip()
		if status == "Paid" or (grand > 0 and outstanding <= 0):
			return True
	return False


def _get_service_request_paid_amount(sr) -> float:
	"""Return cash already received against this lab request's SO / paid SI."""
	so_name = _sales_order_name_for_sr(sr)
	if not so_name or not frappe.db.exists("Sales Order", so_name):
		return 0

	# Prefer paid amount on submitted Sales Invoices from this SO.
	si_paid = 0.0
	for si in _submitted_sales_invoices_for_sales_order(so_name):
		grand = flt(si.get("grand_total"))
		outstanding = flt(si.get("outstanding_amount"))
		paid = max(grand - outstanding, 0)
		si_paid += paid
	if si_paid > 0:
		return si_paid

	advance_paid = flt(frappe.db.get_value("Sales Order", so_name, "advance_paid"))
	if advance_paid > 0:
		return advance_paid

	paid_rows = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(per.allocated_amount), 0)
		FROM `tabPayment Entry Reference` per
		INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
		WHERE per.reference_doctype = 'Sales Order'
		  AND per.reference_name = %s
		  AND pe.docstatus = 1
		  AND pe.payment_type = 'Receive'
		""",
		(so_name,),
	)
	return flt(paid_rows[0][0]) if paid_rows else 0


def _cancel_billing_for_service_request(sr) -> dict:
	"""Cancel/delete linked Sales Invoice(s) and Sales Order for this lab request."""
	from healthcare.api.service_request import _retire_lab_request_sales_order

	return _retire_lab_request_sales_order(sr)


def _cleanup_service_request_if_empty(
	sr_name: str,
	settlement_mode: str = "patient_credit",
) -> dict:
	"""Remove the lab request when no active lab tests remain."""
	remaining = _linked_lab_tests(sr_name)
	if remaining:
		return {"deleted_service_request": False, "service_request": sr_name}

	sr = _get_lab_service_request(sr_name)
	paid_amount = _get_service_request_paid_amount(sr)
	requires_settlement = _lab_request_requires_settlement(sr)
	billing = _cancel_billing_for_service_request(sr)
	so_name = billing.get("previous_sales_order")

	payment_entry = None
	# Auto patient-credit only when a paid invoice existed (same rule as cancel UI).
	if (
		settlement_mode == "patient_credit"
		and requires_settlement
		and paid_amount > 0
	):
		payment_entry = _apply_patient_credit(
			sr,
			paid_amount,
			f"Patient credit for deleted lab request {sr.name}",
		)

	deleted_sr = False
	if sr.docstatus == 0:
		_delete_patient_medical_records_for_reference("Service Request", sr_name)
		frappe.delete_doc("Service Request", sr_name, ignore_permissions=True)
		deleted_sr = True
	else:
		_delete_patient_medical_records_for_reference("Service Request", sr_name)
		_reset_service_request_after_cancel(sr)

	return {
		"deleted_service_request": deleted_sr,
		"service_request": sr_name,
		"sales_order": so_name,
		"payment_entry": payment_entry,
	}


def _delete_or_cancel_lab_test(lab_test_name: str) -> None:
	doc = frappe.get_doc("Lab Test", lab_test_name)
	if doc.docstatus == 1:
		frappe.throw(
			_("Lab Test {0} is submitted and cannot be removed.").format(frappe.bold(lab_test_name))
		)
	if doc.docstatus == 2:
		return
	if _lab_test_has_sample_collected(lab_test_name):
		frappe.throw(
			_("Lab Test {0} has sample collection recorded and cannot be deleted.").format(
				frappe.bold(lab_test_name)
			)
		)
	if (doc.status or "").strip() in POST_SAMPLE_LAB_STATUSES:
		frappe.throw(
			_("Lab Test {0} is in review/results and cannot be deleted.").format(
				frappe.bold(lab_test_name)
			)
		)
	_delete_lab_test_dependencies(lab_test_name)
	frappe.delete_doc("Lab Test", lab_test_name, ignore_permissions=True, force=True)


def _cancel_sales_order_for_service_request(sr) -> str | None:
	"""Back-compat wrapper — prefer `_cancel_billing_for_service_request`."""
	result = _cancel_billing_for_service_request(sr)
	return result.get("previous_sales_order")


def _patient_customer(patient: str) -> str:
	customer = frappe.db.get_value("Patient", patient, "customer")
	if not customer:
		frappe.throw(_("Patient {0} is not linked to a Customer for billing.").format(frappe.bold(patient)))
	return customer


def _default_mode_of_payment() -> str:
	mode = frappe.db.get_single_value("Healthcare Settings", "default_mode_of_payment")
	if mode and frappe.db.exists("Mode of Payment", mode):
		return mode
	return "Cash"


def _apply_patient_credit(sr, amount: float, remark: str) -> str | None:
	amount = flt(amount)
	if amount <= 0:
		return None
	customer = _patient_customer(sr.patient)
	company = sr.company or frappe.defaults.get_user_default("Company")
	if not company:
		frappe.throw(_("Company is required to create patient credit."))

	from healthcare.api.payment_entry import _resolve_accounts

	mode_of_payment = _default_mode_of_payment()
	paid_from, paid_to = _resolve_accounts(company, mode_of_payment)
	currency = frappe.get_cached_value("Company", company, "default_currency") or frappe.defaults.get_global_default(
		"currency"
	)

	pe = frappe.new_doc("Payment Entry")
	pe.payment_type = "Receive"
	pe.party_type = "Customer"
	pe.party = customer
	pe.party_name = frappe.db.get_value("Customer", customer, "customer_name") or customer
	pe.company = company
	pe.posting_date = nowdate()
	pe.mode_of_payment = mode_of_payment
	pe.paid_from = paid_from
	pe.paid_to = paid_to
	pe.paid_from_account_currency = currency
	pe.paid_to_account_currency = currency
	pe.paid_amount = amount
	pe.received_amount = amount
	pe.source_exchange_rate = 1
	pe.target_exchange_rate = 1
	pe.difference_amount = 0
	pe.remarks = remark
	pe.reference_no = remark[:140]
	pe.reference_date = nowdate()
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


def _reset_service_request_after_cancel(sr) -> None:
	sr.db_set(
		{
			"booked": 0,
			"patient_accepted_cost": 0,
			"reference_document_type": None,
			"reference_document_name": None,
			"status": "revoked-Request Status",
		}
	)


@frappe.whitelist()
def get_lab_request_actions(service_request_name: str) -> dict:
	"""Return allowed actions for a lab service request based on workflow phase."""
	_require_lab_roles()
	sr = _get_lab_service_request(service_request_name)
	lab_tests = _linked_lab_tests(sr.name)
	phase = _lab_request_phase(sr, lab_tests)
	requires_settlement = _lab_request_requires_settlement(sr)
	flags = _lab_request_action_flags(phase, lab_tests, requires_settlement=requires_settlement)
	can_force = user_can_force_lab_override()
	return {
		"service_request": sr.name,
		"phase": phase,
		**flags,
		# LAB-039 override (System Manager only).
		"can_force_override": can_force,
		"can_force_cancel_lab_request": can_force and phase != "cancelled",
		"lab_tests": [
			{
				"name": lt["name"],
				"status": lt.get("status"),
				"has_sample_collected": _lab_test_has_sample_collected(lt["name"]),
				"past_sample_collection": _lab_test_past_sample_collection(lt),
				"can_cancel_sample_handling": phase == "sample_collected"
				and not _lab_test_past_sample_collection(lt),
				"can_delete": _can_delete_requested_lab_test(lt),
				"can_force_delete": can_force,
			}
			for lt in lab_tests
		],
	}


def _recompute_lab_request_totals(sr, request_items, general_discount_amount: float) -> None:
	"""Re-price the remaining basket lines and refresh the request totals.

	Mirrors the edit path (`update_service_request`) so a request whose test was
	removed carries the same cost / discount / grand total as if the test had been
	removed in the Edit modal.
	"""
	if not request_items or not getattr(sr, "patient", None):
		if not request_items:
			# Basket emptied: nothing billable is left on the request.
			sr.cost = 0
			sr.grand_total = 0
			sr.discount_amount = 0
		return

	from healthcare.api.service_request import _resolve_patient_care_type
	from healthcare.healthcare.lab_request_items import (
		apply_discounts_to_specs,
		expand_lab_test_specs,
		totals_from_specs,
	)

	patient_care_type = _resolve_patient_care_type(
		getattr(sr, "patient_care_type", None),
		getattr(sr, "patient_visit", None),
		getattr(sr, "inpatient_record", None),
	)
	specs = expand_lab_test_specs(
		request_items,
		sr.patient,
		patient_care_type=patient_care_type,
		cost_center=getattr(sr, "cost_center", None),
	)
	specs = apply_discounts_to_specs(specs, request_items)
	totals = totals_from_specs(specs)
	line_grand_total = flt(totals["grand_total"])
	general_discount_amount = max(0.0, min(flt(general_discount_amount), line_grand_total))
	sr.cost = totals["cost"]
	sr.grand_total = line_grand_total - general_discount_amount
	sr.discount_amount = flt(totals["discount_amount"]) + general_discount_amount
	sr.discount = 0
	sr.discount_margin = "Amount"


def _lab_request_linked_template_names(service_request_name: str) -> set[str]:
	"""Templates of the Lab Tests still active (not cancelled) on a lab request."""
	rows = frappe.get_all(
		"Lab Test",
		filters={"service_request": service_request_name, "docstatus": ["!=", 2]},
		fields=["template"],
		limit=0,
		ignore_permissions=True,
	)
	return {(row.get("template") or "").strip() for row in rows if (row.get("template") or "").strip()}


def _sync_lab_request_items_after_test_removal(sr, template_name: str | None = None) -> dict:
	"""Drop removed lab test(s) from the request basket, re-total and re-bill.

	Keeps `lab_request_items` JSON in sync when a lab test/template is removed, on
	draft *and* submitted lab requests (this helper owns the write, so the
	update-after-submit guard is bypassed instead of aborting the delete). The
	deleted test therefore disappears from the Lab page request row — no more
	"Collect Sample" on a test that no longer exists — and from the request total.

	With no `template_name` the basket is reconciled against the Lab Tests that
	still exist (repairs requests left stale by older deletes).
	"""
	info = {"items_changed": False, "cost": None, "grand_total": None, "billing": {}}
	if getattr(sr, "template_dt", None) != LAB_TEMPLATE_DT:
		return info
	if not getattr(sr, "lab_request_items", None):
		return info

	from healthcare.api.service_request import _get_general_lab_discount
	from healthcare.healthcare.lab_request_items import (
		parse_lab_request_items,
		remove_template_from_lab_request_items,
		stale_lab_request_template_names,
	)

	items_before = parse_lab_request_items(sr)
	if not items_before:
		return info

	template = (template_name or "").strip()
	if template:
		templates = [template]
	else:
		# Reconcile against linked tests only once the request reached the lab;
		# a not-yet-booked request has no Lab Tests by design.
		active = _lab_request_linked_template_names(sr.name) if cint(sr.get("booked")) else set()
		templates = stale_lab_request_template_names(items_before, active)
	if not templates:
		return info

	items = items_before
	for tpl in templates:
		items = remove_template_from_lab_request_items(items, tpl)
	if frappe.as_json(items) == frappe.as_json(items_before):
		return info

	# Request-level (general) discount is whatever is left after the per-test lines.
	general_discount_amount = flt(_get_general_lab_discount(sr))

	billing_before = {
		"cost": flt(sr.cost),
		"grand_total": flt(sr.grand_total),
		"discount_amount": flt(sr.discount_amount),
		"patient_accepted_cost": cint(sr.get("patient_accepted_cost")),
		"reference_document_type": sr.get("reference_document_type"),
		"reference_document_name": (sr.get("reference_document_name") or "").strip(),
	}

	sr.lab_request_items = frappe.as_json(items) if items else None
	# Keep legacy selected_group_templates aligned for single-group requests.
	if hasattr(sr, "selected_group_templates"):
		if len(items) == 1 and (items[0].get("kind") or "").strip().lower() == "group":
			sr.selected_group_templates = frappe.as_json(items[0].get("children") or [])
		elif not items:
			sr.selected_group_templates = None

	_recompute_lab_request_totals(sr, items, general_discount_amount)

	# Submitted lab requests: lab_request_items / cost / totals are not allow_on_submit,
	# and this delete action is the intentional edit path.
	if cint(sr.docstatus) == 1:
		sr.flags.ignore_validate_update_after_submit = True
	sr.save(ignore_permissions=True)

	info["items_changed"] = True
	info["cost"] = flt(sr.cost)
	info["grand_total"] = flt(sr.grand_total)

	# Billed requests: keep the Sales Order in step with the remaining tests
	# (same rule as editing the basket in the Edit modal).
	has_billing = bool(
		billing_before["patient_accepted_cost"]
		or billing_before["reference_document_name"]
		or cint(sr.get("patient_accepted_cost"))
		or (
			(billing_before["reference_document_type"] or "") == "Sales Order"
			and billing_before["reference_document_name"]
		)
	)
	amounts_changed = (
		flt(sr.cost) != billing_before["cost"]
		or flt(sr.grand_total) != billing_before["grand_total"]
		or flt(sr.discount_amount) != billing_before["discount_amount"]
	)
	if has_billing and amounts_changed and items:
		from healthcare.api.service_request import _recreate_lab_request_sales_order

		info["billing"] = _recreate_lab_request_sales_order(sr.name)

	return info


@frappe.whitelist()
def resync_lab_request_items(service_request_name: str) -> dict:
	"""Repair a lab request: drop basket tests whose Lab Test was deleted/cancelled.

	Deletes made before this sync existed left the removed test in
	`lab_request_items`, so the Lab page kept listing it (with "Collect Sample")
	and the request total still counted its price. Re-prices and re-bills the
	request the same way a fresh delete does.
	"""
	_require_lab_roles()
	if not service_request_name:
		frappe.throw(_("Service Request name is required."))
	sr = _get_lab_service_request(service_request_name)
	info = _sync_lab_request_items_after_test_removal(sr)
	frappe.db.commit()
	return {"service_request": sr.name, **info}


def resync_lab_request_items_for_review(sr) -> dict:
	"""Drop basket lines whose Lab Test was deleted/cancelled when the review modal opens.

	The Lab page review lists the request's own ``lab_request_items`` snapshot, so a test
	whose Lab Test was deleted kept showing there (with "Collect Sample" on a test the lab
	no longer has). Opening the modal heals that the same way a fresh delete does — the
	stale lines are dropped, the request is re-priced and re-billed — instead of waiting
	for someone to run ``resync_lab_request_items``.

	A request whose *every* line is stale is left alone: retiring the request and its
	billing belongs to ``resync_lab_request_items`` / the cancel flow, not to a modal
	open. Failures roll back and are logged — the modal still opens on what is stored.
	"""
	info = {"attempted": False, "items_changed": False, "service_request": getattr(sr, "name", None)}
	if (getattr(sr, "template_dt", None) or "") != LAB_TEMPLATE_DT:
		return info
	if not cint(sr.get("booked")) or not getattr(sr, "lab_request_items", None):
		return info

	from healthcare.healthcare.lab_request_items import (
		parse_lab_request_items,
		stale_lab_request_template_names,
		templates_in_lab_request_items,
	)

	items = parse_lab_request_items(sr)
	if not items:
		return info
	stale = stale_lab_request_template_names(items, _lab_request_linked_template_names(sr.name))
	if not stale or not (templates_in_lab_request_items(items) - set(stale)):
		return info

	try:
		info["attempted"] = True
		info.update(_sync_lab_request_items_after_test_removal(sr))
	except Exception:  # noqa: BLE001 - a failed repair must never block the review modal
		frappe.db.rollback()
		frappe.log_error(
			title=f"Failed to resync lab request items for {sr.name}",
			message=frappe.get_traceback(),
		)
		# ``sr`` may carry the un-persisted basket in memory — the caller reloads it.
		return {"attempted": True, "items_changed": False, "service_request": sr.name}
	if info.get("items_changed"):
		# The review is a GET: Frappe rolls those back (frappe.app.sync_database), so the
		# repair has to be committed here to stick — same as resync_lab_request_items.
		frappe.db.commit()
	return info


@frappe.whitelist()
def delete_requested_lab_test(lab_test_name: str) -> dict:
	"""Delete a lab test in Requested status; remove the lab request when it was the last test."""
	_require_lab_roles()
	if not lab_test_name:
		frappe.throw(_("Lab Test name is required."))

	lab_test = frappe.db.get_value(
		"Lab Test",
		lab_test_name,
		["name", "status", "docstatus", "service_request"],
		as_dict=True,
	)
	if not lab_test:
		frappe.throw(_("Lab Test {0} was not found.").format(frappe.bold(lab_test_name)))
	if not _can_delete_requested_lab_test(lab_test):
		frappe.throw(
			_("Only draft lab tests in Requested status with no sample collection can be deleted.")
		)

	sr_name = (lab_test.service_request or "").strip()
	if not sr_name:
		frappe.throw(_("Lab Test is not linked to a Service Request."))

	sr = _get_lab_service_request(sr_name)
	linked_before = _linked_lab_tests(sr_name)
	visit_name = getattr(sr, "order_group", None) or getattr(sr, "patient_visit", None)

	template = (frappe.db.get_value("Lab Test", lab_test_name, "template") or "").strip()

	_delete_or_cancel_lab_test(lab_test_name)
	_remove_lab_tests_from_visit(visit_name, [lab_test_name])

	sr_cleanup = {"deleted_service_request": False, "service_request": sr_name}
	if len(linked_before) <= 1:
		sr_cleanup = _cleanup_service_request_if_empty(sr_name)
	else:
		# Drop the deleted test from the request basket, re-total and re-bill it.
		sr = _get_lab_service_request(sr_name)
		sr_cleanup.update(_sync_lab_request_items_after_test_removal(sr, template))

	frappe.db.commit()
	return {
		"deleted": True,
		"lab_test": lab_test_name,
		**sr_cleanup,
	}


@frappe.whitelist()
def delete_draft_lab_request(service_request_name: str) -> dict:
	"""Delete an unpaid draft lab request that has not been booked."""
	_require_lab_roles()
	sr = _get_lab_service_request(service_request_name)
	lab_tests = _linked_lab_tests(sr.name)
	phase = _lab_request_phase(sr, lab_tests)
	if phase != "draft_unpaid":
		frappe.throw(_("Only draft lab requests awaiting payment can be deleted."))
	if lab_tests:
		frappe.throw(_("This lab request already has linked lab tests and cannot be deleted."))

	frappe.delete_doc("Service Request", sr.name, ignore_permissions=True)
	frappe.db.commit()
	return {"deleted": True, "service_request": service_request_name}


@frappe.whitelist()
def cancel_booked_lab_request(service_request_name: str, settlement_mode: str | None = None) -> dict:
	"""Cancel a booked (or paid-not-booked) lab request.

	Settlement choices (patient credit / refund) are required only when the linked
	Sales Order has a fully paid Sales Invoice. Otherwise the request is cancelled
	and billing docs are retired without a settlement prompt.
	"""
	_require_lab_roles()
	sr = _get_lab_service_request(service_request_name)
	lab_tests = _linked_lab_tests(sr.name)
	phase = _lab_request_phase(sr, lab_tests)
	if phase not in ("booked_pre_sample", "paid_not_booked"):
		frappe.throw(_("This lab request cannot be cancelled at its current stage."))

	requires_settlement = _lab_request_requires_settlement(sr)
	settlement_mode = (settlement_mode or "").strip().lower() or None
	if requires_settlement:
		if settlement_mode not in ("refund", "patient_credit"):
			frappe.throw(_("Choose Patient Credit or Refund to settle the paid invoice."))
	else:
		# No paid invoice — skip settlement UI path.
		settlement_mode = None

	for lt in lab_tests:
		if _lab_test_has_sample_collected(lt["name"]) or _lab_test_past_sample_collection(lt):
			frappe.throw(
				_("Lab Test {0} already has sample collection or results and cannot be cancelled.").format(
					frappe.bold(lt["name"])
				)
			)

	lab_test_names = [lt["name"] for lt in lab_tests]
	for name in lab_test_names:
		_delete_or_cancel_lab_test(name)

	visit_name = getattr(sr, "order_group", None) or getattr(sr, "patient_visit", None)
	_remove_lab_tests_from_visit(visit_name, lab_test_names)

	credit_amount = flt(sr.grand_total) or flt(sr.cost) or 0
	paid_amount = _get_service_request_paid_amount(sr)
	billing = _cancel_billing_for_service_request(sr)
	so_name = billing.get("previous_sales_order")

	payment_entry = None
	if settlement_mode == "patient_credit" and paid_amount > 0:
		payment_entry = _apply_patient_credit(
			sr,
			min(paid_amount, credit_amount) if credit_amount > 0 else paid_amount,
			f"Patient credit for cancelled lab request {sr.name}",
		)

	_reset_service_request_after_cancel(sr)

	if sr.docstatus == 0:
		_delete_patient_medical_records_for_reference("Service Request", sr.name)
		frappe.delete_doc("Service Request", sr.name, ignore_permissions=True)
		deleted_sr = True
	else:
		_delete_patient_medical_records_for_reference("Service Request", sr.name)
		deleted_sr = False

	frappe.db.commit()
	return {
		"ok": True,
		"service_request": service_request_name,
		"deleted_service_request": deleted_sr,
		"settlement_mode": settlement_mode,
		"requires_settlement": requires_settlement,
		"sales_order": so_name,
		"cancelled_sales_invoices": billing.get("cancelled_sales_invoices") or [],
		"payment_entry": payment_entry,
		"lab_tests_removed": lab_test_names,
	}


def _unlink_lab_test_sample_collections(lab_test_doc) -> list[str]:
	"""Remove Sample Collection links from a Lab Test before deleting those documents."""
	unlinked: list[str] = []
	for row in lab_test_doc.get("sample_instances") or []:
		sc_name = (getattr(row, "sample_collection", None) or "").strip()
		if sc_name:
			row.sample_collection = None
			unlinked.append(sc_name)

	main_sample = (getattr(lab_test_doc, "sample", None) or "").strip()
	if main_sample:
		lab_test_doc.sample = None
		if main_sample not in unlinked:
			unlinked.append(main_sample)

	return list(dict.fromkeys(unlinked))


def _cancel_sample_collection_doc(sample_collection_name: str) -> None:
	if not sample_collection_name or not frappe.db.exists("Sample Collection", sample_collection_name):
		return
	doc = frappe.get_doc("Sample Collection", sample_collection_name)
	if doc.docstatus == 1:
		doc.cancel()
	elif doc.docstatus == 0:
		frappe.delete_doc(
			"Sample Collection",
			sample_collection_name,
			ignore_permissions=True,
			force=True,
		)


@frappe.whitelist()
def cancel_lab_sample_handling(service_request_name: str | None = None, lab_test_name: str | None = None) -> dict:
	"""Undo sample collection for sample-handling phase only (not after review/results)."""
	_require_lab_roles()

	if not service_request_name and not lab_test_name:
		frappe.throw(_("Service Request or Lab Test is required."))

	lab_test_names: list[str]
	if lab_test_name:
		sr_name = frappe.db.get_value("Lab Test", lab_test_name, "service_request")
		if not sr_name:
			frappe.throw(_("Lab Test is not linked to a Service Request."))
		lab_test_names = [lab_test_name]
		service_request_name = sr_name
	else:
		sr = _get_lab_service_request(service_request_name)
		lab_test_names = [lt["name"] for lt in _linked_lab_tests(sr.name)]

	sr = _get_lab_service_request(service_request_name)
	lab_tests = _linked_lab_tests(sr.name)
	phase = _lab_request_phase(sr, lab_tests)
	if phase != "sample_collected":
		frappe.throw(_("Sample handling can only be cancelled while samples are collected and before review/results."))

	cancelled_samples: list[str] = []
	for name in lab_test_names:
		lt = next((row for row in lab_tests if row["name"] == name), None)
		if not lt:
			continue
		if _lab_test_past_sample_collection(lt):
			frappe.throw(
				_("Lab Test {0} is in review/results and sample handling cannot be cancelled.").format(
					frappe.bold(name)
				)
			)

		doc = frappe.get_doc("Lab Test", name)
		sample_names = _unlink_lab_test_sample_collections(doc)
		_sync_lab_test_sample_status(doc)
		doc.save(ignore_permissions=True)

		for sc_name in sample_names:
			_cancel_sample_collection_doc(sc_name)
			cancelled_samples.append(sc_name)

	frappe.db.commit()
	return {
		"ok": True,
		"service_request": service_request_name,
		"lab_tests": lab_test_names,
		"sample_collections_cancelled": cancelled_samples,
	}


# --------------------------------------------------------------------------- #
# LAB-039 override — System Manager Force Delete / Force Cancel
# --------------------------------------------------------------------------- #
def _log_force_override(
	patient: str | None,
	action: str,
	detail: str | None = None,
	reason: str | None = None,
) -> None:
	"""Record a forced override on the patient timeline so the removal stays auditable.

	Comments on the removed documents are dropped together with them, so the audit
	note is written against the patient instead.
	"""
	if not patient or not frappe.db.exists("Patient", patient):
		return

	note = _("Force {0} by {1}").format(action, frappe.session.user)
	if detail:
		note = f"{note} — {detail}"
	reason = (reason or "").strip()
	if reason:
		note = f"{note}: {reason}"

	frappe.get_doc("Patient", patient).add_comment("Info", note)


def _lab_test_sample_collection_names(lab_test_doc) -> list[str]:
	"""Sample Collection names linked from a Lab Test (read-only)."""
	names: list[str] = []
	for row in lab_test_doc.get("sample_instances") or []:
		sc_name = (getattr(row, "sample_collection", None) or "").strip()
		if sc_name:
			names.append(sc_name)

	main_sample = (getattr(lab_test_doc, "sample", None) or "").strip()
	if main_sample:
		names.append(main_sample)

	return list(dict.fromkeys(names))


def _force_remove_lab_test(lab_test_name: str) -> list[str]:
	"""Remove a lab test past the LAB-039 sample-collection guard.

	Callers must have verified the System Manager role first. Submitted lab tests are
	cancelled before removal and their Sample Collections are cancelled (never deleted)
	so the sample history stays auditable. Returns the retired Sample Collection names.
	"""
	doc = frappe.get_doc("Lab Test", lab_test_name)
	sample_names = _lab_test_sample_collection_names(doc)

	if doc.docstatus == 1:
		# Keep the audit trail: cancel the submitted test before removing it.
		with allow_sample_collection_override():
			doc.cancel()

	_delete_lab_test_dependencies(lab_test_name)

	for sc_name in sample_names:
		_cancel_sample_collection_doc(sc_name)

	with allow_sample_collection_override():
		frappe.delete_doc("Lab Test", lab_test_name, ignore_permissions=True, force=True)

	return sample_names


@frappe.whitelist()
def force_delete_lab_test(lab_test_name: str, reason: str | None = None) -> dict:
	"""System Manager override of LAB-039: delete a lab test that has sample collection.

	Runs the normal delete path (sample collections are cancelled, results/billing are
	retired, the lab request is removed when it was the last test) with the
	sample-collection block lifted, and records who forced it.
	"""
	_require_force_override_roles()
	if not lab_test_name:
		frappe.throw(_("Lab Test name is required."))

	lab_test = frappe.db.get_value(
		"Lab Test",
		lab_test_name,
		["name", "status", "docstatus", "service_request", "template", "patient"],
		as_dict=True,
	)
	if not lab_test:
		frappe.throw(_("Lab Test {0} was not found.").format(frappe.bold(lab_test_name)))

	sr_name = (lab_test.service_request or "").strip()
	sr = _get_lab_service_request(sr_name) if sr_name else None
	linked_before = _linked_lab_tests(sr_name) if sr else []
	visit_name = None
	if sr is not None:
		visit_name = getattr(sr, "order_group", None) or getattr(sr, "patient_visit", None)

	_log_force_override(lab_test.patient, _("delete lab test"), detail=lab_test_name, reason=reason)

	sample_names = _force_remove_lab_test(lab_test_name)
	_remove_lab_tests_from_visit(visit_name, [lab_test_name])

	sr_cleanup = {"deleted_service_request": False, "service_request": sr_name}
	if sr is not None and len(linked_before) <= 1:
		sr_cleanup = _cleanup_service_request_if_empty(sr_name)
	elif sr is not None:
		# Drop the deleted test from the request basket, re-total and re-bill it
		# (submitted lab requests included).
		sr = _get_lab_service_request(sr_name)
		sr_cleanup.update(_sync_lab_request_items_after_test_removal(sr, lab_test.template))

	frappe.db.commit()
	return {
		"deleted": True,
		"lab_test": lab_test_name,
		"sample_collections_cancelled": sample_names,
		**sr_cleanup,
	}


@frappe.whitelist()
def force_cancel_lab_test(lab_test_name: str, reason: str | None = None) -> dict:
	"""System Manager override of LAB-039: cancel a submitted lab test after sample collection.

	The lab test is cancelled (not deleted) and its sample collections are left
	untouched, so the sample and result history stays visible in the lab lists.
	"""
	_require_force_override_roles()
	if not lab_test_name:
		frappe.throw(_("Lab Test name is required."))

	lab_test = frappe.db.get_value(
		"Lab Test",
		lab_test_name,
		["name", "status", "docstatus", "service_request", "patient"],
		as_dict=True,
	)
	if not lab_test:
		frappe.throw(_("Lab Test {0} was not found.").format(frappe.bold(lab_test_name)))
	if cint(lab_test.docstatus) == 2:
		frappe.throw(_("Lab Test {0} is already cancelled.").format(frappe.bold(lab_test_name)))
	if cint(lab_test.docstatus) == 0:
		frappe.throw(
			_("Lab Test {0} is still a draft — use Force Delete instead.").format(
				frappe.bold(lab_test_name)
			)
		)

	doc = frappe.get_doc("Lab Test", lab_test_name)
	_log_force_override(lab_test.patient, _("cancel lab test"), detail=lab_test_name, reason=reason)

	with allow_sample_collection_override():
		doc.cancel()

	frappe.db.commit()
	return {
		"cancelled": True,
		"lab_test": lab_test_name,
		"reason": (reason or "").strip() or None,
	}


@frappe.whitelist()
def force_cancel_lab_request(
	service_request_name: str,
	reason: str | None = None,
	settlement_mode: str | None = None,
) -> dict:
	"""System Manager override of LAB-039: cancel a lab request after sample collection.

	Linked lab tests are force removed (submitted ones are cancelled first, sample
	collections are cancelled), visit charges and billing are retired exactly like the
	normal cancel path. When a paid invoice exists the amount is credited to the
	patient account (or refunded when `settlement_mode` is "refund"); the caller must
	choose, matching the automatic settlement used when the last lab test of a request
	is deleted.
	"""
	_require_force_override_roles()
	sr = _get_lab_service_request(service_request_name)
	lab_tests = _linked_lab_tests(sr.name)
	phase = _lab_request_phase(sr, lab_tests)
	if phase == "cancelled":
		frappe.throw(_("This lab request is already cancelled."))

	settlement_mode = (settlement_mode or "").strip().lower() or None
	if settlement_mode not in (None, "refund", "patient_credit"):
		frappe.throw(_("Settlement mode must be Patient Credit or Refund."))

	requires_settlement = _lab_request_requires_settlement(sr)
	if requires_settlement and not settlement_mode:
		# Mirror the normal cancel path: never pick a settlement silently.
		frappe.throw(_("Choose Patient Credit or Refund to settle the paid invoice."))
	if not requires_settlement:
		settlement_mode = None

	lab_test_names = [lt["name"] for lt in lab_tests]
	_log_force_override(sr.patient, _("cancel lab request"), detail=sr.name, reason=reason)

	sample_names: list[str] = []
	for name in lab_test_names:
		sample_names.extend(_force_remove_lab_test(name))

	visit_name = getattr(sr, "order_group", None) or getattr(sr, "patient_visit", None)
	_remove_lab_tests_from_visit(visit_name, lab_test_names)

	credit_amount = flt(sr.grand_total) or flt(sr.cost) or 0
	paid_amount = _get_service_request_paid_amount(sr)
	billing = _cancel_billing_for_service_request(sr)
	so_name = billing.get("previous_sales_order")

	payment_entry = None
	if settlement_mode == "patient_credit" and paid_amount > 0:
		payment_entry = _apply_patient_credit(
			sr,
			min(paid_amount, credit_amount) if credit_amount > 0 else paid_amount,
			f"Patient credit for force-cancelled lab request {sr.name}",
		)

	_reset_service_request_after_cancel(sr)

	deleted_sr = False
	_delete_patient_medical_records_for_reference("Service Request", sr.name)
	if sr.docstatus == 0:
		frappe.delete_doc("Service Request", sr.name, ignore_permissions=True, force=True)
		deleted_sr = True

	frappe.db.commit()
	return {
		"ok": True,
		"service_request": sr.name,
		"deleted_service_request": deleted_sr,
		"settlement_mode": settlement_mode,
		"requires_settlement": requires_settlement,
		"sales_order": so_name,
		"cancelled_sales_invoices": billing.get("cancelled_sales_invoices") or [],
		"payment_entry": payment_entry,
		"lab_tests_removed": lab_test_names,
		"sample_collections_cancelled": sample_names,
		"reason": (reason or "").strip() or None,
	}

