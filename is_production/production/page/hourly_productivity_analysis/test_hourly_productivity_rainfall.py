"""Weather is calendar-day context only and does not replace report metrics."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe
from is_production.production.controllers import weather_archive
from is_production.production.controllers import hourly_productivity_rainfall as rain


class TestHourlyRainfall(TestCase):
    def test_date_rollover_zero_missing_and_no_metric_changes(self):
        day = date(2026, 12, 17)
        row = {"date": str(day), "cells": [{"actual_bcm": 50, "category": "red"} for _ in range(24)]}
        with patch.object(rain, "load_calendar_rainfall", return_value={str(day): 0.1, "2026-12-18": 0}) as read:
            data = rain.with_historical_rainfall({"rows": [row]}, "Klipfontein", day, day)
        read.assert_called_once_with("Klipfontein", day, date(2026, 12, 18))
        self.assertIs(data["rows"][0], row)
        self.assertEqual(row["rainfall_mm"], 0.1)
        self.assertEqual((row["cells"][17]["rainfall_date"], row["cells"][17]["rainfall_mm"]), ("2026-12-17", 0.1))
        self.assertEqual((row["cells"][18]["rainfall_date"], row["cells"][18]["rainfall_mm"]), ("2026-12-18", 0))
        self.assertEqual(row["cells"][18]["actual_bcm"], 50)
        self.assertEqual(row["cells"][18]["category"], "red")
        with patch.object(rain, "load_calendar_rainfall", return_value={}):
            rain.with_shift_rainfall({"hours": row["cells"][12:]}, "Klipfontein", day, "Night")
        self.assertIsNone(row["cells"][18]["rainfall_mm"])
        self.assertEqual(row["cells"][18]["rainfall_date"], "2026-12-18")

    def test_live_and_inaccessible_location_never_read_weather(self):
        start = date(2026, 12, 16)
        with patch.object(frappe, "get_roles", return_value=["Production User"]), \
             patch.object(frappe, "has_permission", return_value=True), \
             patch.object(frappe, "get_list", return_value=[]), \
             patch.object(weather_archive, "stored_history_for_report") as archive:
            with patch.object(frappe.local, "site", "live.example", create=True):
                self.assertEqual(rain.load_calendar_rainfall("Klipfontein", start, start), {})
            with patch.object(frappe.local, "site", "juan.isambane.co.za", create=True):
                self.assertEqual(rain.load_calendar_rainfall("Klipfontein", start, start), {})
            archive.assert_not_called()

    def test_invalid_values_and_future_day_are_not_dry(self):
        start, end = date(2026, 12, 13), date(2026, 12, 20)
        records = [{"date": f"2026-12-{index}", "rain": value, "lost": 100}
                   for index, value in enumerate([0, "0.1", -1, float("nan"), None, 4], 13)]
        with patch.object(frappe, "get_roles", return_value=["Production User"]), \
             patch.object(frappe, "has_permission", return_value=True), \
             patch.object(frappe, "get_list", return_value=[{"name": "Klipfontein"}]), \
             patch.object(frappe.local, "site", "juan.isambane.co.za", create=True), \
             patch.object(rain, "nowdate", return_value="2026-12-18"), \
             patch.object(weather_archive, "stored_history_for_report", return_value=records) as archive:
            self.assertEqual(rain.load_calendar_rainfall("Klipfontein", start, end), {"2026-12-13": 0, "2026-12-14": 0.1})
            archive.assert_called_once_with("Klipfontein", start, date(2026, 12, 17))
