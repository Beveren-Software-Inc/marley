# Copyright (c) 2026, healthcare contributors
"""Last Clean: copy / delete of the old system auto visits (code 11)."""

import unittest
from unittest.mock import patch

import frappe

from healthcare.api import last_clean_daily_auto_visit as lc

JOBS = "healthcare.api.data_migration_jobs"


class TestCode11Batch(unittest.TestCase):
	def _run(self, job, names, copies, in_use=(), delete_error=None):
		"""Run one batch with the database replaced by mocks."""
		result = {}

		def progress(_job, offset, **extra):
			result.update(extra, offset=offset)

		with (
			patch.object(lc, "frappe") as fr,
			patch.object(lc, "_code11_copies", return_value=copies),
			patch.object(lc, "_code11_visits_in_use", return_value=set(in_use)),
			patch.object(lc, "_copy_code11_visit") as copy,
			patch.object(lc, "_delete_code11_visit", side_effect=delete_error) as delete,
			patch(f"{JOBS}._set_progress", side_effect=progress),
			patch(f"{JOBS}._release_lock"),
			patch(f"{JOBS}._renew_lock"),
			patch(f"{JOBS}._stop_requested", return_value=False),
		):
			fr.LinkExistsError = frappe.LinkExistsError
			fr.cache.return_value.get_value.return_value = names
			lc.process_code11_batch(job, 0, {"total": len(names), "ok": 0, "skipped": 0, "errors": 0})
		return result, [c.args[0] for c in copy.call_args_list], [c.args[0] for c in delete.call_args_list]

	def test_copy_skips_visits_already_copied_and_never_deletes(self):
		result, copied, deleted = self._run(lc.CODE11_COPY_JOB, ["1", "2"], {"1": "DAV-1"})
		self.assertEqual((copied, deleted), (["2"], []))
		self.assertEqual((result["ok"], result["skipped"], result["done"]), (1, 1, True))

	def test_delete_needs_a_copy_and_no_other_records(self):
		result, copied, deleted = self._run(
			lc.CODE11_DELETE_JOB, ["1", "2", "3"], {"1": "DAV-1", "2": "DAV-2"}, in_use=["2"]
		)
		self.assertEqual((copied, deleted), ([], ["1"]))
		self.assertEqual((result["ok"], result["skipped"]), (1, 2))

	def test_visit_with_an_unexpected_link_is_kept(self):
		result, _copied, _deleted = self._run(
			lc.CODE11_DELETE_JOB, ["1"], {"1": "DAV-1"}, delete_error=frappe.LinkExistsError
		)
		self.assertEqual((result["ok"], result["skipped"], result["errors"]), (0, 1, 0))
