"""Unit tests for the Bell Data Health rules (no Frappe needed).

Run from the repo root: python -m unittest discover -s tests/bell_data_health
"""

import sys
import types
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# The rules make no Frappe calls; stand-ins are enough to import the page controller.
if "frappe" not in sys.modules:
	_frappe = types.ModuleType("frappe")
	_frappe.whitelist = lambda *a, **k: (lambda fn: fn)
	_utils = types.ModuleType("frappe.utils")
	for _name in ("add_days", "date_diff", "flt", "get_datetime", "getdate", "now_datetime"):
		setattr(_utils, _name, None)
	_frappe.utils = _utils
	sys.modules.update({"frappe": _frappe, "frappe.utils": _utils})

from is_production.production.page.bell_data_health import bell_data_health as engine  # noqa: E402

CFG = dict(engine.DEFAULTS)
D = date(2026, 12, 1)
DAY_START = datetime(2026, 12, 1, 6)
NIGHT_START = datetime(2026, 12, 1, 18)
NIGHT_END = datetime(2026, 12, 2, 6)


def hourly_readings(start, hours, rate_h=0.9, fuel_lph=30, loads_ph=3, base_hours=1000.0):
	"""Readings every hour with steady cumulative counters."""
	out = []
	for i in range(hours + 1):
		out.append({
			"reading_time": start + timedelta(hours=i),
			"operating_hours": base_hours + rate_h * i,
			"idle_hours": 100 + 0.1 * i,
			"fuel_used_l": 50000 + fuel_lph * i,
			"load_count": 2000 + loads_ph * i,
		})
	return out


def unit(start, end, shift, **overrides):
	base = {"asset": "ACC-ASS-001", "date": D, "shift": shift, "start": start, "end": end,
	        "shift_hours": 12, "site_worked": True, "recorded": True,
	        "eng_start": None, "eng_end": None, "status": "Available", "unavailable": False,
	        "loads": None, "loads_recorded": False}
	base.update(overrides)
	return base


def run(units, readings, diesel=(), now=None, fuel=(), failed=()):
	return engine.build_report(
		machines=[{"asset": "ACC-ASS-001", "plant_no": "ADT01", "model": "B40E"}],
		shift_units=units, readings_by_asset={"ACC-ASS-001": readings}, diesel_rows=list(diesel),
		period_start=DAY_START, period_end=NIGHT_END, now=now or NIGHT_END + timedelta(hours=1),
		fuel_windows_by_asset={"ACC-ASS-001": list(fuel)}, failed_pulls_by_asset={"ACC-ASS-001": list(failed)})


class TestCounterAt(TestCase):
	def test_interpolates_between_readings(self):
		readings = [{"reading_time": datetime(2026, 12, 1, 5), "operating_hours": 100.0},
		            {"reading_time": datetime(2026, 12, 1, 7), "operating_hours": 102.0}]
		value, conf = engine.counter_at(readings, "operating_hours", DAY_START, CFG)
		self.assertAlmostEqual(value, 101.0)
		self.assertEqual(conf, "exact")

	def test_confidence_drops_with_sparse_readings(self):
		readings = [{"reading_time": datetime(2026, 12, 1, 0), "operating_hours": 100.0},
		            {"reading_time": datetime(2026, 12, 2, 0), "operating_hours": 120.0}]
		_, conf = engine.counter_at(readings, "operating_hours", DAY_START, CFG)
		self.assertEqual(conf, "poor")
		_, conf = engine.counter_at(readings, "operating_hours", datetime(2026, 12, 3), CFG)
		self.assertEqual(conf, "none")


