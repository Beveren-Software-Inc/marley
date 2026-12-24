"""Dated Medical Supervision inclusion and daily coverage, stored in admission Comments.

No clinical rates or posted accounting documents are changed here.
"""
import hashlib
import html
import json
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, today

INCLUSION = "medical_supervision_inclusion"
DAY = "medical_supervision_package_day"


def _read(admission, subject):
    rows = frappe.get_all("Comment", filters={
        "reference_doctype": "Inpatient Admission", "reference_name": admission,
        "comment_type": "Comment", "subject": subject,
    }, fields=["content", "creation"], order_by="creation asc", limit_page_length=0)
    result = []
    for row in rows:
        match = re.search(r"<pre[^>]*>(.*?)</pre>", row.content or "", re.S)
        try:
            data = json.loads(html.unescape(match.group(1))) if match else {}
        except (ValueError, TypeError):
            continue
        if data.get("admission") == admission:
            result.append(data)
    return result


def _write(admission, subject, payload, name=None):
    doc = frappe.get_doc({"doctype": "Comment", "comment_type": "Comment",
        "reference_doctype": "Inpatient Admission", "reference_name": admission,
        "subject": subject,
        "content": "<p>Medical Supervision package coverage</p><pre>"
            + html.escape(json.dumps(payload), quote=False) + "</pre>"})
    doc.insert(ignore_permissions=True, **({"set_name": name} if name else {}))


def sync_quotation_inclusion(doc, method=None):
    """Keep toggle dates across draft reuse/package changes; never backdate."""
    admission = doc.get("custom_inpatient_admission")
    if not admission or cint(doc.get("docstatus")) == 2:
        return
    if not doc.meta.has_field("custom_include_medical_supervision"):
        return
    from healthcare.api.package_service_coverage import applicable_quotation
    adm = frappe.get_doc("Inpatient Admission", admission)
    # New package-change quotations are activated just after insertion.
    old = doc.get_doc_before_save()
    if old and cint(old.get("custom_include_medical_supervision")) == cint(doc.get("custom_include_medical_supervision")):
        return
    frappe.db.get_value("Inpatient Admission", admission, "name", for_update=True)
    changes = inclusion_history(admission)
    enabled = bool(cint(doc.get("custom_include_medical_supervision")))
    if changes and changes[-1]["enabled"] == enabled and changes[-1].get("quotation") == doc.name:
        return
    if not changes and not enabled:
        return
    # Existing unrelated quotations cannot change the active admission coverage.
    if old:
        active = applicable_quotation(adm)
        if not active or active.name != doc.name:
            frappe.throw(_("Only the active admission quotation can change Medical Supervision inclusion."))
    _write(admission, "Medical Supervision inclusion", dict(
        event=INCLUSION, admission=admission, quotation=doc.name, enabled=enabled,
        effective_date=str(getdate(today())), changed_at=str(now_datetime()), user=frappe.session.user))


def inclusion_history(admission):
    return [r for r in _read(admission, "Medical Supervision inclusion") if r.get("event") == INCLUSION]


def _quotation(admission):
    from healthcare.api.package_service_coverage import applicable_quotation
    return applicable_quotation(frappe.get_doc("Inpatient Admission", admission))


def has_inclusion(admission):
    if inclusion_history(admission):
        return True
    quote = _quotation(admission)
    return bool(quote and cint(quote.get("custom_include_medical_supervision")))


def coverage_on(admission, day):
    day = getdate(day)
    changes = inclusion_history(admission)
    if changes:
        applicable = [r for r in changes if getdate(r["effective_date"]) <= day]
        return applicable[-1] if applicable and applicable[-1]["enabled"] else None
    # Compatibility for a checked quotation saved before the hook was installed:
    # never grant dates before that quotation's creation.
    quote = _quotation(admission)
    if quote and cint(quote.get("custom_include_medical_supervision")) and quote.get("creation") and getdate(quote.creation) <= day:
        return dict(quotation=quote.name)
    return None


def day_records(admission, template=None):
    return {getdate(r["service_date"]): r for r in _read(admission, "Medical Supervision covered day")
        if r.get("event") == DAY and (not template or r.get("template") == template)}


def billed_dates(admission, template, start, end):
    """Identify existing SO/SI periods; never discount an already billed day."""
    from healthcare.api.reception_reports import _admission_sales_orders, _admission_sales_invoices
    item = frappe.db.get_value("Healthcare Service Template", template, "item_code")
    if not item:
        return set()
    orders = _admission_sales_orders(admission)
    order_names = [r.name for r in orders]
    invoices = _admission_sales_invoices(admission, order_names)
    dates = set()
    for dt, docs in (("Sales Order", orders), ("Sales Invoice", invoices)):
        # Read only the supervision lines; opening every order in full is slow on long stays.
        parents = {ref.name: ref for ref in docs}
        lines = frappe.get_all(f"{dt} Item", filters={
            "parent": ["in", list(parents)], "parenttype": dt, "item_code": item,
        }, fields=["parent", "item_code", "qty", "description"] + (["sales_order"] if dt == "Sales Invoice" else []),
            order_by="parent, idx", limit_page_length=0) if parents else []
        for row in lines:
            bill = parents[row.parent]
            if row.item_code != item or (dt == "Sales Invoice" and row.get("sales_order") in order_names):
                continue
            qty = max(cint(row.qty), 0)
            if not qty:
                continue
            period = re.search(r"\((\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})\)", row.get("description") or "")
            if period:
                first, last = map(getdate, period.groups())
                if (last - first).days + 1 != qty:
                    frappe.throw(_("Medical Supervision billed period does not match its quantity. Review {0}.").format(bill.name))
            elif qty == 1:
                first = last = getdate(bill.get("transaction_date") or bill.get("posting_date"))
            else:
                # Existing catch-up orders without a readable period: retain
                # the established admission-start/quantity allocation.
                from healthcare.api.package_charge_to_today import _admission_start_date
                admission_start = _admission_start_date(frappe.get_doc("Inpatient Admission", admission)) or getdate(start)
                first, last = admission_start, getdate(add_days(admission_start, qty - 1))
            dates.update(getdate(add_days(first, i)) for i in range((last - first).days + 1))
    return {d for d in dates if getdate(start) <= d <= getdate(end)}


