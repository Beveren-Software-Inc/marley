"""Update Lab Test Template OP / IP rates from July 2026 Lab Prices Excel.

Excel columns:
  Lab Code | Lab/group name | OP price (BHD) | IP price (BHD)

Mapping:
  OP price → Lab Test Template.op_rate
  IP price → Lab Test Template.lab_test_rate (IP Rate)
  Lab/group name → lab_test_name when provided (cleaned sheet names)

Runs synchronously — intended for < ~500 rows.
"""

from __future__ import annotations

import re
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt

from healthcare.api.health_insurance_price_list_import import (
	_apply_item_pricing,
	_build_lab_template_index,
	_is_lab_test_code,
	_load_workbook,
	_norm_header_cell,
	_resolve_lab_template,
)


def _require_admin() -> None:
	frappe.only_for(("System Manager", "Healthcare Administrator"))


def _parse_amount(value: Any) -> float | None:
	"""Parse currency; allow 0 (unlike insurance import which skips non-positive)."""
	if value is None or value == "":
		return None
	text = str(value).strip().upper()
	if text in ("ACTUAL CHARGES", "N/A", "NA", "-", "NONE"):
		return None
	try:
		return flt(value)
	except Exception:
		return None


def _clean_lab_name(value: Any) -> str:
	return re.sub(r"\s+", " ", str(value or "").strip())


def _find_july_lab_price_header(cells: list) -> dict[str, int] | None:
	normalized = [_norm_header_cell(c) for c in cells]
	code_idx = name_idx = op_idx = ip_idx = None

	for idx, label in enumerate(normalized):
		if not label:
			continue
		if code_idx is None and (
			label in ("lab code", "test code", "code") or label.endswith("lab code")
		):
			code_idx = idx
		if name_idx is None and (
			"lab/group name" in label
			or "lab group name" in label
			or label in ("lab name", "test name", "group name", "name")
		):
			name_idx = idx
		if op_idx is None and (
			label.startswith("op price") or label in ("op", "op rate", "op price")
		):
			op_idx = idx
		if ip_idx is None and (
			label.startswith("ip price") or label in ("ip", "ip rate", "ip price")
		):
			ip_idx = idx

	if code_idx is None or (op_idx is None and ip_idx is None):
		return None

	if name_idx is None:
		name_idx = code_idx + 1

	return {
		"test_code": code_idx,
		"test_name": name_idx,
		"op_price": op_idx if op_idx is not None else -1,
		"ip_price": ip_idx if ip_idx is not None else -1,
	}


def _resolve_sheet_header(ws) -> dict[str, int] | None:
	for raw in ws.iter_rows(max_row=30, values_only=True):
		if not raw:
			continue
		header = _find_july_lab_price_header(list(raw))
		if header:
			return header
	return None


def _iter_excel_rows(file_url: str) -> list[dict]:
	wb = _load_workbook(file_url)
	out: list[dict] = []
	try:
		for sheet_name in wb.sheetnames:
			ws = wb[sheet_name]
			header = _resolve_sheet_header(ws)
			if not header:
				continue
			for raw in ws.iter_rows(values_only=True):
				if not raw:
					continue
				cells = list(raw)
				if _find_july_lab_price_header(cells):
					continue
				code_cell = cells[header["test_code"]] if len(cells) > header["test_code"] else None
				if not _is_lab_test_code(code_cell):
					continue
				name_cell = (
					cells[header["test_name"]] if len(cells) > header["test_name"] else None
				)
				op_cell = (
					cells[header["op_price"]]
					if header.get("op_price", -1) >= 0 and len(cells) > header["op_price"]
					else None
				)
				ip_cell = (
					cells[header["ip_price"]]
					if header.get("ip_price", -1) >= 0 and len(cells) > header["ip_price"]
					else None
				)
				out.append(
					{
						"lab_code": str(code_cell).strip(),
						"lab_name": _clean_lab_name(name_cell),
						"op_price": _parse_amount(op_cell),
						"ip_price": _parse_amount(ip_cell),
						"sheet": sheet_name,
					}
				)
	finally:
		wb.close()
	return out


