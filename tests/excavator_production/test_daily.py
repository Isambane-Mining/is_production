import unittest
from io import BytesIO

from is_production.production.page.excavator_production.excavator_production import aggregate, recorded_hours
from is_production.production.page.excavator_production.render_daily import render


def row(machine="EX01", truck="T1", loads=1):
    return dict(excavator_plant_no=machine, truck_plant_no=truck, loads=loads)


class DailyTest(unittest.TestCase):
    def test_repeated_and_zero_load_assignments(self):
        total, groups = aggregate([row(), row(truck=" T1 "), row(truck="T2", loads=0)])
        self.assertEqual(total.trucks, {"T1", "T2"})
        self.assertEqual([(name, group.trucks) for name, group in groups], [("EX01", total.trucks)])

    def test_reassignment(self):
        total, groups = aggregate([row(), row("EX02")])
        self.assertEqual(total.trucks, {"T1"})
        self.assertEqual([(name, group.trucks) for name, group in groups], [("EX01", {"T1"}), ("EX02", {"T1"})])

    def test_fallback_and_missing(self):
        total, groups = aggregate([row(None, loads=0), row(truck="", loads=0), dict(asset_name_shoval="EX2", asset_name_truck=" T3 ")])
        self.assertEqual([(name, group.trucks) for name, group in groups], [("EX2", {"T3"})])

    def test_weighted_haul_and_bcm(self):
        total, groups = aggregate([
            dict(row(), bcms=12, exc_hauling_distance_meter="0-500"),
            dict(row(loads=3), bcms=36, exc_hauling_distance_meter="1000-1500"),
            dict(row(), bcms=12), row(truck="T2", loads=0)])
        self.assertEqual((total.bcm, total.loads, total.known, total.average), (60, 5, 4, 1))
        self.assertEqual(groups[0][1].average, 1)
        self.assertEqual(total.bands, {"0–0.5", "1–1.5"})

    def test_recorded_hours_without_trucks_count_as_zero(self):
        total, groups = aggregate([dict(row(), parent="a"), dict(row(), parent="a"),
                                   dict(row(truck="T2", loads=0), parent="a"),
                                   dict(row("EX02"), parent="a"), dict(row("EX02"), parent="b")])
        self.assertEqual(total.average_trucks(2), 1.5)
        self.assertEqual(groups[0][1].average_trucks(2), 1)
        self.assertEqual(groups[1][1].average_trucks(2), 1)
        self.assertIsNone(total.average_trucks(0))

    def test_partial_day(self):
        total, _ = aggregate([dict(row(), parent="a"), dict(row(truck="T2"), parent="a")])
        self.assertEqual(total.average_trucks(1), 2)

    def test_missing_distances(self):
        total, _ = aggregate([row(), dict(row(), exc_hauling_distance_meter=">5000")])
        self.assertIsNone(total.average)

    def test_hours(self):
        hours = [dict(hour_slot=f"{i}:00-{(i + 1) % 24}:00") for i in range(24)]
        self.assertEqual(recorded_hours(hours), 24)
        self.assertEqual(recorded_hours(hours[1:] + hours[1:2]), 23)

    def test_downloads(self):
        for rows in [[], [row(truck=f"T{i}") for i in range(15)]]:
            pages = render("Test", "Day and night", 14, *aggregate(rows))
            self.assertEqual(len(pages), 1)
            for fmt, signature in [("PNG", b"\x89PNG"), ("PDF", b"%PDF")]:
                stream = BytesIO()
                pages[0].save(stream, fmt)
                self.assertTrue(stream.getvalue().startswith(signature))
