import unittest

from is_production.production.page.excavator_production.summary import summarise


def load(parent="a", truck="T1", machine="EX1", bcm=12, distance="0-500", category="ADT"):
    return dict(parent=parent, truck_plant_no=truck, excavator_plant_no=machine,
                asset_name_truck="Truck", asset_name_shoval=None, bcms=bcm,
                exc_hauling_distance_meter=distance, asset_category=category)


class SummaryTest(unittest.TestCase):
    parents = [dict(name="a", hour_slot="23:00-00:00"), dict(name="b", hour_slot="00:00-01:00")]

    def test_repeated_loads_count_once_per_truck_but_sum_every_bcm(self):
        first, _ = summarise(self.parents, [load(), load(truck=" T1 "), load(truck="T2", bcm=0)])
        row = first["machines"][0]
        self.assertEqual(row["bcm"], 24)
        self.assertEqual(row["groups"], [{"distance": "0-500", "trucks": ["T1", "T2"]}])

    def test_missing_and_multiple_distances(self):
        first, _ = summarise(self.parents, [load(), load(distance=None), load(distance="500-1000")])
        self.assertEqual([g["distance"] for g in first["machines"][0]["groups"]],
                         ["0-500", "", "500-1000"])

    def test_rigid_output_and_unallocated_trucks(self):
        first, _ = summarise(self.parents, [load(category="RIGID"), load(machine=None, bcm=0)])
        self.assertEqual(first["machines"], [{"machine": "EX1", "bcm": 12,
                                              "groups": [{"distance": "0-500", "trucks": []}]}])

    def test_overnight_reassignment_and_empty_hours(self):
        first, second = summarise(self.parents, [load("b", machine="EX2"), load()])
        self.assertEqual(first["machines"][0]["machine"], "EX1")
        self.assertEqual(second["machines"][0]["machine"], "EX2")
        self.assertEqual(second["slot"], "00:00-01:00")
        self.assertEqual(summarise(self.parents, [])[0]["machines"], [])
