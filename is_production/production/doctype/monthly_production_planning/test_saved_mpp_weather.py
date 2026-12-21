"""Read-only MPP weather overlay: timeline, data states, access boundary."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util


MODULE = "is_production.production.doctype.monthly_production_planning.saved_mpp_weather"


def saved_day(day, amounts=None, chance=60):
    return dict(date=day, rain=sum(amounts) if amounts is not None else 15, hourly=amounts, chance=chance)


def sample_plan(*days, system="2x12Hour"):
    return SimpleNamespace(
        location="Klipfontein", shift_system=system, docstatus=1, monthly_target_bcm=123456,
        month_prod_days=list(days),
    )


def plan_day(day_key, **hours):
    return dict(shift_start_date=day_key, **{f"shift_{k}_hours": v for k, v in hours.items()})


class WeatherOverlay(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec(MODULE), "Missing saved weather overlay")
        self.mod = __import__(MODULE, fromlist=["saved_mpp_weather"])
        self.now = datetime(2026, 12, 17, 5, 30)

    def test_distinct_midnight_and_0600_intervals_and_separate_date_probabilities(self):
        first, next_day = [0] * 24, [0] * 24
        for arr, idx, mm in [
            (first, 5, 19), (first, 6, 41), (first, 17, 17), (first, 18, 2),
            (first, 23, 3), (next_day, 0, 4), (next_day, 5, 5), (next_day, 6, 23),
        ]:
            arr[idx] = mm
        plan = sample_plan(plan_day("2026-12-17", day=9, night=9))
        expected = self.mod.overlay(plan, [saved_day("2026-12-17", first, 70), saved_day("2026-12-18", next_day, 40)], self.now, self.now)
        day, night = [expected["2026-12-17"][field] for field in ("shift_day_hours", "shift_night_hours")]
        self.assertEqual(day["rain"], 58)
        self.assertEqual(night["rain"], 14)
        self.assertEqual(night["start"], "2026-12-17 18:00")
        self.assertEqual(night["end"], "2026-12-18 06:00")
        self.assertEqual(night["calendar"][0]["chance"], 70)
        self.assertEqual(night["calendar"][1]["chance"], 40)
        self.assertNotIn("chance", night)
        self.assertEqual(plan.monthly_target_bcm, 123456)
        self.assertEqual(plan.month_prod_days, [plan_day("2026-12-17", day=9, night=9)])

    def test_incomplete_final_night_not_dry_and_present_zero_is_dry(self):
        plan = sample_plan(plan_day("2026-12-17", day=9, night=9))
        results = self.mod.overlay(plan, [saved_day("2026-12-17", [0] * 24)], self.now, self.now)["2026-12-17"]
        self.assertEqual(results["shift_day_hours"]["state"], "hourly")
        self.assertEqual(results["shift_day_hours"]["rain"], 0)
        self.assertEqual(results["shift_night_hours"]["state"], "unavailable")
        self.assertNotIn("rain", results["shift_night_hours"])

    def test_daily_only_is_calendar_context_and_duplicate_or_invalid_row_is_unavailable(self):
        plan = sample_plan(plan_day("2026-12-17", day=9, night=9))
        dates = [saved_day("2026-12-17"), saved_day("2026-12-18")]
        results = self.mod.overlay(plan, dates, self.now, self.now)["2026-12-17"]
        self.assertEqual(results["shift_night_hours"]["state"], "daily")
        self.assertNotIn("rain", results["shift_night_hours"])
        self.assertEqual(results["shift_night_hours"]["calendar"][1]["rain"], 15)
        duplicate = self.mod.overlay(plan, dates + dates[:1], self.now, self.now)
        self.assertEqual(duplicate["2026-12-17"]["shift_day_hours"]["state"], "unavailable")
        corrupt = self.mod.overlay(plan, [saved_day("2026-12-17", [0] * 23)], self.now, self.now)
        self.assertEqual(corrupt["2026-12-17"]["shift_day_hours"]["state"], "unavailable")

    def test_stale_no_saved_snapshot_and_future_timestamp_are_distinct(self):
        plan = sample_plan(plan_day("2026-12-17", day=9))
        rows = [saved_day("2026-12-17", [3] * 24)]
        for saved_at, state in [(None, "unavailable"), (self.now - timedelta(hours=9), "stale"), (self.now + timedelta(minutes=1), "unavailable")]:
            results = self.mod.overlay(plan, rows, saved_at, self.now)
            self.assertEqual(results["2026-12-17"]["shift_day_hours"]["state"], state)
            self.assertNotIn("rain", results["2026-12-17"]["shift_day_hours"])

    def test_no_past_or_unscheduled_rows_three_shifts_and_read_only(self):
        now = self.now.replace(hour=15)
        plan = sample_plan(plan_day("2026-12-16", morning=8), plan_day("2026-12-17", morning=8, afternoon=8, night=8),
                           plan_day("2026-12-18", morning=0), system="3x8Hour")
        results = self.mod.overlay(plan, [], None, now)
        self.assertEqual(list(results), ["2026-12-17"])
        self.assertEqual(list(results["2026-12-17"]), ["shift_night_hours"])
        self.assertEqual(results["2026-12-17"]["shift_night_hours"]["start"], "2026-12-17 22:00")

    def test_archive_runs_only_after_lab_document_and_location_permissions(self):
        mod = self.mod
        plan = sample_plan(plan_day("2026-12-17", day=9))
        plan.check_permission = unittest.mock.Mock()
        with patch.object(mod, "frappe") as frappe, patch.object(mod, "scheduled_forecast_for_report") as reader, patch.object(mod, "now_datetime", return_value=self.now):
            frappe.local.site = "live.example.test"
            self.assertFalse(mod.get_saved_mpp_weather("MPP")["enabled"])
            frappe.get_doc.assert_not_called()
            frappe.local.site = "juan.isambane.co.za"
            frappe.get_doc.return_value = plan
            plan.check_permission.side_effect = PermissionError
            with self.assertRaises(PermissionError):
                mod.get_saved_mpp_weather("MPP")
            reader.assert_not_called()
            plan.check_permission.side_effect = None
            frappe.has_permission.return_value = True
            frappe.get_list.return_value = []
            self.assertFalse(mod.get_saved_mpp_weather("MPP")["enabled"])
            reader.assert_not_called()
            frappe.get_list.return_value = [{"name": "Klipfontein"}]
            reader.return_value = ("visual_crossing", [saved_day("2026-12-17", [0] * 24)], str(self.now))
            out = mod.get_saved_mpp_weather("MPP")
            self.assertEqual(out["rows"]["2026-12-17"]["shift_day_hours"]["state"], "hourly")
            self.assertEqual(reader.call_args.args, ("Klipfontein", self.now.date(), 14))
            self.assertEqual(frappe.get_list.call_args.kwargs["filters"], {"name": "Klipfontein"})
            self.assertEqual(set(out), {"enabled", "site", "shift_system", "saved_at", "rows"})
            frappe.get_doc.assert_called_with("Monthly Production Planning", "MPP")


if __name__ == "__main__":
    unittest.main()