class TestReport(TestCase):
	def test_matching_paper_and_iot_score_full_agreement(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		# 12 h shift at 0.9 meter-h per clock-h = 10.8 h; 3 loads/h = 36 loads
		units = [
			unit(DAY_START, NIGHT_START, "Day", eng_start=1000.9, eng_end=1011.7, loads=36, loads_recorded=True),
			unit(NIGHT_START, NIGHT_END, "Night", eng_start=1011.7, eng_end=1022.5, loads=35, loads_recorded=True),
		]
		report = run(units, readings, diesel=[{"asset": "ACC-ASS-001", "date": D, "litres": 720}],
		             fuel=[{"end": NIGHT_END, "litres": 700}])
		m = report["measures"]
		self.assertEqual(m["hours"]["agree_pct"], 100.0)
		self.assertEqual(m["loads"]["agree_pct"], 100.0)
		self.assertEqual(m["availability"]["agree_pct"], 100.0)
		self.assertEqual(m["diesel"]["agree_pct"], 100.0)
		self.assertEqual(report["summary"]["paper_completeness_pct"], 100.0)
		self.assertTrue(report["summary"]["shift_level_ok"])
		self.assertEqual(report["issue_counts"]["critical"], 0)
		self.assertEqual(report["machines"][0]["hours"]["meter_drift"], 0.0)

	def test_flags_hours_mismatch_and_down_machine_that_ran(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		units = [
			unit(DAY_START, NIGHT_START, "Day", eng_start=1000.9, eng_end=1006.0),  # paper 5.1 h vs 10.8 h
			unit(NIGHT_START, NIGHT_END, "Night", eng_start=1006.0, eng_end=1006.0,
			     status="Breakdown", unavailable=True),
		]
		report = run(units, readings)
		messages = [i["message"] for i in report["issues"]]
		self.assertTrue(any(msg.startswith("Paper 5.1 h vs Bell 10.8 h") for msg in messages))
		self.assertTrue(any("Recorded as 'Breakdown' but the engine ran 10.8 h" in msg for msg in messages))
		# Day shift agrees (both say it worked); night shift contradicts.
		self.assertEqual(report["measures"]["availability"]["agree_pct"], 50.0)

	def test_engine_ran_without_paper_is_critical(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		units = [unit(DAY_START, NIGHT_START, "Day", site_worked=False, recorded=False, status=None)]
		report = run(units, readings)
		self.assertEqual(report["summary"]["paper_completeness_pct"], 0.0)
		self.assertIn("no Pre-Use Hours sheet", report["issues"][0]["message"])
		self.assertEqual(report["issues"][0]["severity"], "critical")

	def test_idle_machine_on_unworked_shift_is_not_expected(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26, rate_h=0, loads_ph=0, fuel_lph=0)
		units = [unit(DAY_START, NIGHT_START, "Day", site_worked=False, recorded=False, status=None)]
		report = run(units, readings)
		self.assertIsNone(report["summary"]["paper_completeness_pct"])

	def test_backwards_counter_and_continuity_break(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		for r in readings[5:]:
			r["load_count"] -= 1990  # counter reset
		units = [
			unit(DAY_START, NIGHT_START, "Day", eng_start=1000.9, eng_end=1011.7),
			unit(NIGHT_START, NIGHT_END, "Night", eng_start=1015.0, eng_end=1025.8),
		]
		report = run(units, readings)
		measures = {i["measure"] for i in report["issues"]}
		self.assertIn("IoT validity", measures)
		self.assertIn("Paper validity", measures)
		self.assertLess(report["summary"]["iot_validity_pct"], 100)

	def test_constant_meter_offset_is_one_warning_not_per_shift(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		units = [
			unit(DAY_START, NIGHT_START, "Day", eng_start=1050.9, eng_end=1061.7),
			unit(NIGHT_START, NIGHT_END, "Night", eng_start=1061.7, eng_end=1072.5),
		]
		report = run(units, readings)
		drift = [i for i in report["issues"] if i["measure"] == "Meter drift"]
		self.assertEqual(len(drift), 1)
		self.assertIn("+50.0 h", drift[0]["message"])
		self.assertEqual(report["measures"]["hours"]["agree_pct"], 100.0)

	def test_sparse_daily_feed_skips_shift_comparison(self):
		readings = [r for r in hourly_readings(DAY_START - timedelta(hours=8), 48) if r["reading_time"].hour == 2]
		units = [unit(DAY_START, NIGHT_START, "Day", eng_start=1000, eng_end=1010)]
		report = run(units, readings)
		self.assertEqual(report["measures"]["hours"]["compared"], 0)
		self.assertFalse(report["summary"]["shift_level_ok"])

	def test_no_readings_is_critical_and_stale(self):
		report = run([unit(DAY_START, NIGHT_START, "Day", eng_start=1000, eng_end=1010)], [])
		self.assertEqual(report["issues"][0]["severity"], "critical")
		self.assertEqual(report["summary"]["iot_coverage_pct"], 0.0)


class TestContinuity(TestCase):
	def test_missing_shift_does_not_also_break_the_next_ones_continuity(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 38)
		units = [
			unit(DAY_START, NIGHT_START, "Day", eng_start=1000.9, eng_end=1011.7),
			unit(NIGHT_START, NIGHT_END, "Night", recorded=False),
			unit(NIGHT_END, NIGHT_END + timedelta(hours=12), "Day", date=D + timedelta(days=1),
			     eng_start=1022.5, eng_end=1033.3),
		]
		report = run(units, readings)
		measures = [i["measure"] for i in report["issues"]]
		self.assertIn("Paper completeness", measures)
		self.assertNotIn("Paper validity", measures)


class TestOutliers(TestCase):
	def test_isolated_glitch_is_reported_once_and_ignored(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		readings[5]["load_count"] = 3  # one bad message mid-shift
		units = [unit(DAY_START, NIGHT_START, "Day", eng_start=1000.9, eng_end=1011.7, loads=36, loads_recorded=True)]
		report = run(units, readings)
		iot_issues = [i for i in report["issues"] if i["measure"] == "IoT validity"]
		self.assertEqual(len(iot_issues), 1)
		self.assertIn("Ignored a bad load count value (3)", iot_issues[0]["message"])
		self.assertEqual(report["measures"]["loads"]["agree_pct"], 100.0)

	def test_real_counter_reset_is_still_flagged(self):
		readings = hourly_readings(DAY_START - timedelta(hours=1), 26)
		for r in readings[5:]:
			r["load_count"] -= 2000  # counter really reset and stayed reset
		_, outliers = engine.clean_readings(readings)
		self.assertEqual(outliers, [])
		health, issues = engine.iot_health(readings, DAY_START, NIGHT_END, NIGHT_END, CFG)
		self.assertTrue(any("went backwards" in i["message"] for i in issues))


class TestBellShapes(TestCase):
	"""Engineering stores the hour meter at shift boundaries and loads in separate snapshots."""

	def test_boundary_meters_and_separate_load_snapshots(self):
		meters = [{"reading_time": DAY_START, "operating_hours": 1000.0},
		          {"reading_time": NIGHT_START, "operating_hours": 1010.5},
		          {"reading_time": NIGHT_END, "operating_hours": 1020.0}]
		loads = [{"reading_time": DAY_START - timedelta(minutes=20), "load_count": 500},
		         {"reading_time": NIGHT_START - timedelta(minutes=30), "load_count": 532},
		         {"reading_time": NIGHT_END - timedelta(minutes=10), "load_count": 561}]
		readings = sorted(meters + loads, key=lambda r: r["reading_time"])
		units = [unit(DAY_START, NIGHT_START, "Day", eng_start=1000.0, eng_end=1010.4, loads=32, loads_recorded=True),
		         unit(NIGHT_START, NIGHT_END, "Night", eng_start=1010.4, eng_end=1019.9, loads=29, loads_recorded=True)]
		report = run(units, readings)
		self.assertEqual(report["measures"]["hours"]["agree_pct"], 100.0)
		self.assertEqual(report["measures"]["loads"]["compared"], 2)
		self.assertEqual(report["machines"][0]["iot"]["coverage_pct"], 100.0)
		self.assertEqual(report["machines"][0]["iot"]["validity_pct"], 100.0)

	def test_missing_shift_end_pull_lowers_coverage_and_failure_is_listed(self):
		meters = [{"reading_time": DAY_START, "operating_hours": 1000.0},
		          {"reading_time": NIGHT_END, "operating_hours": 1020.0}]
		units = [unit(DAY_START, NIGHT_START, "Day", eng_start=1000.0, eng_end=1010.4),
		         unit(NIGHT_START, NIGHT_END, "Night", eng_start=1010.4, eng_end=1019.9)]
		report = run(units, meters, failed=[{"time": NIGHT_START, "error": "Bell API timeout"}])
		self.assertEqual(report["machines"][0]["iot"]["coverage_pct"], 50.0)
		self.assertEqual(report["measures"]["hours"]["compared"], 0)  # 24 h span: not shift-level
		self.assertTrue(any("Bell API timeout" in i["message"] for i in report["issues"]))

	def test_overlapping_fuel_windows_are_not_double_counted(self):
		windows = [{"end": NIGHT_END, "litres": 600}, {"end": NIGHT_END - timedelta(hours=12), "litres": 580}]
		days = engine.fuel_by_day(windows, DAY_START, NIGHT_END)
		self.assertEqual(days, {D: 600})

	def test_bell_fuel_without_any_diesel_issue_is_flagged(self):
		report = run([unit(DAY_START, NIGHT_START, "Day", eng_start=1000, eng_end=1010)],
		             hourly_readings(DAY_START - timedelta(hours=1), 26), fuel=[{"end": NIGHT_END, "litres": 600}])
		self.assertTrue(any("no diesel issues are recorded" in i["message"] for i in report["issues"]))

	def test_shift_after_off_shift_gap_uses_previous_end_meter(self):
		# Sunday: Day 06-14, Night 18-06; Bell pulls only at 14:00 and 06:00.
		sun_day_end = datetime(2026, 12, 1, 14)
		meters = [{"reading_time": DAY_START, "operating_hours": 1000.0},
		          {"reading_time": sun_day_end, "operating_hours": 1007.0},
		          {"reading_time": NIGHT_END, "operating_hours": 1017.0}]
		units = [unit(DAY_START, sun_day_end, "Day", shift_hours=8, eng_start=1000.0, eng_end=1007.0),
		         unit(NIGHT_START, NIGHT_END, "Night", site_worked=False, recorded=False, status=None)]
		report = run(units, meters)
		self.assertEqual(report["summary"]["confidence"]["estimated"], 1)
		self.assertTrue(any("ran 10.0 h but the site has no Pre-Use Hours sheet" in i["message"] for i in report["issues"]))
