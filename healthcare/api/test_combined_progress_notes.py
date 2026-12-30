# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from healthcare.api import clinical_note
from healthcare.api.op_clinical_timeline import _dedupe_progress_notes

SCOPE = "healthcare.api.common.resolve_cost_center_filter"


class TestCombinedProgressNotes(UnitTestCase):
    """Patient Progress Notes lists every specialty for the selected branch and care type."""

    def _notes(self, *types):
        return [
            {
                "name": f"CN-{i}",
                "patient": "P1",
                "posting_date": "2026-12-23 10:00:00",
                "clinical_note_type": note_type,
                "note": "Patient is stable and sleeping well",
            }
            for i, note_type in enumerate(types)
        ]

    def test_same_text_from_two_specialties_is_kept(self):
        notes = self._notes("Doctor Progress Note", "Psychologist Note")
        self.assertEqual(len(_dedupe_progress_notes(notes)), 2)

    def test_same_text_from_one_specialty_is_still_collapsed(self):
        notes = self._notes("Doctor Progress Note", "Doctor Progress Note")
        self.assertEqual(len(_dedupe_progress_notes(notes)), 1)

    def test_ip_without_admission_lists_only_admission_notes(self):
        filters, or_filters = clinical_note._clinical_note_list_filters(
            {"patient": "P1", "ref_doctype": "Inpatient Admission"}
        )
        self.assertIn(["inpatient_admission", "is", "set"], filters)
        self.assertIsNone(or_filters)

    def test_op_patient_notes_exclude_inpatient_admission(self):
        filters, or_filters = clinical_note._clinical_note_list_filters(
            {"patient": "P1", "ref_doctype": "Patient Visit"}
        )
        self.assertIn(["inpatient_admission", "in", ["", None]], filters)
        self.assertIn(["reference_doctype", "=", "Patient Visit"], or_filters)
        self.assertNotIn(
            ["reference_document", "is", "not set"],
            or_filters or [],
        )

    def test_specific_admission_requires_inpatient_link(self):
        filters, or_filters = clinical_note._clinical_note_list_filters(
            {"patient": "P1", "inpatient_admission": "ADM-1"}
        )
        self.assertIn(["inpatient_admission", "=", "ADM-1"], filters)
        self.assertIsNone(or_filters)

    def test_branch_filter_hides_only_other_branches(self):
        with (
            patch(SCOPE, return_value="Branch A"),
            patch.object(
                clinical_note.frappe, "get_all", return_value=["Branch B"]
            ) as get_all,
        ):
            self.assertEqual(
                clinical_note._other_branch_cost_centers("Branch A"), ["Branch B"]
            )
        self.assertEqual(
            get_all.call_args.kwargs["filters"], {"name": ["not in", ["Branch A"]]}
        )

    def test_branch_the_user_may_not_open_returns_nothing(self):
        with (
            patch(SCOPE, return_value=False),
            patch.object(
                clinical_note, "_user_can_read_clinical_note_portal", return_value=True
            ),
        ):
            result = clinical_note.get_clinical_notes(
                patient="P1", cost_center="Branch B"
            )
        self.assertEqual(result, {"data": [], "total_count": 0})

    def test_all_branches_hides_nothing_for_an_unrestricted_user(self):
        with patch(SCOPE, return_value=None):
            self.assertEqual(clinical_note._other_branch_cost_centers(None), [])

    def test_all_branches_still_respects_the_users_branch_permission(self):
        with (
            patch(SCOPE, return_value=["Branch A"]),
            patch.object(
                clinical_note.frappe, "get_all", return_value=["Branch B"]
            ) as get_all,
        ):
            self.assertEqual(
                clinical_note._other_branch_cost_centers(None), ["Branch B"]
            )
        self.assertEqual(
            get_all.call_args.kwargs["filters"], {"name": ["not in", ["Branch A"]]}
        )
