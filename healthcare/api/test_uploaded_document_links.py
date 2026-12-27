# Copyright (c) 2026, Healthcare contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from healthcare.api.common import _upload_attachment_target
from healthcare.api.uploaded_document_links import (
	link_uploaded_files,
	uploaded_file_references,
)


class TestUploadedFileReferences(UnitTestCase):
	"""Uploads must carry the record they belong to, or non-owners get 403."""

	def _admission(self, *urls):
		doc = frappe.new_doc("Inpatient Admission")
		for url in urls:
			doc.append("e_signatures", {"file_name": "doc", "document": url})
		return doc

	def test_child_row_documents_are_reported_with_the_table_fieldname(self):
		doc = self._admission("/private/files/a.png", "/private/files/b.pdf")
		self.assertEqual(
			uploaded_file_references(doc),
			[("/private/files/a.png", "e_signatures"), ("/private/files/b.pdf", "e_signatures")],
		)

	def test_inline_data_signature_is_not_a_file(self):
		doc = frappe.new_doc("Inpatient Admission")
		doc.signature = "data:image/png;base64,AAAA"
		self.assertEqual(uploaded_file_references(doc), [])

	def test_document_without_uploads_has_no_references(self):
		self.assertEqual(uploaded_file_references(frappe.new_doc("Inpatient Admission")), [])

	def test_blank_rows_are_skipped(self):
		doc = self._admission("/private/files/a.png")
		doc.append("e_signatures", {"file_name": "no file", "document": None})
		self.assertEqual(uploaded_file_references(doc), [("/private/files/a.png", "e_signatures")])

	def test_linking_needs_both_a_document_and_references(self):
		self.assertEqual(link_uploaded_files("", "", [("/private/files/a.png", "e_signatures")]), 0)
		self.assertEqual(link_uploaded_files("Inpatient Admission", "HP-0001", []), 0)


class TestUploadAttachmentTarget(UnitTestCase):
	"""Optional ``doctype`` / ``docname`` / ``fieldname`` on upload_patient_file."""

	def test_no_target_without_doctype_and_docname(self):
		self.assertEqual(_upload_attachment_target(), {})
		self.assertEqual(_upload_attachment_target("Inpatient Admission", "", "e_signatures"), {})

	def test_unknown_doctype_leaves_the_file_unlinked(self):
		self.assertEqual(_upload_attachment_target("No Such Doctype", "x", "y"), {})

	def test_missing_document_leaves_the_file_unlinked(self):
		target = _upload_attachment_target("Inpatient Admission", "no-such-admission", "e_signatures")
		self.assertEqual(target, {})