def _template_row(name: str) -> dict | None:
	return frappe.db.get_value(
		"Lab Test Template",
		name,
		["name", "lab_test_name", "op_rate", "lab_test_rate", "item", "disabled"],
		as_dict=True,
	)


def _collect_row_updates(row: dict, current: dict) -> tuple[dict[str, Any], list[str]]:
	updates: dict[str, Any] = {}
	change_bits: list[str] = []

	if row["op_price"] is not None and flt(current.op_rate) != flt(row["op_price"]):
		updates["op_rate"] = row["op_price"]
		change_bits.append(f"OP {flt(current.op_rate)}→{flt(row['op_price'])}")

	if row["ip_price"] is not None and flt(current.lab_test_rate) != flt(row["ip_price"]):
		updates["lab_test_rate"] = row["ip_price"]
		change_bits.append(f"IP {flt(current.lab_test_rate)}→{flt(row['ip_price'])}")

	new_name = row["lab_name"]
	old_name = _clean_lab_name(current.lab_test_name)
	if new_name and new_name.lower() != old_name.lower():
		updates["lab_test_name"] = new_name
		change_bits.append(f"name “{old_name}”→“{new_name}”")

	return updates, change_bits


def _sync_item_ip_rate(item_code: str | None, ip_amount: float) -> None:
	if not item_code:
		return
	if ip_amount > 0:
		_apply_item_pricing(item_code, ip_amount)
	else:
		frappe.db.set_value("Item", item_code, "standard_rate", ip_amount, update_modified=False)


@frappe.whitelist()
def preview_lab_test_template_price_update(file_url: str) -> dict:
	"""Preview OP/IP (and name) updates for Lab Test Templates from July Lab Prices Excel."""
	_require_admin()
	if not file_url:
		frappe.throw(_("Please upload an Excel file."))

	rows = _iter_excel_rows(file_url)
	if not rows:
		frappe.throw(
			_(
				"No Lab Code rows with OP/IP prices found. "
				"Expected columns: Lab Code, Lab/group name, OP price, IP price."
			)
		)

	index = _build_lab_template_index()
	matched = 0
	missing: list[str] = []
	would_update_op = 0
	would_update_ip = 0
	would_update_name = 0
	templates_needing_update = 0
	unchanged = 0
	samples_missing: list[str] = []
	samples_updates: list[str] = []

	for row in rows:
		template = _resolve_lab_template(row["lab_code"], row["lab_name"], index)
		if not template:
			missing.append(row["lab_code"])
			if len(samples_missing) < 12:
				samples_missing.append(
					f"{row['lab_code']} — {row['lab_name'] or ''}".strip(" —")
				)
			continue

		matched += 1
		current = _template_row(template["name"])
		if not current:
			missing.append(row["lab_code"])
			continue

		updates, change_bits = _collect_row_updates(row, current)
		if not updates:
			unchanged += 1
			continue

		templates_needing_update += 1
		if "op_rate" in updates:
			would_update_op += 1
		if "lab_test_rate" in updates:
			would_update_ip += 1
		if "lab_test_name" in updates:
			would_update_name += 1
		if len(samples_updates) < 12:
			samples_updates.append(f"{row['lab_code']}: {'; '.join(change_bits)}")

	return {
		"excel_rows": len(rows),
		"matched": matched,
		"missing": len(missing),
		"missing_codes": missing[:50],
		"samples_missing": samples_missing,
		"would_update_op": would_update_op,
		"would_update_ip": would_update_ip,
		"would_update_name": would_update_name,
		"templates_needing_update": templates_needing_update,
		"unchanged": unchanged,
		"samples_updates": samples_updates,
	}


