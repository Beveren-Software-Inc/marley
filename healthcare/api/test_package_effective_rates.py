"""Dated rates: isolated tests, no database records or accounting writes."""

import copy
import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import getdate

from healthcare.api import package_charge_to_today as charges
from healthcare.api import package_change_quotation as quotes
from healthcare.api import package_effective_rates as dated
from healthcare.api import package_change_history as history
from healthcare.api import test_package_changes as existing
from healthcare.api import test_package_change_quotation as quotation_tests


def reject(message, *args, **kwargs):
    raise ValueError(message)


def snapshot(rate, package="__custom__"):
    return dict(package=package, mode="Daily", rate=rate, quotation=None,
                item=dict(item_code="ROOM", item_name="Room"))


class EffectiveRatesTest(unittest.TestCase):
    def setUp(self):
        for mocked in (
            patch.object(frappe, "get_system_settings", return_value="Commercial Rounding"),
            patch.object(frappe, "throw", side_effect=reject),
            patch.object(dated, "_", side_effect=lambda text: text),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_two_inclusive_periods_match_agreed_total(self):
        change = dict(effective_from="2026-06-04", previous_billing=snapshot(100), new_billing=snapshot(90))
        rows = dated.package_rate_segments("A", "2026-03-06", "2026-12-19", [change])
        self.assertEqual([(r["days"], r["rate"], r["amount"]) for r in rows],
                         [(90, 100, 9000), (199, 90, 17910)])
        self.assertEqual(sum(r["amount"] for r in rows), 26910)

    def test_future_date_preserves_previous_rate_until_boundary(self):
        change = dict(effective_from="2026-06-04", previous_billing=snapshot(100), new_billing=snapshot(90))
        for end, expected in [("2026-06-03", 100), ("2026-06-04", 90)]:
            rows = dated.package_rate_segments("A", end, end, [change])
            self.assertEqual(rows[0]["rate"], expected)

    def test_multiple_changes_and_catchup_start_use_correct_snapshot(self):
        changes = [
            dict(effective_from="2026-06-04", previous_billing=snapshot(100), new_billing=snapshot(90)),
            dict(effective_from="2026-06-10", previous_billing=snapshot(90), new_billing=snapshot(80)),
        ]
        rows = dated.package_rate_segments("A", "2026-06-08", "2026-06-12", list(reversed(changes)))
        self.assertEqual([(r["days"], r["rate"]) for r in rows], [(2, 90), (3, 80)])
        self.assertEqual(dated.package_rate_segments("A", "2026-06-12", "2026-06-12", changes)[0]["rate"], 80)

    def test_repeated_same_date_changes_use_latest_rate_and_keep_earlier_rate(self):
        changes = [
            dict(effective_from="2026-06-04", previous_billing=snapshot(90), new_billing=snapshot(80)),
            dict(effective_from="2026-06-04", previous_billing=snapshot(100), new_billing=snapshot(90)),
        ]
        rows = dated.package_rate_segments("A", "2026-06-03", "2026-06-04", changes)
        self.assertEqual([r["rate"] for r in rows], [100, 80])

    def test_weekly_precision_for_7_8_9_days(self):
        change = dict(effective_from="2026-06-04", previous_billing=snapshot(100), new_billing=snapshot(970 / 7))
        for end, expected in [("2026-06-10", 970), ("2026-06-11", 1108.57), ("2026-06-12", 1247.14)]:
            row = dated.package_rate_segments("A", "2026-06-04", end, [change])[0]
            self.assertEqual(row["rate"], 970 / 7)
            self.assertEqual(row["amount"], expected)

    def test_legacy_history_is_unchanged(self):
        self.assertEqual(dated.package_rate_segments("A", "2026-06-01", "2026-06-10", [dict(new_rate=100)]), [])

    def test_missing_previous_rate_fails_instead_of_repricing_earlier_days(self):
        change = dict(effective_from="2026-06-04", previous_billing=None, new_billing=snapshot(90))
        with self.assertRaisesRegex(ValueError, "Earlier unbilled days"):
            dated.package_rate_segments("A", "2026-06-01", "2026-06-10", [change])

    def test_effective_date_cannot_overlap_billed_days(self):
        admission = frappe._dict(name="A", admission_date="2026-03-06")
        with patch.object(charges, "_days_already_billed", return_value=292), patch.object(charges, "_last_package_billed_to_date", return_value="2026-12-22"):
            with self.assertRaisesRegex(ValueError, "already billed"):
                dated.validate_effective_date(admission, "2026-12-22", [])
            self.assertEqual(dated.validate_effective_date(admission, "2026-12-23", []), "2026-12-23")

    def test_date_validation_before_admission_and_out_of_order(self):
        admission = frappe._dict(name="A", admission_date="2026-03-06")
        with patch.object(charges, "_days_already_billed", return_value=0), patch.object(charges, "_last_package_billed_to_date", return_value=None):
            with self.assertRaisesRegex(ValueError, "admission date"):
                dated.validate_effective_date(admission, "2026-03-05", [])
            with self.assertRaisesRegex(ValueError, "cannot precede the previous"):
                dated.validate_effective_date(admission, "2026-06-03", [dict(effective_from="2026-06-04")])
            self.assertEqual(dated.validate_effective_date(admission, "2026-06-04", [dict(effective_from="2026-06-04")]), "2026-06-04")
            with self.assertRaisesRegex(ValueError, "required"):
                dated.validate_effective_date(admission, None, [dict(effective_from="2026-06-04")])


class EffectiveChargeTest(unittest.TestCase):
    def setUp(self):
        self.fixture = existing.PackageChangesTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def configure(self, effective="2026-11-05"):
        f = self.fixture
        history.record_package_change(f.admission, "Triple", "Daily", 80, "Triple", "Daily", 90,
            dict(effective_from=effective, previous_billing=snapshot(80, "Triple"), new_billing=snapshot(90, "Triple")))
        f.admission.rate_per_day = 90

    def test_change_endpoint_persists_date_and_both_rate_snapshots(self):
        f = self.fixture
        get_doc = f._get_doc
        with (
            patch.object(charges, "_days_already_billed", return_value=2),
            patch.object(charges, "_last_package_billed_to_date", return_value=getdate("2026-11-02")),
            patch.object(dated, "billing_snapshot", side_effect=lambda admission, package, mode, rate, quote: snapshot(rate, package)),
            patch.object(frappe, "get_doc", side_effect=lambda dt, name: frappe._dict(name=name) if dt == "Quotation" else get_doc(dt, name)),
        ):
            f.change(f.admission.name, "__custom__", rate_per_day=90, pricing_mode="Daily", effective_from="2026-11-05")
        change = history.get_package_changes(f.admission.name)[0]
        self.assertEqual(change["effective_from"], "2026-11-05")
        self.assertEqual(change["previous_billing"]["rate"], 80)
        self.assertEqual(change["new_billing"]["rate"], 90)
        self.assertEqual(copy.deepcopy((f.ledger[0], f.orders[0], f.invoice)), f.original)
        f.db.commit.assert_not_called()

    def test_charge_splits_periods_preserves_existing_bills_and_prevents_duplicates(self):
        self.configure()
        f = self.fixture
        result = f._charge("2026-11-07")
        self.assertEqual(result["days_charged"], 5)
        self.assertEqual(result["amount"], 430)
        self.assertEqual([(o.qty, o.rate) for o in f.orders[1:]], [(2, 80), (3, 90)])
        self.assertEqual(copy.deepcopy((f.ledger[0], f.orders[0], f.invoice)), f.original)
        count = len(f.orders)
        self.assertIsNone(f._charge("2026-11-07"))
        self.assertEqual(len(f.orders), count)

    def test_future_effective_rate_and_discharge_catchup(self):
        self.configure("2026-11-10")
        f = self.fixture
        self.assertEqual(f._charge("2026-11-07")["amount"], 400)
        result = f._charge("2026-11-12", discharge=True)
        self.assertEqual(result["amount"], 430)
        self.assertEqual([(o.qty, o.rate) for o in f.orders[2:]], [(2, 80), (3, 90)])


class EffectiveQuotationTest(unittest.TestCase):
    def setUp(self):
        self.fixture = quotation_tests.PackageQuotationCopyTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_new_quote_covers_only_new_period_preserving_old_draft_and_selections(self):
        f = self.fixture
        f.source.docstatus = 0
        original = copy.deepcopy(f.source.as_dict())
        with patch.object(quotes, "_quotation_has_billing", return_value=False):
            result = quotes.create_package_change_quotation(f.admission, "Triple", "__custom__", "Daily", 90, effective_from="2026-11-05")
        self.assertFalse(result["quotation_reused"])
        self.assertEqual(result["quotation_days"], 3)
        self.assertEqual(f.source.as_dict(), original)
        self.assertEqual(f.copy.get("items")[0].qty, 3)
        self.assertEqual(f.copy.get("items")[0].rate, 90)
        self.assertEqual(f.copy.custom_include_observation, 1)
        self.assertEqual(f.copy.custom_include_consultations, 1)
        self.assertEqual(f.copy.custom_additional_services, f.source.custom_additional_services)
        self.assertNotIn("ASSESSMENT", [r.item_code for r in f.copy.get("items")])

    def test_future_date_on_open_stay_creates_one_day_estimate(self):
        f = self.fixture
        f.admission.expected_discharge = None
        result = quotes.create_package_change_quotation(f.admission, "Triple", "__custom__", "Daily", 90, effective_from="2026-12-01")
        self.assertEqual(result["quotation_days"], 1)


class EffectiveDraftChargingTest(unittest.TestCase):
    def test_current_draft_submits_only_when_its_date_is_reached(self):
        Doc = quotation_tests.Doc
        admission = Doc(name="ADM", status="Admitted", package_pricing_mode="Daily")
        package = Doc(name="Double")
        old = Doc(name="OLD-Q", custom_inpatient_admission="ADM", docstatus=1)
        new = Doc(name="NEW-Q", custom_inpatient_admission="ADM", docstatus=0)
        old_before = copy.deepcopy(old.as_dict())
        segments = [
            dict(snapshot(100), quotation="OLD-Q", from_date="2026-06-03", to_date="2026-06-03", days=1, amount=100),
            dict(snapshot(90), quotation="NEW-Q", from_date="2026-06-04", to_date="2026-06-04", days=1, amount=90),
        ]
        db = MagicMock()
        db.exists.return_value = True
        preview = dict(can_charge=True, days_to_charge=1, amount_per_day=90, amount=100,
                       from_date="2026-06-03", to_date="2026-06-03", rate_segments=segments[:1])
        with (
            patch.object(frappe, "db", db, create=True),
            patch.object(frappe, "get_system_settings", return_value="Commercial Rounding"),
            patch.object(frappe, "flags", frappe._dict(), create=True),
            patch.object(frappe, "get_doc", side_effect=lambda dt, name: admission if dt == "Inpatient Admission" else package if dt == "Inpatient Package" else old if name == "OLD-Q" else new),
            patch.object(charges, "_resolve_package_name", return_value="Double"),
            patch.object(charges, "_is_open_daily_package", return_value=True),
            patch.object(charges, "_charge_window", return_value=preview),
            patch.object(charges, "_find_admission_package_quotation", return_value=new),
            patch.object(charges, "_ms_catch_up_window", return_value={}),
            patch.object(charges, "_make_standalone_package_sales_order", side_effect=["OLD-SO", "NEW-SO"]) as orders,
            patch.object(charges, "record_partial_package_charge") as ledger,
            patch.object(charges, "_ordered_amount", return_value=None),
            patch.object(charges, "_days_already_billed", return_value=0),
            patch.object(charges, "_", side_effect=lambda text: text),
        ):
            charges._charge_package_days("ADM", as_of="2026-06-03")
            self.assertEqual(new.docstatus, 0)
            preview.update(rate_segments=segments[1:], amount=90, from_date="2026-06-04", to_date="2026-06-04")
            charges._charge_package_days("ADM", as_of="2026-06-04")
        self.assertEqual(new.docstatus, 1)
        self.assertEqual(new.submissions, 1)
        self.assertEqual(old.as_dict(), old_before)
        self.assertEqual([call.kwargs["amount_per_day"] for call in orders.call_args_list], [100, 90])
        self.assertEqual([call.kwargs["amount"] for call in ledger.call_args_list], [100, 90])


if __name__ == "__main__":
    unittest.main()
