# Copyright (c) 2026, Healthcare and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import flt, nowdate
from frappe import _


def get_healthcare_service_template_rate(
	template_name=None,
	template_doc=None,
	patient_care_type=None,
) -> float:
	"""Resolve header billable rate for a Healthcare Service Template.

	OP (outpatient / patient visit): use ``op_rate`` when set and > 0, else ``rate``.
	IP (inpatient): always use ``rate``.
	Category-specific prices live on ``pricing`` and are applied by
	``get_healthcare_service_charge_base``.
	"""
	if template_doc is None:
		if not template_name:
			return 0.0
		template_doc = frappe.get_doc("Healthcare Service Template", template_name)

	ip_rate = flt(template_doc.rate)
	if (patient_care_type or "").strip().upper() == "OP":
		op_rate = flt(getattr(template_doc, "op_rate", None))
		if op_rate > 0:
			return op_rate
	return ip_rate


def get_service_template_category_price(template_doc, patient_category: str | None) -> float | None:
	"""Explicit price for a patient category on the template child table, if set."""
	category = (patient_category or "").strip()
	if not template_doc or not category:
		return None
	for row in template_doc.get("pricing") or []:
		if (getattr(row, "patient_category", None) or "").strip() != category:
			continue
		price = flt(getattr(row, "price", None))
		if price > 0:
			return price
	return None


def get_healthcare_service_charge_base(
	template_name=None,
	template_doc=None,
	patient_care_type=None,
	patient=None,
	patient_category=None,
) -> tuple[float, bool]:
	"""Header OP/IP rate, or the category child-table price when that row is set.

	Returns (base_rate, skip_multiplier). skip_multiplier is True when the
	category has its own price, so VIP/Royal is not multiplied again.
	"""
	if template_doc is None:
		if not template_name or not frappe.db.exists("Healthcare Service Template", template_name):
			return 0.0, False
		template_doc = frappe.get_doc("Healthcare Service Template", template_name)

	header = get_healthcare_service_template_rate(
		template_doc=template_doc,
		patient_care_type=patient_care_type,
	)
	category = (patient_category or "").strip()
	if not category and patient and frappe.db.exists("Patient", patient):
		category = (frappe.db.get_value("Patient", patient, "category") or "").strip()
	explicit = get_service_template_category_price(template_doc, category)
	if explicit is not None:
		return explicit, True
	return header, False


class HealthcareServiceTemplate(Document):
	"""Template for IP/hospital services (e.g. Transport with Nurse, Transport Only).
	Used as template_dn with template_dt='Healthcare Service Template' on Service Request.
	"""

	def validate(self):
		"""Validate before save"""
		if self.service_id:
			self.service_id = self.service_id.strip().upper()
		self._dedupe_category_rates()

	def _dedupe_category_rates(self):
		seen = set()
		for row in self.get("pricing") or []:
			category = (row.patient_category or "").strip()
			if not category:
				continue
			if category in seen:
				frappe.throw(_("Patient Category {0} is listed more than once.").format(category))
			seen.add(category)

	def before_save(self):
		"""Handle item creation/updating before saving"""
		if getattr(self.flags, "skip_item_sync", False):
			return
		if not self.disabled:
			self.create_or_update_item()
		else:
			self.disable_linked_item()

	def on_trash(self):
		"""Clean up when template is deleted"""
		if self.item_code:
			frappe.db.set_value("Item", self.item_code, "disabled", 1)
			if frappe.db.exists("Item Group", "Disabled Services"):
				frappe.db.set_value("Item", self.item_code, "item_group", "Disabled Services")

	def create_or_update_item(self):
		"""Create or update the linked Item and Item Price"""
		if not self.service_id:
			frappe.throw(_("Service ID is required to create an item"))

		item_data = {
			"doctype": "Item",
			"item_code": self.service_id,
			"item_name": self.service_name,
			"item_group": self.get_item_group(),
			"description": self.description or self.service_name,
			"is_stock_item": 0,
			"is_sales_item": 1,
			"is_purchase_item": 0,
			"stock_uom": "Nos",
			"disabled": 0 if not self.disabled else 1,
		}

		if frappe.db.exists("Item", self.service_id):
			item = frappe.get_doc("Item", self.service_id)
			item.update(item_data)
			item.save()
		else:
			item = frappe.get_doc(item_data)
			item.insert()

		self.item_code = item.name
		self.create_or_update_item_price(item.name)

	def create_or_update_item_price(self, item_code):
		"""Create or update the Item Price for this service"""
		if not self.rate or self.rate <= 0:
			return

		existing_price = frappe.db.exists(
			"Item Price",
			{
				"item_code": item_code,
				"selling": 1,
			},
		)

		price_data = {
			"doctype": "Item Price",
			"item_code": item_code,
			"price_list": "Standard Selling",
			"selling": 1,
			"price_list_rate": self.rate,
			"valid_from": nowdate(),
		}

		if existing_price:
			price = frappe.get_doc("Item Price", existing_price)
			price.price_list_rate = self.rate
			price.save()
		else:
			price = frappe.get_doc(price_data)
			price.insert()

	def disable_linked_item(self):
		"""Disable the linked item when service template is disabled"""
		if self.item_code:
			frappe.db.set_value("Item", self.item_code, "disabled", 1)
			if frappe.db.exists("Item Group", "Disabled Services"):
				frappe.db.set_value("Item", self.item_code, "item_group", "Disabled Services")

	def get_item_group(self):
		"""Use the template item group when set; otherwise map category."""
		if (self.item_group or "").strip() and frappe.db.exists("Item Group", self.item_group):
			return self.item_group

		category_mapping = {
			"Medical Service": "Medical Services",
			"Other Service": "Other Services",
		}
		target_group = category_mapping.get(self.category, "Healthcare Services")
		if not frappe.db.exists("Item Group", target_group):
			frappe.get_doc(
				{
					"doctype": "Item Group",
					"item_group_name": target_group,
					"parent_item_group": "All Item Groups",
				}
			).insert(ignore_permissions=True)
		return target_group

	def on_update(self):
		if getattr(self.flags, "skip_item_sync", False):
			return
		if self.pricing and self.item_code:
			self.sync_pricing_table()

	def sync_pricing_table(self):
		"""Sync legacy price-list rows; category rates do not create Item Prices."""
		for price_row in self.pricing:
			price_list = getattr(price_row, "price_list", None)
			rate = getattr(price_row, "rate", None)
			if not price_list or rate in (None, ""):
				continue
			existing = frappe.db.exists(
				"Item Price",
				{
					"item_code": self.item_code,
					"price_list": price_list,
				},
			)
			if existing:
				item_price = frappe.get_doc("Item Price", existing)
				item_price.price_list_rate = rate
				item_price.valid_from = getattr(price_row, "valid_from", None) or nowdate()
				item_price.save()
			else:
				frappe.get_doc(
					{
						"doctype": "Item Price",
						"item_code": self.item_code,
						"price_list": price_list,
						"selling": 1,
						"price_list_rate": rate,
						"valid_from": getattr(price_row, "valid_from", None) or nowdate(),
					}
				).insert()