@frappe.whitelist()
def update_lab_test_template_prices_from_excel(file_url: str) -> dict:
	"""Apply OP → op_rate and IP → lab_test_rate (and cleaned names) immediately."""
	_require_admin()
	if not file_url:
		frappe.throw(_("Please upload an Excel file."))

	rows = _iter_excel_rows(file_url)
	if not rows:
		frappe.throw(
			_(
				"No Lab Code rows with OP/IP prices found. "
				"Expected columns: Lab Code, Lab/group name, OP price, IP price."
			)
		)

	index = _build_lab_template_index()
	matched = 0
	missing: list[str] = []
	updated_op = 0
	updated_ip = 0
	updated_name = 0
	updated = 0
	unchanged = 0
	errors = 0
	samples_missing: list[str] = []
	samples_updates: list[str] = []

	for row in rows:
		template = _resolve_lab_template(row["lab_code"], row["lab_name"], index)
		if not template:
			missing.append(row["lab_code"])
			if len(samples_missing) < 12:
				samples_missing.append(
					f"{row['lab_code']} — {row['lab_name'] or ''}".strip(" —")
				)
			continue

		matched += 1
		current = _template_row(template["name"])
		if not current:
			missing.append(row["lab_code"])
			continue

		updates, change_bits = _collect_row_updates(row, current)
		if not updates:
			unchanged += 1
			continue

		if "op_rate" in updates:
			updated_op += 1
		if "lab_test_rate" in updates:
			updated_ip += 1
		if "lab_test_name" in updates:
			updated_name += 1
		if len(samples_updates) < 12:
			samples_updates.append(f"{row['lab_code']}: {'; '.join(change_bits)}")

		try:
			frappe.db.set_value(
				"Lab Test Template",
				current.name,
				updates,
				update_modified=True,
			)
			if "lab_test_rate" in updates:
				_sync_item_ip_rate(current.item, flt(updates["lab_test_rate"]))
			updated += 1
		except Exception:
			errors += 1
			frappe.log_error(
				title=f"Lab Test Template price update failed: {row['lab_code']}",
				message=frappe.get_traceback(),
			)

	frappe.db.commit()

	return {
		"ok": True,
		"excel_rows": len(rows),
		"matched": matched,
		"missing": len(missing),
		"missing_codes": missing[:50],
		"samples_missing": samples_missing,
		"updated": updated,
		"updated_op": updated_op,
		"updated_ip": updated_ip,
		"updated_name": updated_name,
		"unchanged": unchanged,
		"errors": errors,
		"samples_updates": samples_updates,
	}


_PARENT_LAB_RE = re.compile(r"^LAB-\d+$", re.IGNORECASE)
_CHILD_LAB_RE = re.compile(r"^(LAB-\d+)-(\d+)$", re.IGNORECASE)


def _excel_single_group_rows(rows: list[dict]) -> list[dict]:
	"""Parent LAB-NNN rows that have no LAB-NNN-xxx children in the same Excel.

	These are single-group tests: Excel shows LAB-089, system child is LAB-089-001.
	Multi-analyte panels (LAB-001 + LAB-001-001…) and bare child codes are skipped.
	"""
	parents_with_children: set[str] = set()
	for row in rows:
		match = _CHILD_LAB_RE.match(str(row.get("lab_code") or "").strip())
		if match:
			parents_with_children.add(match.group(1).upper())

	singles: list[dict] = []
	for row in rows:
		code = str(row.get("lab_code") or "").strip()
		if not _PARENT_LAB_RE.match(code):
			continue
		if code.upper() in parents_with_children:
			continue
		singles.append(row)
	return singles


def _resolve_single_group_child(group_code: str, index: dict) -> dict | None:
	"""Map Excel single group LAB-089 → system child LAB-089-001."""
	child_code = f"{group_code.strip().upper()}-001"
	return _resolve_lab_template(child_code, None, index)


def _single_group_child_fields(name: str) -> dict | None:
	fields = [
		"name",
		"lab_test_name",
		"op_rate",
		"lab_test_rate",
		"item",
		"disabled",
		"lab_group",
		"price_included_in_group",
	]
	return frappe.db.get_value("Lab Test Template", name, fields, as_dict=True)


