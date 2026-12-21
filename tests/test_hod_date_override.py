from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe
from is_production.production.page.hod_presentation import hod_presentation as page


class TestHodDateOverride(TestCase):
    def setUp(self):
        self.filters = {"end_date": "2026-12-20", "site": ["Klipfontein", "Gwab"]}

    def test_no_override_preserves_current_dates_and_sites(self):
        self.assertEqual(page.resolve_hod_date_override(self.filters), self.filters)

    def test_override_forwards_the_same_inclusive_dates_for_all_sites(self):
        data = dict(self.filters, override_start_date="2026-12-14", override_end_date="2026-12-17")
        with (patch.object(page.report, "check_report_access"),
              patch.object(page.report, "execute", return_value=([], [])) as execute):
            page.get_data(data)
        forwarded = execute.call_args.args[0]
        self.assertEqual(forwarded["site"], self.filters["site"])
        self.assertEqual(forwarded["start_date"], "2026-12-14")
        self.assertEqual(forwarded["end_date"], "2026-12-17")
        self.assertEqual(data["end_date"], "2026-12-20")

    def test_partial_malformed_or_reversed_override_is_rejected(self):
        for start, end in [("2026-12-14", ""), ("", "2026-12-17"),
                           ("2026-12-32", "2026-12-17"),
                           ("2026-12-18", "2026-12-17")]:
            with self.subTest(start=start, end=end), patch.object(
                frappe, "throw", side_effect=frappe.ValidationError
            ), patch.object(page, "_", side_effect=lambda label: label):
                with self.assertRaises(frappe.ValidationError):
                    page.resolve_hod_date_override(dict(
                        self.filters, override_start_date=start, override_end_date=end
                    ))

    def test_same_day_is_a_valid_period(self):
        effective = page.resolve_hod_date_override(dict(
            self.filters, override_start_date=str(date(2026, 12, 14)), override_end_date="2026-12-14"
        ))
        self.assertEqual(effective["start_date"], effective["end_date"])
