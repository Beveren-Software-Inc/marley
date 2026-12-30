"""Read-only visit/clinical-note audit. Does not change clinical workflows."""

import re
from html import unescape

import frappe
from frappe import _
from frappe.utils import getdate

from healthcare.api.clinical_note import _enrich_clinical_note_row, _attach_visit_encounter_date
from healthcare.api.patient_visit_practitioner import enrich_patient_visit_practitioner_names
from healthcare.api.patient_visit_type_legacy import apply_legacy_visit_type_fallback


PATIENT_360_ROLES = {"Patient 360 Viewer", "System Manager", "Healthcare Administrator"}


def _require_patient_360_access():
    if frappe.session.user == "Administrator":
        return
    if not PATIENT_360_ROLES.intersection(frappe.get_roles()):
        frappe.throw(_("Not permitted to access Patient 360"), frappe.PermissionError)


def _has_content(value):
    # Empty rich-text paragraphs, whitespace and editor placeholders are not notes.
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", value or "", flags=re.I | re.S)
    if re.search(r"<(img|audio|video)\b", text, flags=re.I):
        return True
    text = unescape(re.sub(r"<[^>]+>", "", text))
    return bool(re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", text))


def _note_text(value):
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", value or "", flags=re.I | re.S)
    text = re.sub(r"<br\b[^>]*>|</(?:p|div|li|tr|h[1-6])\s*>", "\n", text, flags=re.I)
    return unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _note_visit_ids(note):
    for type_field, name_field in (
        ("reference_doctype", "reference_document"),
        ("reference_doc", "reference_name"),
    ):
        doctype, name = note.get(type_field), note.get(name_field)
        if doctype == "Patient Visit" and name:
            yield str(name)
        elif doctype == "VISIT_00_01_HISTORY" and name:
            # Imported history uses <legacy visit id>-<date> keys.
            yield str(name).split("-", 1)[0]


def _audit_rows(visits, notes):
    by_key = {}
    for visit in visits:
        keys = {str(visit[field]) for field in ("name", "old_trans_num", "case_no") if visit.get(field)}
        for key in keys:
            by_key.setdefault((visit.get("patient"), key), []).append(visit["name"])
    written = {}
    for note in notes:
        if note.get("docstatus") == 2:
            continue
        # A linked note counts even when empty — legacy blank visits must show Written.
        for key in _note_visit_ids(note):
            matches = by_key.get((note.get("patient"), key), [])
            # An ambiguous legacy key must never mark several visits as written.
            if len(matches) == 1:
                written.setdefault(matches[0], []).append(note["name"])
    rows = []
    for visit in visits:
        label = visit.get("visit_type_label") or visit.get("visit_type") or ""
        normalized = re.sub(r"[^a-z0-9]+", " ", label.casefold()).strip()
        if normalized in {"pharmacy", "pharmacy visit", "medical report", "medical report visit", "daily auto visit", "auto visit"}:
            continue
        note_names = list(dict.fromkeys(written.get(visit["name"], [])))
        rows.append({
            "visit": visit["name"], "file_no": visit.get("patient"),
            "patient_name": visit.get("patient_name"), "visit_date": str(visit.get("encounter_date") or ""),
            "visit_type": label, "doctor": visit.get("practitioner_name") or visit.get("practitioner"),
            "note_status": "Written" if note_names else "Missing", "notes": note_names,
        })
    return rows


@frappe.whitelist()
def get_clinical_notes_audit(from_date=None, to_date=None, practitioner=None, cost_center=None):
    _require_patient_360_access()
    if not from_date or not to_date:
        frappe.throw(_("Select From Date and To Date"))
    start, end = getdate(from_date), getdate(to_date)
    if start > end:
        frappe.throw(_("From Date must not be after To Date"))
    from healthcare.api.daily_patient_visit import DAILY_AUTO_VISIT_TYPE

    filters = {
        "docstatus": ["!=", 2],
        "status": ["!=", "Cancelled"],
        "encounter_date": ["between", [start, end]],
        "visit_type": ["!=", DAILY_AUTO_VISIT_TYPE],
    }
    if practitioner:
        filters["practitioner"] = practitioner
    if cost_center:
        filters["cost_center"] = cost_center
    # Report-scoped read access; the Viewer role does not grant general DocType access.
    visits = frappe.get_all("Patient Visit", filters=filters, fields=[
        "name", "patient", "patient_name", "encounter_date", "practitioner", "practitioner_name",
        "visit_type", "old_visit_type_", "old_trans_num", "case_no",
    ], order_by="encounter_date desc, encounter_time desc, name desc", limit_page_length=0)
    apply_legacy_visit_type_fallback(visits)
    labels = {r.name: r.visit_type for r in frappe.get_all("Patient Visit Type", fields=["name", "visit_type"], limit_page_length=0)}
    for visit in visits:
        visit["visit_type_label"] = labels.get(visit.get("visit_type")) or visit.get("visit_type_label") or visit.get("visit_type")
    enrich_patient_visit_practitioner_names(visits)
    notes = []
    # One set-based query instead of loading each patient's entire note history.
    # Visit IDs already passed report access above; _audit_rows additionally
    # verifies patient identity and rejects ambiguous legacy aliases.
    patients = sorted({r.patient for r in visits if r.patient})
    keys = sorted({str(visit[field]) for visit in visits for field in ("name", "old_trans_num", "case_no") if visit.get(field)})
    if patients and keys:
        notes = frappe.db.sql("""
            SELECT name, patient, note, docstatus, reference_doctype,
                   reference_document, reference_doc, reference_name
            FROM `tabClinical Note`
            WHERE docstatus != 2 AND patient IN %(patients)s AND (
                (reference_doctype = 'Patient Visit' AND reference_document IN %(keys)s)
                OR (reference_doc = 'Patient Visit' AND reference_name IN %(keys)s)
                OR (reference_doctype = 'VISIT_00_01_HISTORY'
                    AND SUBSTRING_INDEX(reference_document, '-', 1) IN %(keys)s)
                OR (reference_doc = 'VISIT_00_01_HISTORY'
                    AND SUBSTRING_INDEX(reference_name, '-', 1) IN %(keys)s)
            )
            ORDER BY modified DESC
        """, {"patients": patients, "keys": keys}, as_dict=True)
    rows = _audit_rows(visits, notes)
    written = sum(row["note_status"] == "Written" for row in rows)
    note_names = sorted({name for row in rows for name in row["notes"]})
    readable = set(note_names)
    content = {note["name"]: _note_text(note.get("note")) for note in notes if note["name"] in readable}
    for row in rows:
        row["notes"] = [name for name in row["notes"] if name in readable]
        row["note_contents"] = [{"name": name, "text": content[name]} for name in row["notes"]]
    doctors = {r.get("practitioner"): r.get("practitioner_name") or r.get("practitioner") for r in visits if r.get("practitioner")}
    return {"rows": rows, "summary": {"total": len(rows), "written": written, "missing": len(rows) - written},
            "doctors": [{"name": name, "label": label} for name, label in sorted(doctors.items(), key=lambda pair: pair[1] or "")]}


@frappe.whitelist()
def get_patient_360_note(name, visit):
    """Read a note belonging to an eligible audit visit, without broader DocPerms."""
    _require_patient_360_access()
    visit_row = frappe.db.get_value("Patient Visit", visit, [
        "name", "patient", "visit_type", "old_visit_type_", "old_trans_num", "case_no", "docstatus", "status",
    ], as_dict=True)
    from healthcare.api.daily_patient_visit import DAILY_AUTO_VISIT_TYPE

    if (
        not visit_row
        or visit_row.docstatus == 2
        or visit_row.status == "Cancelled"
        or (visit_row.visit_type or "") == DAILY_AUTO_VISIT_TYPE
    ):
        frappe.throw(_("Patient Visit is not available in Patient 360"), frappe.PermissionError)
    doc = frappe.get_doc("Clinical Note", name)
    apply_legacy_visit_type_fallback([visit_row])
    if visit_row.get("visit_type"):
        visit_row["visit_type_label"] = frappe.db.get_value("Patient Visit Type", visit_row["visit_type"], "visit_type") or visit_row["visit_type"]
    matches = _audit_rows([visit_row], [doc.as_dict()])
    if not matches or name not in matches[0]["notes"]:
        frappe.throw(_("Clinical Note is not linked to this Patient 360 visit"), frappe.PermissionError)
    row = _enrich_clinical_note_row(doc.as_dict())
    _attach_visit_encounter_date(row)
    return row