def _collect_single_group_child_updates(
	row: dict, current: dict, group_code: str
) -> tuple[dict[str, Any], list[str]]:
	"""OP/IP from Excel group row → child; set lab_group, enable, price_included_in_group."""
	updates: dict[str, Any] = {}
	change_bits: list[str] = []

	if row["op_price"] is not None and flt(current.op_rate) != flt(row["op_price"]):
		updates["op_rate"] = row["op_price"]
		change_bits.append(f"OP {flt(current.op_rate)}→{flt(row['op_price'])}")

	if row["ip_price"] is not None and flt(current.lab_test_rate) != flt(row["ip_price"]):
		updates["lab_test_rate"] = row["ip_price"]
		change_bits.append(f"IP {flt(current.lab_test_rate)}→{flt(row['ip_price'])}")

	group_name = group_code.strip()
	if not (current.lab_group or "").strip():
		# Only set when blank; requires the group template to exist as Link target.
		if frappe.db.exists("Lab Test Template", group_name):
			updates["lab_group"] = group_name
			change_bits.append(f"lab_group→{group_name}")

	if cint(current.disabled):
		updates["disabled"] = 0
		change_bits.append("enabled")

	if not cint(current.price_included_in_group):
		updates["price_included_in_group"] = 1
		change_bits.append("price_included_in_group")

	return updates, change_bits


def _preview_or_apply_single_group_child_prices(file_url: str, *, apply: bool) -> dict:
	_require_admin()
	if not file_url:
		frappe.throw(_("Please upload an Excel file."))

	rows = _iter_excel_rows(file_url)
	if not rows:
		frappe.throw(
			_(
				"No Lab Code rows with OP/IP prices found. "
				"Expected columns: Lab Code, Lab/group name, OP price, IP price."
			)
		)

	singles = _excel_single_group_rows(rows)
	if not singles:
		frappe.throw(
			_(
				"No single-group Lab Codes found in this Excel. "
				"Expected parent codes like LAB-089 with no LAB-089-xxx children in the sheet."
			)
		)

	index = _build_lab_template_index()
	matched = 0
	missing: list[str] = []
	would_update_op = 0
	would_update_ip = 0
	would_set_lab_group = 0
	would_enable = 0
	would_include_in_group = 0
	templates_needing_update = 0
	updated = 0
	unchanged = 0
	errors = 0
	samples_missing: list[str] = []
	samples_updates: list[str] = []

	for row in singles:
		group_code = str(row["lab_code"]).strip().upper()
		child = _resolve_single_group_child(group_code, index)
		child_code = f"{group_code}-001"
		if not child:
			missing.append(child_code)
			if len(samples_missing) < 15:
				samples_missing.append(
					f"{group_code} → {child_code} — {row['lab_name'] or ''}".strip(" —")
				)
			continue

		matched += 1
		current = _single_group_child_fields(child["name"])
		if not current:
			missing.append(child_code)
			continue

		updates, change_bits = _collect_single_group_child_updates(row, current, group_code)
		if not updates:
			unchanged += 1
			continue

		templates_needing_update += 1
		if "op_rate" in updates:
			would_update_op += 1
		if "lab_test_rate" in updates:
			would_update_ip += 1
		if "lab_group" in updates:
			would_set_lab_group += 1
		if "disabled" in updates:
			would_enable += 1
		if "price_included_in_group" in updates:
			would_include_in_group += 1
		if len(samples_updates) < 15:
			samples_updates.append(f"{group_code}→{child_code}: {'; '.join(change_bits)}")

		if not apply:
			continue

		try:
			frappe.db.set_value(
				"Lab Test Template",
				current.name,
				updates,
				update_modified=True,
			)
			if "lab_test_rate" in updates:
				_sync_item_ip_rate(current.item, flt(updates["lab_test_rate"]))
			if "disabled" in updates and current.item:
				frappe.db.set_value(
					"Item",
					current.item,
					"disabled",
					0,
					update_modified=False,
				)
			updated += 1
		except Exception:
			errors += 1
			frappe.log_error(
				title=f"Single-group lab child update failed: {child_code}",
				message=frappe.get_traceback(),
			)

	if apply:
		frappe.db.commit()

	return {
		"ok": True,
		"excel_rows": len(rows),
		"single_group_rows": len(singles),
		"matched": matched,
		"missing": len(missing),
		"missing_codes": missing[:50],
		"samples_missing": samples_missing,
		"templates_needing_update": templates_needing_update,
		"would_update_op": would_update_op,
		"would_update_ip": would_update_ip,
		"would_set_lab_group": would_set_lab_group,
		"would_enable": would_enable,
		"would_include_in_group": would_include_in_group,
		"updated": updated if apply else templates_needing_update,
		"updated_op": would_update_op,
		"updated_ip": would_update_ip,
		"updated_lab_group": would_set_lab_group,
		"updated_enabled": would_enable,
		"updated_price_included": would_include_in_group,
		"unchanged": unchanged,
		"errors": errors,
		"samples_updates": samples_updates,
	}


