"""Cancelled room orders stop counting as charged days. No database records."""

import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import getdate

from healthcare.api import package_charge_to_today as charges
from healthcare.api import package_effective_rates as dated
from healthcare.api import package_ledger as ledger

ROOM = "Private Room — 2 day(s) @ 80.00/day (2026-12-23 to 2026-12-24)"
SUPERVISION = "Medical Supervision — 2 day(s) @ 30.0/day (2026-12-23 to 2026-12-24)"


class PackageLedgerTest(unittest.TestCase):
	def setUp(self):
		self.details, self.orders, self.lines, self.items = [], {}, {}, {}
		self.counter = 2
		self.db = MagicMock()
		self.db.has_column.return_value = True
		self.db.get_value.side_effect = self.get_value
		self.db.set_value.side_effect = self.set_value
		self.db.exists.side_effect = lambda dt, f: any(
			d.sales_order == f.get("sales_order") for d in self.details
		)
		for mocked in (
			patch.object(frappe.local, "db", self.db, create=True),
			patch.object(frappe, "get_all", side_effect=self.get_all),
			patch.object(frappe, "throw", side_effect=lambda msg, *a, **k: self.reject(msg)),
			patch.object(frappe, "get_system_settings", return_value="Commercial Rounding"),
			patch.object(ledger, "_", side_effect=lambda text: text),
			patch.object(dated, "_", side_effect=lambda text: text),
			patch.object(charges, "_days_from_unledgered_quotations", return_value=0),
			patch.object(charges, "_find_admission_package_quotation", return_value=None),
		):
			mocked.start()
			self.addCleanup(mocked.stop)

	def reject(self, message):
		raise ValueError(message)

	def order(self, name, docstatus=1, text=ROOM, amended_from=None, date="2026-12-24", item=None):
		self.orders[name] = frappe._dict(
			name=name, docstatus=docstatus, amended_from=amended_from, transaction_date=date
		)
		self.lines[name] = text
		self.items[name] = item or ("MS" if text == SUPERVISION else "ROOM-ITEM")

	def detail(self, order, start="2026-12-23", end="2026-12-24", days=2, status="Open"):
		row = frappe._dict(name="PD-" + order, admission_no="A", sales_order=order, from_date=start,
			to_date=end, total_days=days, vch_status=status)
		self.details.append(row)
		return row

	def get_all(self, doctype, filters=None, pluck=None, **kwargs):
		filters = filters or {}
		match = lambda value, rule: value in rule[1] if isinstance(rule, list) else value == rule
		if doctype == "Package Detail":
			rows = [frappe._dict(d) for d in self.details
				if all(match(d.get(k), v) for k, v in filters.items())]
			return [r[pluck] for r in rows] if pluck else rows
		if doctype == "Healthcare Service Unit Type":
			self.assertEqual(filters["inpatient_occupancy"], 1)
			return [i for i in ["ROOM-ITEM"] if "item" in filters and match(i, filters["item"])]
		if doctype == "Healthcare Service Template":
			return [i for i in ["MS"] if match(i, filters["item_code"])]
		if doctype == "Sales Order":
			names = filters["name"][1] if "name" in filters else list(self.orders)
			rows = [o for n, o in self.orders.items() if n in names and o.docstatus == filters["docstatus"]]
			return [r.name for r in rows] if pluck else rows
		if doctype == "Sales Order Item":
			rows = [frappe._dict(parent=n, description=self.lines[n], item_code=self.items[n]) for n in self.orders]
			rows = [r for r in rows if all(match(r.get(k), v) for k, v in filters.items())]
			return [r[pluck] for r in rows] if pluck else rows
		if doctype == "Quotation":
			return []
		raise AssertionError(doctype)

	def get_value(self, doctype, name, field=None, **kwargs):
		if doctype == "Sales Order" and field == "amended_from":
			return self.orders[name].amended_from if name in self.orders else None
		if doctype == "Sales Order":
			return next((o for o in self.orders.values() if o.amended_from == name["amended_from"]), None)
		if doctype == "Package Detail":
			return next((d.name for d in self.details if d.sales_order == name["sales_order"]), None)
		return self.counter if field == "package_days_billed" else name

	def set_value(self, doctype, name, field, value, **kwargs):
		if doctype == "Inpatient Admission":
			self.counter = value
		else:
			next(d for d in self.details if d.name == name)[field] = value

	def cancel(self, name):
		self.orders[name].docstatus = 2
		ledger.on_sales_order_cancel(frappe._dict(name=name))

	def test_client_case_cancel_room_order_then_backdate(self):
		admission = frappe._dict(name="A", admission_date="2026-12-23")
		self.order("ROOM")
		self.order("SUPERVISION", text=SUPERVISION)
		self.detail("ROOM")
		with self.assertRaisesRegex(ValueError, "already billed"):
			dated.validate_effective_date(admission, "2026-12-23", [])
		self.cancel("ROOM")
		self.assertEqual(self.details[0].vch_status, "Cancelled")
		self.assertEqual(self.counter, 0)
		# The supervision order is still submitted and must not block.
		self.assertEqual(dated.validate_effective_date(admission, "2026-12-23", []), "2026-12-23")

	def test_only_the_cancelled_orders_days_are_removed(self):
		self.order("ONE")
		self.order("TWO")
		self.detail("ONE", "2026-12-20", "2026-12-22", 3)
		self.detail("TWO")
		self.cancel("TWO")
		self.assertEqual(self.counter, 3)
		self.assertEqual(charges._last_package_billed_to_date("A"), getdate("2026-12-22"))

	def test_old_leftover_and_stale_counter_are_ignored_without_repair(self):
		self.order("OLD", docstatus=2)
		self.detail("OLD")
		self.assertEqual(charges._days_already_billed("A"), 0)
		self.assertIsNone(charges._last_package_billed_to_date("A"))
		self.assertEqual((self.details[0].vch_status, self.counter), ("Open", 2))

	def test_old_row_still_counts_when_its_order_was_amended(self):
		self.order("OLD", docstatus=2)
		self.order("OLD-1", docstatus=2, amended_from="OLD")
		self.order("OLD-2", amended_from="OLD-1")
		self.detail("OLD")
		self.assertEqual(charges._days_already_billed("A"), 2)

	def test_cancelling_the_last_amendment_frees_the_original_row(self):
		self.order("OLD", docstatus=2)
		self.order("OLD-1", amended_from="OLD")
		self.detail("OLD")
		self.cancel("OLD-1")
		self.assertEqual((self.details[0].vch_status, self.counter), ("Cancelled", 0))

	def test_amendment_split_into_daily_lines_keeps_all_days(self):
		self.order("OLD", docstatus=2)
		self.order("OLD-1", docstatus=2, amended_from="OLD")
		old = self.detail("OLD", "2026-10-30", "2026-12-22", 54, status="Cancelled")
		text = "Private Room — 54 day(s) @ 80.00/day (2026-10-30 to 2026-12-22)"
		lines = [frappe._dict(item_code="ROOM-ITEM", description=text, qty=1, amount=64.74) for _i in range(54)]
		lines.append(frappe._dict(item_code="MS", description=SUPERVISION, qty=9, amount=270))
		self.order("OLD-2", amended_from="OLD-1")
		[new] = self.submit("OLD-2", "OLD-1", lines, old)
		self.assertEqual((new.total_days, new.to_date, new.transaction_amount),
			(54, getdate("2026-12-22"), 3495.96))
		self.assertEqual(self.counter, 54)

	def test_counter_is_kept_when_there_is_no_ledger(self):
		self.assertEqual(charges._days_already_billed("A"), 2)

	def test_submitted_room_order_without_ledger_still_blocks(self):
		self.order("ROOM")
		self.assertEqual(charges._last_package_billed_to_date("A"), getdate("2026-12-24"))

	def test_cancelling_an_unrelated_order_changes_nothing(self):
		self.order("SUPERVISION", text=SUPERVISION)
		self.cancel("SUPERVISION")
		self.db.set_value.assert_not_called()

	def test_amended_order_cannot_charge_days_twice(self):
		self.order("ROOM", docstatus=2)
		self.detail("ROOM", status="Cancelled")
		self.order("NEW")
		self.detail("NEW")
		doc = frappe._dict(name="ROOM-1", amended_from="ROOM", items=[frappe._dict(item_code="ROOM-ITEM", description=ROOM, qty=2)])
		with patch.object(frappe, "get_doc", return_value=self.details[0]):
			with self.assertRaisesRegex(ValueError, "already charged on Sales Order NEW"):
				ledger.on_sales_order_submit(doc)

	def submit(self, name, amended_from, lines, old):
		"""Submit an amendment and return the ledger rows it created."""
		def copy(source):
			row = frappe._dict(source, name="NEW-" + str(len(self.details)))
			row.insert = lambda **kwargs: self.details.append(row)
			return row

		before = len(self.details)
		with patch.object(frappe, "get_doc", return_value=old), patch.object(frappe, "copy_doc", side_effect=copy):
			ledger.on_sales_order_submit(frappe._dict(name=name, amended_from=amended_from, items=lines))
		return self.details[before:]

	def room(self, dates, qty=1, amount=80):
		text = "Private Room — " + str(qty) + " day(s) @ 80.00/day" + (" (" + dates + ")" if dates else "")
		return frappe._dict(item_code="ROOM-ITEM", description=text, qty=qty, amount=amount)

	# Review gap 1
	def test_room_order_amended_to_supervision_only_counts_no_room_days(self):
		for status in ("Open", "Cancelled"):
			with self.subTest(status=status):
				self.details.clear()
				self.order("OLD", docstatus=2)
				old = self.detail("OLD", status=status)
				self.order("OLD-1", amended_from="OLD", text=SUPERVISION)
				line = frappe._dict(item_code="MS", description=SUPERVISION, qty=2, amount=60)
				self.assertEqual(self.submit("OLD-1", "OLD", [line], old), [])
				self.assertEqual(charges._days_already_billed("A"), 0)
				self.assertIsNone(charges._last_package_billed_to_date("A"))

	# Review gap 2
	def test_only_room_items_are_room_charges_whatever_the_text_says(self):
		lines = [
			frappe._dict(item_code="MS", description="<p>" + SUPERVISION + "</p>"),
			frappe._dict(item_code="NURSING", description="Private nurse — 2 day(s) @ 40/day"),
			frappe._dict(item_code="NURSING", description="Inpatient Package extra"),
			frappe._dict(item_code="ROOM-ITEM", description="edited by hand"),
		]
		self.assertEqual(ledger.room_lines(lines), lines[3:])

	def test_retired_room_item_is_known_from_its_ledger_row(self):
		self.order("OLD", item="ROOM-23")
		self.detail("OLD")
		self.order("NEXT", item="ROOM-23")
		self.order("NURSE", item="NURSING")
		self.assertEqual(ledger.room_orders(["NEXT", "NURSE"]), {"NEXT"})

	# Review gap 3
	def test_amendment_covers_the_dates_written_on_its_lines(self):
		self.order("OLD", docstatus=2)
		old = self.detail("OLD", status="Cancelled")
		self.order("OLD-1", amended_from="OLD")
		[new] = self.submit("OLD-1", "OLD", [self.room("2026-12-24 to 2026-12-24")], old)
		self.assertEqual((new.from_date, new.to_date, new.total_days),
			(getdate("2026-12-24"), getdate("2026-12-24"), 1))
		self.assertEqual(self.counter, 1)

	def test_amendment_with_a_gap_gets_one_row_per_period(self):
		self.order("OLD", docstatus=2)
		old = self.detail("OLD", "2026-12-20", "2026-12-24", 5, status="Cancelled")
		self.order("OLD-1", amended_from="OLD")
		lines = [self.room("2026-12-20 to 2026-12-21", 2, 160), self.room("<b>2026-12-24</b> to 2026-12-24")]
		rows = self.submit("OLD-1", "OLD", lines, old)
		self.assertEqual([(str(r.from_date), str(r.to_date), r.transaction_amount) for r in rows],
			[("2026-12-20", "2026-12-21", 160), ("2026-12-24", "2026-12-24", 80)])
		self.assertEqual(self.counter, 3)

	def test_amendment_without_dates_keeps_the_original_start(self):
		self.order("OLD", docstatus=2)
		old = self.detail("OLD", status="Cancelled")
		self.order("OLD-1", amended_from="OLD")
		[new] = self.submit("OLD-1", "OLD", [self.room(None)], old)
		self.assertEqual((new.from_date, new.to_date), (getdate("2026-12-23"), getdate("2026-12-23")))

	def test_dates_that_do_not_match_the_quantity_are_refused(self):
		self.order("OLD", docstatus=2)
		old = self.detail("OLD", status="Cancelled")
		self.order("OLD-1", amended_from="OLD")
		with self.assertRaisesRegex(ValueError, "charge 1 day.*cover 2 day"):
			self.submit("OLD-1", "OLD", [self.room("2026-12-23 to 2026-12-24")], old)
		self.assertEqual(len(self.details), 1)


if __name__ == "__main__":
	unittest.main()
