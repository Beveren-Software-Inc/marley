# Copyright (c) 2026, Healthcare contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from healthcare.api import medicine_given

LOTS = [
	{
		"name": "LOT-OLD",
		"batch_no": "BATCH-OLD",
		"remaining_qty": 3.0,
		"uom": "UNIT",
		"stock_uom": "PACK",
	},
	{
		"name": "LOT-NEW",
		"batch_no": "BATCH-NEW",
		"remaining_qty": 30.0,
		"uom": "UNIT",
		"stock_uom": "PACK",
	},
]

# BATCH-OLD has only 0.07 PACK (2.1 UNIT) although its lot says 3 UNIT.
# BATCH-NEW has 0.9666667 PACK (29 UNIT).
BATCH_STOCK = {"BATCH-OLD": 0.07, "BATCH-NEW": 0.9666667}


def _conversion_factor(_item_code, uom, _stock_uom=None):
	return 1 / 30 if uom == "UNIT" else 1.0


class TestDispensingLotAllocation(UnitTestCase):
	def _allocate(self, qty, **kwargs):
		with (
			patch.object(medicine_given, "_item_requires_dispensing_lot", return_value=True),
			patch.object(
				medicine_given,
				"_get_dispensing_lots_for_item",
				return_value=[dict(lot) for lot in LOTS],
			),
			patch.object(
				medicine_given,
				"_get_batch_stock_qty",
				side_effect=lambda batch_no, _warehouse, _cache: BATCH_STOCK.get(batch_no),
			),
			patch.object(
				medicine_given,
				"_resolve_batch_doc_name",
				side_effect=lambda batch_no, _item_code=None: batch_no,
			),
			patch.object(
				medicine_given,
				"_uom_conversion_factor",
				side_effect=_conversion_factor,
			),
		):
			return medicine_given.allocate_dispensing_lots_for_qty(
				"ITEM", "WAREHOUSE", qty, **kwargs
			)

	def test_caps_lot_by_actual_batch_stock_and_opens_next_fifo_lot(self):
		allocations = self._allocate(30, batch_no="BATCH-OLD", qty_uom="UNIT")

		self.assertEqual(
			allocations,
			[
				{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 2.1},
				{"batch_no": "BATCH-NEW", "dispensing_lot": "LOT-NEW", "qty": 27.9},
			],
		)

	def test_converts_allocations_to_the_requested_uom(self):
		allocations = self._allocate(1, batch_no="BATCH-OLD", qty_uom="PACK")

		self.assertEqual(
			allocations,
			[
				{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 0.07},
				{"batch_no": "BATCH-NEW", "dispensing_lot": "LOT-NEW", "qty": 0.93},
			],
		)

	def test_keeps_one_lot_when_it_covers_the_request(self):
		allocations = self._allocate(2, batch_no="BATCH-OLD", qty_uom="UNIT")

		self.assertEqual(
			allocations,
			[{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 2.0}],
		)

	def test_allocates_across_multiple_manually_selected_lots(self):
		allocations = self._allocate(
			30,
			batch_no="BATCH-OLD",
			preferred_dispensing_lot="LOT-OLD\nLOT-NEW",
			allow_other_batches=False,
			qty_uom="UNIT",
		)

		self.assertEqual(
			allocations,
			[
				{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 2.1},
				{"batch_no": "BATCH-NEW", "dispensing_lot": "LOT-NEW", "qty": 27.9},
			],
		)

	def test_preferred_lot_is_used_first_then_other_lots_fill_the_rest(self):
		allocations = self._allocate(
			30,
			batch_no="BATCH-OLD",
			preferred_dispensing_lot="LOT-OLD",
			allow_other_batches=True,
			qty_uom="UNIT",
		)

		self.assertEqual(
			allocations,
			[
				{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 2.1},
				{"batch_no": "BATCH-NEW", "dispensing_lot": "LOT-NEW", "qty": 27.9},
			],
		)

	def test_shared_tracker_prevents_repeated_drug_over_allocation(self):
		tracker: dict[str, float] = {}
		first = self._allocate(
			20, batch_no="BATCH-OLD", qty_uom="UNIT", allocated_batch_stock=tracker
		)
		self.assertEqual(
			first,
			[
				{"batch_no": "BATCH-OLD", "dispensing_lot": "LOT-OLD", "qty": 2.1},
				{"batch_no": "BATCH-NEW", "dispensing_lot": "LOT-NEW", "qty": 17.9},
			],
		)

		with self.assertRaises(frappe.ValidationError):
			self._allocate(20, batch_no="BATCH-OLD", qty_uom="UNIT", allocated_batch_stock=tracker)

	def test_manual_selection_does_not_open_unselected_lots(self):
		with self.assertRaises(frappe.ValidationError):
			self._allocate(
				30,
				batch_no="BATCH-OLD",
				preferred_dispensing_lot="LOT-OLD",
				allow_other_batches=False,
				qty_uom="UNIT",
			)