@frappe.whitelist()
def preview_single_group_lab_child_price_update(file_url: str) -> dict:
	"""Preview updates for Excel single-group codes → system LAB-xxx-001 children."""
	return _preview_or_apply_single_group_child_prices(file_url, apply=False)


@frappe.whitelist()
def update_single_group_lab_child_prices_from_excel(file_url: str) -> dict:
	"""Apply Excel single-group prices onto LAB-xxx-001: OP/IP, lab_group, enable, included."""
	return _preview_or_apply_single_group_child_prices(file_url, apply=True)


# Lab Test Price List (group OP / child OP+IP / BrMC branch OP).
BMC_COST_CENTER = "British Medical Center W.L.L - SPH"


def _price_list_header(cells: list) -> dict[str, int] | None:
	normalized = [_norm_header_cell(c) for c in cells]
	found = {}
	for idx, label in enumerate(normalized):
		if not label:
			continue
		if label in ("group no", "group no.", "group number"):
			found["group_no"] = idx
		elif label in ("group name",):
			found["group_name"] = idx
		elif label in ("test code", "lab code"):
			found["test_code"] = idx
		elif label in ("test name", "lab name"):
			found["test_name"] = idx
		elif label in ("op price", "op prices"):
			found["op_price"] = idx
		elif label in ("ip price", "ip prices"):
			found["ip_price"] = idx
		elif label in ("op", "op rate"):
			found["group_op"] = idx
		elif label in ("brmc", "bmc"):
			found["brmc"] = idx
		elif label in ("ip total", "ip"):
			found.setdefault("ip_total", idx)
	if "group_no" in found and "brmc" in found and "op_price" in found:
		return found
	return None


def _cell(cells: list, idx: int | None):
	if idx is None or idx < 0 or idx >= len(cells):
		return None
	return cells[idx]


def _iter_price_list_rows(file_url: str) -> list[dict]:
	wb = _load_workbook(file_url)
	out: list[dict] = []
	try:
		for sheet_name in wb.sheetnames:
			ws = wb[sheet_name]
			header = None
			for raw in ws.iter_rows(values_only=True):
				cells = list(raw or [])
				found = _price_list_header(cells)
				if found:
					header = found
					continue
				if not header:
					continue
				group_no = _clean_lab_name(_cell(cells, header.get("group_no")))
				group_name = _clean_lab_name(_cell(cells, header.get("group_name")))
				test_code = _clean_lab_name(_cell(cells, header.get("test_code")))
				test_name = _clean_lab_name(_cell(cells, header.get("test_name")))
				if not any((group_no, group_name, test_code, test_name)):
					continue
				op_price = _parse_amount(_cell(cells, header.get("op_price")))
				ip_price = _parse_amount(_cell(cells, header.get("ip_price")))
				group_op = _parse_amount(_cell(cells, header.get("group_op")))
				brmc = _parse_amount(_cell(cells, header.get("brmc")))
				ip_total = _parse_amount(_cell(cells, header.get("ip_total")))
				if all(value is None for value in (op_price, ip_price, group_op, brmc, ip_total)):
					continue
				out.append(
					{
						"group_no": group_no,
						"group_name": group_name,
						"test_code": test_code,
						"test_name": test_name,
						"op_price": op_price,
						"ip_price": ip_price,
						"group_op": group_op,
						"brmc": brmc,
						"ip_total": ip_total,
						"sheet": sheet_name,
					}
				)
	finally:
		wb.close()
	return out


