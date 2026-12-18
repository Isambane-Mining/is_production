"""The Productivity report runs as a prepared (background) report.

Run with: python -m unittest tests.productivity.test_prepared
"""

import json
import sys
import types
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "is_production"
REPORT_JSON = APP_DIR / "production" / "report" / "productivity" / "productivity.json"


class TestProductivityPrepared(unittest.TestCase):
	def test_report_json_is_prepared(self):
		self.assertEqual(json.loads(REPORT_JSON.read_text())["prepared_report"], 1)

	def test_patch_is_registered(self):
		lines = (APP_DIR / "patches.txt").read_text().splitlines()
		self.assertIn("is_production.patches.make_productivity_prepared", lines)

	def test_patch_sets_existing_report(self):
		calls = []
		db = types.SimpleNamespace(exists=lambda *a: True, set_value=lambda *a: calls.append(a))
		sys.modules["frappe"] = types.SimpleNamespace(db=db)
		try:
			sys.modules.pop("is_production.patches.make_productivity_prepared", None)
			sys.path.insert(0, str(APP_DIR.parent))
			from is_production.patches import make_productivity_prepared

			make_productivity_prepared.execute()
		finally:
			sys.modules.pop("frappe", None)
		self.assertEqual(calls, [("Report", "Productivity", "prepared_report", 1)])


if __name__ == "__main__":
	unittest.main()
