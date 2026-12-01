"""Import Serene service price list onto Healthcare Service Template.

Price Matrix columns:
  Item Code, Item Name, Department, Item Group, GL Code, Branch,
  Doctor Income (Y/N), Duration (mins),
  JAU HOSPITAL-PATIENTS, NORMAL-REGULAR, ROYAL/VIP-REGULAR, OP-STANDARD, Notes

Mapping:
  Department → department (IP / OP / IOP)
  Item Group → template + linked Item item_group
  GL Code → service_income_gl_code
  Branch → cost_center:
    Juffair → Serene Hospital - SPH
    Jau → Jau Hospital - SPH
    All → no cost center
  Duration (mins) → duration (e.g. IP-0084 60)
  Notes → notes
  NORMAL-REGULAR → header IP rate (rate) and Regular category price
  ROYAL/VIP-REGULAR → VIP category price
  OP-STANDARD → header OP rate (op_rate)
  JAU HOSPITAL-PATIENTS → header IP rate when NORMAL-REGULAR is empty
"""

from __future__ import annotations

import re
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt

from healthcare.api.health_insurance_price_list_import import _load_workbook, _norm_header_cell
from healthcare.api.lab_test_template_price_update import _parse_amount, _require_admin

REGULAR_CATEGORY = "Regular"
VIP_CATEGORY = "VIP"

BRANCH_COST_CENTERS = {
	"JAU": "Jau Hospital - SPH",
	"JUFFAIR": "Serene Hospital - SPH",
}
SCALAR_FIELDS = (
	"service_name",
	"department",
	"item_group",
	"service_income_gl_code",
	"cost_center",
	"duration",
	"notes",
	"is_doc_income",
	"rate",
	"op_rate",
)

ITEM_GROUP_PARENT = "Services"


def _cell(cells: list, idx: int | None):
	if idx is None or idx < 0 or idx >= len(cells):
		return None
	return cells[idx]


def _clean(value: Any) -> str:
	return str(value or "").strip()


def _price_matrix_header(cells: list) -> dict[str, int] | None:
	normalized = [_norm_header_cell(c) for c in cells]
	found: dict[str, int] = {}
	for idx, label in enumerate(normalized):
		if not label:
			continue
		if label in ("item code", "service id", "code"):
			found["item_code"] = idx
		elif label in ("item name", "service name", "name"):
			found["item_name"] = idx
		elif label == "department":
			found["department"] = idx
		elif label == "item group":
			found["item_group"] = idx
		elif "gl code" in label:
			found["gl_code"] = idx
		elif label == "branch":
			found["branch"] = idx
		elif "doctor income" in label:
			found["doctor_income"] = idx
		elif "duration" in label:
			found["duration"] = idx
		elif "jau hospital" in label:
			found["jau"] = idx
		elif "normal" in label and "regular" in label:
			found["normal"] = idx
		elif "royal" in label or "vip" in label:
			found["royal"] = idx
		elif "op-standard" in label or "op standard" in label:
			found["op_standard"] = idx
		elif label == "notes":
			found["notes"] = idx
	if "item_code" in found and "department" in found:
		return found
	return None


def _iter_price_matrix_rows(file_url: str) -> list[dict]:
	wb = _load_workbook(file_url)
	out: list[dict] = []
	try:
		sheet_names = ["Price Matrix"] if "Price Matrix" in wb.sheetnames else list(wb.sheetnames)
		for sheet_name in sheet_names:
			ws = wb[sheet_name]
			header = None
			for raw in ws.iter_rows(values_only=True):
				cells = list(raw or [])
				found = _price_matrix_header(cells)
				if found:
					header = found
					continue
				if not header:
					continue
				item_code = _clean(_cell(cells, header.get("item_code"))).upper()
				if not item_code:
					continue
				out.append(
					{
						"item_code": item_code,
						"item_name": _clean(_cell(cells, header.get("item_name"))),
						"department": _clean(_cell(cells, header.get("department"))).upper(),
						"item_group": _clean(_cell(cells, header.get("item_group"))),
						"gl_code": _clean(_cell(cells, header.get("gl_code"))),
						"branch": _clean(_cell(cells, header.get("branch"))),
						"doctor_income": _clean(_cell(cells, header.get("doctor_income"))).upper(),
						"duration": _parse_minutes(_cell(cells, header.get("duration"))),
						"jau": _parse_amount(_cell(cells, header.get("jau"))),
						"normal": _parse_amount(_cell(cells, header.get("normal"))),
						"royal": _parse_amount(_cell(cells, header.get("royal"))),
						"op_standard": _parse_amount(_cell(cells, header.get("op_standard"))),
						"notes": _clean(_cell(cells, header.get("notes"))),
						"sheet": sheet_name,
					}
				)
			if out:
				break
	finally:
		wb.close()
	return out


def _parse_yes_no(value: Any) -> int | None:
	text = str(value or "").strip().upper()
	if text in ("Y", "YES", "1", "TRUE"):
		return 1
	if text in ("N", "NO", "0", "FALSE"):
		return 0
	return None


