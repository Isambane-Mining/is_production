"""Security regression tests for the HOD Safety endpoint."""

import logging
import unittest
from unittest.mock import patch

import frappe


class TestHodSafetySecurity(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from is_production.production.page.hod_presentation import (
            hod_presentation as page,
        )
        cls.page = page

    def test_report_access_denied(self):
        with (
            patch.object(
                self.page.report,
                "check_report_access",
                side_effect=frappe.PermissionError,
            ),
            patch.object(
                self.page.report,
                "check_hod_site_access",
            ) as site_check,
        ):
            with self.assertRaises(frappe.PermissionError):
                self.page.get_hod_safety_data(
                    sites=["Klipfontein"],
                    end_date="2026-01-31",
                )

        site_check.assert_not_called()

    def test_unauthorized_hod_site_rejected(self):
        with (
            patch(
                "frappe.utils.nowdate",
                return_value="2026-11-27",
            ),
            patch.object(
                self.page.report,
                "check_report_access",
            ),
            patch.object(
                self.page.report,
                "check_hod_site_access",
                side_effect=frappe.PermissionError,
            ) as site_check,
            patch.object(
                frappe,
                "get_single",
            ) as settings,
        ):
            with self.assertRaises(frappe.PermissionError):
                self.page.get_hod_safety_data(
                    sites=["Klipfontein"],
                    end_date="2026-01-31",
                )

        site_check.assert_called_once_with("Klipfontein")
        settings.assert_not_called()

    def test_missing_sites_rejected(self):
        with (
            patch.object(
                self.page.report,
                "check_report_access",
            ),
            patch.object(
                frappe,
                "throw",
                side_effect=frappe.ValidationError,
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                self.page.get_hod_safety_data(
                    sites=[],
                    end_date="2026-01-31",
                )

    def test_excessive_site_selection_rejected(self):
        sites = [f"Test Site {number}" for number in range(31)]

        with (
            patch.object(
                self.page.report,
                "check_report_access",
            ),
            patch.object(
                frappe,
                "throw",
                side_effect=frappe.ValidationError,
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                self.page.get_hod_safety_data(
                    sites=sites,
                    end_date="2026-01-31",
                )

    def test_future_date_rejected(self):
        with (
            patch(
                "frappe.utils.nowdate",
                return_value="2026-11-27",
            ),
            patch.object(
                self.page.report,
                "check_report_access",
            ),
            patch.object(
                frappe,
                "throw",
                side_effect=frappe.ValidationError,
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                self.page.get_hod_safety_data(
                    sites=["Klipfontein"],
                    end_date="2999-12-31",
                )


    def test_unauthorized_safety_site_excluded_from_queries(self):
        from types import SimpleNamespace
        from safety.safety.report.monthly_she_performance import (
            monthly_she_performance as she,
        )
        from safety.safety.report.site_safe_days import site_safe_days

        class StopBeforeQuery(Exception):
            pass

        sites = ["Klipfontein", "Restricted Site", "Plot 22"]

        settings = SimpleNamespace(
            get=lambda key, default=None: [
                {"site": "Klipfontein", "operation": "Mining"},
                {"site": "Restricted Site", "operation": "Mining"},
                {"site": "Plot 22", "operation": "Workshop"},
            ] if key == "site_and_start_date" else default
        )

        def check_hod_access(site):
            if site == "Restricted Site":
                raise frappe.PermissionError()

        with (
            patch("frappe.utils.nowdate", return_value="2026-11-27"),
            patch.object(self.page.report, "check_report_access"),
            patch.object(
                self.page.report,
                "check_hod_site_access",
                side_effect=check_hod_access,
            ),
            patch.object(frappe, "get_single", return_value=settings),
            patch.object(
                site_safe_days,
                "resolve_safety_dashboard_sites",
                return_value=sites,
            ),
            patch.object(
                she,
                "fetch_incidents",
                side_effect=StopBeforeQuery,
            ) as fetch,
        ):
            with self.assertRaises(StopBeforeQuery):
                self.page.get_hod_safety_data(
                    sites=["Klipfontein"],
                    end_date="2026-01-31",
                )

        fetch.assert_called_once()

        queried_sites = fetch.call_args.args[0]

        self.assertEqual(
            list(queried_sites),
            ["Klipfontein"],
        )

        self.assertNotIn("Restricted Site", queried_sites)
        self.assertNotIn("Plot 22", queried_sites)


if __name__ == "__main__":
    unittest.main()
