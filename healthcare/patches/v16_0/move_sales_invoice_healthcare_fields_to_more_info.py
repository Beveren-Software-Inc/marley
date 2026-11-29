"""Move Sales Invoice healthcare fields from Connections into More Info.

Insurance / Health Reference were chained after write-off fields under
``connections_tab``. Section Breaks also cannot sit after the last More Info
field (``is_discounted``) without sliding past the Connections tab.

Anchor the Insurance section after ``custom_medication_order`` so the
healthcare fields stay on the More Info tab (after Delivery, before Print Settings).
"""

from __future__ import annotations

import frappe


def execute():
	name = frappe.db.get_value(
		"Custom Field",
		{"dt": "Sales Invoice", "fieldname": "custom_insurance"},
		"name",
	)
	if not name:
		return

	frappe.db.set_value(
		"Custom Field",
		name,
		"insert_after",
		"custom_medication_order",
		update_modified=False,
	)
	frappe.clear_cache(doctype="Sales Invoice")