def plan(admission, template, start, end):
    start, end = getdate(start), getdate(end)
    records = day_records(admission, template)
    bills = billed_dates(admission, template, start, end)
    covered, chargeable = [], []
    for i in range(max((end - start).days + 1, 0)):
        day = getdate(add_days(start, i))
        if day in bills or day in records:
            continue
        decision = coverage_on(admission, day)
        (covered if decision else chargeable).append(day)
    return dict(covered=covered, chargeable=chargeable, billed=bills, recorded=records)


def record_day(admission, template, day, amount, quotation=None):
    day = getdate(day)
    if day > getdate(today()):
        frappe.throw(_("Future Medical Supervision cannot be recorded as performed."))
    frappe.db.get_value("Inpatient Admission", admission, "name", for_update=True)
    token = json.dumps([admission, template, str(day)], separators=(",", ":"))
    name = "MSPKG-" + hashlib.sha256(token.encode()).hexdigest()[:32]
    if frappe.db.exists("Comment", name):
        return name
    _write(admission, "Medical Supervision covered day", dict(
        event=DAY, admission=admission, template=template, service_date=str(day),
        amount=flt(amount), quotation=quotation), name)
    return name


def cover_day(admission, template, day, amount):
    """None means normal billing; a result means no new billing is needed."""
    if not has_inclusion(admission):
        return None
    frappe.db.get_value("Inpatient Admission", admission, "name", for_update=True)
    day = getdate(day)
    state = plan(admission, template, day, day)
    if day in state["billed"]:
        frappe.throw(_("Medical Supervision is already billed for {0}. Use the existing billing document.").format(day))
    if day in state["recorded"]:
        return dict(covered_by_package=True, already_recorded=True)
    if day not in state["covered"]:
        return None
    decision = coverage_on(admission, day)
    record_day(admission, template, day, amount, decision.get("quotation"))
    return dict(covered_by_package=True, quotation=decision.get("quotation"))


def process_window(admission, template, start, end, rate):
    """Split only covered windows; keep uncovered catch-up segments as orders."""
    from healthcare.api.medical_supervision import bill_medical_supervision_days
    frappe.db.get_value("Inpatient Admission", admission, "name", for_update=True)
    end = min(getdate(end), getdate(today()))
    state = plan(admission, template, start, end)
    for day in state["covered"]:
        decision = coverage_on(admission, day)
        record_day(admission, template, day, rate, decision.get("quotation"))
    groups = []
    for day in state["chargeable"]:
        if groups and day == getdate(add_days(groups[-1][-1], 1)):
            groups[-1].append(day)
        else:
            groups.append([day])
    created = [bill_medical_supervision_days(admission, template, len(days), rate=rate,
        billing_date=days[-1], from_date=days[0], to_date=days[-1], _coverage_checked=True) for days in groups]
    days = len(state["chargeable"])
    return dict(created=created, skipped=[], days_charged=days, amount=flt(rate) * days,
        amount_per_day=rate, template=template, from_date=str(start), to_date=str(end),
        days_covered=len(state["covered"]), covered_amount=flt(rate) * len(state["covered"]),
        covered_by_package=bool(state["covered"] or state["recorded"]),
        sales_order=created[0]["sales_order"] if len(created) == 1 else None,
        message=_("Medical Supervision: {0} billed day(s), {1} package-covered day(s).").format(days, len(state["covered"])))


def soa_covered(admission, from_date=None, to_date=None):
    rows = []
    records = {(r["template"], r["service_date"]): r
        for r in _read(admission, "Medical Supervision covered day") if r.get("event") == DAY}
    # Distinct template/day records use recorded amounts, never current prices.
    for (_, date), event in records.items():
        day = getdate(date)
        if (from_date and day < getdate(from_date)) or (to_date and day > getdate(to_date)):
            continue
        template = event["template"]
        if day in billed_dates(admission, template, day, day):
            continue
        amount = flt(event["amount"])
        rows.append(dict(item_code=template, item_name=frappe.db.get_value(
            "Healthcare Service Template", template, "service_name") or template,
            category="Medical Supervision", rate=amount, qty=1, frequency=1,
            amount=amount, discount_amount=amount, covered_by_package=True,
            service_category="medical_supervision", service_date=str(day)))
    grouped = {}
    for row in rows:
        key = (row["item_code"], row["rate"])
        if key not in grouped:
            grouped[key] = dict(row, qty=0, frequency=0, amount=0, discount_amount=0)
        target = grouped[key]
        target["qty"] += 1
        target["frequency"] += 1
        target["amount"] += row["amount"]
        target["discount_amount"] += row["discount_amount"]
    rows = list(grouped.values())
    return dict(amount=sum(r["amount"] for r in rows), rows=rows)
