# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.api.clinical_note import (
	_clinical_note_display_date,
	_history_row_is_unlinked_to_visit,
	_posting_on_visit_date,
	_prefer_visit_notes_over_linked_history,
	_sort_notes_by_display_date,
)


class TestUnlinkedVisitHistoryNotes(UnitTestCase):
	"""Hide Notes where Visit History is not linked to Visit Completely."""

	def test_history_with_patient_visit_link_is_kept(self):
		self.assertFalse(
			_history_row_is_unlinked_to_visit("859498", "859497", {"859498"})
		)

	def test_deleted_visit_history_is_unlinked_even_if_another_visit_is_same_day(self):
		# 859497 was deleted; 859498 is a different visit the same day.
		self.assertTrue(
			_history_row_is_unlinked_to_visit("", "859497", {"859498"})
		)

	def test_history_whose_visit_num_still_exists_is_kept(self):
		self.assertFalse(
			_history_row_is_unlinked_to_visit("", "859497", {"859497", "859498"})
		)


class TestPrioritizeVisitDateOnVisitHistory(UnitTestCase):
	"""CR_DATE is save time; visit_date is the visit. Show the visit note first."""

	def test_posting_keeps_cr_time_on_visit_day(self):
		self.assertEqual(
			_posting_on_visit_date("2026-06-26", "2026-07-02 15:11:14"),
			"2026-06-26 15:11:14",
		)

	def test_visit_note_hides_linked_history(self):
		notes = [
			{
				"name": "CN-VISIT",
				"reference_doctype": "Patient Visit",
				"reference_document": "136428",
				"posting_date": "2026-06-26 00:00:00",
			},
			{
				"name": "CN-146526",
				"reference_doctype": "VISIT_00_01_HISTORY",
				"reference_document": "136428-2026-07-02-15-11-14",
				"linked_patient_visit": "136428",
				"posting_date": "2026-06-26 15:11:14",
			},
		]
		kept = _prefer_visit_notes_over_linked_history(notes)
		self.assertEqual([n["name"] for n in kept], ["CN-VISIT"])

	def test_latest_history_kept_when_visit_has_no_note(self):
		notes = [
			{
				"name": "CN-OLD",
				"reference_doctype": "VISIT_00_01_HISTORY",
				"reference_document": "136428-a",
				"linked_patient_visit": "136428",
				"posting_date": "2026-06-26 15:11:14",
			},
			{
				"name": "CN-NEW",
				"reference_doctype": "VISIT_00_01_HISTORY",
				"reference_document": "136428-b",
				"linked_patient_visit": "136428",
				"posting_date": "2026-06-26 16:02:06",
			},
		]
		kept = _prefer_visit_notes_over_linked_history(notes)
		self.assertEqual([n["name"] for n in kept], ["CN-NEW"])


class TestProgressNoteListVisitDate(UnitTestCase):
	"""Patient Progress Notes list shows — and orders by — the linked visit date."""

	def test_note_filed_after_the_visit_shows_the_visit_date(self):
		note = {
			"posting_date": "2026-12-28 14:25:00",
			"visit_encounter_date": "2026-12-21",
		}
		self.assertEqual(_clinical_note_display_date(note), "2026-12-21 14:25:00")

	def test_note_filed_on_the_visit_day_keeps_posting_date(self):
		note = {
			"posting_date": "2026-12-21 09:10:00",
			"visit_encounter_date": "2026-12-21",
		}
		self.assertEqual(_clinical_note_display_date(note), "2026-12-21 09:10:00")

	def test_inpatient_admission_note_keeps_posting_date(self):
		note = {
			"posting_date": "2026-12-28 14:25:00",
			"reference_doctype": "Inpatient Admission",
			"reference_document": "1946",
		}
		self.assertEqual(_clinical_note_display_date(note), "2026-12-28 14:25:00")

	def test_list_is_ordered_by_the_date_it_shows(self):
		notes = [
			{
				"name": "late-for-old-visit",
				"posting_date": "2026-12-28 11:00:00",
				"visit_encounter_date": "2026-12-21",
			},
			{
				"name": "same-visit-next-day",
				"posting_date": "2026-12-22 19:17:00",
				"visit_encounter_date": "2026-12-21",
			},
			{
				"name": "newer-visit",
				"posting_date": "2026-12-20 08:00:00",
				"visit_encounter_date": "2026-12-27",
			},
			{
				"name": "inpatient",
				"posting_date": "2026-12-25 10:00:00",
				"reference_doctype": "Inpatient Admission",
			},
		]
		ordered = _sort_notes_by_display_date(notes)
		self.assertEqual(
			[n["name"] for n in ordered],
			["newer-visit", "inpatient", "same-visit-next-day", "late-for-old-visit"],
		)
