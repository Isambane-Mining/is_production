import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch, Mock

from is_production.production.doctype.hourly_production import hourly_production as hourly


def event(asset, began, ended=None, kind="Breakdown"):
    return SimpleNamespace(asset_name=asset, breakdown_start_datetime=began,
        resolved_datetime=ended, open_closed="Closed" if ended else "Open", downtime_type=kind)


class TestHourlyEquipmentDowntime(unittest.TestCase):
    def test_resolution_boundary_and_open(self):
        rows = [
            event("ADT1", "2026-12-18 09:15:00"),
            event("EX1", "2026-12-18 09:20:00", "2026-12-18 10:15:00"),
            event("EX2", "2026-12-18 09:20:00", "2026-12-18 10:00:00"),
            event("EX3", "2026-12-18 08:20:00", "2026-12-18 09:59:00"),
            event("ADT2", "2026-12-18 08:00:00", "2026-12-18 09:00:00"),
            event("ADT3", "2026-12-18 09:30:00", kind="Planned Maintenance"),
            event("ADT4", "2026-12-18 10:00:00"),
            event("ADT5", "2026-12-18 08:00:00", kind="Planned Maintenance"),
        ]
        keys = [(r.asset_name, None) for r in rows]
        with patch.object(hourly.frappe, "get_all", return_value=rows) as read:
            result = hourly._truck_downtime("Kriel Rehabilitation", "2026-12-18", "09:00-10:00", keys,
                now=datetime(2026,12,18,12))
        self.assertEqual(result["ADT1"], {"seconds": 2700, "blocked": False})
        self.assertEqual(result["EX1"], {"seconds": 2400, "blocked": False})
        self.assertEqual(result["EX2"], {"seconds": 2400, "blocked": False})
        self.assertFalse(result["EX3"]["blocked"])
        self.assertNotIn("ADT2", result)
        self.assertFalse(result["ADT3"]["blocked"])
        self.assertNotIn("ADT4", result)
        self.assertTrue(result["ADT5"]["blocked"])
        self.assertEqual(read.call_args.kwargs["filters"]["location"], "Kriel Rehabilitation")

    def test_cross_hour_breakdown_and_one_available_minute(self):
        rows = [
            event("EX016", "2026-12-21 10:20:00", "2026-12-21 11:03:00"),
            event("ADT1", "2026-12-21 10:01:00"),
            event("FULL", "2026-12-21 10:00:00"),
            event("UNION", "2026-12-21 09:50:00", "2026-12-21 10:40:00"),
            event("UNION", "2026-12-21 10:30:00", "2026-12-21 11:05:00", "Planned Maintenance"),
        ]
        keys = [(r.asset_name, None) for r in rows]
        with patch.object(hourly.frappe, "get_all", return_value=rows):
            def check(slot, now=datetime(2026, 12, 21, 12)):
                return hourly._truck_downtime("Uitgevallen", "2026-12-21", slot, keys, now=now)

            first = check("10:00-11:00")
            self.assertEqual(first["EX016"], {"seconds": 2400, "blocked": False})
            self.assertEqual(first["ADT1"], {"seconds": 3540, "blocked": False})
            self.assertEqual(first["FULL"], {"seconds": 3600, "blocked": True})
            self.assertEqual(first["UNION"], {"seconds": 3600, "blocked": True})
            second = check("11:00-12:00")
            self.assertEqual(second["EX016"], {"seconds": 180, "blocked": False})
            self.assertTrue(second["ADT1"]["blocked"])
            live = check("10:00-11:00", now=datetime(2026, 12, 21, 10, 15))
            self.assertEqual(live["ADT1"], {"seconds": 840, "blocked": False})
            self.assertEqual(live["FULL"], {"seconds": 900, "blocked": True})

    def test_partial_open_breakdown_warns_but_leaves_loads_editable(self):
        rows = [
            event("ADT1", "2026-12-21 10:05:00"),
            event("ADT2", "2026-12-21 09:00:00", "2026-12-21 10:55:00"),
            event("EX1", "2026-12-21 10:05:00"),
            event("PM", "2026-12-21 10:05:00", kind="Planned Maintenance"),
        ]
        for row in rows:
            row.name = row.asset_name
        with (patch.object(hourly.frappe, "get_all", return_value=rows),
              patch.object(hourly.frappe, "has_permission", return_value=False)):
            status = hourly._truck_downtime(
                "Uitgevallen", "2026-12-21", "10:00-11:00",
                [(row.asset_name, None) for row in rows], now=datetime(2026, 12, 21, 11), include_details=True,
            )
        for asset in ("ADT1", "EX1"):
            self.assertFalse(status[asset]["blocked"])
            self.assertTrue(status[asset].get("current_breakdown", False))
        self.assertFalse(status["ADT2"]["blocked"])
        self.assertFalse(status["ADT2"].get("current_breakdown", False))
        self.assertTrue(status["ADT2"]["had_breakdown"])
        self.assertFalse(status["PM"].get("current_breakdown", False))

    def test_save_validation_accepts_partial_downtime_for_either_machine(self):
        load = SimpleNamespace(name="row", idx=1, asset_name_truck="ADT1", truck_plant_no="ADT1",
            asset_name_shoval="EX016", excavator_plant_no="EX016", loads=4)
        doc = Mock(location="Uitgevallen", prod_date="2026-12-21", hour_slot="10:00-11:00", truck_loads=[load])
        doc.get_doc_before_save.return_value = None
        rows = [
            event("EX016", "2026-12-21 10:20:00", "2026-12-21 11:03:00"),
            event("ADT1", "2026-12-21 10:01:00"),
        ]
        with (patch.object(hourly.frappe, "get_all", return_value=rows),
              patch.object(hourly, "now_datetime", return_value=datetime(2026, 12, 21, 12)),
              patch.object(hourly.frappe, "throw") as reject):
            hourly.HourlyProduction.validate_truck_downtime_loads(doc)
            doc.get_doc_before_save.return_value = SimpleNamespace(
                location=doc.location, prod_date=doc.prod_date, hour_slot=doc.hour_slot,
                truck_loads=[SimpleNamespace(**{**vars(load), "loads": 3})],
            )
            hourly.HourlyProduction.validate_truck_downtime_loads(doc)
        reject.assert_not_called()

    def test_summary_is_permission_filtered_without_changing_downtime(self):
        opened = event("EX016", "2026-12-21 10:20:00")
        hidden = event("EX016", "2026-12-21 09:55:00", "2026-12-21 10:10:00")
        opened.name, hidden.name = "permitted", "restricted"
        fields = dict(
            name=opened.name, downtime_type="Breakdown", failure_classification="Cooling System",
            breakdown_start_datetime=opened.breakdown_start_datetime, resolved_datetime=None, open_closed="Open",
        )
        with (patch.object(hourly.frappe, "get_all", return_value=[opened, hidden]),
              patch.object(hourly.frappe, "has_permission", return_value=True),
              patch.object(hourly.frappe, "get_list", return_value=[hourly.frappe._dict(fields)]) as allowed):
            result = hourly._truck_downtime("Uitgevallen", "2026-12-21", "10:00-11:00",
                [("EX016", None)], now=datetime(2026, 12, 21, 12), include_details=True)
        self.assertEqual(set(allowed.call_args.kwargs["filters"]["name"][1]), {"permitted", "restricted"})
        self.assertEqual(result["EX016"], {"seconds": 3000, "blocked": False, "had_breakdown": True, "current_breakdown": True, "details": [{
            "type": "Breakdown", "classification": "Cooling System",
            "start": "2026-12-21 10:20:00", "end": None,
        }]})

    def test_card_permission_denial_does_not_disable_capture(self):
        row = event("EX016", "2026-12-21 10:20:00", "2026-12-21 11:03:00")
        row.name = "private-record"
        with (patch.object(hourly.frappe, "get_all", return_value=[row]),
              patch.object(hourly.frappe, "has_permission", return_value=True),
              patch.object(hourly.frappe, "get_list", side_effect=hourly.frappe.PermissionError)):
            result = hourly._truck_downtime("Uitgevallen", "2026-12-21", "10:00-11:00",
                [("EX016", None)], now=datetime(2026, 12, 21, 12), include_details=True)
        self.assertEqual(result["EX016"], {"seconds": 2400, "blocked": False, "had_breakdown": True, "current_breakdown": False})

    def validate(self, old=None, *, blocked="EX1"):
        self.doc = Mock(location="Kriel Rehabilitation", prod_date="2026-12-18", hour_slot="09:00-10:00")
        self.doc.truck_loads = [SimpleNamespace(name="row", idx=1, asset_name_truck="ADT1", truck_plant_no="ADT1",
            asset_name_shoval="EX1", excavator_plant_no="EX1", loads=4)]
        self.doc.get_doc_before_save.return_value = (
            SimpleNamespace(location=self.doc.location, prod_date=self.doc.prod_date, hour_slot=self.doc.hour_slot,
                truck_loads=[SimpleNamespace(name="row", asset_name_truck="ADT1", asset_name_shoval=old, loads=4)]) if old else None
        )
        with (patch.object(hourly, "_truck_downtime", return_value={blocked: {"blocked": True}}) as status,
            patch.object(hourly.frappe, "throw", side_effect=lambda message, **kwargs: self.errors.append(message))):
            hourly.HourlyProduction.validate_truck_downtime_loads(self.doc)
            return status

    def setUp(self):
        self.errors = []
        self.enterContext(patch.object(hourly, "_", side_effect=lambda message: message))

    def test_breakdown_excavator_rejects_new_loads(self):
        status = self.validate()
        self.assertIn(("EX1", "EX1"), status.call_args.args[-1])
        self.assertEqual(self.errors, ["EX1 was down during this hour. Remove its loads or check the breakdown record."])

    def test_breakdown_adt_rejects_new_loads(self):
        self.validate(blocked="ADT1")
        self.assertEqual(self.errors, ["ADT1 was down during this hour. Remove its loads or check the breakdown record."])

    def test_reassignment_with_same_positive_loads_is_checked(self):
        status = self.validate(old="EX2")
        status.assert_called_once()
        self.assertEqual(len(self.errors), 1)

    def test_unchanged_historical_loads_are_preserved(self):
        status = self.validate(old="EX1")
        status.assert_not_called()
        self.assertEqual(self.errors, [])
