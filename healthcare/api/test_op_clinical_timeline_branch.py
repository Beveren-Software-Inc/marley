# Copyright (c) 2026, healthcare contributors
"""Branch filter of the Patient History → Clinical summary (OP) tab."""

import unittest

from healthcare.api.op_clinical_timeline import _drop_rows_of_other_branch_visits

BRANCH = "Center"
VISITS = [{"name": "V1", "encounter_date": "2026-12-01"}, {"name": "V2", "encounter_date": "2026-12-05"}]
OTHER_VISITS = [{"name": "X1", "encounter_date": "2026-12-02"}, {"name": "X2", "encounter_date": "2026-12-05"}]


class TestTimelineBranchFilter(unittest.TestCase):
	def _kept(self, **row):
		return bool(
			_drop_rows_of_other_branch_visits(
				[row], BRANCH, VISITS, OTHER_VISITS, ("reference_document",), ("posting_date",)
			)
		)

	def test_row_follows_its_linked_visit(self):
		self.assertTrue(self._kept(reference_document="V1", posting_date="2026-12-02"))
		self.assertFalse(self._kept(reference_document="X2", posting_date="2026-12-05"))

	def test_unlinked_row_follows_the_visit_of_the_day(self):
		self.assertFalse(self._kept(posting_date="2026-12-02 10:00:00"))
		self.assertTrue(self._kept(posting_date="2026-12-05 10:00:00"))

	def test_row_without_any_visit_is_kept(self):
		self.assertTrue(self._kept(posting_date="2026-12-20"))

	def test_row_of_the_selected_branch_is_kept(self):
		self.assertTrue(self._kept(cost_center=BRANCH, posting_date="2026-12-02"))