def _template_keys(row: dict) -> set[str]:
	keys = set()
	for value in (row.get("name"), row.get("no"), row.get("lab_test_code"), row.get("lab_test_name")):
		key = _clean_lab_name(value).upper()
		if key:
			keys.add(key)
	return keys


def _build_price_list_index() -> dict:
	groups: dict[str, dict] = {}
	children_by_group: dict[str, list] = {}
	any_by_key: dict[str, list] = {}
	rows = frappe.get_all(
		"Lab Test Template",
		fields=["name", "no", "lab_test_name", "lab_test_code", "lab_group", "is_group", "item", "op_rate", "lab_test_rate"],
		limit_page_length=0,
	)
	for row in rows:
		keys = _template_keys(row)
		for key in keys:
			any_by_key.setdefault(key, []).append(row)
		if cint(row.is_group):
			for key in keys:
				groups.setdefault(key, row)
		else:
			parent = (row.lab_group or "").strip()
			if parent:
				children_by_group.setdefault(parent, []).append(row)
	return {"groups": groups, "children_by_group": children_by_group, "any_by_key": any_by_key, "rows": rows}


def _keyed_templates(index: dict, key: str, *, group: bool | None) -> list[dict]:
	hits = []
	seen = set()
	for row in index["any_by_key"].get(key) or []:
		if group is True and not cint(row.is_group):
			continue
		if group is False and cint(row.is_group):
			continue
		if row.name in seen:
			continue
		seen.add(row.name)
		hits.append(row)
	return hits


def _best_template(index: dict, keys: list[str], *, group: bool | None) -> dict | None:
	"""Prefer template id and lab code over a display name that another template also uses."""
	for key in keys:
		for field in ("name", "lab_test_code", "no"):
			hits = [
				row
				for row in _keyed_templates(index, key, group=group)
				if _clean_lab_name(row.get(field)).upper() == key
			]
			if len(hits) == 1:
				return hits[0]
	for key in keys:
		hits = [
			row
			for row in _keyed_templates(index, key, group=group)
			if _clean_lab_name(row.get("lab_test_name")).upper() == key
		]
		if len(hits) == 1:
			return hits[0]
	return None


def _row_keys(*values) -> list[str]:
	keys = []
	for value in values:
		key = _clean_lab_name(value).upper()
		if key and key not in keys:
			keys.append(key)
	return keys


def _resolve_group_template(row: dict, index: dict) -> dict | None:
	return _best_template(index, _row_keys(row.get("group_no"), row.get("group_name")), group=True)


def _resolve_test_template(row: dict, index: dict, group_template: str | None) -> dict | None:
	keys = _row_keys(row.get("test_code"), row.get("test_name"))
	if group_template:
		for child in index["children_by_group"].get(group_template) or []:
			if _template_keys(child) & set(keys):
				return child
		loose = []
		for key in keys:
			for child in _keyed_templates(index, key, group=False):
				parent = (child.lab_group or "").strip()
				if parent not in ("", group_template):
					continue
				if _clean_lab_name(child.get("lab_test_code")).upper() != key and child.name.upper() != key:
					continue
				if child.name not in {row.name for row in loose}:
					loose.append(child)
		if len(loose) == 1:
			return loose[0]
	return _best_template(index, keys, group=False)


