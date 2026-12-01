"""Medical Supervision package coverage regressions; in-memory records only."""
from datetime import date
from types import SimpleNamespace
import unittest
import sys
from unittest.mock import MagicMock, patch
import frappe
from healthcare.api import medical_supervision_coverage as ms
from healthcare.api import medical_supervision as billing

REAL_BILLED_DATES = ms.billed_dates


class MedicalCoverageTest(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.exists.return_value = False
        self.enterContext(patch.object(frappe, "db", self.db, create=True))
        self.enterContext(patch.object(frappe, "throw", side_effect=ValueError))
        self.enterContext(patch.object(ms, "_", side_effect=lambda text: text))
        self.enterContext(patch.object(ms, "today", return_value="2026-12-05"))
        self.enterContext(patch.object(ms, "now_datetime", return_value="2026-12-05 12:00:00"))
        self.enterContext(patch.object(frappe, "session", SimpleNamespace(user="TEST"), create=True))
        self.history = self.enterContext(patch.object(ms, "inclusion_history", return_value=[]))
        self.quote = frappe._dict(name="Q", creation="2026-12-03", custom_include_medical_supervision=1)
        self.enterContext(patch.object(ms, "_quotation", return_value=self.quote))
        self.records = self.enterContext(patch.object(ms, "day_records", return_value={}))
        self.billed = self.enterContext(patch.object(ms, "billed_dates", return_value=set()))

    def test_enable_disable_reenable_dates(self):
        self.history.return_value = [
            dict(effective_date="2026-12-02", enabled=True, quotation="Q1"),
            dict(effective_date="2026-12-04", enabled=False, quotation="Q1"),
            dict(effective_date="2026-12-05", enabled=True, quotation="Q2"),
        ]
        self.assertIsNone(ms.coverage_on("ADM", "2026-12-01"))
        self.assertEqual(ms.coverage_on("ADM", "2026-12-02")["quotation"], "Q1")
        self.assertIsNone(ms.coverage_on("ADM", "2026-12-04"))
        self.assertEqual(ms.coverage_on("ADM", "2026-12-05")["quotation"], "Q2")

    def test_legacy_checked_quotation_never_backdates(self):
        self.assertIsNone(ms.coverage_on("ADM", "2026-12-02"))
        self.assertEqual(ms.coverage_on("ADM", "2026-12-03")["quotation"], "Q")
        self.quote.custom_include_medical_supervision = 0
        self.assertIsNone(ms.coverage_on("ADM", "2026-12-05"))

    def test_plan_excludes_billed_and_previously_covered_days(self):
        self.history.return_value = [dict(effective_date="2026-12-02", enabled=True, quotation="Q")]
        self.billed.return_value = {date(2026, 12, 1)}
        self.records.return_value = {date(2026, 12, 3): {}}
        state = ms.plan("ADM", "T", "2026-12-01", "2026-12-05")
        self.assertEqual(state["chargeable"], [])
        self.assertEqual(state["covered"], [date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 5)])

    def test_process_window_mixes_billing_and_discount_without_changing_rate(self):
        self.history.return_value = [dict(effective_date="2026-12-03", enabled=True, quotation="Q")]
        with patch.object(ms, "record_day") as record, patch.object(billing, "bill_medical_supervision_days", return_value={"sales_order": "SO", "amount": 60}) as bill:
            result = ms.process_window("ADM", "T", "2026-12-01", "2026-12-05", 30)
        self.assertEqual(result["days_charged"], 2)
        self.assertEqual(result["days_covered"], 3)
        self.assertEqual(result["amount"], 60)
        self.assertEqual(result["covered_amount"], 90)
        self.assertEqual(record.call_count, 3)
        self.assertEqual(bill.call_count, 1)
        self.assertEqual(bill.call_args.args[2], 2)
        self.assertEqual(bill.call_args.kwargs["rate"], 30)
        self.assertTrue(bill.call_args.kwargs["_coverage_checked"])

    def test_all_covered_creates_no_sales_order(self):
        self.history.return_value = [dict(effective_date="2026-12-01", enabled=True, quotation="Q")]
        with patch.object(ms, "record_day") as record, patch.object(billing, "bill_medical_supervision_days") as bill:
            result = ms.process_window("ADM", "T", "2026-12-01", "2026-12-05", 30)
        bill.assert_not_called()
        self.assertEqual(result["amount"], 0)
        self.assertEqual(result["covered_amount"], 150)
        self.assertEqual(record.call_count, 5)

    def test_repeated_cover_day_does_not_record_twice_or_replace_bill(self):
        self.history.return_value = [dict(effective_date="2026-12-01", enabled=True, quotation="Q")]
        with patch.object(ms, "record_day") as record:
            self.records.return_value = {date(2026, 12, 5): {"amount": 30}}
            self.assertTrue(ms.cover_day("ADM", "T", "2026-12-05", 30)["already_recorded"])
            record.assert_not_called()
            self.records.return_value = {}
            self.billed.return_value = {date(2026, 12, 5)}
            with self.assertRaises(ValueError):
                ms.cover_day("ADM", "T", "2026-12-05", 30)
            record.assert_not_called()

    def test_record_day_is_idempotent_and_rejects_future_usage(self):
        with patch.object(ms, "_write") as write:
            first = ms.record_day("ADM", "T", "2026-12-05", 30, "Q")
            self.db.exists.return_value = True
            second = ms.record_day("ADM", "T", "2026-12-05", 99, "NEW-Q")
            self.assertEqual(first, second)
            write.assert_called_once()
            with self.assertRaises(ValueError):
                ms.record_day("ADM", "T", "2026-12-06", 30, "Q")

    def test_soa_uses_recorded_amounts_and_distinct_template_day_keys(self):
        entries = [dict(event=ms.DAY, admission="ADM", template="T", service_date="2026-12-03", amount=30),
            dict(event=ms.DAY, admission="ADM", template="T", service_date="2026-12-03", amount=30),
            dict(event=ms.DAY, admission="ADM", template="T2", service_date="2026-12-03", amount=20),
            dict(event=ms.DAY, admission="ADM", template="T", service_date="2026-12-04", amount=30)]
        with patch.object(ms, "_read", return_value=entries):
            result = ms.soa_covered("ADM")
            self.assertEqual(result["amount"], 80)
            self.assertEqual(sum(r["discount_amount"] for r in result["rows"]), 80)
            self.assertEqual(ms.soa_covered("ADM", "2026-12-04")["amount"], 30)
            self.billed.return_value = {date(2026, 12, 3)}
            self.assertEqual(ms.soa_covered("ADM")["amount"], 30)

    def test_quotation_hook_records_toggle_once_with_current_date(self):
        from healthcare.api import package_service_coverage
        doc = MagicMock()
        doc.get.side_effect = {"custom_inpatient_admission": "ADM",
            "custom_include_medical_supervision": 1, "docstatus": 0}.get
        doc.name = "Q"
        doc.get_doc_before_save.return_value = None
        with patch.object(frappe, "get_doc", return_value=frappe._dict(name="ADM")), patch.object(ms, "_write") as write:
            ms.sync_quotation_inclusion(doc)
            payload = write.call_args.args[2]
            self.assertEqual(payload["effective_date"], "2026-12-05")
            self.assertTrue(payload["enabled"])
            self.history.return_value = [payload]
            ms.sync_quotation_inclusion(doc)
            write.assert_called_once()
            old = frappe._dict(custom_include_medical_supervision=1)
            doc.get_doc_before_save.return_value = old
            doc.get.side_effect = {"custom_inpatient_admission": "ADM",
                "custom_include_medical_supervision": 0, "docstatus": 0}.get
            with patch.object(package_service_coverage, "applicable_quotation", return_value=frappe._dict(name="Q")):
                ms.sync_quotation_inclusion(doc)
            self.assertFalse(write.call_args.args[2]["enabled"])

    def test_existing_order_and_direct_invoice_dates_are_protected(self):
        order = frappe._dict(name="SO", docstatus=1, transaction_date="2026-12-03",
            items=[frappe._dict(item_code="ITEM", qty=3, description="Medical Supervision (2026-12-01 to 2026-12-03)")])
        invoice = frappe._dict(name="SI", docstatus=1, posting_date="2026-12-04",
            items=[frappe._dict(item_code="ITEM", qty=3, sales_order="SO"),
                frappe._dict(item_code="ITEM", qty=1)])
        reports = SimpleNamespace(_admission_sales_orders=lambda adm: [frappe._dict(name="SO")],
            _admission_sales_invoices=lambda adm, orders: [frappe._dict(name="SI")])
        self.db.get_value.return_value = "ITEM"
        with patch.dict(sys.modules, {"healthcare.api.reception_reports": reports}), patch.object(
            frappe, "get_doc", side_effect=lambda dt, name: order if dt == "Sales Order" else invoice):
            dates = REAL_BILLED_DATES("ADM", "T", "2026-12-01", "2026-12-05")
        self.assertEqual(dates, {date(2026, 12, d) for d in (1, 2, 3, 4)})

    def test_catch_up_uses_shared_coverage_window_before_creating_orders(self):
        admission_module = SimpleNamespace(
            _get_medical_supervision_ip_rate=lambda template: 30,
            _validate_medical_supervision_template=lambda template: None)
        self.history.return_value = [dict(effective_date="2026-12-03", enabled=True, quotation="Q")]
        with patch.dict(sys.modules, {"healthcare.api.inpatient_admission": admission_module}), patch.object(billing, "_admission_ms_context", return_value={"status": "Admitted", "active_amount": 30}), patch.object(billing, "resolve_medical_supervision_template", return_value="T"), patch.object(billing, "preview_medical_supervision_catch_up", return_value={"from_date": "2026-12-01", "to_date": "2026-12-05"}), patch.object(ms, "process_window", return_value={"covered_by_package": True}) as process, patch.object(billing, "bill_medical_supervision_days") as bill:
            self.assertTrue(billing.catch_up_medical_supervision_charges("ADM")["covered_by_package"])
            process.assert_called_once_with("ADM", "T", "2026-12-01", "2026-12-05", 30)
            bill.assert_not_called()

    def test_initial_billing_preserves_sr_but_skips_order_when_covered(self):
        sr = frappe._dict(name="SR", inpatient_record="ADM", template_dt="Healthcare Service Template",
            template_dn="T", grand_total=30, cost=30, patient_accepted_cost=0)
        sr.db_set = MagicMock()
        with patch.dict(sys.modules, {
            "healthcare.api.service_request": SimpleNamespace(apply_service_request_refs_to_sales_order=MagicMock()),
            "healthcare.controllers.insurance_pricing": SimpleNamespace(sales_item_from_list_and_discount=MagicMock()),
        }), patch.object(frappe, "get_doc", return_value=sr), patch.object(ms, "cover_day", return_value={"covered_by_package": True}), patch.object(frappe, "new_doc") as new_doc:
            self.assertIsNone(billing.bill_medical_supervision_service_request("SR", "2026-12-05"))
            new_doc.assert_not_called()
            sr.db_set.assert_called_once_with("status", "active-Request Status")


if __name__ == "__main__":
    unittest.main()
