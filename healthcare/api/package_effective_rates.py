"""Dated room-rate snapshots; existing posted charges are never rewritten."""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from healthcare.api.package_change_history import get_package_changes


def validate_effective_date(admission, effective_from, changes):
    from healthcare.api.package_charge_to_today import (
        _admission_start_date, _days_already_billed, _last_package_billed_to_date,
    )

    if not effective_from:
        if any(change.get("effective_from") for change in changes):
            frappe.throw(_("Effective From is required after a dated package change."))
        return None
    try:
        date = getdate(effective_from)
    except (ValueError, TypeError):
        frappe.throw(_("Enter a valid Effective From date."))
    start = _admission_start_date(admission)
    if not start or date < start:
        frappe.throw(_("Effective From cannot precede the admission date."))
    billed_to = _last_package_billed_to_date(admission.name)
    first_unbilled = add_days(start, _days_already_billed(admission.name))
    if billed_to:
        first_unbilled = max(first_unbilled, add_days(getdate(billed_to), 1))
    if date < first_unbilled:
        frappe.throw(_("Effective From overlaps already billed stay days. Select {0} or later.").format(first_unbilled))
    dated = [getdate(c["effective_from"]) for c in changes if c.get("effective_from")]
    if dated and date < max(dated):
        frappe.throw(_("Effective From cannot precede the previous dated package change."))
    end = admission.get("expected_discharge")
    if end and date > getdate(end):
        frappe.throw(_("Extend the expected stay before selecting this Effective From date."))
    return str(date)


def billing_snapshot(admission, package, mode, rate, quotation=None):
    from healthcare.api.inpatient_admission import _resolve_package_quotation_item
    from healthcare.api.package_charge_to_today import _package_line_from_quotation

    line = _package_line_from_quotation(quotation) if quotation else None
    item = ({"item_code": line.item_code, "item_name": line.get("item_name"),
             "description": line.get("description")} if line else
            _resolve_package_quotation_item(admission, package_name=package))
    return {"package": package, "mode": mode, "rate": rate,
            "quotation": quotation.name if quotation else None, "item": item}


def package_rate_segments(admission, from_date, to_date, changes=None):
    """Return inclusive, non-overlapping ranges, or [] for the legacy workflow."""
    changes = get_package_changes(admission) if changes is None else changes
    dated = sorted((c for c in reversed(changes) if c.get("effective_from")),
                   key=lambda c: c["effective_from"])
    if not dated or not from_date or not to_date:
        return []
    start, end = getdate(from_date), getdate(to_date)
    if start > end:
        return []
    snapshot = dated[0].get("previous_billing")
    result = []

    def append(left, right, selected):
        if left > right:
            return
        if not selected or flt(selected.get("rate")) <= 0 or not selected.get("item", {}).get("item_code"):
            frappe.throw(_("Earlier unbilled days have no saved room rate. Review the package history before charging."))
        days = (right - left).days + 1
        result.append({**selected, "from_date": str(left), "to_date": str(right),
                       "days": days, "amount": flt(flt(selected["rate"]) * days, 2)})

    cursor = start
    for change in dated:
        date = getdate(change["effective_from"])
        if date > end:
            break
        if date > cursor:
            append(cursor, add_days(date, -1), snapshot)
            cursor = date
        snapshot = change.get("new_billing")
    append(cursor, end, snapshot)
    return result
