# Copyright (c) 2026, Healthcare contributors
"""Link SPA-uploaded Files to the record that references them.

``healthcare.api.common.upload_patient_file`` stores every upload as a private
``File`` (``/private/files/…``) and the SPA only writes the returned URL into a
document field or a ``Patient Upload Document`` row — nothing used to set
``attached_to_doctype`` / ``attached_to_name``. Frappe lets a private File be read
by someone other than its owner only when it is attached to a document that user
can read (``frappe/core/doctype/file/file.py::has_permission``), so a document
added in *Edit Admission > Documents* answered 403 Forbidden to every doctor,
nurse and receptionist while the uploader could still open it.

Saving the parent now mirrors Desk's attach control: every File referenced by an
Attach field or a ``Patient Upload Document`` row of the saved document is
stamped with ``attached_to_doctype`` / ``attached_to_name`` /
``attached_to_field``. Blank links are filled and existing ones are left alone,
so a File that already belongs to another document is never stolen. Read access
then follows the parent record (anyone who can read the admission can open its
documents) while the files themselves stay private — no republishing to
``/files/…``.

Uploads that already know their document (edit screens) are linked straight away
by ``upload_patient_file(doctype=…, docname=…, fieldname=…)``; everything else is
linked here when the document is saved. Rows saved before this existed are
handled by ``healthcare.patches.v16_0.link_uploaded_documents_to_parents``.
"""

from __future__ import annotations

import frappe
from frappe.utils import cstr

ATTACH_FIELDTYPES = ("Attach", "Attach Image")
DOCUMENT_CHILD_DOCTYPE = "Patient Upload Document"
DOCUMENT_URL_FIELD = "document"

#: Never worth scanning: these doctypes store templates/metadata, not uploads.
SKIP_DOCTYPES = frozenset(
	{
		"File",
		"Version",
		"Deleted Document",
		"DocType",
		"DocField",
		"Custom Field",
		"Property Setter",
		"Module Def",
		"Print Format",
		"Email Template",
	}
)


def _looks_like_file_url(value: str) -> bool:
	"""True for a stored file reference (``/files/…``, ``/private/files/…``, URL).

	Inline ``data:`` signatures are not Files, so they are ignored.
	"""
	return bool(value) and value.startswith(("/", "http://", "https://"))


def uploaded_file_references(doc) -> list[tuple[str, str]]:
	"""``[(file_url, fieldname)]`` for every upload ``doc`` points at.

	``fieldname`` is the Attach field for a single attachment, or the child-table
	fieldname (``e_signatures``, ``patient_document``, …) for a
	``Patient Upload Document`` row — the same values Desk stores in
	``File.attached_to_field``. Reads the document only; no database query.
	"""
	references: list[tuple[str, str]] = []
	for df in doc.meta.fields:
		if df.fieldtype in ATTACH_FIELDTYPES:
			value = cstr(doc.get(df.fieldname)).strip()
			if _looks_like_file_url(value):
				references.append((value, df.fieldname))
		elif df.fieldtype == "Table" and df.options == DOCUMENT_CHILD_DOCTYPE:
			for row in doc.get(df.fieldname) or []:
				value = cstr(row.get(DOCUMENT_URL_FIELD)).strip()
				if _looks_like_file_url(value):
					references.append((value, df.fieldname))
	return references


def link_uploaded_files(doctype: str, docname: str, references) -> int:
	"""Attach still-unlinked Files from ``references`` to ``doctype``/``docname``.

	Returns the number of ``File`` rows linked. A File that already has
	``attached_to_doctype`` / ``attached_to_name`` is never re-pointed.
	"""
	if not (doctype and docname and references):
		return 0

	field_by_url: dict[str, str] = {}
	for file_url, fieldname in references:
		field_by_url.setdefault(file_url, fieldname)
	if not field_by_url:
		return 0

	files = frappe.get_all(
		"File",
		filters={"file_url": ["in", list(field_by_url)]},
		fields=["name", "file_url", "attached_to_doctype", "attached_to_name"],
		limit_page_length=0,
		ignore_permissions=True,
	)

	linked = 0
	for file in files:
		if cstr(file.attached_to_doctype).strip() or cstr(file.attached_to_name).strip():
			continue
		frappe.db.set_value(
			"File",
			file.name,
			{
				"attached_to_doctype": doctype,
				"attached_to_name": docname,
				"attached_to_field": field_by_url.get(file.file_url),
			},
			update_modified=False,
		)
		linked += 1

	return linked


def link_uploaded_files_on_update(doc, method=None):
	"""``on_update`` hook: keep uploads linked to the record that saved them.

	Covers save, insert and submit. The reference scan is in-memory, so documents
	without an Attach value (the vast majority of saves) never touch the database.
	A failure here must never fail the save of a clinical record.
	"""
	if doc.doctype in SKIP_DOCTYPES:
		return
	try:
		references = uploaded_file_references(doc)
		if not references:
			return
		link_uploaded_files(doc.doctype, doc.name, references)
	except Exception:  # noqa: BLE001 - a missing link must never fail a clinical save
		frappe.log_error(frappe.get_traceback(), "link_uploaded_files_on_update")
