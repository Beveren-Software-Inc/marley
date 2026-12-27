"""Link already-uploaded documents to the record that references them.

``upload_patient_file`` stored a private ``File`` (``/private/files/…``) with no
``attached_to_doctype`` / ``attached_to_name``. Frappe serves a private File to a
non-owner only through its attached document, so documents added in *Edit
Admission > Documents* / *Patient Documents* answered 403 to every other user and
the customer patched the rows with two temporary scripts ("Link Uploaded
Documents - Admission" / "- Patient").

New saves are linked by ``healthcare.api.uploaded_document_links``; this patch
does the same for the rows already in the database. Idempotent: it only fills
blank links and skips rows whose parent record no longer exists.
"""

from __future__ import annotations

import frappe

from healthcare.api.uploaded_document_links import (
	DOCUMENT_CHILD_DOCTYPE,
	DOCUMENT_URL_FIELD,
)

BATCH_SIZE = 500

#: (parent doctype, parent name, child-table fieldname) of the row that owns a URL.
Owner = tuple[str, str, str]


def execute():
	if not frappe.db.table_exists(DOCUMENT_CHILD_DOCTYPE):
		return

	linked = 0
	last_name = ""

	while True:
		rows = frappe.get_all(
			DOCUMENT_CHILD_DOCTYPE,
			filters={"name": [">", last_name], DOCUMENT_URL_FIELD: ["is", "set"]},
			fields=["name", "parenttype", "parent", "parentfield", DOCUMENT_URL_FIELD],
			order_by="name asc",
			limit_page_length=BATCH_SIZE,
			ignore_permissions=True,
		)
		if not rows:
			break
		last_name = rows[-1]["name"]

		# One URL can appear on several rows; the first parent wins (same rule as
		# the on_update hook — never steal a File from a document that owns it).
		owner_by_url: dict[str, Owner] = {}
		for row in rows:
			url = (row.get(DOCUMENT_URL_FIELD) or "").strip()
			if not url or not row.get("parenttype") or not row.get("parent"):
				continue
			if not url.startswith(("/", "http://", "https://")):
				continue
			owner_by_url.setdefault(
				url, (row["parenttype"], row["parent"], row.get("parentfield") or DOCUMENT_URL_FIELD)
			)
		if not owner_by_url:
			continue

		owner_by_url = _drop_missing_parents(owner_by_url)
		if not owner_by_url:
			continue

		files = frappe.db.sql(
			"""
			SELECT name, file_url
			FROM `tabFile`
			WHERE file_url IN %(urls)s
				AND IFNULL(attached_to_doctype, '') = ''
				AND IFNULL(attached_to_name, '') = ''
			""",
			{"urls": tuple(owner_by_url)},
			as_dict=True,
		)
		for file in files:
			doctype, docname, fieldname = owner_by_url[file.file_url]
			frappe.db.set_value(
				"File",
				file.name,
				{
					"attached_to_doctype": doctype,
					"attached_to_name": docname,
					"attached_to_field": fieldname,
				},
				update_modified=False,
			)
			linked += 1

		frappe.db.commit()

	frappe.db.commit()
	print(f"link_uploaded_documents_to_parents: linked {linked} file(s)")


def _drop_missing_parents(owner_by_url: dict[str, Owner]) -> dict[str, Owner]:
	"""Remove references whose parent record was deleted."""
	names_by_doctype: dict[str, set[str]] = {}
	for doctype, docname, _fieldname in owner_by_url.values():
		names_by_doctype.setdefault(doctype, set()).add(docname)

	existing: dict[str, set[str]] = {}
	for doctype, names in names_by_doctype.items():
		if not frappe.db.exists("DocType", doctype):
			existing[doctype] = set()
			continue
		existing[doctype] = set(
			frappe.get_all(
				doctype,
				filters={"name": ["in", sorted(names)]},
				pluck="name",
				limit_page_length=0,
				ignore_permissions=True,
			)
		)

	return {
		url: owner
		for url, owner in owner_by_url.items()
		if owner[1] in existing.get(owner[0], set())
	}
