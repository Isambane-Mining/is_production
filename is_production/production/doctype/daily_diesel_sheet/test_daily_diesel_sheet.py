# Copyright (c) 2025, Isambane Mining (Pty) Ltd and Contributors
# See license.txt
"""Bench tests for filling in a Daily Diesel Sheet from its scan.

	bench --site <site> run-tests --module is_production.production.doctype.daily_diesel_sheet.test_daily_diesel_sheet

Most of the logic is tested without a bench in tests/daily_diesel_sheet/. These
tests check it works inside Frappe: file permissions, attachments, the installed
OCR packages, and this site's own records.

To try a real scan against this site's records:

	DAILY_SHEET=/path/to/04668.pdf bench --site <site> run-tests \
		--module is_production.production.doctype.daily_diesel_sheet.test_daily_diesel_sheet --test test_real_scan
"""

import json
import os
import sys
from pathlib import Path

import frappe
from frappe.tests.utils import FrappeTestCase

from is_production.production.doctype.daily_diesel_sheet.daily_diesel_sheet import scan_daily_sheet

TESTS = Path(__file__).resolve().parents[4] / "tests" / "daily_diesel_sheet"


def _attach(content: bytes, file_name: str):
	return frappe.get_doc(
		{"doctype": "File", "file_name": file_name, "content": content, "is_private": 1}
	).insert(ignore_permissions=True)


def _scan(content: bytes, file_name: str) -> dict:
	file_doc = _attach(content, file_name)
	try:
		return scan_daily_sheet(file_doc.file_url)
	finally:
		frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)


class TestDailyDieselSheet(FrappeTestCase):
	def test_drawn_sheet_end_to_end(self):
		"""The OCR packages are installed and a sheet reads through the whitelisted method."""
		sys.path.insert(0, str(TESTS))
		import make_daily_sheet

		out = _scan(make_daily_sheet.as_pdf(make_daily_sheet.draw(rows=5)), "test-daily-diesel-sheet.pdf")
		self.assertEqual(len(out["rows"]), 5)
		self.assertIn(out["fields"]["daily_diesel_sheet_ref"]["value"], ("04206", "104206", "I 04206"))
		self.assertTrue(out["rows"][0]["closing"].startswith("data:image/jpeg;base64,"))
		# Site, bowser and operator depend on this site's records: a value, or a note saying why not.
		for key in ("location", "asset_name", "employee_name"):
			if key in out["fields"]:
				self.assertTrue(out["fields"][key]["value"] or out["warnings"] or out["notes"], key)

	def test_unreadable_file_gives_a_clear_message(self):
		with self.assertRaises(frappe.ValidationError):
			_scan(b"not an image", "notes.txt")

	def test_another_companys_layout_gives_a_clear_message(self):
		sys.path.insert(0, str(TESTS))
		import make_daily_sheet

		with self.assertRaises(frappe.ValidationError):
			_scan(make_daily_sheet.as_png(make_daily_sheet.draw_other_layout()), "other.png")

	def test_real_scan(self):
		path = os.environ.get("DAILY_SHEET")
		if not path:
			self.skipTest(
				"Set DAILY_SHEET to a scanned Daily Diesel Sheet to try it against this site's records."
			)
		with open(path, "rb") as f:
			out = _scan(f.read(), os.path.basename(path))
		out["crops"] = sorted(out["crops"])  # names only; the images are long
		out["rows"] = len(out["rows"])
		out["row_images"] = len(out["row_images"])
		print("\n" + json.dumps(out, indent=1, default=str))
