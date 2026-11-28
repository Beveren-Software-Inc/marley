"""Backfill package coverage events for observations recorded before SOA support.

Observation coverage used to be recorded only when a billing document was
attempted, so covered observation days stayed off the inpatient Statement of
Account until the nightly observation job ran. Record one coverage event per
billable day of every active observation on a package admission; the event
identity is the observation plus the service date, so re-running is a no-op and
days that were already billed separately are skipped.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, getdate, nowdate

from healthcare.api.observation import _observation_is_billable_on_date
from healthcare.api.package_service_coverage import coverage_for, record_coverage, recorded_amount

MAX_DAYS_PER_OBSERVATION = 400


def execute():
	if not frappe.db.has_column("Observation", "admission_no"):
		return

	# Only observations on admissions with an active package quotation can be
	# covered, so keep the query narrow instead of loading clinical history.
	rows = frappe.db.sql(
		"""
		SELECT DISTINCT o.name
		FROM `tabObservation` o
		INNER JOIN `tabInpatient Admission` a
			ON a.name = o.admission_no
			AND IFNULL(a.status, '') NOT IN ('Discharged', 'Cancelled')
		INNER JOIN `tabQuotation` q
			ON q.custom_inpatient_admission = o.admission_no
			AND q.docstatus < 2
		WHERE o.docstatus = 1
			AND o.status NOT IN ('Cancelled', 'Entered in Error', 'Rejected')
			AND o.start_date IS NOT NULL
		""",
		as_dict=True,
	)
	if not rows:
		return

	today = getdate(nowdate())
	for row in rows:
		obs = frappe.get_doc("Observation", row.name)
		coverage = coverage_for(obs, category="observation")
		if not coverage:
			continue
		amount = recorded_amount(obs, "amount", "paid_amount", "grand_total", "cost")
		day = getdate(obs.start_date)
		for _ in range(MAX_DAYS_PER_OBSERVATION):
			if day > today:
				break
			if _observation_is_billable_on_date(obs, day):
				record_coverage(obs, coverage, amount, day)
			day = add_days(day, 1)

	frappe.db.commit()
