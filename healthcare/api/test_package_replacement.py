import unittest
from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from healthcare.api import package_replacement as replacement


def row(start, end, order="SO-1", **extra):
	return frappe._dict(name=f"PD-{start}", from_date=start, to_date=end, sales_order=order, **extra)


def refuse(message, *args, **kwargs):
	raise ValueError(message)


class ReplacementCase(unittest.TestCase):
	def setUp(self):
		self.db = MagicMock()
		self.enterContext(patch.object(frappe, "db", self.db, create=True))
		self.enterContext(patch.object(frappe, "throw", side_effect=refuse))
		self.enterContext(patch.object(replacement, "_", side_effect=lambda text: text))


class TestSplitPeriods(ReplacementCase):
	def test_order_across_the_date_is_split(self):
		before, after = replacement.split_periods([row("2026-12-13", "2026-12-21")], "2026-12-20")
		self.assertEqual([(start, end) for _row, start, end in before], [(date(2026, 12, 13), date(2026, 12, 19))])
		self.assertEqual(after, [(date(2026, 12, 20), date(2026, 12, 21))])

	def test_adjacent_new_days_merge_and_gaps_stay_uncharged(self):
		rows = [
			row("2026-12-24", "2026-12-24", "SO-3"),
			row("2026-12-20", "2026-12-21"),
			row("2026-12-22", "2026-12-22", "SO-2"),
		]
		before, after = replacement.split_periods(rows, "2026-12-20")
		self.assertEqual(before, [])
		self.assertEqual(
			after, [(date(2026, 12, 20), date(2026, 12, 22)), (date(2026, 12, 24), date(2026, 12, 24))]
		)

	def test_day_charged_twice_is_refused(self):
		with self.assertRaises(ValueError):
			replacement.split_periods(
				[row("2026-12-20", "2026-12-22"), row("2026-12-22", "2026-12-23", "SO-2")], "2026-12-20"
			)


class TestLoadOrders(ReplacementCase):
	def load(self, order, invoices=()):
		with (
			patch.object(replacement, "_live_order", return_value=order.name),
			patch.object(replacement, "_open_invoices", return_value=list(invoices)),
			patch.object(replacement, "room_lines", side_effect=lambda items: [i for i in items if i.room]),
			patch.object(frappe, "get_doc", return_value=order),
		):
			return replacement._load_orders("ADM", [row("2026-12-20", "2026-12-21")])

	def order(self, *rooms, per_billed=0):
		return SimpleNamespace(
			name="SO-1", get={"per_billed": per_billed}.get, items=[SimpleNamespace(room=room) for room in rooms]
		)

	def test_uninvoiced_room_order_is_accepted(self):
		self.assertEqual(self.load(self.order(True))["SO-1"].name, "SO-1")

	def test_any_open_invoice_is_refused_and_named(self):
		with self.assertRaisesRegex(ValueError, "SI-DRAFT"):
			self.load(self.order(True), ["SI-DRAFT"])

	def test_partly_billed_order_is_refused(self):
		with self.assertRaisesRegex(ValueError, "already billed"):
			self.load(self.order(True, per_billed=10))

	def test_order_with_other_services_is_refused(self):
		with self.assertRaisesRegex(ValueError, "other services"):
			self.load(self.order(True, False))

	def test_missing_active_order_is_refused(self):
		with patch.object(replacement, "_live_order", return_value=None):
			with self.assertRaisesRegex(ValueError, "no active Sales Order"):
				replacement._load_orders("ADM", [row("2026-12-20", "2026-12-21")])

	def test_draft_invoices_are_included_in_the_search(self):
		calls = []

		def get_all(doctype, **kwargs):
			calls.append((doctype, kwargs.get("filters")))
			if doctype == "Sales Invoice Item" and "sales_order" in kwargs["filters"] and "parent" not in kwargs["filters"]:
				return ["SI-DRAFT"]
			return ["SI-DRAFT"] if "name" in kwargs["filters"] else []

		with patch.object(frappe, "get_all", side_effect=get_all):
			self.assertEqual(replacement._open_invoices("ADM", ["SO-1"]), ["SI-DRAFT"])
		self.assertEqual(calls[-1][1]["docstatus"], ["<", 2])


class TestConfirmation(ReplacementCase):
	def setUp(self):
		super().setUp()
		self.enterContext(patch.object(replacement, "_check_access"))
		self.enterContext(patch.object(replacement, "_clear_trial_cache"))
		self.enterContext(patch.object(replacement, "_single_transaction", side_effect=nullcontext))

	def test_changed_charges_are_undone(self):
		for result in ({"required": True, "token": "NEW"}, {"required": False}):
			self.db.rollback.reset_mock()
			with self.subTest(result), patch.object(replacement, "_replace", return_value=result):
				with self.assertRaisesRegex(ValueError, "charges changed"):
					replacement.replace_package("ADM", "PKG", "OLD", effective_from="2026-12-20")
				self.db.rollback.assert_called_once()

	def test_failure_part_way_is_undone(self):
		with patch.object(replacement, "_replace", side_effect=RuntimeError("submit failed")):
			with self.assertRaises(RuntimeError):
				replacement.replace_package("ADM", "PKG", "T", effective_from="2026-12-20")
		self.db.rollback.assert_called_once()

	def test_token_follows_amounts_not_new_order_numbers(self):
		old = [{"sales_order": "SO-1", "modified": "m", "amount": 100}]
		charge = {"sales_order": "SO-2", "package": "P", "from_date": "a", "to_date": "b", "amount": 50}
		token = replacement._fingerprint(old, [charge])
		self.assertEqual(token, replacement._fingerprint(old, [{**charge, "sales_order": "SO-9"}]))
		self.assertNotEqual(token, replacement._fingerprint(old, [{**charge, "amount": 51}]))
		self.assertNotEqual(token, replacement._fingerprint([{**old[0], "modified": "later"}], [charge]))


if __name__ == "__main__":
	unittest.main()