def _bmc_branch_op(template: str) -> float | None:
	if not frappe.db.exists("DocType", "Lab Test Branch Rate"):
		return None
	value = frappe.db.get_value(
		"Lab Test Branch Rate",
		{"parent": template, "parenttype": "Lab Test Template", "branch": BMC_COST_CENTER},
		"op_rate",
	)
	return None if value is None else flt(value)


def _apply_bmc_branch_op(template: str, amount: float | None) -> str | None:
	"""Set or clear British Medical Center OP on the template branch-rate child table."""
	if not frappe.db.exists("Cost Center", BMC_COST_CENTER):
		frappe.throw(_("Cost Center {0} was not found.").format(BMC_COST_CENTER))
	existing = frappe.get_all(
		"Lab Test Branch Rate",
		filters={"parent": template, "parenttype": "Lab Test Template", "branch": BMC_COST_CENTER},
		fields=["name", "op_rate"],
	)
	if amount is None or flt(amount) <= 0:
		if not existing:
			return None
		for row in existing:
			frappe.delete_doc("Lab Test Branch Rate", row.name, ignore_permissions=True, force=True)
		return "cleared"
	if existing:
		if flt(existing[0].op_rate) == flt(amount) and len(existing) == 1:
			return None
		frappe.db.set_value("Lab Test Branch Rate", existing[0].name, "op_rate", flt(amount), update_modified=False)
		for extra in existing[1:]:
			frappe.delete_doc("Lab Test Branch Rate", extra.name, ignore_permissions=True, force=True)
		return "updated"
	frappe.clear_document_cache("Lab Test Template", template)
	parent = frappe.get_doc("Lab Test Template", template)
	parent.append("branch_rates", {"branch": BMC_COST_CENTER, "op_rate": flt(amount), "ip_rate": 0})
	parent.flags.ignore_permissions = True
	parent.save(ignore_permissions=True)
	return "added"


