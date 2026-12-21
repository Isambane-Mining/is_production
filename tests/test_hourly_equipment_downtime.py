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
        self.assertTrue(result["ADT1"]["blocked"])
        self.assertTrue(result["EX1"]["blocked"])
        self.assertTrue(result["EX2"]["blocked"])
        self.assertFalse(result["EX3"]["blocked"])
        self.assertNotIn("ADT2", result)
        self.assertFalse(result["ADT3"]["blocked"])
        self.assertNotIn("ADT4", result)
        self.assertTrue(result["ADT5"]["blocked"])
        self.assertEqual(read.call_args.kwargs["filters"]["location"], "Kriel Rehabilitation")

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
