"""Import only the legacy prescriptions that carry no ``VISIT_CD``.

``Reconcile Prescriptions`` (``healthcare.api.prescription_sync``) walks the
prescriptions one visit at a time, and the workbook importers rebuild a whole
visit's Patient Medication Order. Neither is a safe way to pick up the handful
of Oracle rows that never got a visit: the HIS side cancels and re-creates a
submitted HIS prescription to rebuild its line set, so an operator sees
prescriptions being cancelled while a couple of visit-less rows are imported.

This module does the narrow job instead - it only ever **creates**:

* reads the ``PATIENT_VISIT_PRESCRIPTION`` / ``PATIENT_VISIT_PRESCRIPTION_HIS``
  rows whose ``VISIT_CD`` is blank (live Oracle, or the uploaded Excel exports),
* skips every row whose prescription is already in ERPNext
  (``existing_pmo_for_novisit_group``, keyed on patient + prescription date /
  ``PRESCRIP_ID`` / medicine - never on ``visit_cd``),
* creates the missing ones as legacy Patient Medication Orders with a blank
  ``patient_encounter`` / ``visit_cd`` and a ``general_remark`` that says why.

Nothing is cancelled, rewritten or deleted, and no visit-bound prescription is
touched: ``prescription_sync`` keeps its own promises, this button only fills
the rows it leaves behind.

Usage::

    bench --site <site> execute healthcare.api.prescription_novisit_import.preview_prescriptions_without_visit
    bench --site <site> execute healthcare.api.prescription_novisit_import.import_prescriptions_without_visit
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from healthcare.api.oracle_excel_source import current_source, excel_source, normalize_files
from healthcare.api.oracle_sync import _fetch_rows
from healthcare.api.patient_info_import import _require_admin
from healthcare.api.patient_visit_prescription_common import (
	existing_pmo_for_novisit_group,
	is_novisit_key,
)
from healthcare.api.patient_visit_prescription_his_import import (
	EXCEL_HEADER_MAP as HIS_HEADER_MAP,
	_group_rows_by_visit as group_his_rows_by_visit,
	_prepare_line_row as prepare_his_line_row,
	import_patient_medication_order_for_visit as import_his_prescription,
)
from healthcare.api.patient_visit_prescription_import import (
	EXCEL_HEADER_MAP as OP_HEADER_MAP,
	_group_rows_by_visit as group_op_rows_by_visit,
	_prepare_line_row as prepare_op_line_row,
	import_patient_medication_order_for_visit as import_op_prescription,
)

OP_TABLE = "PATIENT_VISIT_PRESCRIPTION"
HIS_TABLE = "PATIENT_VISIT_PRESCRIPTION_HIS"

# Oracle stores "no visit" as NULL, an Excel export stores an empty cell, and the
# Excel source compares that cell to '' (SQLite never matches NULL there).
NO_VISIT_WHERE = "(VISIT_CD is null or trim(VISIT_CD) is null or trim(VISIT_CD) = '')"

# The two tables this button reads, and how a row of each is imported. ``extra_where``
# keeps HIS rows that carry no medicine out: they cannot become a medicine line.
LEGS = (
	{
		"table": OP_TABLE,
		"label": "OP prescriptions",
		"header_map": OP_HEADER_MAP,
		"prepare": prepare_op_line_row,
		"group": group_op_rows_by_visit,
		"import": import_op_prescription,
		"source_flag": "patient_visit_prescription",
		"extra_where": "",
	},
	{
		"table": HIS_TABLE,
		"label": "HIS prescriptions",
		"header_map": HIS_HEADER_MAP,
		"prepare": prepare_his_line_row,
		"group": group_his_rows_by_visit,
		"import": import_his_prescription,
		"source_flag": "patient_visit_prescription_his",
		"extra_where": " and MEDICINE_CD is not null",
	},
)


def _map_rows(raw_rows: list[dict], header_map: dict[str, str], prepare) -> list[dict]:
	rows: list[dict] = []
	for raw in raw_rows or []:
		row = {header_map.get(name, (name or "").lower()): value for name, value in raw.items()}
		prepared = prepare(row)
		if prepared:
			rows.append(prepared)
	return rows


def _leg_groups(leg: dict[str, Any], *, tables_missing: set[str]) -> dict[str, Any]:
	"""The visit-less rows of one Oracle table, grouped the way its importer expects."""
	table = leg["table"]
	source = current_source()
	if source is not None and not source.has_table(table):
		# The uploaded workbook holds only one of the two tables: read the one it has.
		tables_missing.add(table)
		return {"groups": {}, "rows": 0}

	raw = _fetch_rows(
		table,
		where=NO_VISIT_WHERE + leg["extra_where"],
		order_by="PATIENT_FILE_NO, PRESCRIP_ID",
	)
	rows = _map_rows(raw, leg["header_map"], leg["prepare"])
	grouped = {
		key: payload
		for key, payload in leg["group"](rows).items()
		# A numeric key would belong to a visit and must not be touched here.
		if is_novisit_key(key)
	}
	return {"groups": grouped, "rows": len(rows)}


def _collect(files: Any = None) -> dict[str, Any]:
	"""Every visit-less prescription in the source, per table, plus the row counts."""
	files = normalize_files(files)
	tables_missing: set[str] = set()
	legs: list[dict[str, Any]] = []
	with excel_source(files or None, tables=[]):
		for leg in LEGS:
			collected = _leg_groups(leg, tables_missing=tables_missing)
			legs.append({**leg, **collected})
	return {"legs": legs, "tables_missing": sorted(tables_missing)}


def _plan(legs: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""Every group with the legacy PMO that already holds it (``None`` when missing)."""
	plan: list[dict[str, Any]] = []
	for leg in legs:
		for key, payload in leg["groups"].items():
			plan.append(
				{
					"leg": leg,
					"key": key,
					"payload": payload,
					"existing": existing_pmo_for_novisit_group(
						key, source_flag=leg["source_flag"]
					),
				}
			)
	return plan


