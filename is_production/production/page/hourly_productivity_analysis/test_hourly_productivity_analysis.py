from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from is_production.production.page.hourly_productivity_analysis import hourly_productivity_analysis as report
from is_production.production.page.hourly_productivity_summary import test_hourly_productivity_summary as fixtures


class TestHourlyProductivityAnalysis(TestCase):
    def setUp(self):
        self.f = fixtures.TestHourlyProductivitySummary()
        self.f.setUp()
        self.plan = dict(self.f.plan, location="Koppie", prod_month_start_date="2026-10-01",
                         prod_month_end_date="2026-10-31", modified="2026-10-01 00:00:00")
        self.plan["month_prod_days"] = [{
            "shift_start_date": "2026-10-12",
            "production_excavators": "2",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 7920,
        }]
        self.plan["month_prod_days"] = [{
            "shift_start_date": "2026-10-12",
            "production_excavators": "2",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 7920,
        }]

    def build(self, docs=(), plans=None, pbm=(), start="2026-10-12", end="2026-10-12", now=None, fatigue=()):
        return report.build_analysis(start, end, "Koppie", [self.plan] if plans is None else plans,
                                     self.f.assets, pbm, docs, now=now or datetime(2026, 11, 2), fatigue=fatigue)



    def test_excavator_roster_counts_production_and_spares_once(self):
        plan = dict(
            self.plan,
            excluded_production_machines=[
                {"asset": "EX2", "machine_type": "Truck"},
            ],
        )

        self.assertEqual(
            report.mpp_excavator_roster(plan),
            {"EX1", "EX2", "SPARE"},
        )

        plan["excluded_production_machines"].append({
            "asset": "SPARE",
            "machine_type": "Excavator",
        })

        self.assertEqual(
            report.mpp_excavator_roster(plan),
            {"EX1", "EX2"},
        )

    def test_excavator_availability_uses_total_roster_and_pbm_colours(self):
        docs = [
            self.f.doc("06:00-07:00"),
            self.f.doc("07:00-08:00"),
            self.f.doc("08:00-09:00"),
        ]

        ex1, ex2, _spare = sorted(report.mpp_excavator_roster(self.plan))

        def pbm(asset, start, resolved, reason, kind="Breakdown", exclude=0):
            return {
                "location": "Koppie",
                "asset_name": asset,
                "downtime_type": kind,
                "breakdown_start_datetime": start,
                "resolved_datetime": resolved,
                "open_closed": "Closed",
                "breakdown_reason": reason,
                "resolution_summary": "Fixed",
                "exclude_from_au": exclude,
                "docstatus": 0,
            }

        breakdowns = [
            pbm(ex1, "2026-10-12 06:15:00", "2026-10-12 06:45:00",
                "Aircon fault", exclude=1),
            pbm(ex1, "2026-10-12 08:00:00", "2026-10-12 09:00:00",
                "Jump start"),
            pbm(ex2, "2026-10-12 08:30:00", "2026-10-12 09:00:00",
                "Planned service", kind="Planned Maintenance"),
        ]

        data = report.build_excavator_availability(
            "2026-10-12", "2026-10-12", "Koppie",
            [self.plan], self.f.assets, breakdowns, docs,
            now=datetime(2026, 10, 14),
        )

        cells = data["rows"][0]["cells"]

        self.assertEqual(cells[0]["available"], 2)
        self.assertEqual(cells[0]["category"], "green")
        self.assertEqual(
            [(x["start_minute"], x["end_minute"]) for x in cells[0]["segments"]],
            [(0, 15), (15, 45), (45, 60)],
        )
        self.assertEqual(
            [x["category"] for x in cells[0]["segments"]],
            ["green", "green", "green"],
        )

        machine = next(x for x in cells[0]["details"] if x["asset"] == ex1)
        self.assertTrue(machine["events"][0]["exclude_from_au"])

        self.assertEqual(cells[1]["available"], 3)
        self.assertEqual(cells[1]["category"], "green")

        self.assertEqual(cells[2]["available"], 1)
        self.assertEqual(cells[2]["category"], "red")
        self.assertEqual(
            [x["category"] for x in cells[2]["segments"]],
            ["green", "red"],
        )

    def test_excavator_availability_missing_hour_is_unknown(self):
        data = report.build_excavator_availability(
            "2026-10-12",
            "2026-10-12",
            "Koppie",
            [self.plan],
            self.f.assets,
            [],
            [self.f.doc("06:00-07:00")],
            now=datetime(2026, 10, 14),
        )

        self.assertEqual(data["rows"][0]["cells"][0]["category"], "green")
        self.assertEqual(data["rows"][0]["cells"][1]["category"], "unknown")
        self.assertIsNone(data["rows"][0]["cells"][1]["available"])



    def test_excavator_roster_counts_production_and_spares_once(self):
        plan = dict(
            self.plan,
            excluded_production_machines=[
                {"asset": "EX2", "machine_type": "Truck"},
            ],
        )

        self.assertEqual(
            report.mpp_excavator_roster(plan),
            {"EX1", "EX2", "SPARE"},
        )

        plan["excluded_production_machines"].append({
            "asset": "SPARE",
            "machine_type": "Excavator",
        })

        self.assertEqual(
            report.mpp_excavator_roster(plan),
            {"EX1", "EX2"},
        )

    def test_excavator_availability_uses_total_roster_and_pbm_colours(self):
        docs = [
            self.f.doc("06:00-07:00"),
            self.f.doc("07:00-08:00"),
            self.f.doc("08:00-09:00"),
        ]

        ex1, ex2, _spare = sorted(report.mpp_excavator_roster(self.plan))

        breakdowns = [
            {
                "location": "Koppie",
                "asset_name": ex1,
                "downtime_type": "Breakdown",
                "breakdown_start_datetime": "2026-10-12 06:15:00",
                "resolved_datetime": "2026-10-12 06:45:00",
                "open_closed": "Closed",
                "breakdown_reason": "Aircon fault",
                "resolution_summary": "Fixed",
                "exclude_from_au": 1,
                "docstatus": 0,
            },
            {
                "location": "Koppie",
                "asset_name": ex1,
                "downtime_type": "Breakdown",
                "breakdown_start_datetime": "2026-10-12 08:00:00",
                "resolved_datetime": "2026-10-12 09:00:00",
                "open_closed": "Closed",
                "breakdown_reason": "Jump start",
                "resolution_summary": "Fixed",
                "exclude_from_au": 0,
                "docstatus": 0,
            },
            {
                "location": "Koppie",
                "asset_name": ex2,
                "downtime_type": "Planned Maintenance",
                "breakdown_start_datetime": "2026-10-12 08:30:00",
                "resolved_datetime": "2026-10-12 09:00:00",
                "open_closed": "Closed",
                "breakdown_reason": "Planned service",
                "resolution_summary": "Fixed",
                "exclude_from_au": 0,
                "docstatus": 0,
            },
        ]

        data = report.build_excavator_availability(
            "2026-10-12", "2026-10-12", "Koppie",
            [self.plan], self.f.assets, breakdowns, docs,
            now=datetime(2026, 10, 14),
        )

        row = data["rows"][0]

        self.assertEqual(row["fleet_total"], 3)
        self.assertEqual(
            [row["cells"][i]["available"] for i in range(3)],
            [2, 3, 1],
        )
        self.assertEqual(
            [row["cells"][i]["category"] for i in range(3)],
            ["green", "green", "red"],
        )

        # Verify exact partial-hour colour segments.
        self.assertEqual(
            [
                (x["start_minute"], x["end_minute"], x["category"])
                for x in row["cells"][0]["segments"]
            ],
            [
                (0, 15, "green"),
                (15, 45, "green"),
                (45, 60, "green"),
            ],
        )

        self.assertEqual(
            [
                (x["start_minute"], x["end_minute"], x["category"])
                for x in row["cells"][2]["segments"]
            ],
            [
                (0, 30, "green"),
                (30, 60, "red"),
            ],
        )

        # Verify breakdown reason is available for the popup.
        machine = next(
            x for x in row["cells"][0]["details"] if x["asset"] == ex1
        )
        self.assertEqual(machine["events"][0]["reason"], "Aircon fault")
        self.assertTrue(machine["events"][0]["exclude_from_au"])

    def test_excavator_availability_missing_hour_is_unknown(self):
        data = report.build_excavator_availability(
            "2026-10-12",
            "2026-10-12",
            "Koppie",
            [self.plan],
            self.f.assets,
            [],
            [self.f.doc("06:00-07:00")],
            now=datetime(2026, 10, 14),
        )

        self.assertEqual(data["rows"][0]["cells"][0]["category"], "green")
        self.assertEqual(data["rows"][0]["cells"][1]["category"], "unknown")
        self.assertIsNone(data["rows"][0]["cells"][1]["available"])

    def test_operational_day_has_24_hours_and_next_date_midnight(self):
        docs = [self.f.doc("00:00-01:00", "2026-10-13", [self.f.row(bcm=50)]),
                self.f.doc("00:00-01:00", "2026-10-12", [self.f.row(bcm=999)]),
                self.f.doc("06:00-07:00", "2026-10-13", [self.f.row(bcm=999)])]
        data = self.build(docs)
        cells = data["rows"][0]["cells"]
        self.assertEqual(len(cells), 24)
        self.assertEqual(cells[18]["actual_bcm"], 50)
        self.assertEqual(sum(c["actual_bcm"] for c in cells), 50)
        self.assertEqual([cells[i]["target_bcm"] for i in (0, 11, 12, 23)], [110, 330, 110, 330])

    def test_daily_targets_use_date_specific_mpp_hours_without_changing_hourly_targets(self):
        plan = dict(self.plan, month_prod_days=[
            {
                "shift_start_date": "2026-10-12",
                "production_excavators": "2",
                "shift_day_hours": 9,
                "shift_night_hours": 9,
                "bcm_per_day": 7920,
            },
            {
                "shift_start_date": "2026-10-13",
                "production_excavators": "2",
                "shift_day_hours": 7,
                "shift_night_hours": 7,
                "bcm_per_day": 6160,
            },
            {
                "shift_start_date": "2026-10-14",
                "production_excavators": "0",
                "shift_day_hours": 0,
                "shift_night_hours": 0,
                "bcm_per_day": 0,
            },
        ])

        data = self.build(
            plans=[plan],
            start="2026-10-12",
            end="2026-10-14",
        )

        self.assertEqual(
            [row["mpp_daily_target_bcm"] for row in data["rows"]],
            [7920, 6160, 0],
        )

        # Existing hourly targets must remain unchanged.
        for row in data["rows"]:
            self.assertEqual(
                [row["cells"][i]["target_bcm"] for i in (0, 1, 11, 12, 23)],
                [110, 440, 330, 110, 330],
            )

    def test_three_shift_mpp_daily_target_includes_all_required_hours(self):
        plan = dict(self.plan, num_excavators=3, month_prod_days=[
            {
                "shift_start_date": "2026-10-12",
                "production_excavators": "3",
                "shift_morning_hours": 8,
                "shift_afternoon_hours": 8,
                "shift_night_hours": 8,
                "bcm_per_day": 15840,
            }
        ])

        data = self.build(plans=[plan])

        self.assertEqual(data["rows"][0]["mpp_daily_target_bcm"], 15840)


    def test_koppie_night_shift_stored_production_date(self):
        values = {
            "02:00-03:00": 432,
            "03:00-04:00": 432,
            "04:00-05:00": 444,
            "05:00-06:00": 192,
        }
        docs = []
        for slot, bcm in values.items():
            doc = self.f.doc(slot, "2026-10-22", [self.f.row(bcm=bcm)])
            doc["shift"] = "Night"
            docs.append(doc)

        data = self.build(docs, start="2026-10-22", end="2026-10-22")
        cells = data["rows"][0]["cells"]

        for index, bcm in zip(range(20, 24), values.values()):
            self.assertEqual(cells[index]["actual_bcm"], bcm)
            self.assertTrue(cells[index]["has_record"])

        self.assertEqual(sum(c["actual_bcm"] for c in cells), 1500)

    def test_colour_thresholds_and_zero_missing_status(self):
        docs = [self.f.doc("06:00-07:00", rows=[self.f.row(bcm=220)]),
                self.f.doc("07:00-08:00", rows=[self.f.row(bcm=430)]),
                self.f.doc("08:00-09:00", rows=[self.f.row(bcm=399)]), self.f.doc("09:00-10:00")]
        data = self.build(docs)
        cells = data["rows"][0]["cells"]
        self.assertEqual([c["category"] for c in cells[:5]], ["green", "amber", "red", "red", "red"])
        self.assertTrue(cells[3]["has_record"])
        self.assertFalse(cells[4]["has_record"])
        self.assertEqual(data["pie"]["total_hours"], 24)
        self.assertEqual(data["pie"]["categories"]["green"]["hours"], 1)
        self.assertAlmostEqual(data["pie"]["categories"]["green"]["percent"], 100 / 24)
        self.assertAlmostEqual(sum(v["percent"] for v in data["pie"]["categories"].values()), 100)


    def test_combined_threshold_boundaries_for_one_two_three_excavators(self):
        for count, green, orange, below in ((1, 220, 200, 199), (2, 440, 400, 399), (3, 660, 600, 599)):
            plan = dict(self.plan, num_excavators=count)
            for actual, expected in ((green, "green"), (green - 1, "amber"), (orange, "amber"), (below, "red"), (0, "red")):
                with self.subTest(count=count, actual=actual):
                    doc = self.f.doc("07:00-08:00", rows=[self.f.row(bcm=actual)])
                    cell = self.build([doc], plans=[plan])["rows"][0]["cells"][1]
                    self.assertEqual(cell["target_bcm"], count * 220)
                    self.assertEqual(cell["category"], expected)

    def test_spare_fleet_and_pbm_availability_do_not_change_bcm_thresholds(self):
        # Saved MPP production count stays 2 even when many spare identities exist.
        docs = [self.f.doc("07:00-08:00", rows=[self.f.row(bcm=880)]),
                self.f.doc("08:00-09:00", rows=[self.f.row(bcm=420)]),
                self.f.doc("09:00-10:00", rows=[self.f.row(bcm=399)])]
        baseline = self.build(docs)
        assets = self.f.assets + [{"name": f"SPARE{i}", "asset_name": f"SPARE{i}",
                                   "location": "Koppie", "asset_category": "Excavator"} for i in range(12)]
        plan = dict(self.plan, excavator_truck_assignments=self.plan["excavator_truck_assignments"] + [
            {"excavator": f"SPARE{i}", "truck": None} for i in range(12)])
        pbm = [{"asset_name": name, "breakdown_start_datetime": "2026-10-12 06:00:00",
                "resolved_datetime": "2026-10-13 06:00:00"} for name in ("EX1", "EX2", "T1", "T2", "T3")]
        changed = report.build_analysis("2026-10-12", "2026-10-12", "Koppie", [plan], assets, pbm, docs,
                                        now=datetime(2026, 11, 2))
        for data in (baseline, changed):
            cells = data["rows"][0]["cells"]
            self.assertEqual([cell["category"] for cell in cells[1:4]], ["green", "amber", "red"])
            self.assertEqual([cell["target_bcm"] for cell in cells[1:4]], [440, 440, 440])
        self.assertEqual(baseline["rows"][0]["cells"][1]["available"], 3)
        self.assertEqual(changed["rows"][0]["cells"][1]["available"], 0)
        self.assertEqual(baseline["rows"][0]["cells"][1]["excavator_available"], 2)
        self.assertEqual(changed["rows"][0]["cells"][1]["excavator_available"], 0)

    def test_adt_scope_does_not_change_production_bcm_threshold(self):
        plan = dict(self.plan, excavator_truck_assignments=self.plan["excavator_truck_assignments"] + [
            {"excavator": None, "truck": "T4"}])
        assets = self.f.assets + [{"name": "T4", "asset_name": "T4", "asset_category": "ADT", "location": "Koppie"}]
        docs = [self.f.doc("07:00-08:00", rows=[self.f.row(bcm=880)])]
        available = []
        for scope in ("all", "production", "spare"):
            data = report.build_analysis("2026-10-12", "2026-10-12", "Koppie", [plan], assets, [], docs,
                                         now=datetime(2026, 11, 2), machine_scope=scope)
            cell = data["rows"][0]["cells"][1]
            available.append(cell["available"])
            self.assertEqual(cell["target_bcm"], 440)
            self.assertEqual(cell["category"], "green")
        self.assertEqual(available, [4, 3, 1])

    def test_missing_production_excavator_count_has_no_invented_bcm_threshold(self):
        for missing in (None, "", "invalid", -1, 1.5, float("nan"), float("inf")):
            with self.subTest(count=missing):
                plan = dict(self.plan, num_excavators=missing)
                data = self.build(plans=[plan])
                self.assertEqual(data["rows"], [])
                self.assertIn("Production Excavator Count", data["configuration_error"]["title"])

    def test_one_excavator_compensates_for_another(self):
        for amounts, expected in (((700, 180), "green"), ((300, 100), "amber"), ((300, 99), "red")):
            with self.subTest(amounts=amounts):
                doc = self.f.doc("07:00-08:00", rows=[self.f.row(bcm=amounts[0]), self.f.row("EX2", "T3", bcm=amounts[1])])
                cell = self.build([doc])["rows"][0]["cells"][1]
                self.assertEqual(cell["actual_bcm"], sum(amounts))
                self.assertEqual(cell["category"], expected)

    def test_partial_first_last_hours_scale_both_thresholds(self):
        for count in (1, 2, 3):
            plan = dict(self.plan, num_excavators=count)
            for slot, index, base_target, green, orange in (
                ("06:00-07:00", 0, 55, 55, 50),
                ("17:00-18:00", 11, 165, 165, 150),
                ("18:00-19:00", 12, 55, 55, 50),
                ("05:00-06:00", 23, 165, 165, 150),
            ):
                for actual, expected in ((green * count, "green"), (green * count - .01, "amber"),
                                         (orange * count, "amber"), (orange * count - .01, "red")):
                    with self.subTest(count=count, slot=slot, actual=actual):
                        doc = self.f.doc(slot, "2026-10-13" if index == 23 else "2026-10-12", [self.f.row(bcm=actual)])
                        cell = self.build([doc], plans=[plan])["rows"][0]["cells"][index]
                        self.assertEqual(cell["target_bcm"], base_target * count)
                        self.assertEqual(cell["category"], expected)

    def test_zero_and_fatigue_use_only_four_categories(self):
        fatigue = [{"site": "Koppie", "shift": "Day", "day_type": "Weekday", "fatigue_start": "13:00", "fatigue_end": "13:30"}]
        data = self.build([self.f.doc()], fatigue=fatigue)
        self.assertEqual(set(data["pie"]["categories"]), {"green", "amber", "red", "grey"})
        self.assertEqual(data["pie"]["categories"]["red"]["hours"], 23.5)
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], .5)
        self.assertEqual(data["rows"][0]["cells"][0]["category"], "red")

    def test_zero_during_full_excavator_pbm_is_ordinary_red_and_target_fixed(self):
        pbm = [{"asset_name": exc, "breakdown_start_datetime": "2026-10-12 06:00:00",
                "resolved_datetime": "2026-10-12 07:00:00"} for exc in ("EX1", "EX2")]
        cell = self.build([self.f.doc()], pbm=pbm)["rows"][0]["cells"][0]
        self.assertEqual(cell["category"], "red")
        self.assertEqual(cell["target_bcm"], 110)

    def test_unknown_production_identities_keep_zero_red(self):
        self.plan["num_excavators"] = 3
        data = self.build([self.f.doc()])
        cell = data["rows"][0]["cells"][0]
        self.assertEqual(cell["target_bcm"], 165)
        self.assertIsNone(cell["excavator_available"])
        self.assertEqual(cell["category"], "red")
        self.assertTrue(any("browser" in warning for warning in data["warnings"]))

    def test_zero_machine_count_does_not_prove_non_working_hours(self):
        self.plan["num_excavators"] = 0
        self.plan["excavator_truck_assignments"] = [{"excavator": "SPARE", "truck": None}]
        data = self.build()
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], 0)
        self.assertEqual(data["rows"][0]["cells"][0]["category"], "red")

    def test_month_boundary_uses_each_operational_dates_plan(self):
        september = dict(self.plan, name="SEP", num_excavators=1, prod_month_start_date="2026-09-01",
                         prod_month_end_date="2026-09-30",
                         excavator_truck_assignments=[{"excavator": "EX1", "truck": "T1"}])
        september["month_prod_days"] = [{
            "shift_start_date": "2026-09-30",
            "production_excavators": "1",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 3960,
        }]
        self.plan["month_prod_days"] = [{
            "shift_start_date": "2026-10-01",
            "production_excavators": "2",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 7920,
        }]
        september["month_prod_days"] = [{
            "shift_start_date": "2026-09-30",
            "production_excavators": "1",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 3960,
        }]
        self.plan["month_prod_days"] = [{
            "shift_start_date": "2026-10-01",
            "production_excavators": "2",
            "shift_day_hours": 9,
            "shift_night_hours": 9,
            "bcm_per_day": 7920,
        }]
        data = self.build(plans=[september, self.plan], start="2026-09-30", end="2026-10-01")
        self.assertEqual([r["plan_name"] for r in data["rows"]], ["SEP", "MPP"])
        self.assertEqual([r["cells"][0]["target_bcm"] for r in data["rows"]], [55, 110])
        self.assertEqual(data["rows"][0]["cells"][18]["target_bcm"], 220)
        self.assertEqual(data["pie"]["total_hours"], 48)

    def test_latest_covering_plan_draft_allowed_cancelled_and_other_site_excluded(self):
        newer = dict(self.plan, name="NEW", modified="2026-10-02", num_excavators=1,
                     excavator_truck_assignments=[{"excavator": "EX1", "truck": "T1"}])
        plans = [self.plan, newer, dict(newer, name="CANCELLED", modified="2026-10-03", docstatus=2),
                 dict(newer, name="OTHER", modified="2026-10-04", location="Gwab")]
        self.assertEqual(self.build(plans=plans)["rows"][0]["plan_name"], "NEW")

    def test_record_dedup_spare_bcm_included_dozer_excluded(self):
        doc = self.f.doc(rows=[self.f.row("SPARE", "T1", bcm=110, name="LOAD1")])
        doc["dozer_production"] = [{"bcm_hour": 999}]
        data = self.build([doc, dict(doc)])
        self.assertEqual(data["rows"][0]["cells"][0]["actual_bcm"], 110)
        self.assertEqual(data["rows"][0]["cells"][0]["category"], "green")

    def test_pending_hours_are_not_claimed_zero_with_verified_availability(self):
        data = self.build(now=datetime(2026, 10, 12, 7))
        self.assertEqual(data["rows"][0]["cells"][2]["category"], "red")
        self.assertEqual(data["rows"][0]["cells"][2]["record_status"], "pending")
        self.assertEqual(data["pie"]["total_hours"], 24)
        self.assertTrue(data["warnings"])

    def test_invalid_or_excessive_range_rejected(self):
        for start, end in [("2026-10-13", "2026-10-12"), ("2025-01-01", "2026-10-12")]:
            with self.assertRaises(ValueError):
                self.build(start=start, end=end)

    def test_guest_rejected_before_loading(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="Guest")):
            with self.assertRaises(report.frappe.PermissionError):
                report.get_analysis("Koppie", "2026-10-12", "2026-10-12")

    def test_analysis_endpoint_loads_through_next_morning_and_respects_denial(self):
        def load(site, start, end, *, plans):
            self.assertEqual(site, "Koppie")
            self.assertEqual(start, datetime(2026, 9, 30, 6))
            self.assertEqual(end, datetime(2026, 10, 2, 6))
            raise report.frappe.PermissionError("restricted source")
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report.summary, "load_sources", side_effect=load), \
                patch.object(report, "load_plans", return_value=[dict(self.plan, prod_month_start_date="2026-09-01")]):
            with self.assertRaises(report.frappe.PermissionError):
                report.get_analysis("Koppie", "2026-09-30", "2026-10-01")

    def test_defaults_stop_at_last_completed_operational_day(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")):
            for now, expected in [(datetime(2026, 10, 13, 2), "2026-10-11"),
                                  (datetime(2026, 10, 13, 6), "2026-10-12")]:
                with patch.object(report, "now_datetime", return_value=now):
                    self.assertEqual(report.get_defaults()["to_date"], expected)

    def test_shift_load_times_keep_day_and_night_restarts_separate(self):
        docs = [self.f.doc(rows=[self.f.row(exc_start_load_time="06:15", exc_end_load_time="10:20")]),
                self.f.doc("16:00-17:00", rows=[self.f.row(exc_start_load_time="11:10", exc_end_load_time="17:45")]),
                self.f.doc("18:00-19:00", rows=[self.f.row(exc_start_load_time="18:20", exc_end_load_time="23:45")]),
                self.f.doc("00:00-01:00", "2026-10-13", [self.f.row(exc_start_load_time="00:30", exc_end_load_time="05:50")])]
        loads = self.build(docs)["rows"][0]["load_times"]
        day = next(r for r in loads["Day"] if r["excavator"] == "EX1")
        night = next(r for r in loads["Night"] if r["excavator"] == "EX1")
        self.assertEqual((day["first_load_time"], day["last_load_time"]), ("06:15", "17:45"))
        self.assertEqual((night["first_load_time"], night["last_load_time"]), ("18:20", "05:50"))

    def test_missing_plans_report_all_months_without_results_or_traceback(self):
        data = self.build(plans=[], start="2026-09-01", end="2026-10-02")
        self.assertEqual(data["rows"], [])
        self.assertNotIn("pie", data)
        error = data["planning_error"]
        self.assertEqual(error["title"], "Monthly Production Planning Not Found")
        self.assertEqual([r["month"] for r in error["issues"]], ["September 2026", "October 2026"])
        self.assertIn("permission", error["issues"][0]["message"])

    def test_explicit_mpp_zero_hours_controls_shift_independently_of_weekday(self):
        self.plan["month_prod_days"] = [
            {"shift_start_date": "2026-10-11", "shift_day_hours": 12, "shift_night_hours": 0},
            {"shift_start_date": "2026-10-12", "shift_day_hours": 0, "shift_night_hours": 12}]
        data = self.build(start="2026-10-11", end="2026-10-12")
        sunday, monday = data["rows"]
        self.assertEqual(sunday["cells"][0]["category"], "red")
        self.assertEqual(sunday["cells"][12]["category"], "grey")
        self.assertEqual(monday["cells"][0]["category"], "grey")
        self.assertEqual(monday["cells"][12]["category"], "red")
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], 24)
        self.assertEqual(monday["cells"][0]["target_bcm"], 110)

    def test_partial_fatigue_preserves_bcm_target_and_weights_pie(self):
        fatigue = [{"site": "Koppie", "shift": "Day", "day_type": "Weekday",
                    "fatigue_start": "13:00", "fatigue_end": "13:30"}]
        data = self.build([self.f.doc("13:00-14:00", rows=[self.f.row(bcm=880)])], fatigue=fatigue)
        cell = data["rows"][0]["cells"][7]
        self.assertEqual(cell["actual_bcm"], 880)
        self.assertEqual(cell["target_bcm"], 440)
        self.assertEqual(cell["non_working_minutes"], 30)
        self.assertEqual(cell["segments"], [
            {"start_percent": 0, "end_percent": 50, "category": "grey"},
            {"start_percent": 50, "end_percent": 100, "category": "green"}])
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], .5)
        self.assertEqual(data["pie"]["categories"]["green"]["hours"], .5)
        self.assertEqual(sum(v["hours"] for v in data["pie"]["categories"].values()), 24)

    def test_fatigue_crosses_midnight_and_uses_shift_start_day_type(self):
        fatigue = [{"site": "Koppie", "shift": "Night", "day_type": "Weekday",
                    "fatigue_start": "23:45", "fatigue_end": "00:15"},
                   {"site": "Other", "shift": "Day", "day_type": "Weekday",
                    "fatigue_start": "06:00", "fatigue_end": "18:00"}]
        data = self.build(fatigue=fatigue)
        cells = data["rows"][0]["cells"]
        self.assertEqual(cells[17]["non_working_minutes"], 15)
        self.assertEqual(cells[18]["non_working_minutes"], 15)
        self.assertEqual(cells[0]["non_working_minutes"], 0)

    def test_non_working_shift_and_fatigue_do_not_double_count(self):
        self.plan["month_prod_days"] = [{"shift_start_date": "2026-10-12", "shift_day_hours": 0,
                                        "shift_night_hours": 12}]
        data = self.build(fatigue=[{"site": "Koppie", "shift": "Day", "day_type": "Weekday",
                                   "fatigue_start": "13:00", "fatigue_end": "13:30"}])
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], 12)

    def test_missing_daily_hours_are_not_assumed_zero(self):
        self.plan["month_prod_days"] = [{"shift_start_date": "2026-10-12", "shift_day_hours": None}]
        data = self.build()
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], 0)
        self.assertTrue(any("working hours" in w for w in data["warnings"]))

    def test_endpoint_missing_plans_returns_message_before_other_sources(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report, "load_plans", return_value=[]):
            data = report.get_analysis("Koppie", "2026-09-01", "2026-10-02")
        self.assertEqual(len(data["planning_error"]["issues"]), 2)
        self.assertNotIn("pie", data)

    def test_endpoint_known_mpp_permission_denial_has_no_record_details(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report, "load_plans", return_value=None):
            data = report.get_analysis("Koppie", "2026-09-01", "2026-10-02")
        self.assertEqual(data["planning_error"]["title"], "Monthly Production Planning Access Denied")
        self.assertEqual([i["status"] for i in data["planning_error"]["issues"]],
                         ["permission_denied", "permission_denied"])
        self.assertNotIn("MPP-", str(data))

    def test_endpoint_fatigue_permission_denial_does_not_publish_misleading_chart(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report, "load_plans", return_value=[self.plan]), \
                patch.object(report.summary, "load_sources", return_value=([], [], [], [])), \
                patch.object(report, "load_fatigue", side_effect=report.frappe.PermissionError):
            data = report.get_analysis("Koppie", "2026-10-12", "2026-10-12")
        self.assertIn("configuration_error", data)
        self.assertNotIn("pie", data)

    def test_month_boundary_uses_daily_hours_from_each_plan(self):
        september = dict(self.plan, name="SEP", prod_month_start_date="2026-09-01",
                         prod_month_end_date="2026-09-30", month_prod_days=[
                             {"shift_start_date": "2026-09-30", "shift_day_hours": 0, "shift_night_hours": 12}])
        self.plan["month_prod_days"] = [{"shift_start_date": "2026-10-01", "shift_day_hours": 12,
                                        "shift_night_hours": 0}]
        data = self.build(plans=[september, self.plan], start="2026-09-30", end="2026-10-01")
        self.assertEqual([r["cells"][0]["non_working_minutes"] for r in data["rows"]], [60, 0])
        self.assertEqual([r["cells"][12]["non_working_minutes"] for r in data["rows"]], [0, 60])

    def test_fatigue_configuration_is_specific_to_day_type_and_shift(self):
        configs = [{"site": "Koppie", "shift": "Day", "day_type": kind,
                    "fatigue_start": start, "fatigue_end": end} for kind, start, end in
                   [("Weekday", "13:00", "13:30"), ("Sunday", "12:15", "12:45")]]
        cells = self.build(start="2026-10-11", end="2026-10-11", fatigue=configs)["rows"][0]["cells"]
        self.assertEqual(cells[6]["non_working_minutes"], 30)
        self.assertEqual(cells[7]["non_working_minutes"], 0)
        self.assertEqual(cells[18]["non_working_minutes"], 0)

    def test_different_day_type_does_not_supply_fatigue(self):
        fatigue = [{"site": "Koppie", "shift": "Day", "day_type": "Weekday",
                    "fatigue_start": "13:00", "fatigue_end": "14:00"}]
        data = self.build(start="2026-10-11", end="2026-10-11", fatigue=fatigue)
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], 0)
        self.assertTrue(any("Sunday" in warning for warning in data["warnings"]))

    def test_hidden_daily_hours_cannot_be_used_as_zero_schedule(self):
        # Frappe document loading/field stripping is external; exercise our permission gate.
        doc = Mock()
        doc.as_dict.side_effect = [
            {"month_prod_days": [{"shift_day_hours": 0}]}, {"month_prod_days": None}]
        with patch.object(report.frappe, "get_doc", return_value=doc):
            with self.assertRaises(report.frappe.PermissionError):
                report._schedule_document("Monthly Production Planning", "restricted", ("month_prod_days",))

    def test_site_access_denial_remains_denied_before_diagnostics(self):
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report.summary, "_read_document", side_effect=report.frappe.PermissionError):
            with self.assertRaises(report.frappe.PermissionError):
                report.get_analysis("Koppie", "2026-09-01", "2026-10-02")

    def test_endpoint_passes_loaded_fatigue_to_analysis(self):
        docs = [self.f.doc("13:00-14:00", rows=[self.f.row(bcm=880)])]
        fatigue = [{"site": "Koppie", "shift": "Day", "day_type": "Weekday",
                    "fatigue_start": "13:00", "fatigue_end": "13:30"}]
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report, "load_plans", return_value=[self.plan]), \
                patch.object(report.summary, "load_sources", return_value=([], docs, self.f.assets, [])), \
                patch.object(report, "load_fatigue", return_value=fatigue), \
                patch.object(report, "now_datetime", return_value=datetime(2026, 11, 2)):
            data = report.get_analysis("Koppie", "2026-10-12", "2026-10-12")
        self.assertEqual(data["rows"][0]["cells"][7]["non_working_minutes"], 30)
        self.assertEqual(data["pie"]["categories"]["grey"]["hours"], .5)

    def test_inaccessible_plan_does_not_hide_other_readable_months(self):
        september = dict(self.plan, name="SEP", prod_month_start_date="2026-09-01",
                         prod_month_end_date="2026-09-30")
        with patch.object(report.frappe, "session", report.frappe._dict(user="user@example.com")), \
                patch.object(report.summary, "_read_document", return_value={"name": "Koppie"}), \
                patch.object(report.frappe, "has_permission", return_value=True), \
                patch.object(report.summary, "_permitted_rows", return_value=[
                    report.frappe._dict(name="SEP"), report.frappe._dict(name="PRIVATE")]), \
                patch.object(report, "_schedule_document", side_effect=[september, report.frappe.PermissionError]):
            data = report.get_analysis("Koppie", "2026-09-01", "2026-10-02")
        self.assertEqual([i["month"] for i in data["planning_error"]["issues"]], ["October 2026"])
        self.assertNotIn("PRIVATE", str(data))


    def test_historical_mpp_scope_site_transfer_and_pbm(self):
        assets = self.f.assets + [{
            "name": "T4", "asset_name": "T4",
            "asset_category": "ADT", "location": "Plot 22"
        }]
        plan = dict(
            self.plan,
            excavator_truck_assignments=[
                {"excavator": "EX1", "truck": "T1"},
                {"excavator": "EX1", "truck": "T2"},
                {"excavator": "EX2", "truck": "T3"},
                {"excavator": None, "truck": "T4"},
            ],
        )
        changed = dict(
            plan,
            name="CHANGED",
            prod_month_start_date="2026-10-13",
            prod_month_end_date="2026-10-31",
            excavator_truck_assignments=[
                {"excavator": "EX1", "truck": "T1"},
                {"excavator": "EX1", "truck": "T2"},
                {"excavator": None, "truck": "T3"},
                {"excavator": None, "truck": "T4"},
            ],
        )
        plan["prod_month_end_date"] = "2026-10-12"

        docs = [
            self.f.doc(date="2026-10-12", rows=[
                self.f.row(truck="T1"),
                self.f.row(truck="T4"),
            ]),
            self.f.doc(date="2026-10-13", rows=[
                self.f.row(truck="T3"),
            ]),
        ]
        pbm = [{
            "asset_name": "T4",
            "breakdown_start_datetime": "2026-10-12 06:00:00",
            "resolved_datetime": "2026-10-12 06:30:00",
        }]

        for scope, expected in (
            ("production", [(3, 1), (2, 0)]),
            ("spare", [(0.5, 1), (2, 1)]),
        ):
            data = report.build_analysis(
                "2026-10-12", "2026-10-13", "Koppie",
                [plan, changed], assets, pbm, docs,
                now=datetime(2026, 11, 2),
                machine_scope=scope,
            )
            for day, (available, utilised) in enumerate(expected):
                cell = data["rows"][day]["cells"][0]
                self.assertAlmostEqual(cell["available"], available)
                self.assertEqual(cell["utilised"], utilised)

    def test_machine_counts_use_asset_fleet_pbm_overlap_and_distinct_recorded_adts(self):
        docs = [self.f.doc(rows=[self.f.row(truck="T1", loads=1),
                                 self.f.row(truck="T1", loads=2),
                                 self.f.row(truck="T2", loads=0)])]
        pbm = [{"asset_name":"T1", "breakdown_start_datetime":"2026-10-12 06:00:00",
                "resolved_datetime":"2026-10-12 06:30:00"}]
        cell = self.build(docs,pbm=pbm)["rows"][0]["cells"][0]
        self.assertEqual(cell["available"],2.5)
        self.assertEqual(cell["utilised"],1)
        self.assertTrue(cell["has_record"])
        self.assertNotIn("spare",cell)

    def test_machine_counts_are_not_invented_from_saved_excavator_count(self):
        self.plan["num_excavators"] = 99
        cell = self.build([self.f.doc()])["rows"][0]["cells"][0]
        self.assertEqual(cell["available"],3)
        self.assertEqual(cell["utilised"],0)
        self.assertIsNone(cell["excavator_available"])

    def test_pbmonly_availability_shows_sunday_without_hourly_production(self):
        data = report.build_machine_availability_analysis(
            "2026-10-11", "2026-10-11", "Koppie",
            [self.plan], self.f.assets, [],
            now=datetime(2026, 10, 14),
            machine_scope="all",
        )

        row = data["rows"][0]
        fleet = report.mpp_adt_scope(self.plan, "all")

        self.assertEqual(len(row["cells"]), 24)
        for cell in row["cells"]:
            self.assertTrue(cell["availability_verified"])
            self.assertAlmostEqual(cell["available"], len(fleet))
            self.assertTrue(all(
                segment["category"] == "green"
                for segment in cell["production_availability_segments"]
            ))

    def test_pbmonly_availability_ignores_mpp_shift_hours(self):
        zero_hours_plan = dict(
            self.plan,
            month_prod_days=[{
                "shift_start_date": "2026-10-12",
                "shift_day_hours": 0,
                "shift_night_hours": 0,
                "bcm_per_day": 0,
            }]
        )

        data = report.build_machine_availability_analysis(
            "2026-10-12", "2026-10-12", "Koppie",
            [zero_hours_plan], self.f.assets, [],
            now=datetime(2026, 10, 14),
            machine_scope="all",
        )

        fleet = report.mpp_adt_scope(zero_hours_plan, "all")
        cells = data["rows"][0]["cells"]

        self.assertEqual(len(cells), 24)
        for cell in cells:
            self.assertTrue(cell["availability_verified"])
            self.assertAlmostEqual(cell["available"], len(fleet))
            self.assertTrue(all(
                segment["category"] == "green"
                for segment in cell["production_availability_segments"]
            ))

    def test_pbmonly_availability_uses_breakdown_and_planned_maintenance(self):
        self.plan["excavator_truck_assignments"].append(
            {"excavator": None, "truck": "T4"}
        )
        self.f.assets.append({
            "name": "T4",
            "asset_name": "T4",
            "asset_category": "ADT",
            "location": "Koppie",
        })

        production = sorted(report.mpp_production_adt_roster(self.plan))
        spare = sorted(report.mpp_adt_scope(self.plan, "spare"))
        all_fleet = report.mpp_adt_scope(self.plan, "all")

        self.assertTrue(spare)

        maintenance = {
            **self._production_adt_pbm(
                production[0], "2026-10-12 06:10:00",
                "2026-10-12 06:20:00"
            ),
            "downtime_type": "Planned Maintenance",
        }

        breakdown = self._production_adt_pbm(
            spare[0], "2026-10-12 06:10:00",
            "2026-10-12 06:20:00"
        )

        data = report.build_machine_availability_analysis(
            "2026-10-12", "2026-10-12", "Koppie",
            [self.plan], self.f.assets, [maintenance, breakdown],
            now=datetime(2026, 10, 14),
            machine_scope="all",
        )

        cell = data["rows"][0]["cells"][0]
        segments = cell["production_availability_segments"]

        self.assertTrue(cell["availability_verified"])
        self.assertAlmostEqual(
            cell["available"],
            (len(all_fleet) * 50 + (len(all_fleet) - 2) * 10) / 60
        )
        self.assertEqual(
            [
                (x["start_minute"], x["end_minute"], x["category"])
                for x in segments
            ],
            [
                (0, 10, "green"),
                (10, 20, "orange"),
                (20, 30, "green"),
                (30, 60, "green"),
            ]
        )

    def test_machine_availability_endpoint_never_loads_hourly_production(self):
        from types import SimpleNamespace

        with patch.object(
            report.frappe, "session",
            SimpleNamespace(user="test@example.com")
        ), patch.object(
            report, "load_plans", return_value=[self.plan]
        ), patch.object(
            report, "planning_error", return_value=None
        ), patch.object(
            report, "load_mpp_adt_assets", return_value=self.f.assets
        ), patch.object(
            report, "load_excavator_pbm", return_value=[]
        ), patch.object(
            report, "now_datetime", return_value=datetime(2026, 10, 14)
        ), patch.object(
            report.frappe, "has_permission", return_value=True
        ), patch.object(
            report.summary, "load_sources",
            side_effect=AssertionError("Hourly Production must not be loaded")
        ):
            data = report.get_machine_availability(
                "Koppie", "2026-10-11", "2026-10-11"
            )

        self.assertEqual(len(data["rows"]), 1)
        cell = data["rows"][0]["cells"][0]
        self.assertTrue(cell["availability_verified"])
        self.assertEqual(
            cell["available"],
            len(report.mpp_adt_scope(self.plan, "all"))
        )

    def test_excavator_availability_reports_production_spare_and_total(self):
        composition = report.mpp_excavator_composition(self.plan)

        self.assertEqual(composition, {
            "production": 2,
            "spare": 1,
            "total": 3,
        })

        data = report.build_excavator_availability(
            "2026-10-12", "2026-10-12", "Koppie",
            [self.plan], self.f.assets, [],
            [self.f.doc("06:00-07:00")],
            now=datetime(2026, 10, 14),
        )

        self.assertEqual(
            data["rows"][0]["fleet_composition"],
            composition
        )

    def test_excavator_spare_unavailable_remains_green_when_production_met(self):
        roster = report.mpp_excavator_roster(self.plan)

        production = {
            row.get("excavator")
            for row in self.plan["excavator_truck_assignments"]
            if row.get("excavator") and (
                bool(row.get("truck"))
                or str(row.get("is_production_excavator") or "").strip()
                in ("1", "1.0", "true", "True")
            )
        }

        spare = next(iter(roster - production))
        asset = next(row for row in self.f.assets if row["name"] == spare)

        pbm = [{
            "location": "Koppie",
            "asset_name": asset.get("asset_name") or spare,
            "downtime_type": "Breakdown",
            "breakdown_start_datetime": "2026-10-12 06:00:00",
            "resolved_datetime": "2026-10-12 07:00:00",
            "open_closed": "Closed",
            "breakdown_reason": "Spare excavator breakdown",
            "resolution_summary": "Test",
            "exclude_from_au": 0,
            "docstatus": 0,
        }]

        data = report.build_excavator_availability(
            "2026-10-12", "2026-10-12", "Koppie",
            [self.plan], self.f.assets, pbm,
            [self.f.doc("06:00-07:00")],
            now=datetime(2026, 10, 14),
        )

        cell = data["rows"][0]["cells"][0]

        self.assertEqual(cell["available"], 2)
        self.assertEqual(cell["category"], "green")
        self.assertEqual(
            [segment["category"] for segment in cell["segments"]],
            ["green"]
        )

    def _production_adt_segments(self, breakdowns=(), start=None, end=None, now=None):
        from datetime import datetime

        roster = report.mpp_production_adt_roster(self.plan)
        self.assertIsNotNone(roster)

        return report.production_adt_availability_segments(
            roster,
            self.f.assets,
            breakdowns,
            start or datetime(2026, 10, 12, 6),
            end or datetime(2026, 10, 12, 7),
            now or datetime(2026, 10, 14),
            all_adts=report.mpp_adt_scope(self.plan, "all"),
        )

    def _production_adt_pbm(self, asset, start, resolved=None, status="Closed"):
        source = next(row for row in self.f.assets if row["name"] == asset)
        return {
            "asset_name": source.get("asset_name") or source["name"],
            "downtime_type": "Breakdown",
            "breakdown_start_datetime": start,
            "resolved_datetime": resolved,
            "open_closed": status,
        }

    def test_planned_maintenance_is_included_in_adt_availability(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        maintenance = self._production_adt_pbm(
            roster[0], "2026-10-12 06:10:00",
            "2026-10-12 06:20:00"
        )
        maintenance["downtime_type"] = "Planned Maintenance"

        breakdown = dict(maintenance, downtime_type="Breakdown")

        maintenance_segments = self._production_adt_segments([maintenance])
        breakdown_segments = self._production_adt_segments([breakdown])

        self.assertEqual(maintenance_segments, breakdown_segments)

    def test_production_adt_availability_uses_half_hour_breakdown_segments(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        self.assertGreaterEqual(len(roster), 2)

        green = self._production_adt_segments()
        self.assertEqual([x["category"] for x in green], ["green", "green"])

        one_down = self._production_adt_segments([
            self._production_adt_pbm(roster[0], "2026-10-12 06:00:00",
                                     "2026-10-12 07:00:00")
        ])
        self.assertEqual([x["category"] for x in one_down], ["orange", "orange"])

        two_down = self._production_adt_segments([
            self._production_adt_pbm(asset, "2026-10-12 06:00:00",
                                     "2026-10-12 07:00:00")
            for asset in roster[:2]
        ])
        self.assertEqual([x["category"] for x in two_down], ["red", "red"])

    def test_production_adt_availability_colours_exact_pbm_intervals(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        segments = self._production_adt_segments([
            self._production_adt_pbm(
                roster[0], "2026-10-12 06:10:00",
                "2026-10-12 06:20:00"
            )
        ])

        self.assertEqual(
            [
                (x["start_minute"], x["end_minute"], x["category"])
                for x in segments
            ],
            [
                (0, 10, "green"),
                (10, 20, "orange"),
                (20, 30, "green"),
                (30, 60, "green"),
            ]
        )

    def test_production_adt_breakdown_starting_halfway_only_colours_second_half(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        segments = self._production_adt_segments([
            self._production_adt_pbm(roster[0], "2026-10-12 06:30:00",
                                     "2026-10-12 07:00:00")
        ])
        self.assertEqual([x["category"] for x in segments], ["green", "orange"])

    def test_production_adt_overlapping_records_do_not_double_count_one_truck(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        segments = self._production_adt_segments([
            self._production_adt_pbm(roster[0], "2026-10-12 06:00:00",
                                     "2026-10-12 06:20:00"),
            self._production_adt_pbm(roster[0], "2026-10-12 06:10:00",
                                     "2026-10-12 06:30:00"),
        ])
        self.assertEqual(
            [x["category"] for x in segments],
            ["orange", "orange", "orange", "green"]
        )
        self.assertEqual(
            [x["unavailable"] for x in segments[:3]], [1, 1, 1]
        )

    def test_spare_capacity_offsets_production_breakdowns_until_requirement_is_missed(self):
        self.plan["excavator_truck_assignments"].append(
            {"excavator": None, "truck": "T4"}
        )
        self.f.assets.append({
            "name": "T4",
            "asset_name": "T4",
            "asset_category": "ADT",
            "location": "Koppie",
        })

        spare = report.mpp_adt_scope(self.plan, "spare")
        production = sorted(report.mpp_production_adt_roster(self.plan))
        self.assertEqual(spare, {"T4"})

        spare_down = self._production_adt_pbm(
            "T4", "2026-10-12 06:00:00", "2026-10-12 07:00:00"
        )
        production_one_down = self._production_adt_pbm(
            production[0], "2026-10-12 06:00:00", "2026-10-12 07:00:00"
        )
        production_two_down = self._production_adt_pbm(
            production[1], "2026-10-12 06:00:00", "2026-10-12 07:00:00"
        )

        # One spare unavailable: remaining fleet still meets production requirement.
        segments = self._production_adt_segments([spare_down])
        self.assertEqual([x["category"] for x in segments], ["green", "green"])
        self.assertEqual(segments[0]["available"], len(production))

        # One spare + one production ADT unavailable: one below requirement.
        segments = self._production_adt_segments([spare_down, production_one_down])
        self.assertEqual([x["category"] for x in segments], ["orange", "orange"])
        self.assertEqual(segments[0]["available"], len(production) - 1)

        # One spare + two production ADTs unavailable: two below requirement.
        segments = self._production_adt_segments([
            spare_down, production_one_down, production_two_down
        ])
        self.assertEqual([x["category"] for x in segments], ["red", "red"])
        self.assertEqual(segments[0]["available"], len(production) - 2)

    def test_production_adt_open_breakdown_remains_unavailable(self):
        roster = sorted(report.mpp_production_adt_roster(self.plan))
        segments = self._production_adt_segments([
            self._production_adt_pbm(roster[0], "2026-10-12 06:30:00",
                                     status="Open")
        ], now=__import__("datetime").datetime(2026, 10, 12, 7))
        self.assertEqual([x["category"] for x in segments], ["green", "orange"])

    def test_production_adt_unknown_roster_is_neutral(self):
        from datetime import datetime

        self.assertIsNone(report.mpp_production_adt_roster(
            dict(self.plan, excavator_truck_assignments=None)
        ))
        segments = report.production_adt_availability_segments(
            None, self.f.assets, [],
            datetime(2026, 10, 12, 6),
            datetime(2026, 10, 12, 7),
            datetime(2026, 10, 14),
        )
        self.assertEqual([x["category"] for x in segments], ["unknown"])

    def test_production_adt_availability_handles_midnight(self):
        from datetime import datetime

        roster = sorted(report.mpp_production_adt_roster(self.plan))
        segments = report.production_adt_availability_segments(
            set(roster), self.f.assets,
            [self._production_adt_pbm(
                roster[0], "2026-10-12 23:45:00", "2026-10-13 00:15:00"
            )],
            datetime(2026, 10, 12, 23, 30),
            datetime(2026, 10, 13, 0, 30),
            datetime(2026, 10, 13, 1, 0),
        )
        self.assertEqual([x["category"] for x in segments], ["green", "orange", "orange", "green"])

    def test_production_adt_future_half_hour_remains_neutral(self):
        from datetime import datetime

        roster = report.mpp_production_adt_roster(self.plan)
        segments = report.production_adt_availability_segments(
            roster, self.f.assets, [],
            datetime(2026, 10, 12, 6),
            datetime(2026, 10, 12, 7),
            datetime(2026, 10, 12, 6, 15),
        )
        self.assertEqual(
            [(x["start_minute"], x["end_minute"], x["category"]) for x in segments],
            [(0, 15, "green"), (15, 30, "unknown"), (30, 60, "unknown")],
        )

    def test_production_adt_roster_rejects_incomplete_mpp_count(self):
        plan = dict(self.plan, num_excavators=3)
        self.assertIsNone(report.mpp_production_adt_roster(plan))

    def test_production_adt_roster_rejects_truck_assigned_to_multiple_excavators(self):
        assignments = list(self.plan["excavator_truck_assignments"])
        assignments.append({"excavator": "EX2", "truck": "T1"})
        plan = dict(self.plan, excavator_truck_assignments=assignments)
        self.assertIsNone(report.mpp_production_adt_roster(plan))

    def test_mpp_shift_hours_reads_day_and_night_schedule(self):
        plan = {
            "month_prod_days": [{
                "shift_start_date": "2026-10-12",
                "shift_day_hours": 0,
                "shift_night_hours": 9,
            }]
        }

        self.assertEqual(
            report.get_mpp_shift_hours(plan, "2026-10-12", "Day"), 0
        )
        self.assertEqual(
            report.get_mpp_shift_hours(plan, "2026-10-12", "Night"), 9
        )

    def test_mpp_shift_hours_missing_schedule_is_unverified(self):
        self.assertIsNone(
            report.get_mpp_shift_hours({}, "2026-10-12", "Day")
        )
        self.assertIsNone(
            report.get_mpp_shift_hours(
                {"month_prod_days": [{
                    "shift_start_date": "2026-10-12",
                    "shift_day_hours": None,
                }]},
                "2026-10-12",
                "Day",
            )
        )

    def test_analysis_rows_include_mpp_excavator_composition(self):
        result = self.build()
        self.assertEqual(
            result["rows"][0]["excavator_fleet"],
            report.mpp_excavator_composition(self.plan),
        )

    def test_average_productive_hours_respects_first_normal_and_last_hour_targets(self):
        self.assertAlmostEqual(
            report.get_average_productive_hours(110, 2, 0), 0.25
        )
        self.assertAlmostEqual(
            report.get_average_productive_hours(440, 2, 0), 1.0
        )
        self.assertAlmostEqual(
            report.get_average_productive_hours(330, 2, 0), 0.75
        )

    def test_average_productive_hours_excludes_fatigue_and_clamps_at_zero(self):
        self.assertAlmostEqual(
            report.get_average_productive_hours(440, 2, 15), 0.75
        )
        self.assertAlmostEqual(
            report.get_average_productive_hours(110, 2, 15), 0.0
        )
        self.assertAlmostEqual(
            report.get_average_productive_hours(440, 2, 90), 0.0
        )

    def test_average_productive_hours_is_unavailable_when_fatigue_is_unverified(self):
        self.assertIsNone(
            report.get_average_productive_hours(440, 2, 0, verified=False)
        )
        self.assertIsNone(
            report.get_average_productive_hours(440, None, 0)
        )


    def test_shared_pbm_loader_applies_identical_au_filters(self):
        record = {
            "name": "PBM-TEST",
            "location": "Koppie",
            "asset_name": "IS535",
            "downtime_type": "Breakdown",
            "breakdown_start_datetime": "2026-12-02 07:00:00",
            "resolved_datetime": None,
            "open_closed": "Open",
            "exclude_from_au": 0,
            "breakdown_reason": "Test",
            "resolution_summary": "",
            "docstatus": 0,
        }

        row = Mock()
        row.name = "PBM-TEST"

        with patch.object(report.frappe, "has_permission") as permission, \
             patch.object(
                 report.summary, "_permitted_rows", return_value=[row]
             ) as permitted, \
             patch.object(
                 report.summary, "_read_document", return_value=record
             ):
            result = report.summary.load_pbm_records(
                "Koppie",
                datetime(2026, 12, 2, 6),
                datetime(2026, 12, 3, 6),
                [{"name": "IS535", "asset_name": "IS535"}],
            )

        permission.assert_called_once_with(
            "Plant Breakdown or Maintenance", "read", throw=True
        )

        filters = permitted.call_args.args[1]
        self.assertEqual(filters["exclude_from_au"], 0)
        self.assertEqual(filters["docstatus"], ["<", 2])
        self.assertEqual(
            filters["downtime_type"],
            ["in", ["Breakdown", "Planned Maintenance"]],
        )
        self.assertEqual(result, [record])

    def test_availability_loader_delegates_to_shared_pbm_loader(self):
        assets = [{"name": "IS535", "asset_name": "IS535"}]
        records = [{"name": "PBM-TEST"}]
        start = datetime(2026, 12, 2, 6)
        end = datetime(2026, 12, 3, 6)

        with patch.object(
            report.summary, "load_pbm_records", return_value=records
        ) as shared:
            result = report.load_excavator_pbm(
                "Koppie", start, end, assets
            )

        self.assertEqual(result, records)
        shared.assert_called_once_with("Koppie", start, end, assets)
