import unittest

from datetime import date
from unittest.mock import patch

import frappe
import frappe.utils

from is_production.production.page.hod_presentation import (
    hod_presentation as hod,
)

from safety.safety.report.monthly_she_performance import (
    monthly_she_performance as she,
)

from safety.safety.report.site_safe_days import (
    site_safe_days as safe,
)


class TestHODSafetySecurity(unittest.TestCase):

    def setUp(self):
        self.enterContext(
            patch(
                "frappe.utils.data.get_system_timezone",
                return_value="Africa/Johannesburg",
            )
        )

        self.enterContext(
            patch(
                "frappe.utils.nowdate",
                return_value="2026-12-04",
            )
        )

        def throw(message, exc=frappe.ValidationError, **kwargs):
            raise exc(message)

        self.enterContext(
            patch.object(
                frappe,
                "throw",
                side_effect=throw,
            )
        )

        self.enterContext(patch.object(hod, "_hod_safety_sources_installed", return_value=True))
        self.enterContext(patch.object(frappe, "clear_last_message"))

        self.report_access = self.enterContext(
            patch.object(
                hod.report,
                "check_report_access",
            )
        )

        self.site_access = self.enterContext(
            patch.object(
                hod.report,
                "check_hod_site_access",
            )
        )

        self.resolve = self.enterContext(
            patch.object(
                safe,
                "resolve_safety_dashboard_sites",
                return_value=["Gwab", "Klipfontein"],
            )
        )

        self.service = self.enterContext(
            patch.object(
                she,
                "get_safety_presentation_data",
                return_value={"authorized": True},
            )
        )

    def call_hod(self, sites=None, end_date="2026-06-30"):
        return hod.get_hod_safety_data(
            sites=sites if sites is not None else ["Gwab"],
            end_date=end_date,
            selected_sites_only=1,
        )

    def test_report_permission_denied(self):
        self.report_access.side_effect = (
            frappe.PermissionError("Denied")
        )

        with self.assertRaises(frappe.PermissionError):
            self.call_hod()

        self.resolve.assert_not_called()
        self.service.assert_not_called()

    def test_hod_site_permission_denied(self):
        self.site_access.side_effect = (
            frappe.PermissionError("Denied")
        )

        with self.assertRaises(frappe.PermissionError):
            self.call_hod()

        self.resolve.assert_not_called()
        self.service.assert_not_called()

    def test_hod_without_safety_role_gets_only_requested_site_totals(self):
        self.resolve.side_effect = frappe.PermissionError("No Safety role")
        with patch.object(hod, "_has_hod_safety_role", return_value=False), \
             patch.object(she, "_get_hod_site_safety_totals", create=True) as totals:
            totals.return_value = {"aggregate_only": True, "safe_days_sites": ["Gwab"]}
            self.assertEqual(self.call_hod(), totals.return_value)
            totals.assert_called_once_with(["Gwab"], date(2026, 6, 30))
        self.service.assert_not_called()

    def test_safety_permission_denied(self):
        self.resolve.side_effect = (
            frappe.PermissionError("Denied")
        )

        with patch.object(hod, "_has_hod_safety_role", return_value=True):
            with self.assertRaises(frappe.PermissionError):
                self.call_hod()

        self.service.assert_not_called()

    def test_selected_site_scope(self):
        result = self.call_hod(["Gwab"])

        self.assertEqual(result, {"authorized": True})

        self.service.assert_called_once_with(
            requested=["Gwab"],
            safe_days_sites=["Gwab"],
            selected_date=date(2026, 6, 30),
        )

    def test_empty_authorized_intersection(self):
        self.resolve.return_value = ["Klipfontein"]

        with self.assertRaises(frappe.PermissionError):
            self.call_hod(["Gwab"])

        self.service.assert_not_called()

    def test_future_date_denied(self):
        with self.assertRaises(frappe.ValidationError):
            self.call_hod(end_date="2027-01-01")

        self.service.assert_not_called()

    def test_empty_requested_sites(self):
        with self.assertRaises(frappe.ValidationError):
            self.call_hod([])

        self.service.assert_not_called()

    def test_legacy_scope_excludes_hod_denied_sites(self):
        def check_site(site):
            if site == "Klipfontein":
                raise frappe.PermissionError("Denied")

        self.site_access.side_effect = check_site

        hod.get_hod_safety_data(
            sites=["Gwab"],
            end_date="2026-06-30",
            selected_sites_only=0,
        )

        self.service.assert_called_once_with(
            requested=["Gwab"],
            safe_days_sites=["Gwab"],
            selected_date=date(2026, 6, 30),
        )


if __name__ == "__main__":
    unittest.main()
