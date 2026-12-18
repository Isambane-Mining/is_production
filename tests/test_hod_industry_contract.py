"""Offline regression for Industry Engine sources crossing into HOD."""
import ast
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


REPORT = (
    Path(__file__).resolve().parents[1]
    / "is_production/production/report/hod_presentation/hod_presentation.py"
)
SITE = "Klipfontein"
DAY = "2026-12-13"
FORMULA = "Industry Formula"


class HodIndustrySourcesTest(unittest.TestCase):
    def run_snapshot(self, source_data, expectation):
        def total(rows, formula):
            self.assertEqual(formula, FORMULA)
            return {
                "availability_percent": .8 if rows else None,
                "use_of_availability_percent": .75 if rows else None,
                "utilisation_percent": .6 if rows else None,
                "total_hours": 9 if rows else 0,
                "effective_working_hours": 6 if rows else 0,
                "breakdown_hours": 1 if rows else 0,
                "planned_maintenance_hours": 0,
            }

        filters = SimpleNamespace(from_date=DAY, to_date=DAY)
        shifts = [{"is_atomic": True, "site": SITE, "asset_type": "ADT",
                   "fleet_number": "IS001", "shift_date": DAY}] if source_data[0] else []
        engine = SimpleNamespace(
            check_access=Mock(), validate_filters=Mock(return_value=filters),
            read_sources=Mock(return_value=source_data),
            build_rows=Mock(return_value=(shifts, [])),
            sources=SimpleNamespace(get_spare_swing_assets=lambda *_: []),
            filter_assets_by_scope=lambda *_: [],
            total_row=total,
        )
        snapshot = next(
            node for node in ast.parse(REPORT.read_text()).body
            if isinstance(node, ast.FunctionDef) and node.name == "_industry_snapshot"
        )
        namespace = {
            "request_cache": lambda f: f,
            "importlib": SimpleNamespace(import_module=lambda _: engine),
            "INDUSTRY": FORMULA, "AU_CATEGORIES": ("ADT",),
            "defaultdict": defaultdict, "_hod_gauge_excluded_machine_keys": lambda *_: set(),
        }
        exec(compile(ast.Module(body=[snapshot], type_ignores=[]), str(REPORT), "exec"), namespace)
        fleet, daily, count = namespace["_industry_snapshot"](
            "user@example.invalid", SITE, DAY, DAY, "All Machines", "All Assets"
        )
        engine.check_access.assert_called_once_with()
        engine.build_rows.assert_called_once_with(filters, *source_data)
        self.assertEqual(count, len(shifts))
        self.assertEqual(fleet["averages"]["including"]["util"], expectation)
        self.assertEqual(daily.get(("ADT", DAY), {}).get("util"), expectation)

    def test_current_engine_forwards_nonzero_configured_hours(self):
        self.run_snapshot(([object()], {}, {}, [], {(SITE, "Day", "weekday"): 9}), 75)

    def test_no_eligible_assets_preserves_empty_hod_result(self):
        self.run_snapshot(([], {}, {}, [], {}), None)

    def test_previous_four_value_engine_still_loads(self):
        self.run_snapshot(([object()], {}, {}, []), 75)


if __name__ == "__main__":
    unittest.main()