def _counts(plan: list[dict[str, Any]], legs: list[dict[str, Any]]) -> dict[str, Any]:
	to_create = [item for item in plan if not item["existing"]]
	rows = {leg["table"]: cint(leg["rows"]) for leg in legs}
	return {
		"op_rows": rows.get(OP_TABLE, 0),
		"his_rows": rows.get(HIS_TABLE, 0),
		"rows": sum(rows.values()),
		"prescriptions": len(plan),
		"already_present": len(plan) - len(to_create),
		"to_create": len(to_create),
		"without_patient": len(
			[1 for item in plan if not item["payload"].get("patient_file_no")]
		),
		"to_create_samples": sorted(item["key"] for item in to_create)[:15],
		"already_present_samples": sorted(
			f"{item['key']} -> {item['existing']}" for item in plan if item["existing"]
		)[:15],
	}


@frappe.whitelist()
def preview_prescriptions_without_visit(files: Any = None) -> dict[str, Any]:
	"""How many prescriptions the source has without a visit, and how many are missing."""
	_require_admin()
	collected = _collect(files)
	result = _counts(_plan(collected["legs"]), collected["legs"])
	result["tables_missing"] = collected["tables_missing"]
	return result


@frappe.whitelist()
def import_prescriptions_without_visit(files: Any = None, dry_run: int = 0) -> dict[str, Any]:
	"""Create the visit-less prescriptions ERPNext is still missing.

	Only prescription groups that are **not** in ERPNext yet are imported; every
	group that already exists is listed as ``already_present`` and left exactly
	as it is. Nothing is cancelled, rewritten or deleted here.
	"""
	_require_admin()
	dry_run = cint(dry_run)
	collected = _collect(files)
	plan = _plan(collected["legs"])
	result = _counts(plan, collected["legs"])
	result.update(
		{
			"tables_missing": collected["tables_missing"],
			"dry_run": dry_run,
			"created": 0,
			"lines": 0,
			"skipped": 0,
			"cancelled": 0,
			"errors": [],
		}
	)
	if dry_run:
		return result

	for index, item in enumerate(plan, start=1):
		if item["existing"]:
			continue
		savepoint = f"novisit_presc_{index}"
		try:
			frappe.db.savepoint(savepoint)
			outcome = item["leg"]["import"](item["payload"])
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			result["errors"].append(f"{item['key']}: {frappe.get_traceback()}")
			frappe.log_error(title=f"Visit-less prescription import failed: {item['key']}")
			continue
		if (outcome or {}).get("status") == "created":
			result["created"] += 1
			result["lines"] += cint((outcome or {}).get("lines"))
		else:
			result["skipped"] += 1

	if result["created"]:
		frappe.db.commit()
	return result
