# Copyright (c) 2025, Isambane Mining (Pty) Ltd and Contributors
# See license.txt
"""Bench tests for reading scanned diesel sheets.

    bench --site <site> run-tests --module is_production.production.doctype.diesel_receipt.test_diesel_receipt

Most of the logic is tested without a bench in tests/diesel_receipt/. These
tests check it works inside Frappe: file permissions, attachments, the
installed OCR packages, and this site's own records.

To try a real scan against this site's records:

    DIESEL_SHEET=/path/to/06567.pdf bench --site <site> run-tests \
        --module is_production.production.doctype.diesel_receipt.test_diesel_receipt --test test_real_scan
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from is_production.production.doctype.diesel_receipt import diesel_receipt
from is_production.production.doctype.diesel_receipt.diesel_receipt import scan_receipt

TESTS = Path(__file__).resolve().parents[4] / "tests" / "diesel_receipt"


def _attach(content: bytes, file_name: str):
	return frappe.get_doc({"doctype": "File", "file_name": file_name, "content": content, "is_private": 1}).insert(
		ignore_permissions=True
	)


class TestDieselReceipt(FrappeTestCase):
	def test_drawn_sheet_end_to_end(self):
		"""The OCR packages are installed and a sheet reads through the whitelisted method."""
		sys.path.insert(0, str(TESTS))
		import make_sheet

		file_doc = _attach(make_sheet.as_pdf(make_sheet.draw_sheet()), "test-diesel-sheet.pdf")
		try:
			out = scan_receipt(file_doc.file_url)
		finally:
			frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)

		fields = out["fields"]
		self.assertEqual(fields["diesel_receipt"]["value"], "06567")
		# Handwriting isn't read: those fields are typed from the crops.
		for key in ("bowser_plant_hours_km", "open_reading_ltrs", "close_reading_ltrs"):
			self.assertEqual(fields[key]["status"], "type")
		self.assertTrue(out["rows"][out["row"]]["closing"].startswith("data:image/jpeg;base64,"))
		# Site, bowser and operator depend on this site's records; they must come
		# back as a value or a clear warning, never an error.
		for key in ("location", "asset_name", "employee_name"):
			if key in fields:
				self.assertTrue(fields[key]["value"] or out["warnings"] or out["notes"], key)

	def test_unreadable_file_gives_a_clear_message(self):
		file_doc = _attach(b"not an image", "notes.txt")
		try:
			with self.assertRaises(frappe.ValidationError):
				scan_receipt(file_doc.file_url)
		finally:
			frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)

	def test_missing_ocr_packages_only_affect_scanning(self):
		with patch.object(diesel_receipt, "load_scan_packages", side_effect=ImportError("No module named 'cv2'")):
			file_doc = _attach(b"%PDF-1.4", "x.pdf")
			try:
				self.assertRaises(frappe.ValidationError, scan_receipt, file_doc.file_url)
			finally:
				frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)

	def test_real_scan(self):
		path = os.environ.get("DIESEL_SHEET")
		if not path:
			self.skipTest("Set DIESEL_SHEET to a scanned diesel sheet to try it against this site's records.")
		with open(path, "rb") as f:
			file_doc = _attach(f.read(), os.path.basename(path))
		try:
			out = scan_receipt(file_doc.file_url)
		finally:
			frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)
		out["crops"] = sorted(out["crops"])  # names only; the images are long
		out["rows"] = [sorted(r) for r in out["rows"]]
		out["row_images"] = len(out["row_images"])
		print("\n" + json.dumps(out, indent=1, default=str))