def _parse_minutes(value: Any) -> int | None:
	"""Duration cells are often strings like '60' or '60 mins'."""
	if value is None or value == "":
		return None
	if isinstance(value, (int, float)) and not isinstance(value, bool):
		return cint(value)
	text = str(value).strip()
	if not text or text.upper() in ("N/A", "NA", "-", "NONE"):
		return None
	match = re.search(r"\d+", text)
	if not match:
		return None
	return cint(match.group(0))


def _map_cost_center(branch: str) -> str | None:
	"""Juffair → Serene Hospital - SPH, Jau → Jau Hospital - SPH, All → none."""
	key = (branch or "").strip().upper()
	if not key or key in ("ALL", "-", "N/A", "NA", "NONE"):
		return None
	name = None
	if "JUFFAIR" in key:
		name = BRANCH_COST_CENTERS["JUFFAIR"]
	elif key == "JAU" or key.startswith("JAU ") or key.startswith("JAU-") or "JAU HOSPITAL" in key:
		name = BRANCH_COST_CENTERS["JAU"]
	elif key in BRANCH_COST_CENTERS:
		name = BRANCH_COST_CENTERS[key]
	if name and frappe.db.exists("Cost Center", name):
		return name
	return None


def _ensure_item_group(name: str) -> str | None:
	name = (name or "").strip()
	if not name:
		return None
	if frappe.db.exists("Item Group", name):
		return name
	parent = ITEM_GROUP_PARENT if frappe.db.exists("Item Group", ITEM_GROUP_PARENT) else "All Item Groups"
	doc = frappe.get_doc(
		{
			"doctype": "Item Group",
			"item_group_name": name,
			"parent_item_group": parent,
			"is_group": 0,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _ip_rate(row: dict) -> float | None:
	if row["normal"] is not None:
		return flt(row["normal"])
	if row["jau"] is not None:
		return flt(row["jau"])
	return None


def _collect_updates(row: dict, template) -> tuple[dict[str, Any], dict[str, float | None], list[str]]:
	updates: dict[str, Any] = {}
	category_prices: dict[str, float | None] = {}
	bits: list[str] = []

	if row["item_name"] and _clean(template.service_name) != row["item_name"]:
		updates["service_name"] = row["item_name"]
		bits.append(f"name {template.service_name}→{row['item_name']}")

	dept = row["department"] if row["department"] in ("IP", "OP", "IOP") else None
	current_dept = getattr(template, "department", None) or ""
	if dept and current_dept != dept:
		updates["department"] = dept
		bits.append(f"dept {current_dept or '—'}→{dept}")

	current_group = getattr(template, "item_group", None) or ""
	if row["item_group"] and current_group != row["item_group"]:
		updates["item_group"] = row["item_group"]
		bits.append(f"group {current_group or '—'}→{row['item_group']}")

	if row["gl_code"] and (template.service_income_gl_code or "") != row["gl_code"]:
		updates["service_income_gl_code"] = row["gl_code"]
		bits.append(f"GL {template.service_income_gl_code or '—'}→{row['gl_code']}")

	wanted_cc = _map_cost_center(row["branch"]) or ""
	current_cc = getattr(template, "cost_center", None) or ""
	if wanted_cc != current_cc:
		updates["cost_center"] = wanted_cc or None
		bits.append(f"CC {current_cc or '—'}→{wanted_cc or 'none'}")

	wanted_duration = row["duration"]
	current_duration = cint(getattr(template, "duration", 0) or 0)
	if wanted_duration is not None and current_duration != cint(wanted_duration):
		updates["duration"] = cint(wanted_duration)
		bits.append(f"duration {current_duration}→{cint(wanted_duration)}")

	if row["notes"] and (getattr(template, "notes", None) or "") != row["notes"]:
		updates["notes"] = row["notes"]
		bits.append("notes")

	wanted_doc_income = _parse_yes_no(row["doctor_income"])
	if wanted_doc_income is not None and cint(template.is_doc_income) != wanted_doc_income:
		updates["is_doc_income"] = wanted_doc_income
		bits.append(
			f"doctor income {'Yes' if cint(template.is_doc_income) else 'No'}→{'Yes' if wanted_doc_income else 'No'}"
		)

	ip_rate = _ip_rate(row)
	if ip_rate is not None and flt(template.rate) != flt(ip_rate):
		updates["rate"] = flt(ip_rate)
		bits.append(f"IP {flt(template.rate)}→{flt(ip_rate)}")

	if row["op_standard"] is not None and flt(template.op_rate) != flt(row["op_standard"]):
		updates["op_rate"] = flt(row["op_standard"])
		bits.append(f"OP {flt(template.op_rate)}→{flt(row['op_standard'])}")

	current_prices = {
		(r.patient_category or "").strip(): flt(r.price)
		for r in (template.get("pricing") or [])
		if r.patient_category
	}
	if row["normal"] is not None:
		if flt(current_prices.get(REGULAR_CATEGORY, 0)) != flt(row["normal"]):
			category_prices[REGULAR_CATEGORY] = flt(row["normal"])
			bits.append(f"Regular {flt(current_prices.get(REGULAR_CATEGORY, 0))}→{flt(row['normal'])}")
	if row["royal"] is not None:
		if flt(current_prices.get(VIP_CATEGORY, 0)) != flt(row["royal"]):
			category_prices[VIP_CATEGORY] = flt(row["royal"])
			bits.append(f"VIP {flt(current_prices.get(VIP_CATEGORY, 0))}→{flt(row['royal'])}")

	return updates, category_prices, bits


def _apply_category_prices(template, category_prices: dict[str, float | None]) -> None:
	if not category_prices:
		return
	by_cat = {}
	for row in template.get("pricing") or []:
		if row.patient_category:
			by_cat[row.patient_category] = row
	for category, price in category_prices.items():
		if category in by_cat:
			by_cat[category].price = flt(price)
		else:
			template.append("pricing", {"patient_category": category, "price": flt(price), "multiplier": 0})


def _preview_or_apply(file_url: str, *, apply: bool) -> dict:
	_require_admin()
	if not file_url:
		frappe.throw(_("Please upload an Excel file."))

	rows = _iter_price_matrix_rows(file_url)
	if not rows:
		frappe.throw(
			_(
				"No Price Matrix rows found. Expected Item Code, Department, "
				"Item Group, GL Code, NORMAL-REGULAR, ROYAL/VIP-REGULAR, OP-STANDARD."
			)
		)

	matched = missing = needing = unchanged = updated = errors = 0
	would_ip = would_op = would_category = would_group = would_duration = 0
	samples_updates: list[str] = []
	samples_missing: list[str] = []

	for row in rows:
		name = row["item_code"]
		if not frappe.db.exists("Healthcare Service Template", name):
			missing += 1
			if len(samples_missing) < 15:
				samples_missing.append(f"{name} ({row['item_name']})")
			continue
		matched += 1
		template = frappe.get_doc("Healthcare Service Template", name)
		updates, category_prices, bits = _collect_updates(row, template)
		if not bits:
			unchanged += 1
			continue
		needing += 1
		if "rate" in updates:
			would_ip += 1
		if "op_rate" in updates:
			would_op += 1
		if category_prices:
			would_category += 1
		if "item_group" in updates:
			would_group += 1
		if "duration" in updates:
			would_duration += 1
		if len(samples_updates) < 15:
			samples_updates.append(f"{name}: {'; '.join(bits)}")
		if not apply:
			continue
		try:
			if apply and row["item_group"]:
				updates["item_group"] = _ensure_item_group(row["item_group"]) or row["item_group"]
			template.flags.ignore_permissions = True
			template.flags.skip_item_sync = True
			template.update(updates)
			_apply_category_prices(template, category_prices)
			template.save(ignore_permissions=True)
			scalars = {key: updates[key] for key in SCALAR_FIELDS if key in updates}
			if scalars:
				# Duration / cost center / department must land even if doc save skipped a new field.
				frappe.db.set_value("Healthcare Service Template", name, scalars, update_modified=True)
			item_code = template.item_code or name
			if item_code and frappe.db.exists("Item", item_code) and template.item_group:
				frappe.db.set_value("Item", item_code, "item_group", template.item_group, update_modified=False)
			if item_code and frappe.db.exists("Item", item_code) and "rate" in updates:
				from healthcare.api.lab_test_template_price_update import _sync_item_ip_rate

				_sync_item_ip_rate(item_code, flt(updates["rate"]))
			updated += 1
		except Exception:
			errors += 1
			frappe.log_error(
				title=f"Healthcare service price update failed: {name}",
				message=frappe.get_traceback(),
			)

	if apply:
		frappe.db.commit()

	return {
		"ok": True,
		"excel_rows": len(rows),
		"matched": matched,
		"missing": missing,
		"templates_needing_update": needing,
		"would_update_ip": would_ip,
		"would_update_op": would_op,
		"would_update_category": would_category,
		"would_update_group": would_group,
		"would_update_duration": would_duration,
		"updated": updated if apply else needing,
		"updated_ip": would_ip,
		"updated_op": would_op,
		"updated_category": would_category,
		"updated_group": would_group,
		"updated_duration": would_duration,
		"unchanged": unchanged,
		"errors": errors,
		"samples_updates": samples_updates,
		"samples_missing": samples_missing,
	}


@frappe.whitelist()
def preview_healthcare_service_price_update(file_url: str) -> dict:
	"""Preview Serene service price list against Healthcare Service Templates."""
	return _preview_or_apply(file_url, apply=False)


@frappe.whitelist()
def update_healthcare_service_prices_from_excel(file_url: str) -> dict:
	"""Apply Serene service price list onto Healthcare Service Templates."""
	return _preview_or_apply(file_url, apply=True)
