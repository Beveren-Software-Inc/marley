# Copyright (c) 2026, Healthcare contributors
# See license.txt

from frappe.tests import UnitTestCase

from healthcare.healthcare.lab_request_items import (
	stale_lab_request_template_names,
	templates_in_lab_request_items,
)


class TestStaleLabRequestTemplateNames(UnitTestCase):
	"""Lab Request review drops basket lines whose Lab Test was deleted/cancelled."""

	def test_single_without_lab_test_is_stale(self):
		items = [
			{"kind": "single", "template": "LAB-023-001"},
			{"kind": "single", "template": "LAB-046-001"},
		]
		self.assertEqual(
			stale_lab_request_template_names(items, {"LAB-023-001"}),
			["LAB-046-001"],
		)

	def test_group_child_without_lab_test_is_stale(self):
		items = [
			{
				"kind": "group",
				"parent": "LAB-024",
				"children": ["LAB-024-001", "LAB-024-002"],
			}
		]
		self.assertEqual(
			stale_lab_request_template_names(items, {"LAB-024-002"}),
			["LAB-024-001"],
		)

	def test_group_parent_never_gets_a_lab_test(self):
		# The group parent is billed only — no Lab Test is created for it, so it must
		# never be reported as a stale line.
		items = [{"kind": "group", "parent": "LAB-024", "children": ["LAB-024-001"]}]
		self.assertEqual(
			[code for code in templates_in_lab_request_items(items) if code == "LAB-024"],
			[],
		)
		self.assertEqual(stale_lab_request_template_names(items, {"LAB-024-001"}), [])

	def test_request_with_no_lab_tests_is_left_alone(self):
		# A request that never reached the lab has no Lab Tests by design, so an empty
		# active set must not mark every basket line as stale.
		items = [{"kind": "single", "template": "LAB-046-001"}]
		self.assertEqual(stale_lab_request_template_names(items, set()), [])
		self.assertEqual(stale_lab_request_template_names(items, None), [])

	def test_nothing_stale_when_every_line_has_a_lab_test(self):
		items = [
			{"kind": "single", "template": "LAB-001-001"},
			{"kind": "group", "parent": "LAB-002", "children": ["LAB-002-001"]},
		]
		self.assertEqual(
			stale_lab_request_template_names(items, {"LAB-001-001", "LAB-002-001"}),
			[],
		)
