"""Temporary helper: re-count the figures in docs/oracle-dump-migration/README.md.

Run with::

    bench --site serene execute healthcare.api._tmp_doc_verify.report
    bench --site serene execute healthcare.api._tmp_doc_verify.button_counts
    bench --site serene execute healthcare.api._tmp_doc_verify.rx_counts

``button_counts`` prints the ``Dump / ERPNext / Gap`` numbers for all 40
Oracle -> ERPNext buttons; the other two cover the prescription figures.

Delete this module after the doc has been checked.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import cint

from healthcare.api.oracle_sync import _oracle_schema, _query

PMO = "`tabPatient Medication Order`"
LINE = "`tabInpatient Medication Order Entry`"
GIVE_OUT = "`tabLong Acting Medicine Give Out`"
LAB_LINE = "`tabLab Test Line`"


def _s(statement: str, values=None):
	rows = frappe.db.sql(statement) if values is None else frappe.db.sql(statement, values)
	return rows[0][0] if rows else None


def _o(statement: str, schema: str):
	rows = _query(statement.format(s=schema))
	if not rows:
		return None
	return rows[0].get("C")


def oracle() -> dict:
	schema = _oracle_schema()
	out: dict[str, object] = {}

	out["columns_visit_00_04"] = [
		row.get("COLUMN_NAME")
		for row in _query(
			"select column_name from all_tab_columns "
			f"where owner = '{schema}' and table_name = 'VISIT_00_04' order by column_id"
		)
	]

	queries = {
		"PATIENT_INFO_01": "select count(*) as C from {s}.PATIENT_INFO_01",
		"IP_ADMISSION_01": "select count(*) as C from {s}.IP_ADMISSION_01",
		"VISIT_00_01": "select count(*) as C from {s}.VISIT_00_01",
		"VISIT_00_01_HISTORY": "select count(*) as C from {s}.VISIT_00_01_HISTORY",
		"APPOINTMENTS_INFO_01": "select count(*) as C from {s}.APPOINTMENTS_INFO_01",
		"USR_00_01": "select count(*) as C from {s}.USR_00_01",
		"VISIT_00_02": "select count(*) as C from {s}.VISIT_00_02",
		"VISIT_00_02_KEYS": "select count(*) as C from "
		"(select distinct VISIT_NUM, SR_NUM from {s}.VISIT_00_02) x",
		"VISIT_00_02_VISIT_SERV_KEYS": "select count(*) as C from "
		"(select distinct VISIT_NUM, SERV_NUM from {s}.VISIT_00_02) x",
		"VISIT_00_03": "select count(*) as C from {s}.VISIT_00_03",
		"VISIT_00_03_KEYS": "select count(*) as C from "
		"(select distinct VISIT_NUM, SR_NUM from {s}.VISIT_00_03) x",
		"VISIT_00_03_VISITS": "select count(distinct VISIT_NUM) as C from {s}.VISIT_00_03",
		"VISIT_00_03_GROUP_SUB_KEYS": "select count(*) as C from "
		"(select distinct VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM from {s}.VISIT_00_03) x",
		"VISIT_00_04": "select count(*) as C from {s}.VISIT_00_04",
		"VISIT_00_04_BLANK_MED": "select count(*) as C from {s}.VISIT_00_04 where MEDICATION is null",
		"VISIT_00_05": "select count(*) as C from {s}.VISIT_00_05",
		"VISIT_DIAGNOSES_01": "select count(*) as C from {s}.VISIT_DIAGNOSES_01",
		"VISIT_DIAGNOSES_01_BLANK_CODE": "select count(*) as C from {s}.VISIT_DIAGNOSES_01 "
		"where CODE_NUM is null",
		"VISIT_COMPLAIN_01": "select count(*) as C from {s}.VISIT_COMPLAIN_01",
		"VISIT_COMPLAIN_01_BLANK_CODE": "select count(*) as C from {s}.VISIT_COMPLAIN_01 "
		"where CODE_NUM is null",
		"VISIT_POSITIVE_FINDING_01": "select count(*) as C from {s}.VISIT_POSITIVE_FINDING_01",
		"PATIENT_MEDICAL_REPORT_01": "select count(*) as C from {s}.PATIENT_MEDICAL_REPORT_01",
		"MEDICAL_REPORT": "select count(*) as C from {s}.MEDICAL_REPORT",
		"MEDICAL_REPORT_BLANK_TRANS": "select count(*) as C from {s}.MEDICAL_REPORT "
		"where TRANS_NUM is null",
		"OP_LINES": "select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION",
		"OP_VISITS": "select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION",
		"OP_BLANK_MED": "select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION "
		"where MEDICINE_CD is null",
		"HIS_LINES": "select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS",
		"HIS_VISITS": "select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS",
		"HIS_BLANK_MED": "select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS "
		"where MEDICINE_CD is null",
		"HIS_SHARED_PRESCRIP": "select count(distinct h.PRESCRIP_ID) as C "
		"from {s}.PATIENT_VISIT_PRESCRIPTION_HIS h "
		"where h.PRESCRIP_ID is not null and exists ("
		"select 1 from {s}.PATIENT_VISIT_PRESCRIPTION p where p.PRESCRIP_ID = h.PRESCRIP_ID)",
		"HIS_SHARED_LINES": "select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS h "
		"where h.PRESCRIP_ID is not null and exists ("
		"select 1 from {s}.PATIENT_VISIT_PRESCRIPTION p where p.PRESCRIP_ID = h.PRESCRIP_ID)",
		"IP_LINES": "select count(*) as C from {s}.IP_ADMISSION_MEDICINE",
		"IP_ADMISSIONS": "select count(distinct ADMISSION_NUM) as C from {s}.IP_ADMISSION_MEDICINE",
		"IP_BLANK_MED": "select count(*) as C from {s}.IP_ADMISSION_MEDICINE "
		"where MEDICINE_NUM is null",
	}
	for label, template in queries.items():
		try:
			out[label] = _o(template, schema)
		except Exception as exc:  # noqa: BLE001
			out[label] = f"ERROR: {exc}"

	out["VISIT_00_04_BLANK_ROWS"] = _query(
		"select TRANS_NUM, IS_CANCELLED from {s}.VISIT_00_04 where MEDICATION is null".format(
			s=schema
		)
	)
	return out



def erp() -> dict:
	out: dict[str, object] = {
		"Patient": frappe.db.count("Patient"),
		"Inpatient Admission": frappe.db.count("Inpatient Admission"),
		"Patient Visit": frappe.db.count("Patient Visit"),
		"Patient Appointment": frappe.db.count("Patient Appointment"),
		"Oracle User": frappe.db.count("Oracle User"),
		"Clinical Note": frappe.db.count("Clinical Note"),
		"Service Request": frappe.db.count("Service Request"),
		"Session Schedule": frappe.db.count("Session Schedule"),
		"Medical Diagnosis Entry": frappe.db.count("Medical Diagnosis Entry"),
		"VISIT_COMPLAIN_01": frappe.db.count("VISIT_COMPLAIN_01"),
		"Visit Positive Finding": frappe.db.count("Visit Positive Finding"),
		"Patient Medical Report": frappe.db.count("Patient Medical Report"),
		"IP Medical Report": frappe.db.count("IP Medical Report"),
		"Patient Medication Order": frappe.db.count("Patient Medication Order"),
		"Long Acting Medicine": frappe.db.count("Long Acting Medicine"),
		"Long Acting Medicine Give Out": frappe.db.count("Long Acting Medicine Give Out"),
		"Lab Test": frappe.db.count("Lab Test"),
		"Lab Test Line": frappe.db.count("Lab Test Line"),
	}
	out["pmo_non_cancelled"] = _s(f"select count(*) from {PMO} where docstatus < 2")
	out["op_pmo"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and patient_visit_prescription = 1"
	)
	out["op_lines"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription = 1"
	)
	out["his_pmo"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and patient_visit_prescription_his = 1"
	)
	out["his_lines"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1"
	)
	out["his_lines_flagged_deduplicate"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1 "
		"and ifnull(l.is_deduplicate, 0) = 1"
	)
	out["ip_pmo_written_inpatient_admission"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 "
		"and ifnull(written_inpatient_admission, '') != ''"
	)
	out["ip_lines_written_inpatient_admission"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(p.written_inpatient_admission, '') != ''"
	)
	out["ip_pmo_inpatient_record"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and ifnull(inpatient_record, '') != ''"
	)
	out["ip_lines_inpatient_record"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(p.inpatient_record, '') != ''"
	)
	out["pmo_with_reference_no"] = _s(
		f"select count(distinct p.name) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
	)
	out["lines_with_reference_no"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
	)
	out["give_out_total"] = frappe.db.count("Long Acting Medicine Give Out")
	out["give_out_cancelled"] = _s(
		f"select count(*) from {GIVE_OUT} where ifnull(is_cancelled, 0) = 1"
	)
	out["give_out_distinct_trans_no"] = _s(f"select count(distinct trans_no) from {GIVE_OUT}")
	out["lab_test_v03"] = _s("select count(*) from `tabLab Test` where trans_num like 'V03/%'")
	out["lab_line_v03"] = _s(f"select count(*) from {LAB_LINE} where trans_num like 'V03/%'")
	out["lab_line_v03_blank_group_sub"] = _s(
		f"select count(*) from {LAB_LINE} where trans_num like 'V03/%' "
		"and (ifnull(lab_group_num, '') = '' and ifnull(lab_sub_num, '') = '')"
	)
	out["lab_line_v03_blank_group_only"] = _s(
		f"select count(*) from {LAB_LINE} where trans_num like 'V03/%' "
		"and (ifnull(lab_group_num, '') = '' and ifnull(lab_sub_num, '') != '')"
	)
	out["lab_line_v03_blank_sub_only"] = _s(
		f"select count(*) from {LAB_LINE} where trans_num like 'V03/%' "
		"and (ifnull(lab_group_num, '') != '' and ifnull(lab_sub_num, '') = '')"
	)
	out["lab_line_v03_visits"] = _s(
		"select count(distinct substring_index(substring_index(trans_num, '/', 2), '/', -1)) "
		f"from {LAB_LINE} where trans_num like 'V03/%'"
	)
	return out


def _erp_lab_keys() -> set[tuple[str, str]]:
	rows = frappe.db.sql(
		f"select trans_num from {LAB_LINE} where trans_num like 'V03/%'", as_dict=True
	)
	keys = set()
	for row in rows:
		parts = (row["trans_num"] or "").split("/")
		if len(parts) >= 3:
			keys.add((parts[1], parts[2]))
	return keys


def _visit_map() -> dict[str, str]:
	rows = frappe.db.sql(
		"select name, ifnull(old_trans_num, '') as old from `tabPatient Visit`", as_dict=True
	)
	visit_map = {row["name"]: row["name"] for row in rows}
	for row in rows:
		if row["old"]:
			visit_map.setdefault(row["old"], row["name"])
	return visit_map


def labs() -> dict:
	schema = _oracle_schema()
	visit_map = _visit_map()
	rows = _query("select VISIT_NUM, SR_NUM from {s}.VISIT_00_03".format(s=schema))
	oracle_keys = {(visit_map.get(r["VISIT_NUM"], r["VISIT_NUM"]), r["SR_NUM"]) for r in rows}
	erp_keys = _erp_lab_keys()
	missing = oracle_keys - erp_keys
	return {
		"oracle_rows": len(rows),
		"oracle_keys": len(oracle_keys),
		"erp_keys": len(erp_keys),
		"matched_keys": len(oracle_keys & erp_keys),
		"missing_keys": len(missing),
		"missing_visits": len({key[0] for key in missing}),
		"missing_sample": sorted(missing)[:20],
	}


def labs2() -> dict:
	"""Dump grain (visit, lab_group_num, lab_sub_num) vs Lab Test Line on visit Lab Tests."""
	schema = _oracle_schema()
	visit_map = _visit_map()
	rows = _query(
		"select VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM from {s}.VISIT_00_03".format(s=schema)
	)
	oracle_keys = {
		(
			visit_map.get(row["VISIT_NUM"], row["VISIT_NUM"]),
			(row.get("LAB_GROUP_NUM") or "").strip(),
			(row.get("LAB_SUB_NUM") or "").strip(),
		)
		for row in rows
	}
	oracle_visits = {(visit_map.get(row["VISIT_NUM"], row["VISIT_NUM"])) for row in rows}
	erp_rows = frappe.db.sql(
		"select t.patient_visit as visit, ifnull(l.lab_group_num, '') as g, "
		"ifnull(l.lab_sub_num, '') as s from `tabLab Test Line` l "
		"join `tabLab Test` t on t.name = l.parent "
		"where ifnull(t.patient_visit, '') != ''",
		as_dict=True,
	)
	erp_keys = {(r["visit"], r["g"].strip(), r["s"].strip()) for r in erp_rows}
	erp_visits = {r["visit"] for r in erp_rows}
	erp_visits_nonblank = {r["visit"] for r in erp_rows if r["g"].strip() and r["s"].strip()}
	erp_blank = [r for r in erp_rows if not r["g"].strip() or not r["s"].strip()]
	missing = oracle_keys - erp_keys
	return {
		"oracle_rows": len(rows),
		"oracle_keys": len(oracle_keys),
		"oracle_visits": len(oracle_visits),
		"erp_visit_lines": len(erp_rows),
		"erp_visit_lines_on_oracle_visits": sum(1 for r in erp_rows if r["visit"] in oracle_visits),
		"erp_keys": len(erp_keys),
		"erp_keys_on_oracle_visits": len({k for k in erp_keys if k[0] in oracle_visits}),
		"erp_keys_on_oracle_visits_nonblank": len(
			{k for k in erp_keys if k[0] in oracle_visits and k[1] and k[2]}
		),
		"erp_visits": len(erp_visits),
		"erp_visits_on_oracle": len(erp_visits & oracle_visits),
		"erp_visits_nonblank": len(erp_visits_nonblank),
		"erp_blank_group_or_sub_lines": len(erp_blank),
		"matched_keys": len(oracle_keys & erp_keys),
		"missing_keys": len(missing),
		"missing_keys_blank_group_or_sub": sum(1 for k in missing if not k[1] or not k[2]),
		"missing_keys_nonblank": sum(1 for k in missing if k[1] and k[2]),
		"missing_visits": len({k[0] for k in missing}),
		"missing_visits_with_no_erp_lines": len({k[0] for k in missing} - erp_visits),
		"oracle_visits_with_no_erp_lines": len(oracle_visits - erp_visits),
		"missing_visit_sample": sorted({k[0] for k in missing})[:20],
		"erp_only_visits": len(erp_visits - oracle_visits),
	}

def labs4() -> dict:
	schema = _oracle_schema()
	visit_map = _visit_map()
	out: dict[str, object] = {}
	out["lab_test_flag"] = _s("select count(*) from `tabLab Test` where ifnull(visit_00_03, 0) = 1")
	out["lab_test_flag_with_legacy_visit"] = _s(
		"select count(*) from `tabLab Test` where ifnull(visit_00_03, 0) = 1 "
		"and ifnull(legacy_visit_num, '') != ''"
	)
	out["lab_line_flag"] = _s(
		"select count(*) from `tabLab Test Line` l join `tabLab Test` t on t.name = l.parent "
		"where ifnull(t.visit_00_03, 0) = 1"
	)
	rows = frappe.db.sql(
		"select t.legacy_visit_num as lv, t.patient_visit as pv, "
		"ifnull(l.lab_group_num, '') as g, ifnull(l.lab_sub_num, '') as s "
		"from `tabLab Test Line` l join `tabLab Test` t on t.name = l.parent "
		"where ifnull(t.visit_00_03, 0) = 1",
		as_dict=True,
	)
	raw_visits = {(r["lv"] or r["pv"]) for r in rows}
	mapped_visits = {(visit_map.get(r["lv"] or r["pv"], r["lv"] or r["pv"])) for r in rows}
	out["erp_visits_raw"] = len(raw_visits)
	out["erp_visits_mapped"] = len(mapped_visits)
	out["erp_keys_raw"] = len({(r["lv"] or r["pv"], r["g"].strip(), r["s"].strip()) for r in rows})
	oracle_rows = _query(
		"select VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM from {s}.VISIT_00_03".format(s=schema)
	)
	oracle_keys = {
		(
			row["VISIT_NUM"],
			(row.get("LAB_GROUP_NUM") or "").strip(),
			(row.get("LAB_SUB_NUM") or "").strip(),
		)
		for row in oracle_rows
	}
	erp_keys = {(r["lv"] or r["pv"], r["g"].strip(), r["s"].strip()) for r in rows}
	out["oracle_keys"] = len(oracle_keys)
	out["matched_keys"] = len(oracle_keys & erp_keys)
	out["missing_keys"] = len(oracle_keys - erp_keys)
	out["oracle_visits"] = len({k[0] for k in oracle_keys})
	out["missing_visits"] = len({k[0] for k in (oracle_keys - erp_keys)})
	out["matched_visits"] = len({k[0] for k in oracle_keys} & {k[0] for k in erp_keys})
	out["missing_sample"] = sorted(oracle_keys - erp_keys)[:10]
	return out

def visit_cover() -> dict:
	schema = _oracle_schema()
	oracle = {
		(row.get("VISIT_NUM") or "").strip()
		for row in _query("select VISIT_NUM from {s}.VISIT_00_01".format(s=schema))
	}
	oracle.discard("")
	erp = {r[0] for r in frappe.db.sql("select name from `tabPatient Visit`")}
	erp |= {(r[0] or "").strip() for r in frappe.db.sql("select case_no from `tabPatient Visit`")}
	return {
		"oracle_visits": len(oracle),
		"erp_visits": len(erp),
		"matched": len(oracle & erp),
		"missing_count": len(oracle - erp),
		"missing_sample": sorted(oracle - erp)[:10],
	}


def appt_sample() -> dict:
	schema = _oracle_schema()
	rows = _query("select * from {s}.APPOINTMENTS_INFO_01".format(s=schema))
	return {"first": rows[0] if rows else None}


def appt_cover() -> dict:
	schema = _oracle_schema()
	oracle = {
		(row.get("APP_NUM") or "").strip()
		for row in _query("select APP_NUM from {s}.APPOINTMENTS_INFO_01".format(s=schema))
	}
	oracle.discard("")
	erp = {(r[0] or "").strip() for r in frappe.db.sql("select trans_no from `tabPatient Appointment`")}
	erp.discard("")
	return {
		"oracle_app_nums": len(oracle),
		"erp_trans_no": len(erp),
		"matched": len(oracle & erp),
		"missing_count": len(oracle - erp),
		"missing_sample": sorted(oracle - erp)[:10],
		"erp_without_oracle": len(erp - oracle),
	}

def mr_cover() -> dict:

	schema = _oracle_schema()
	rows = _query("select TRANS_NUM from {s}.MEDICAL_REPORT where TRANS_NUM is not null".format(s=schema))
	tns = {(row.get("TRANS_NUM") or "").strip() for row in rows}
	tns.discard("")
	erp = {
		(r[0] or "").strip()
		for r in frappe.db.sql("select transaction_no from `tabIP Medical Report`")
	}
	return {
		"oracle_with_trans": len(tns),
		"matched": len(tns & erp),
		"missing": sorted(tns - erp)[:10],
		"missing_count": len(tns - erp),
	}

def patient_missing() -> dict:
	schema = _oracle_schema()
	oracle = {
		(row.get("PATIENT_NUM") or "").strip()
		for row in _query(
			"select PATIENT_NUM, FULL_NAME from {s}.PATIENT_INFO_01".format(s=schema)
		)
	}
	rows = _query(
		"select PATIENT_NUM, FULL_NAME from {s}.PATIENT_INFO_01".format(s=schema)
	)
	erp = {r[0] for r in frappe.db.sql("select name from `tabPatient`")}
	missing = [
		{
			"PATIENT_NUM": (row.get("PATIENT_NUM") or "").strip(),
			"PATIENT_NAME": (row.get("FULL_NAME") or "").strip()[:40],
		}
		for row in rows
		if (row.get("PATIENT_NUM") or "").strip() and (row.get("PATIENT_NUM") or "").strip() not in erp
	]
	return {"missing_rows": missing, "count": len(missing), "oracle_patients": len(oracle)}

def core_cover() -> dict:

	schema = _oracle_schema()
	oracle_patients = {
		(row.get("PATIENT_NUM") or "").strip()
		for row in _query("select PATIENT_NUM from {s}.PATIENT_INFO_01".format(s=schema))
	}
	oracle_patients.discard("")
	erp_patients = {r[0] for r in frappe.db.sql("select name from `tabPatient`")}
	oracle_adm = {
		(row.get("ADMISSION_NUM") or "").strip()
		for row in _query("select ADMISSION_NUM from {s}.IP_ADMISSION_01".format(s=schema))
	}
	oracle_adm.discard("")
	erp_adm = {r[0] for r in frappe.db.sql("select name from `tabInpatient Admission`")}
	erp_adm |= {(r[0] or "").strip() for r in frappe.db.sql("select admission_no_old from `tabInpatient Admission`")}
	erp_adm |= {(r[0] or "").strip() for r in frappe.db.sql("select trans_no from `tabInpatient Admission`")}
	return {
		"oracle_patients": len(oracle_patients),
		"patient_missing": len(oracle_patients - erp_patients),
		"oracle_admissions": len(oracle_adm),
		"admission_missing": len(oracle_adm - erp_adm),
		"admission_missing_sample": sorted(oracle_adm - erp_adm)[:10],
	}

def patient_cols() -> dict:
	schema = _oracle_schema()
	rows = _query(
		"select column_name from all_tab_columns "
		f"where owner = '{schema}' and table_name = 'PATIENT_INFO_01' order by column_id"
	)
	return {"columns": [row.get("COLUMN_NAME") for row in rows]}

def visit_columns() -> dict:


	schema = _oracle_schema()
	return {
		"columns": [
			row.get("COLUMN_NAME")
			for row in _query(
				"select column_name from all_tab_columns "
				f"where owner = '{schema}' and table_name = 'VISIT_00_01' order by column_id"
			)
		]
	}


def visit_probe2() -> dict:
	schema = _oracle_schema()
	out = {}
	for vn in ("136886", "136895", "853657", "853673"):
		rows = _query(
			"select VISIT_NUM, VISIT_PATIENT_NUM, VISIT_DATE from {s}.VISIT_00_01 "
			f"where VISIT_NUM = '{vn}'".format(s=schema)
		)
		row = rows[0] if rows else {}
		pv = []
		if row.get("VISIT_PATIENT_NUM"):
			pv = frappe.db.sql(
				"select name, patient, encounter_date, case_no, old_trans_num from `tabPatient Visit` "
				"where patient = %s order by encounter_date desc limit 5",
				(row.get("VISIT_PATIENT_NUM") or "").strip(),
				as_dict=True,
			)
		out[vn] = {"oracle": row, "erp_patient_visits": pv}
	return out

def visit_cover3() -> dict:
	from datetime import datetime

	schema = _oracle_schema()
	MONTHS = {
		"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
		"JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
	}

	def parse(value: str) -> str:
		value = (value or "").strip()
		try:
			day, mon, year = value.split("-")
			year_int = int(year) + (2000 if int(year) < 70 else 1900)
			return f"{year_int:04d}-{MONTHS[mon.upper()]:02d}-{int(day):02d}"
		except Exception:  # noqa: BLE001
			return ""

	rows = _query(
		"select VISIT_NUM, VISIT_PATIENT_NUM, VISIT_DATE from {s}.VISIT_00_01".format(s=schema)
	)
	oracle = {
		(row.get("VISIT_NUM") or "").strip(): (
			(row.get("VISIT_PATIENT_NUM") or "").strip(),
			parse(row.get("VISIT_DATE")),
		)
		for row in rows
	}
	oracle.pop("", None)
	erp_names = {r[0] for r in frappe.db.sql("select name from `tabPatient Visit`")}
	erp_names |= {(r[0] or "").strip() for r in frappe.db.sql("select case_no from `tabPatient Visit`")}
	old = {(r[0] or "").strip() for r in frappe.db.sql("select old_trans_num from `tabPatient Visit`")}
	old.discard("")
	pairs = {
		((r[0] or "").strip(), str(r[1]))
		for r in frappe.db.sql("select patient, encounter_date from `tabPatient Visit`")
	}
	missing = {v for v in oracle if v not in erp_names}
	remapped = {v for v in missing if v in old}
	rest = missing - remapped
	same_day = {v for v in rest if v in oracle and oracle[v] in pairs}
	return {
		"oracle_visits": len(oracle),
		"present": len(oracle) - len(missing),
		"missing": len(missing),
		"remapped_old_trans_num": len(remapped),
		"same_patient_same_date": len(same_day),
		"still_missing": len(rest) - len(same_day),
		"still_missing_sample": sorted(rest - same_day)[:10],
	}

def visit_cover2() -> dict:


	schema = _oracle_schema()
	oracle = {
		(row.get("VISIT_NUM") or "").strip()
		for row in _query("select VISIT_NUM from {s}.VISIT_00_01".format(s=schema))
	}
	oracle.discard("")
	erp = {r[0] for r in frappe.db.sql("select name from `tabPatient Visit`")}
	erp |= {(r[0] or "").strip() for r in frappe.db.sql("select case_no from `tabPatient Visit`")}
	old = {(r[0] or "").strip() for r in frappe.db.sql("select old_trans_num from `tabPatient Visit`")}
	old.discard("")
	missing = oracle - erp
	return {
		"missing": len(missing),
		"missing_in_old_trans_num": len(missing & old),
		"still_missing": len(missing - old),
		"still_missing_sample": sorted(missing - old)[:10],
	}


def mr_blank_cover() -> dict:
	schema = _oracle_schema()
	rows = _query(
		"select PATIENT_NUM, DETAILS_NOTES from {s}.MEDICAL_REPORT where TRANS_NUM is null".format(
			s=schema
		)
	)
	out = []
	for row in rows:
		patient = (row.get("PATIENT_NUM") or "").strip()
		notes = (row.get("DETAILS_NOTES") or "")[:120]
		erp = frappe.db.sql(
			"select name, visit_no, left(ifnull(details_notes,''), 120) as notes from `tabIP Medical Report` "
			"where patient = %s",
			patient,
			as_dict=True,
		)
		out.append(
			{
				"patient": patient,
				"oracle_notes": notes[:60],
				"erp_count": len(erp),
				"erp_names": [r["name"] for r in erp][:5],
			}
		)
	return {"rows": out}

def mr_blank() -> dict:


	schema = _oracle_schema()
	rows = _query(
		"select PATIENT_NUM, VISIT_NUM from {s}.MEDICAL_REPORT where TRANS_NUM is null".format(
			s=schema
		)
	)
	return {"oracle_blank_trans": rows, "count": len(rows)}


def go_blank() -> dict:
	schema = _oracle_schema()
	oracle = _query(
		"select TRANS_NUM, MEDICATION, IS_CANCELLED from {s}.VISIT_00_04 ".format(s=schema)
		+ "where trim(MEDICATION) is null"
	)
	nums = sorted({(row.get("TRANS_NUM") or "").strip() for row in oracle})
	erp = frappe.db.sql(
		"select name, trans_no, ifnull(medication,'') as medication, ifnull(is_cancelled,0) as is_cancelled "
		"from `tabLong Acting Medicine Give Out` where trans_no in %(nums)s",
		{"nums": nums},
		as_dict=True,
	)
	return {
		"oracle": [
			{
				"TRANS_NUM": (row.get("TRANS_NUM") or "").strip(),
				"MEDICATION": row.get("MEDICATION"),
				"IS_CANCELLED": row.get("IS_CANCELLED"),
			}
			for row in oracle
		],
		"erp": erp,
		"erp_missing_nums": sorted(set(nums) - {r["trans_no"] for r in erp}),
		"cancelled_3370": frappe.db.sql(
			"select trans_no, medication from `tabLong Acting Medicine Give Out` where trans_no in ('3370','4161')",
			as_dict=True,
		),
	}

	schema = _oracle_schema()
	return {
		"null_medication": _o(
			"select count(*) as C from {s}.VISIT_00_04 where MEDICATION is null", schema
		),
		"blank_or_null": _o(
			"select count(*) as C from {s}.VISIT_00_04 where trim(MEDICATION) is null", schema
		),
		"4161": [
			{"TRANS_NUM": r.get("TRANS_NUM"), "MEDICATION": r.get("MEDICATION")}
			for r in _query(
				"select TRANS_NUM, MEDICATION from {s}.VISIT_00_04 ".format(s=schema)
				+ "where trim(MEDICATION) is null"
			)
		],
	}
def usr_cover() -> dict:
	schema = _oracle_schema()
	nums = {
		(row.get("USR_NUM") or "").strip()
		for row in _query("select USR_NUM from {s}.USR_00_01".format(s=schema))
	}
	nums.discard("")
	erp = {r[0] for r in frappe.db.sql("select name from `tabOracle User`")}
	return {
		"oracle": len(nums),
		"erp": len(erp),
		"missing": len(nums - erp),
		"missing_sample": sorted(nums - erp)[:10],
	}


def long_acting() -> dict:


	schema = _oracle_schema()
	return {
		"dump_rows": _o("select count(*) as C from {s}.VISIT_00_04", schema),
		"dump_cancelled_rows": _o(
			"select count(*) as C from {s}.VISIT_00_04 where IS_CANCELLED = 'Y'", schema
		),
		"dump_blank_med_rows": _o(
			"select count(*) as C from {s}.VISIT_00_04 where MEDICATION is null", schema
		),
		"dump_cancelled_trans_nums": _query(
			"select TRANS_NUM, MEDICATION from {s}.VISIT_00_04 where IS_CANCELLED = 'Y'".format(
				s=schema
			)
		),
		"erp_rows": frappe.db.count("Long Acting Medicine Give Out"),
		"erp_distinct_trans_no": _s(f"select count(distinct trans_no) from {GIVE_OUT}"),
		"erp_cancelled_rows": _s(f"select count(*) from {GIVE_OUT} where ifnull(is_cancelled, 0) = 1"),
		"erp_long_acting_medicine": frappe.db.count("Long Acting Medicine"),
	}

def visit_probe() -> dict:

	out = {}
	for visit_num in ("102338", "133761", "135000", "46188", "100002"):
		pv = frappe.db.sql(
			"select name, old_trans_num, case_no, patient, encounter_date from `tabPatient Visit` "
			"where name = %s or old_trans_num = %s or case_no = %s limit 5",
			(visit_num, visit_num, visit_num),
			as_dict=True,
		)
		labs = frappe.db.sql(
			"select t.name, t.patient_visit, l.lab_group_num, l.lab_sub_num "
			"from `tabLab Test` t left join `tabLab Test Line` l on l.parent = t.name "
			"where t.patient_visit = %s limit 5",
			visit_num,
			as_dict=True,
		)
		out[visit_num] = {"patient_visit": pv, "lab_rows": labs}
	return out

def ip_blank() -> dict:

	schema = _oracle_schema()
	rows = _query(
		"select TRANS_NUM from {s}.IP_ADMISSION_MEDICINE where MEDICINE_NUM is null".format(
			s=schema
		)
	)
	tns = [(row.get("TRANS_NUM") or "").strip() for row in rows]
	tns = [t for t in tns if t]
	present = []
	for tn in tns:
		if frappe.db.sql(
			f"select 1 from {LINE} l join {PMO} p on p.name = l.parent "
			"where l.reference_no = %s limit 1",
			tn,
		):
			present.append(tn)
	return {
		"dump_blank_medicine_rows": len(tns),
		"present_in_erp_lines": len(present),
		"missing": sorted(set(tns) - set(present)),
	}
def sr_cover() -> dict:
	from healthcare.api.op_visit_line_reconcile import (
		ENTITIES,
		_oracle_index_rows,
		_service_request_sets,
		prepare_service_request_row,
	)

	ids, contents, erp_count, stale = _service_request_sets()
	oracle_rows = 0
	key_matched = 0
	stale_matched = 0
	content_skipped = 0
	missing: list[tuple[str, str]] = []
	missing_visits: set[str] = set()
	serv_by_visit: dict[str, set[str]] = {}
	_all_keys: list[tuple[str, str]] = []
	for raw in _oracle_index_rows(ENTITIES["service_request"]):
		row = prepare_service_request_row(raw)
		if not row:
			continue
		oracle_rows += 1
		key = row["legacy_record_key"]
		visit = row.get("visit_num") or ""
		_all_keys.append((key, visit))
		serv_by_visit.setdefault(visit, set()).add((row.get("serv_num") or "").upper())
		if key in ids:
			key_matched += 1
			if key in stale:
				stale_matched += 1
			continue
		if row.get("content_key") and row["content_key"] in contents:
			content_skipped += 1
			continue
		missing.append((key, visit))
		missing_visits.add(visit)

	# same visit already carries the same SERV_NUM in ERPNext (duplicate skip)
	erp_serv: dict[str, set[str]] = {}
	rows = frappe.db.sql(
		"select patient_visit, ifnull(template_dn,'') as t, ifnull(item_code,'') as i, "
		"ifnull(legacy_visit_num,'') as l from `tabService Request`",
		as_dict=True,
	)
	for row in rows:
		visits = [row["l"]] if row["l"] else [row["patient_visit"]]
		serv = (row["t"] or row["i"] or "").upper()
		for visit in visits:
			if visit and serv:
				erp_serv.setdefault(visit, set()).add(serv)
	dup = 0
	true_missing: list[tuple[str, str]] = []
	for key, visit in missing:
		servs = serv_by_visit.get(visit) or set()
		if servs and servs & (erp_serv.get(visit) or set()):
			dup += 1
		else:
			true_missing.append((key, visit))
	return {
		"oracle_rows": oracle_rows,
		"oracle_keys": len({key for key, _v in [(k, v) for k, v in _all_keys]}),
		"key_unmatched": len(_all_keys) - key_matched,
		"key_unmatched_visits": len({v for k, v in _all_keys if k not in ids}),
		"key_unmatched_sample": sorted(k for k, v in _all_keys if k not in ids)[:10],
		"erp_rows": erp_count,
		"erp_ids": len(ids),
		"erp_stale_titles": len(stale),
		"key_matched": key_matched,
		"key_matched_stale_title": stale_matched,
		"content_skipped": content_skipped,
		"missing_keys": len(missing),
		"missing_visits": len(missing_visits),
		"missing_same_visit_serv_skip": dup,
		"genuine_leftover": len(true_missing),
		"genuine_leftover_sample": true_missing[:10],
	}

def sr_remap() -> dict:


	schema = _oracle_schema()
	visit_map = _visit_map()
	rows = _query("select distinct VISIT_NUM from {s}.VISIT_00_02".format(s=schema))
	oracle_visits = {(row.get("VISIT_NUM") or "").strip() for row in rows}
	remapped = {v for v in oracle_visits if visit_map.get(v) and visit_map[v] != v}
	return {
		"oracle_visits_00_02": len(oracle_visits),
		"remapped_visits": len(remapped),
		"remapped_sample": sorted(remapped)[:15],
		"patient_visit_total": frappe.db.count("Patient Visit"),
		"patient_visit_with_old_trans_num": _s(
			"select count(*) from `tabPatient Visit` where ifnull(old_trans_num, '') != ''"
		),
	}

def misc() -> dict:

	schema = _oracle_schema()
	out: dict[str, object] = {}
	out["patient_visit_remapped"] = _s(
		"select count(*) from `tabPatient Visit` where ifnull(old_trans_num, '') != '' "
		"and old_trans_num != name"
	)
	out["lab_blank_rows"] = _query(
		"select VISIT_NUM from {s}.VISIT_00_03 "
		"where LAB_GROUP_NUM is null or LAB_SUB_NUM is null".format(s=schema)
	)
	out["lab_blank_visits"] = sorted(
		{(row.get("VISIT_NUM") or "").strip() for row in out["lab_blank_rows"]}
	)
	out["complain_blank_rows"] = _query(
		"select * from {s}.VISIT_COMPLAIN_01 where CODE_NUM is null".format(s=schema)
	)
	out["lab_test_visit_docs"] = _s(
		"select count(*) from `tabLab Test` where ifnull(visit_00_03, 0) = 1"
	)
	return out

def ip_adm() -> dict:

	schema = _oracle_schema()
	out: dict[str, object] = {}
	dump = _query("select distinct ADMISSION_NUM from {s}.IP_ADMISSION_MEDICINE".format(s=schema))
	dump_adm = {(row.get("ADMISSION_NUM") or "").strip() for row in dump}
	dump_adm.discard("")
	out["dump_admissions"] = len(dump_adm)
	rows = frappe.db.sql(
		"select ifnull(trans_no, '') as t, ifnull(admission_no_old, '') as a "
		"from `tabInpatient Admission`",
		as_dict=True,
	)
	erp_vals = set()
	for row in rows:
		if row["t"]:
			erp_vals.add(row["t"].strip())
		if row["a"]:
			erp_vals.add(row["a"].strip())
	out["erp_admission_keys"] = len(erp_vals)
	out["matched_admissions"] = len(dump_adm & erp_vals)
	out["missing_admissions"] = len(dump_adm - erp_vals)
	out["missing_sample"] = sorted(dump_adm - erp_vals)[:15]
	names = {
		row["name"]
		for row in frappe.db.sql("select name from `tabInpatient Admission`", as_dict=True)
	}
	erp_vals_with_names = erp_vals | names
	out["matched_admissions_incl_names"] = len(dump_adm & erp_vals_with_names)
	out["missing_admissions_incl_names"] = len(dump_adm - erp_vals_with_names)
	out["missing_sample_incl_names"] = sorted(dump_adm - erp_vals_with_names)[:15]
	return out

def ip_cover() -> dict:

	schema = _oracle_schema()
	out: dict[str, object] = {}
	out["dump_trans_nums"] = _o(
		"select count(distinct TRANS_NUM) as C from {s}.IP_ADMISSION_MEDICINE", schema
	)
	dump = _query(
		"select TRANS_NUM from {s}.IP_ADMISSION_MEDICINE where MEDICINE_NUM is not null".format(
			s=schema
		)
	)
	dump_tns = {(row.get("TRANS_NUM") or "").strip() for row in dump}
	dump_tns.discard("")
	erp_rows = frappe.db.sql(
		f"select distinct ifnull(l.reference_no, '') as ref from {LINE} l "
		f"join {PMO} p on p.name = l.parent where p.docstatus < 2 "
		"and ifnull(l.reference_no, '') != ''",
		as_dict=True,
	)
	erp_refs = {(r["ref"] or "").strip() for r in erp_rows}
	out["dump_rows_with_medicine"] = len(dump)
	out["dump_distinct_trans_with_medicine"] = len(dump_tns)
	out["erp_distinct_reference_no"] = len(erp_refs)
	out["matched_trans_nums"] = len(dump_tns & erp_refs)
	out["missing_trans_nums"] = len(dump_tns - erp_refs)
	out["missing_sample"] = sorted(dump_tns - erp_refs)[:15]
	return out

def ip_pmo() -> dict:

	out: dict[str, object] = {}
	out["pmo_written"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and ifnull(written_inpatient_admission, '') != ''"
	)
	out["pmo_inpatient_record"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and ifnull(inpatient_record, '') != ''"
	)
	out["pmo_ref"] = _s(
		f"select count(distinct p.name) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
	)
	out["pmo_union"] = _s(
		f"select count(*) from {PMO} p where p.docstatus < 2 and ("
		"ifnull(p.written_inpatient_admission, '') != '' "
		"or ifnull(p.inpatient_record, '') != '' "
		f"or exists (select 1 from {LINE} l where l.parent = p.name "
		"and ifnull(l.reference_no, '') != ''))"
	)
	out["lines_written"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(p.written_inpatient_admission, '') != ''"
	)
	out["lines_union"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and (ifnull(p.written_inpatient_admission, '') != '' "
		"or ifnull(p.inpatient_record, '') != '' or ifnull(l.reference_no, '') != '')"
	)
	out["pmo_with_any_ip_medicine_ref"] = _s(
		f"select count(distinct p.name) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != '' "
		"and ifnull(p.written_inpatient_admission, '') = ''"
	)
	return out

def give_out() -> dict:

	out: dict[str, object] = {}
	trans_nos = ["2087", "2492", "3018", "3377", "3021", "3342", "3782", "4161"]
	out["cancelled_rows"] = frappe.db.sql(
		f"select trans_no, medication, is_cancelled, parent from {GIVE_OUT} "
		"where ifnull(is_cancelled, 0) = 1",
		as_dict=True,
	)
	out["blank_med_rows"] = frappe.db.sql(
		f"select trans_no, is_cancelled from {GIVE_OUT} "
		"where ifnull(medication, '') = ''",
		as_dict=True,
	)
	out["dump_blank_med_trans_nos_present"] = frappe.db.sql(
		f"select trans_no, count(*) as c from {GIVE_OUT} "
		f"where trans_no in ({', '.join(['%s'] * len(trans_nos))}) group by trans_no",
		trans_nos,
		as_dict=True,
	)
	out["dump_blank_med_trans_nos_missing"] = [
		tn
		for tn in trans_nos
		if not frappe.db.sql(f"select 1 from {GIVE_OUT} where trans_no = %s limit 1", tn)
	]
	return out

def labs5() -> dict:

	schema = _oracle_schema()
	out: dict[str, object] = {}
	rows = frappe.db.sql(
		"select t.patient_visit as visit, ifnull(l.lab_group_num, '') as g, "
		"ifnull(l.lab_sub_num, '') as s from `tabLab Test Line` l "
		"join `tabLab Test` t on t.name = l.parent "
		"where ifnull(t.patient_visit, '') != ''",
		as_dict=True,
	)
	erp_keys = {(r["visit"], r["g"].strip(), r["s"].strip()) for r in rows}
	oracle_rows = _query(
		"select VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM from {s}.VISIT_00_03".format(s=schema)
	)
	oracle_keys = {
		(
			row["VISIT_NUM"],
			(row.get("LAB_GROUP_NUM") or "").strip(),
			(row.get("LAB_SUB_NUM") or "").strip(),
		)
		for row in oracle_rows
	}
	missing = sorted(oracle_keys - erp_keys)
	missing_visits = sorted({k[0] for k in missing})
	out["missing_total"] = len(missing)
	out["missing_visits"] = len(missing_visits)
	out["missing_keys_sample"] = missing[:25]
	out["visit_rows"] = [
		{
			"oracle_visit": v,
			"exists_as_erp_visit": frappe.db.exists("Patient Visit", v) or None,
			"erp_has_any_lab_line": bool(
				frappe.db.sql("select 1 from `tabLab Test` where patient_visit = %s limit 1", v)
			),
		}
		for v in missing_visits[:25]
	]
	out["v03_lab_test_patient_visit_sample"] = frappe.db.sql(
		"select name, patient_visit, trans_num from `tabLab Test` where name like 'V03/%' limit 5",
		as_dict=True,
	)
	return out

def labs3() -> dict:


	schema = _oracle_schema()
	return {
		"rows_blank_group": _o(
			"select count(*) as C from {s}.VISIT_00_03 where LAB_GROUP_NUM is null", schema
		),
		"rows_blank_sub": _o(
			"select count(*) as C from {s}.VISIT_00_03 where LAB_SUB_NUM is null", schema
		),
		"rows_blank_both": _o(
			"select count(*) as C from {s}.VISIT_00_03 "
			"where LAB_GROUP_NUM is null and LAB_SUB_NUM is null",
			schema,
		),
		"rows_blank_either": _o(
			"select count(*) as C from {s}.VISIT_00_03 "
			"where LAB_GROUP_NUM is null or LAB_SUB_NUM is null",
			schema,
		),
		"dup_key_rows": _o(
			"select sum(N) - count(*) as C from (select VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM, "
			"count(*) as N from {s}.VISIT_00_03 group by VISIT_NUM, LAB_GROUP_NUM, LAB_SUB_NUM "
			"having count(*) > 1)",
			schema,
		),
		"erp_lab_test_total": frappe.db.count("Lab Test"),
		"erp_lab_test_v03_named": _s("select count(*) from `tabLab Test` where name like 'V03/%'"),
		"erp_lab_test_with_patient_visit": _s(
			"select count(*) from `tabLab Test` where ifnull(patient_visit, '') != ''"
		),
	}

def report() -> None:


	print(json.dumps({"oracle": oracle(), "erp": erp(), "labs": labs()}, indent=2, default=str))


def ip_ref_lines() -> dict:
	"""Lines on live PMOs whose reference_no is a dump IP_ADMISSION_MEDICINE TRANS_NUM."""
	schema = _oracle_schema()
	rows = _query(
		"select TRANS_NUM from {s}.IP_ADMISSION_MEDICINE where TRANS_NUM is not null".format(s=schema)
	)
	trans = {(row.get("TRANS_NUM") or "").strip() for row in rows}
	trans.discard("")
	lines = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
	)
	refs = frappe.db.sql(
		f"select ifnull(l.reference_no, '') as ref from {LINE} l "
		f"join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''",
		as_dict=True,
	)
	matching = [row["ref"].strip() for row in refs if row["ref"].strip() in trans]
	return {
		"dump_trans_nums": len(trans),
		"erp_lines_with_reference_no": lines,
		"erp_lines_with_dump_trans_num": len(matching),
		"erp_distinct_dump_trans_num": len(set(matching)),
		"pmo_with_dump_trans_num": _s(
			f"select count(distinct p.name) from {LINE} l join {PMO} p on p.name = l.parent "
			"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
		),
	}




def rx_remainder() -> dict:
	"""OP / HIS dump rows that have no PMO child line (README: OP 26, HIS 1,249)."""
	schema = _oracle_schema()
	op_rows = _query(
		"select VISIT_CD, PRESCRIP_ID, MEDICINE_CD from {s}.PATIENT_VISIT_PRESCRIPTION".format(
			s=schema
		)
	)
	his_rows = _query(
		"select VISIT_CD, PRESCRIP_ID, MEDICINE_CD from {s}.PATIENT_VISIT_PRESCRIPTION_HIS".format(
			s=schema
		)
	)

	def erp_keys(flag: str) -> tuple[set, set]:
		rows = frappe.db.sql(
			f"select ifnull(l.prescrip_id, '') as pid, ifnull(p.visit_cd, '') as visit, "
			f"ifnull(l.medicine_no, '') as med from {LINE} l "
			f"join {PMO} p on p.name = l.parent "
			f"where p.docstatus < 2 and p.{flag} = 1",
			as_dict=True,
		)
		return (
			{(r["pid"] or "").strip() for r in rows if (r["pid"] or "").strip()},
			{
				((r["visit"] or "").strip(), (r["med"] or "").strip())
				for r in rows
				if (r["visit"] or "").strip()
			},
		)

	def split(rows: list[dict], flag: str) -> dict:
		pids, visit_med = erp_keys(flag)
		missing = []
		for row in rows:
			pid = (row.get("PRESCRIP_ID") or "").strip()
			visit = (row.get("VISIT_CD") or "").strip()
			med = (row.get("MEDICINE_CD") or "").strip()
			if pid and pid in pids:
				continue
			if not pid and (visit, med) in visit_med:
				continue
			missing.append((visit, pid, med))
		return {
			"dump_rows": len(rows),
			"erp_prescrip_ids": len(pids),
			"missing_rows": len(missing),
			"missing_blank_medicine": sum(1 for _v, _p, med in missing if not med),
			"missing_with_medicine": sum(1 for _v, _p, med in missing if med),
			"missing_sample": missing[:10],
		}

	return {
		"op": split(op_rows, "patient_visit_prescription"),
		"his": split(his_rows, "patient_visit_prescription_his"),
	}


def sess_cover() -> dict:
	return {
		"erp_session_total": frappe.db.count("Session Schedule"),
		"erp_session_visit_00_05": _s(
			"select count(*) from `tabSession Schedule` where ifnull(visit_00_05, 0) = 1"
		),
		"erp_session_with_patient_visit": _s(
			"select count(*) from `tabSession Schedule` where ifnull(patient_visit, '') != ''"
		),
	}


def mde_cover() -> dict:
	schema = _oracle_schema()
	visit_map = _visit_map()
	rows = _query("select VISIT_NUM, SR_NO from {s}.VISIT_DIAGNOSES_01".format(s=schema))
	oracle_keys = {
		(
			visit_map.get((r.get("VISIT_NUM") or "").strip(), (r.get("VISIT_NUM") or "").strip()),
			(r.get("SR_NO") or "").strip(),
		)
		for r in rows
	}
	erp_rows = frappe.db.sql(
		"select ifnull(visit_num,'') as v, ifnull(sr_no,'') as s from `tabMedical Diagnosis Entry`",
		as_dict=True,
	)
	erp_keys = {((r["v"] or "").strip(), (r["s"] or "").strip()) for r in erp_rows}
	missing = sorted(oracle_keys - erp_keys)
	return {
		"oracle_rows": len(rows),
		"oracle_keys": len(oracle_keys),
		"erp_keys": len(erp_keys),
		"matched_keys": len(oracle_keys & erp_keys),
		"missing_keys": len(missing),
		"missing_sample": missing[:10],
		"erp_total": len(erp_rows),
	}



def safe(name: str) -> dict:
	import sys
	import traceback

	module = sys.modules[__name__]
	fn = getattr(module, name, None)
	if fn is None:
		return {"error": f"missing function {name}"}
	try:
		return {"ok": fn()}
	except Exception:
		return {"error": traceback.format_exc()}


def op_dry_run() -> dict:
	"""Read-only OP/HIS pass with prescription_sync internals (no writes)."""
	from healthcare.api import prescription_sync as ps

	progress = ps._new_progress()
	work = ps._build_work()
	visits = work["visits"]
	chunks = 0
	for start in range(0, len(visits), ps.OP_CHUNK):
		ps._apply_op_chunk(visits[start : start + ps.OP_CHUNK], progress, dry_run=1)
		chunks += 1
	out = {
		"visits_total": len(visits),
		"chunks": chunks,
	}
	for key in (
		"op_visits",
		"op_complete_visits",
		"op_missing_visits",
		"op_partial_visits",
		"op_missing_lines",
		"op_unresolved_visits",
		"op_hs_visits",
		"op_hs_lines",
		"op_hs_deduplicate_lines",
		"op_hs_skipped",
		"op_hs_unresolved_visits",
	):
		out[key] = progress.get(key)
	out["errors"] = (progress.get("errors") or [])[:3]
	return out



def op_bulk() -> dict:
	"""One pass of the OP prescription plan (no writes) listing the rows still missing."""
	from healthcare.api.op_prescription_cleanup import _build_coverage, _build_import_plan
	from healthcare.api.patient_visit_prescription_common import _bulk_visit_links
	from healthcare.api.patient_visit_prescription_import import _group_rows_by_visit
	from healthcare.api.prescription_sync import OP_TABLE, _map_op_rows

	from healthcare.api.oracle_sync import _fetch_rows

	rows = _map_op_rows(_fetch_rows(OP_TABLE, order_by="VISIT_CD, PRESCRIP_ID"))
	grouped = _group_rows_by_visit(rows)
	visit_links = _bulk_visit_links(list(grouped))
	coverage = _build_coverage(grouped, visit_links)
	imports, stats = _build_import_plan(grouped, coverage)
	out = {
		"dump_rows": len(rows),
		"visits": len(grouped),
		"visit_links": sum(1 for value in visit_links.values() if value),
	}
	out.update(stats)
	out["import_visits"] = len(imports)
	out["import_lines"] = sum(len(item["rows"]) for item in imports)
	out["missing"] = [
		{
			"visit": item["visit_cd"],
			"mode": item["mode"],
			"patient": item.get("patient"),
			"lines": [
				{
					"prescrip_id": row.get("prescrip_id"),
					"medicine_cd": row.get("medicine_cd"),
					"medicine": row.get("medicine"),
					"order_date": row.get("order_date"),
				}
				for row in item["rows"]
			],
		}
		for item in imports
	]

	# Duplicate-aware view: rows with a medicine vs child lines per visit.
	erp_lines: dict[str, int] = {}
	for row in frappe.db.sql(
		f"select ifnull(p.visit_cd, '') as visit_cd, count(*) as lc from {LINE} l "
		f"join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription = 1 group by p.visit_cd",
		as_dict=True,
	):
		erp_lines[(row["visit_cd"] or "").strip()] = cint(row["lc"])
	dump_rows = 0
	duplicate_rows = 0
	for visit_cd, payload in grouped.items():
		lines = payload.get("lines") or []
		rows = [row for row in lines if row.get("medicine_cd")]
		dump_rows += len(rows)
		seen: set[tuple] = set()
		for row in rows:
			key = (row.get("prescrip_id"), row.get("medicine_cd"))
			if key in seen:
				duplicate_rows += 1
			seen.add(key)
	out["dump_rows_with_medicine"] = dump_rows
	out["dump_duplicate_signature_rows"] = duplicate_rows
	out["erp_lines_for_those_visits"] = sum(erp_lines.get(visit_cd, 0) for visit_cd in grouped)
	return out


BUTTON_ORDER = [
	"Patients",
	"Insurance Register",
	"IP Admission",
	"OP Visit",
	"Daily Patient Visit Setup",
	"Cleanup IP Admission",
	"Reconcile Prescriptions",
	"Reconcile Long Acting Medicine",
	"Clinical Notes",
	"Visit History",
	"Nursing Notes",
	"Warning Messages",
	"Allergies",
	"Lab Tests",
	"Observations",
	"Vital Signs",
	"Physical Examination",
	"IP Grooming Chart",
	"IP Mental State",
	"IP Admission Transfer",
	"Medical Diagnosis Entry",
	"Morse Fall Scale",
	"Patient Assessment",
	"Medicine Given",
	"Legacy Sales / Pharmacy Dispensed",
	"Appointments",
	"CPR and Signatures",
	"Patient Documents",
	"ECT Details",
	"Session Schedule",
	"Service Request",
	"Lab Test (Visit)",
	"Visit Complain",
	"Visit Positive Finding",
	"Patient Medical Report",
	"IP Medical Report",
	"Patient History",
	"Discharge",
	"Insurance Claims",
	"User",
]

# Oracle dump rows the button reads (``{s}`` is the CLINIC2 schema).
_ORACLE_SQL = {
	"Patients": "select count(*) as C from {s}.PATIENT_INFO_01",
	"Insurance Register": "select count(distinct PATIENT_NUM) as C from {s}.INSURANCE_00_01",
	"IP Admission": "select count(*) as C from {s}.IP_ADMISSION_01",
	"OP Visit": "select count(*) as C from {s}.VISIT_00_01",
	"Daily Patient Visit Setup": "select count(*) as C from {s}.DAILY_PATIENTS_01",
	"Reconcile Prescriptions": (
		"select (select count(*) from {s}.PATIENT_VISIT_PRESCRIPTION) "
		"+ (select count(*) from {s}.PATIENT_VISIT_PRESCRIPTION_HIS) "
		"+ (select count(*) from {s}.IP_ADMISSION_MEDICINE) as C from dual"
	),
	"Reconcile Long Acting Medicine": "select count(*) as C from {s}.VISIT_00_04",
	"Clinical Notes": (
		"select (select count(*) from {s}.VISIT_00_01) "
		"+ (select count(*) from {s}.VISIT_00_01_HISTORY) "
		"+ (select count(*) from {s}.IP_ADMISSION_DIAGNOSES) as C from dual"
	),
	"Visit History": "select count(*) as C from {s}.VISIT_00_01_HISTORY",
	"Nursing Notes": "select count(*) as C from {s}.IP_NURSING",
	"Warning Messages": "select count(*) as C from {s}.PATIENT_WARNING_MESSAGES",
	"Allergies": (
		"select count(*) as C from {s}.PATIENT_INFO_01 where ALLERGIES_HISTORY is not null"
	),
	"Lab Tests": "select count(*) as C from {s}.LAB_00_03",
	"Observations": "select count(*) as C from {s}.IP_OBSERVATION_LEVEL",
	"Vital Signs": "select count(*) as C from {s}.IP_PATIENT_VITALS",
	"Physical Examination": "select count(*) as C from {s}.IP_ADMISSION_PHY_EXAM",
	"IP Grooming Chart": "select count(*) as C from {s}.IP_GROOMING_CHART",
	"IP Mental State": "select count(*) as C from {s}.IP_MENTAL_STATE",
	"IP Admission Transfer": "select count(*) as C from {s}.IP_ADMISSION_TRANSFER",
	"Medical Diagnosis Entry": "select count(*) as C from {s}.VISIT_DIAGNOSES_01",
	"Morse Fall Scale": "select count(*) as C from {s}.MORSE_FALL_SCALE_01",
	"Patient Assessment": "select count(distinct ADMISSION_NUM) as C from {s}.IP_PATIENT_ASSESSMENT",
	"Medicine Given": (
		"select count(*) as C from {s}.IP_ADMISSION_MEDICINE_SHEET where GIVEN_YN = 'Y'"
	),
	"Legacy Sales / Pharmacy Dispensed": (
		"select count(*) as C from {s}.INV_00_01 where TRANS_SOURCE in ('IP', 'OP')"
	),
	"Appointments": "select count(*) as C from {s}.APPOINTMENTS_INFO_01",
	"ECT Details": "select count(*) as C from {s}.ECT_00_01",
	"Session Schedule": "select count(*) as C from {s}.VISIT_00_05",
	"Service Request": "select count(*) as C from {s}.VISIT_00_02",
	"Lab Test (Visit)": "select count(*) as C from {s}.VISIT_00_03",
	"Visit Complain": "select count(*) as C from {s}.VISIT_COMPLAIN_01",
	"Visit Positive Finding": "select count(*) as C from {s}.VISIT_POSITIVE_FINDING_01",
	"Patient Medical Report": "select count(*) as C from {s}.PATIENT_MEDICAL_REPORT_01",
	"IP Medical Report": "select count(*) as C from {s}.MEDICAL_REPORT",
	"Patient History": "select count(distinct ADMISSION_NUM) as C from {s}.IP_ADMISSION_02",
	"Discharge": (
		"select count(*) as C from {s}.IP_ADMISSION_01 "
		"where trim(to_char(ADMISION_STATUS)) in ('2', '2.0', 'DISCHARGED', 'DISCHARGE')"
	),
	"Insurance Claims": "select count(*) as C from {s}.INSURANCE_00_01",
	"User": "select count(*) as C from {s}.USR_00_01",
}

# Extra dump figures quoted in the README note column.
_ORACLE_EXTRA = {
	"DAILY_PATIENTS_02": "select count(*) as C from {s}.DAILY_PATIENTS_02",
	"VISIT_ALLERGIES": (
		"select count(*) as C from {s}.VISIT_00_01 where VISIT_ALLERGIES_HISTORY is not null"
	),
	"LAB_00_04": "select count(*) as C from {s}.LAB_00_04",
	"ASSESSMENT_ROWS": "select count(*) as C from {s}.IP_PATIENT_ASSESSMENT",
	"MEDICINE_SHEET_23_GIVEN": (
		"select count(*) as C from {s}.IP_ADMISSION_MEDICINE_SHEET_23 where GIVEN_YN = 'Y'"
	),
	"INV_00_02": "select count(*) as C from {s}.INV_00_02",
	"ECT_00_02": "select count(*) as C from {s}.ECT_00_02",
	"INSURANCE_00_02": "select count(*) as C from {s}.INSURANCE_00_02",
	"IP_ADMISSION_02_ROWS": "select count(*) as C from {s}.IP_ADMISSION_02",
}


# ERPNext documents the button creates.
_ERP_COUNT = {
	"Patients": "Patient",
	"Insurance Register": "Insurance Patient Register",
	"IP Admission": "Inpatient Admission",
	"OP Visit": "Patient Visit",
	"Daily Patient Visit Setup": "Daily Patient Visit Setup",
	"Reconcile Long Acting Medicine": "Long Acting Medicine Give Out",
	"Clinical Notes": "Clinical Note",
	"Visit History": "VISIT_00_01_HISTORY",
	"Nursing Notes": "Main Nursing Note",
	"Warning Messages": "Warning Message",
	"Lab Tests": "Lab Test",
	"Observations": "Observation",
	"Vital Signs": "Vital Signs",
	"Physical Examination": "Physical Examination",
	"IP Grooming Chart": "IP Grooming Chart",
	"IP Mental State": "Mental State",
	"IP Admission Transfer": "Transfer Admission Event",
	"Medical Diagnosis Entry": "Medical Diagnosis Entry",
	"Morse Fall Scale": "Morse Fall Scale",
	"Patient Assessment": "Patient Assessment",
	"Medicine Given": "Medicine Given",
	"Legacy Sales / Pharmacy Dispensed": "Legacy Sales Transactions",
	"Appointments": "Patient Appointment",
	"Patient Documents": "Legacy Visit Document",
	"ECT Details": "ECT Details",
	"Session Schedule": "Session Schedule",
	"Service Request": "Service Request",
	"Lab Test (Visit)": "Lab Test",
	"Visit Complain": "VISIT_COMPLAIN_01",
	"Visit Positive Finding": "Visit Positive Finding",
	"Patient Medical Report": "Patient Medical Report",
	"IP Medical Report": "IP Medical Report",
	"Patient History": "Patient History",
	"Discharge": "Discharge",
	"Insurance Claims": "Insurance Claim",
	"User": "Oracle User",
}

# ERPNext figures quoted in the README note column.
_ERP_EXTRA = {
	"Warning Message (is_allergy = 1)": (
		"select count(*) from `tabWarning Message` where ifnull(is_allergy, 0) = 1"
	),
	"Warning Message (is_allergy = 0)": (
		"select count(*) from `tabWarning Message` where ifnull(is_allergy, 0) = 0"
	),
	"Lab Test (is_legacy_import = 1)": (
		"select count(*) from `tabLab Test` where ifnull(is_legacy_import, 0) = 1"
	),
	"Lab Test Line": "select count(*) from `tabLab Test Line`",
	"Lab Test with patient_visit": (
		"select count(*) from `tabLab Test` where ifnull(patient_visit, '') != ''"
	),
	"Patient with CPR photo": (
		"select count(*) from `tabPatient` where ifnull(cprigama_front_photo, '') != '' "
		"or ifnull(cprigama_back_photo, '') != ''"
	),
	"Patient signature rows": (
		"select count(*) from `tabPatient Upload Document` "
		"where parenttype = 'Patient' and parentfield = 'patient_document' "
		"and upper(ifnull(document_name, '')) like '%SIGN%'"
	),
	"Inpatient Admission signature rows": (
		"select count(*) from `tabPatient Upload Document` "
		"where parenttype = 'Inpatient Admission' and parentfield = 'e_signatures'"
	),
	"Patient Medication Order (OP lines)": (
		"select count(*) from `tabInpatient Medication Order Entry` l "
		"join `tabPatient Medication Order` p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription = 1"
	),
	"Patient Medication Order (HIS lines)": (
		"select count(*) from `tabInpatient Medication Order Entry` l "
		"join `tabPatient Medication Order` p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1"
	),
	"Patient Medication Order (IP lines by reference_no)": (
		"select count(*) from `tabInpatient Medication Order Entry` l "
		"join `tabPatient Medication Order` p on p.name = l.parent "
		"where p.docstatus < 2 and ifnull(l.reference_no, '') != ''"
	),
	"Patient Visit with old_trans_num": (
		"select count(*) from `tabPatient Visit` where ifnull(old_trans_num, '') != ''"
	),
}


def button_counts() -> dict:
	"""Dump rows vs ERPNext documents for every Oracle -> ERPNext button."""
	schema = _oracle_schema()
	out: dict[str, object] = {"schema": schema, "buttons": [], "extra": {}, "erp_extra": {}}

	for button in BUTTON_ORDER:
		row: dict[str, object] = {"button": button}
		statement = _ORACLE_SQL.get(button)
		if statement:
			try:
				row["dump"] = _o(statement, schema)
			except Exception as exc:  # noqa: BLE001
				row["dump"] = f"ERROR: {exc}"
		doctype = _ERP_COUNT.get(button)
		if doctype:
			try:
				row["erp"] = frappe.db.count(doctype)
			except Exception as exc:  # noqa: BLE001
				row["erp"] = f"ERROR: {exc}"
		out["buttons"].append(row)

	for label, statement in _ORACLE_EXTRA.items():
		try:
			out["extra"][label] = _o(statement, schema)
		except Exception as exc:  # noqa: BLE001
			out["extra"][label] = f"ERROR: {exc}"

	for label, statement in _ERP_EXTRA.items():
		try:
			out["erp_extra"][label] = _s(statement)
		except Exception as exc:  # noqa: BLE001
			out["erp_extra"][label] = f"ERROR: {exc}"

	return out


def rx_counts() -> dict:
	"""Oracle prescription rows vs ERPNext PMO / child-line counts."""
	schema = _oracle_schema()
	out: dict[str, object] = {
		"op_dump_rows": _o("select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION", schema),
		"op_dump_rows_with_medicine": _o(
			"select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION where MEDICINE_CD is not null",
			schema,
		),
		"op_dump_visits": _o(
			"select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION "
			"where VISIT_CD is not null",
			schema,
		),
		"op_dump_visits_with_medicine": _o(
			"select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION "
			"where VISIT_CD is not null and MEDICINE_CD is not null",
			schema,
		),
		"his_dump_rows": _o("select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS", schema),
		"his_dump_rows_with_medicine": _o(
			"select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS where MEDICINE_CD is not null",
			schema,
		),
		"his_dump_visits": _o(
			"select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS "
			"where VISIT_CD is not null",
			schema,
		),
		"his_dump_visits_with_medicine": _o(
			"select count(distinct VISIT_CD) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS "
			"where VISIT_CD is not null and MEDICINE_CD is not null",
			schema,
		),
		"op_dump_rows_blank_visit": _o(
			"select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION "
			"where VISIT_CD is null or trim(to_char(VISIT_CD)) = ''",
			schema,
		),
		"his_dump_rows_blank_visit": _o(
			"select count(*) as C from {s}.PATIENT_VISIT_PRESCRIPTION_HIS "
			"where VISIT_CD is null or trim(to_char(VISIT_CD)) = ''",
			schema,
		),
	}
	out["erp_op_pmos"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and patient_visit_prescription = 1"
	)
	out["erp_op_lines"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription = 1"
	)
	out["erp_op_visits"] = _s(
		f"select count(distinct p.visit_cd) from {PMO} p "
		"where p.docstatus < 2 and p.patient_visit_prescription = 1"
	)
	out["erp_his_pmos"] = _s(
		f"select count(*) from {PMO} where docstatus < 2 and patient_visit_prescription_his = 1"
	)
	out["erp_his_lines"] = _s(
		f"select count(*) from {LINE} l join {PMO} p on p.name = l.parent "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1"
	)
	out["erp_his_visits"] = _s(
		f"select count(distinct p.visit_cd) from {PMO} p "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1"
	)
	return out




def his_bulk() -> dict:
	"""HIS rows with a medicine vs the HIS PMO lines already in ERPNext.

	Mirrors ``_his_visit_complete``: a visit counts as complete when **some**
	non-cancelled HIS PMO of that visit already holds exactly the expected number of
	child lines. Duplicate Oracle rows are counted separately.
	"""
	from healthcare.api.oracle_sync import _fetch_rows
	from healthcare.api.patient_visit_prescription_import import _group_rows_by_visit
	from healthcare.api.prescription_sync import HS_TABLE, _map_op_rows

	rows = _map_op_rows(_fetch_rows(HS_TABLE, where="MEDICINE_CD is not null"))
	grouped = _group_rows_by_visit(rows)
	erp: dict[str, dict[str, int]] = {}
	for row in frappe.db.sql(
		f"select p.name, ifnull(p.visit_cd, '') as visit_cd, count(l.name) as lc "
		f"from {PMO} p left join {LINE} l on l.parent = p.name "
		"where p.docstatus < 2 and p.patient_visit_prescription_his = 1 group by p.name",
		as_dict=True,
	):
		visit = (row["visit_cd"] or "").strip()
		if not visit:
			continue
		erp.setdefault(visit, {})[row["name"]] = cint(row["lc"])

	complete = partial = absent = 0
	missing_lines = extra_lines = 0
	duplicate_rows = 0
	samples: list[dict] = []
	for visit_cd, payload in grouped.items():
		lines = payload.get("lines") or []
		seen: set[tuple] = set()
		for row in lines:
			key = (row.get("prescrip_id"), row.get("medicine_cd"))
			if key in seen:
				duplicate_rows += 1
			seen.add(key)
		candidates = erp.get(visit_cd) or {}
		expected = len(lines)
		if not candidates:
			absent += 1
			missing_lines += expected
			if len(samples) < 5:
				samples.append({"visit": visit_cd, "state": "no HIS PMO", "lines": expected})
			continue
		if expected in candidates.values():
			complete += 1
			continue
		partial += 1
		best_name, best_count = max(candidates.items(), key=lambda item: item[1])
		missing_lines += max(0, expected - best_count)
		extra_lines += max(0, best_count - expected)
		if len(samples) < 5:
			samples.append(
				{
					"visit": visit_cd,
					"pmo": best_name,
					"lines": expected,
					"children": best_count,
					"candidate_counts": sorted(candidates.values()),
				}
			)
	return {
		"his_rows_with_medicine": len(rows),
		"his_duplicate_rows": duplicate_rows,
		"his_visits_with_medicine": len(grouped),
		"erp_his_visits": len(erp),
		"complete_visits": complete,
		"partial_visits": partial,
		"visits_without_pmo": absent,
		"missing_lines": missing_lines,
		"extra_lines": extra_lines,
		"samples": samples,
	}
