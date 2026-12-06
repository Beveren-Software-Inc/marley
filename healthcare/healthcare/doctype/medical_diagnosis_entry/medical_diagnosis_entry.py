# Copyright (c) 2026, earthians Health Informatics Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import cint


def sync_vd_naming_series() -> int:
	"""Keep Series ``VD-`` at or above the highest existing Medical Diagnosis Entry.

	Oracle / SQL imports insert ``VD-#####`` names without updating ``tabSeries``.
	UI creates then reuse an old counter and hit DuplicateEntryError.
	"""
	row = frappe.db.sql(
		"""
		select max(cast(substring(name, 4) as unsigned))
		from `tabMedical Diagnosis Entry`
		where name regexp '^VD-[0-9]+$'
		"""
	)
	max_n = cint(row[0][0] if row else 0)
	if not max_n:
		return 0

	series_row = frappe.db.sql("select `current` from `tabSeries` where name=%s", "VD-")
	current = cint(series_row[0][0] if series_row else 0)
	if current < max_n:
		if frappe.db.exists("Series", "VD-"):
			frappe.db.sql("update `tabSeries` set `current`=%s where name=%s", (max_n, "VD-"))
		else:
			frappe.db.sql(
				"insert into `tabSeries` (`name`, `current`) values (%s, %s)",
				("VD-", max_n),
			)
	return max_n


class MedicalDiagnosisEntry(Document):
	def before_insert(self):
		# Autoname uses tabSeries; keep it ahead of SQL-imported VD- rows.
		sync_vd_naming_series()
