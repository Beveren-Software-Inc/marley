"""Isolated audit classification tests; no database writes or Frappe site needed."""

import ast
import json
import re
import unittest
from datetime import date
from html import unescape
from pathlib import Path
from unittest.mock import MagicMock


source = ast.parse(Path(__file__).with_name("clinical_notes_audit.py").read_text())
namespace = {"re": re, "unescape": unescape}
namespace['PATIENT_360_ROLES'] = ast.literal_eval(next(node.value for node in source.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'PATIENT_360_ROLES' for target in node.targets)))
functions = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name.startswith("_")]
exec(compile(ast.Module(body=functions, type_ignores=[]), "clinical_notes_audit.py", "exec"), namespace)


class ClinicalNotesAuditTest(unittest.TestCase):
    def visit(self, name="V1", patient="P1", **kwargs):
        return dict(name=name, patient=patient, visit_type="Followup", **kwargs)

    def note(self, **kwargs):
        return dict({"name": "N1", "patient": "P1", "note": "<p>Reviewed patient</p>", "docstatus": 0,
                     "reference_doctype": "Patient Visit", "reference_document": "V1"}, **kwargs)

    def rows(self, visits=None, notes=None):
        return namespace["_audit_rows"](visits or [self.visit()], notes or [])

    def test_draft_with_content_is_written(self):
        row = self.rows(notes=[self.note()])[0]
        self.assertEqual(row["note_status"], "Written")
        self.assertEqual(row["notes"], ["N1"])

    def test_submitted_with_content_is_written(self):
        self.assertEqual(self.rows(notes=[self.note(docstatus=1)])[0]["note_status"], "Written")

    def test_empty_html_linked_note_is_written(self):
        # Legacy blank visit stubs still count as Written once linked.
        for value in (None, "", "<p><br></p>", "<p>&nbsp; \u200b</p>", "<script>test</script>"):
            with self.subTest(value=value):
                self.assertEqual(self.rows(notes=[self.note(note=value)])[0]["note_status"], "Written")

    def test_no_note_or_cancelled_note_is_missing(self):
        self.assertEqual(self.rows()[0]["note_status"], "Missing")
        self.assertEqual(self.rows(notes=[self.note(docstatus=2)])[0]["note_status"], "Missing")

    def test_no_patient_or_date_only_matching(self):
        for note in (self.note(reference_document="V2"), self.note(patient="P2"),
                     self.note(reference_doctype="Inpatient Admission"), self.note(reference_document=None)):
            self.assertEqual(self.rows(notes=[note])[0]["note_status"], "Missing")

    def test_old_reference_field_pair(self):
        note = self.note(reference_doctype=None, reference_document=None, reference_doc="Patient Visit", reference_name="V1")
        self.assertEqual(self.rows(notes=[note])[0]["note_status"], "Written")

    def test_legacy_history_reference(self):
        note = self.note(reference_doctype="VISIT_00_01_HISTORY", reference_document="123-2026-12-12")
        row = self.rows(visits=[self.visit(old_trans_num="123")], notes=[note])[0]
        self.assertEqual(row["note_status"], "Written")

    def test_ambiguous_legacy_reference_does_not_mark_two_visits(self):
        visits = [self.visit(old_trans_num="123"), self.visit(name="V2", old_trans_num="123")]
        note = self.note(reference_doctype="VISIT_00_01_HISTORY", reference_document="123-2026-12-12")
        self.assertEqual([r["note_status"] for r in self.rows(visits, [note])], ["Missing", "Missing"])

    def test_repeated_alias_on_same_visit_is_not_ambiguous(self):
        row = self.rows([self.visit(old_trans_num="V1", case_no="V1")], [self.note()])[0]
        self.assertEqual(row["note_status"], "Written")

    def test_exclusions_and_ordinary_visits(self):
        for label in ("Pharmacy", "PHARMACY", "Medical Report,", "Medical Report", "Daily Auto Visit"):
            visit = self.visit()
            visit["visit_type"] = label
            self.assertEqual(self.rows([visit]), [])
        self.assertEqual(len(self.rows()), 1)

    def test_multiple_notes_count_visit_once(self):
        rows = self.rows(notes=[self.note(), self.note(name="N2"), self.note()])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["notes"], ["N1", "N2"])

    def test_image_content_is_written(self):
        self.assertEqual(self.rows(notes=[self.note(note='<p><img src="/files/note.png"></p>')])[0]["note_status"], "Written")

    def test_preview_text_is_plain_and_preserves_paragraphs(self):
        self.assertEqual(namespace["_note_text"]('<p>First &amp; second</p><p>Next</p><script>bad()</script>'), 'First & second\nNext')