def _preview_or_apply_price_list(file_url: str, *, apply: bool) -> dict:
	"""Group OP → group op_rate, IP Total → group IP, BrMC → BMC branch OP.

	Child rows: OP Price → op_rate, IP Price → lab_test_rate.
	"""
	_require_admin()
	if not file_url:
		frappe.throw(_("Please upload an Excel file."))
	if apply and (
		not frappe.db.exists("DocType", "Lab Test Branch Rate")
		or not frappe.get_meta("Lab Test Template").has_field("branch_rates")
	):
		frappe.throw(
			_("Branch rates are not installed yet. Run bench migrate for healthcare, then upload the price list again.")
		)

	rows = _iter_price_list_rows(file_url)
	if not rows:
		frappe.throw(
			_(
				"No price-list rows found. Expected columns: Group No, Group Name, "
				"Test Code, Test Name, OP Price, IP Price, OP, BrMC, IP Total."
			)
		)

	index = _build_price_list_index()
	current_group = None
	matched_groups = 0
	matched_tests = 0
	missing: list[str] = []
	samples_missing: list[str] = []
	samples_updates: list[str] = []
	would_op = would_ip = would_brmc = 0
	needing = 0
	updated = unchanged = errors = 0
	seen_group_updates: set[str] = set()
	seen_test_updates: set[str] = set()

	def _note_missing(label: str):
		missing.append(label)
		if len(samples_missing) < 15:
			samples_missing.append(label)

	for row in rows:
		is_group_line = bool(row["group_no"] or row["group_name"]) and not row["test_code"]
		is_test_line = bool(row["test_code"] or (row["test_name"] and not is_group_line))
		targets: list[tuple[str, dict]] = []

		if is_group_line or (row["group_no"] and row["group_op"] is not None):
			group = _resolve_group_template(row, index)
			if group:
				current_group = group.name
				targets.append(("group", group))
			elif is_group_line:
				current_group = None
				_note_missing(row["group_no"] or row["group_name"])

		if is_test_line:
			test = _resolve_test_template(row, index, current_group)
			if test:
				targets.append(("test", test))
			else:
				_note_missing(row["test_code"] or row["test_name"])

		for kind, template in targets:
			if kind == "group":
				matched_groups += 1
				new_op = row["group_op"]
				new_ip = row["ip_total"]
				new_brmc = row["brmc"]
			else:
				matched_tests += 1
				new_op = row["op_price"]
				new_ip = row["ip_price"]
				new_brmc = None

			updates: dict[str, Any] = {}
			bits: list[str] = []
			if new_op is not None and flt(template.op_rate) != flt(new_op):
				updates["op_rate"] = flt(new_op)
				bits.append(f"OP {flt(template.op_rate)}→{flt(new_op)}")
			if new_ip is not None and flt(template.lab_test_rate) != flt(new_ip):
				updates["lab_test_rate"] = flt(new_ip)
				bits.append(f"IP {flt(template.lab_test_rate)}→{flt(new_ip)}")

			brmc_change = None
			if kind == "group" and new_brmc is not None:
				current_brmc = _bmc_branch_op(template.name)
				if flt(new_brmc) <= 0:
					if current_brmc is not None:
						brmc_change = "clear"
						bits.append(f"BRMC OP {flt(current_brmc)}→cleared")
				elif current_brmc is None or flt(current_brmc) != flt(new_brmc):
					brmc_change = "set"
					bits.append(f"BRMC OP {flt(current_brmc or 0)}→{flt(new_brmc)}")

			dedupe = seen_group_updates if kind == "group" else seen_test_updates
			if template.name in dedupe and not bits:
				continue
			if not bits:
				unchanged += 1
				dedupe.add(template.name)
				continue

			needing += 1
			dedupe.add(template.name)
			if "op_rate" in updates:
				would_op += 1
			if "lab_test_rate" in updates:
				would_ip += 1
			if brmc_change:
				would_brmc += 1
			if len(samples_updates) < 15:
				samples_updates.append(f"{template.name} ({template.lab_test_name}): {'; '.join(bits)}")

			if not apply:
				continue
			try:
				if updates:
					frappe.db.set_value("Lab Test Template", template.name, updates, update_modified=True)
					template.op_rate = updates.get("op_rate", template.op_rate)
					template.lab_test_rate = updates.get("lab_test_rate", template.lab_test_rate)
					if "lab_test_rate" in updates:
						_sync_item_ip_rate(template.item, flt(updates["lab_test_rate"]))
				if brmc_change == "clear":
					_apply_bmc_branch_op(template.name, 0)
				elif brmc_change == "set":
					_apply_bmc_branch_op(template.name, flt(new_brmc))
				updated += 1
			except Exception:
				errors += 1
				frappe.log_error(
					title=f"Lab price list update failed: {template.name}",
					message=frappe.get_traceback(),
				)

	if apply:
		frappe.db.commit()

	return {
		"ok": True,
		"excel_rows": len(rows),
		"matched_groups": matched_groups,
		"matched_tests": matched_tests,
		"matched": matched_groups + matched_tests,
		"missing": len(missing),
		"samples_missing": samples_missing,
		"templates_needing_update": needing,
		"would_update_op": would_op,
		"would_update_ip": would_ip,
		"would_update_brmc": would_brmc,
		"updated": updated if apply else needing,
		"updated_op": would_op,
		"updated_ip": would_ip,
		"updated_brmc": would_brmc,
		"unchanged": unchanged,
		"errors": errors,
		"samples_updates": samples_updates,
		"branch": BMC_COST_CENTER,
	}


@frappe.whitelist()
def preview_lab_price_list_update(file_url: str) -> dict:
	"""Preview Lab Test Price List: group OP, child OP/IP, BrMC branch OP."""
	return _preview_or_apply_price_list(file_url, apply=False)


@frappe.whitelist()
def update_lab_price_list_from_excel(file_url: str) -> dict:
	"""Apply Lab Test Price List onto Lab Test Templates and BMC branch rates."""
	return _preview_or_apply_price_list(file_url, apply=True)
