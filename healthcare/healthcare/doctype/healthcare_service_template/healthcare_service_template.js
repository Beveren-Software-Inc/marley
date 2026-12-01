// Copyright (c) 2026, Healthcare and contributors
// For license information, please see license.txt

frappe.ui.form.on('Healthcare Service Template', {
	refresh(frm) {
		frm.set_df_property(
			'pricing',
			'description',
			__(
				'Regular uses the NORMAL-REGULAR price. VIP uses ROYAL/VIP-REGULAR. '
					+ 'When a category has a price here, that price is used. '
					+ 'Otherwise the header IP/OP rate is used, multiplied only if '
					+ 'Apply Multiplier on Healthcare Service is ticked in Healthcare Settings.'
			)
		);
	},
});