class AuditApiTest(unittest.TestCase):
    visit = ClinicalNotesAuditTest.visit
    note = ClinicalNotesAuditTest.note

    def setUp(self):
        class Row(dict):
            __getattr__ = dict.get

        self.frappe = MagicMock()
        def throw(message, exc=ValueError):
            raise exc(message)
        self.frappe.throw.side_effect = throw
        self.frappe.PermissionError = PermissionError
        self.frappe.session.user = 'audit-test@example.invalid'
        self.frappe.get_roles.return_value = ['Patient 360 Viewer']
        self.frappe.has_permission.return_value = True
        self.frappe.get_list.side_effect = lambda doctype, **kwargs: [Row(self.visit(encounter_date="2026-12-12", practitioner="D1"))] if doctype == 'Patient Visit' else ['N1']
        self.frappe.get_all.side_effect = lambda doctype, **kwargs: [Row(self.visit(encounter_date="2026-12-12", practitioner="D1"))] if doctype == 'Patient Visit' else []
        self.frappe.db.sql.return_value = [self.note()]
        scope = dict(namespace, frappe=self.frappe, _=lambda value: value, getdate=date.fromisoformat,
                     _enrich_clinical_note_row=lambda row: row, _attach_visit_encounter_date=lambda row: None,
                     apply_legacy_visit_type_fallback=lambda rows: rows,
                     enrich_patient_visit_practitioner_names=lambda rows: rows)
        functions = [node for node in source.body if isinstance(node, ast.FunctionDef)]
        for function in functions:
            function.decorator_list = []
        exec(compile(ast.Module(body=functions, type_ignores=[]), "clinical_notes_audit.py", "exec"), scope)
        self.run_report = scope["get_clinical_notes_audit"]
        self.open_note = scope['get_patient_360_note']

    def test_api_summary_and_filters(self):
        result = self.run_report("2026-12-12", "2026-12-12", practitioner="D1", cost_center="Branch")
        self.assertEqual(result["summary"], {"total": 1, "written": 1, "missing": 0})
        filters = self.frappe.get_all.call_args_list[0].kwargs["filters"]
        self.assertEqual(filters["practitioner"], "D1")
        self.assertEqual(filters["cost_center"], "Branch")
        self.frappe.has_permission.assert_not_called()
        self.assertNotIn("note", result["rows"][0])
        self.assertEqual(result['rows'][0]['note_contents'], [{'name': 'N1', 'text': 'Reviewed patient'}])
        self.frappe.db.sql.assert_called_once()
        query, params = self.frappe.db.sql.call_args.args
        self.assertIn('SUBSTRING_INDEX', query)
        self.assertEqual(params, {'patients': ['P1'], 'keys': ['V1']})

    def test_api_invalid_dates(self):
        for start, end in ((None, None), ("2026-12-13", "2026-12-12")):
            with self.assertRaises(ValueError):
                self.run_report(start, end)
        self.frappe.get_all.assert_not_called()

    def test_api_no_visits_does_not_read_notes(self):
        self.frappe.get_all.side_effect = None
        self.frappe.get_all.return_value = []
        result = self.run_report("2026-12-12", "2026-12-12")
        self.assertEqual(result["summary"]["total"], 0)
        self.frappe.db.sql.assert_not_called()
        self.assertTrue(all(call.args[0] != "Clinical Note" for call in self.frappe.get_all.call_args_list))

    def test_viewer_does_not_need_general_document_permissions(self):
        self.frappe.has_permission.return_value = False
        result = self.run_report("2026-12-12", "2026-12-12")
        self.assertEqual(result["rows"][0]["note_status"], "Written")
        self.assertEqual(result["rows"][0]["notes"], ['N1'])
        self.assertEqual(result["rows"][0]["note_contents"], [{'name':'N1', 'text':'Reviewed patient'}])

    def test_only_approved_roles_can_read_report(self):
        for role in ['Patient 360 Viewer', 'System Manager', 'Healthcare Administrator']:
            self.frappe.get_roles.return_value = [role]
            self.assertEqual(self.run_report('2026-12-12', '2026-12-12')['summary']['total'], 1)

    def test_unauthorized_roles_cannot_read_report_or_note(self):
        for role in ['Doctor', 'Reception', 'Nurse', 'Website Manager', 'Guest']:
            self.frappe.get_roles.return_value = [role]
            with self.assertRaises(PermissionError):
                self.run_report('2026-12-12', '2026-12-12')
            with self.assertRaises(PermissionError):
                self.open_note('N1','V1')
        self.frappe.db.sql.assert_not_called()
        self.frappe.get_all.assert_not_called()
        self.frappe.get_doc.assert_not_called()

    def test_builtin_administrator_can_read(self):
        self.frappe.session.user = 'Administrator'
        self.frappe.get_roles.return_value = []
        self.assertEqual(self.run_report('2026-12-12', '2026-12-12')['summary']['total'], 1)

    def prepare_note(self, **changes):
        class Row(dict):
            __getattr__ = dict.get
        self.frappe.db.get_value.side_effect = lambda doctype, *args, **kwargs: Row(self.visit(docstatus=0, status='Open')) if doctype == 'Patient Visit' else 'Followup'
        self.frappe.get_doc.return_value.as_dict.return_value = self.note(**changes)

    def test_viewer_can_open_linked_note(self):
        self.prepare_note()
        self.assertEqual(self.open_note('N1','V1')['name'],'N1')

    def test_other_patient_or_unlinked_or_cancelled_note_is_rejected(self):
        for fields in [{'patient':'P2'}, {'reference_document':'V2'}, {'docstatus':2}, {'note':''}]:
            self.prepare_note(**fields)
            with self.assertRaises(PermissionError):
                self.open_note('N1','V1')

    def test_role_is_shipped_as_filtered_fixture(self):
        root = Path(__file__).resolve().parents[1]
        fixture = json.loads((root / 'fixtures/role.json').read_text())
        self.assertEqual([row['name'] for row in fixture], ['Patient 360 Viewer'])
        hooks = ast.parse((root / 'hooks.py').read_text())
        fixtures = ast.literal_eval(next(node.value for node in hooks.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'fixtures' for target in node.targets)))
        self.assertIn({'doctype':'Role','filters':[['name','=','Patient 360 Viewer']]}, fixtures)


if __name__ == "__main__":
    unittest.main()
