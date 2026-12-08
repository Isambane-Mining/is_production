"""Tests for reading scanned diesel sheets into Diesel Receipts.

Run without a bench:  python -m unittest discover -s tests/diesel_receipt

READ_06567 is exactly what sheet_reader reads off the real scan of sheet
I 06567 (kept out of this public repo). Some of it is wrong in the ways
handwriting goes wrong: the opening reading (29699417 read as 29699647, with
low confidence), "Received by" (2742 read as 8742), the letters of the
fleet number, and the date. CAPTURED_06567 is what a clerk captured for that
sheet; the point of the tests is that the form lands close to it and flags
what it got wrong.

To also run the reader on the real scan:
    DIESEL_SHEET_06567=/path/to/06567.pdf python -m unittest discover -s tests/diesel_receipt
"""

import copy
import importlib
import os
import sys
import types
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from is_production.production.doctype.diesel_receipt import receipt_scan as rs  # noqa: E402

TODAY = date(2026, 12, 8)

READ_06567 = {
	"receipt_number": "106567",
	"site": None,
	"shift": None,
	"date": None,
	"rows": [
		{
			"equipment": None,
			"fleet_no": "562126",
			"hours_km": "6193",
			"opening": "29699647",
			"closing": "29708844",
			"total_litres": "9427.8",
			"time": "16H39",
			"received_by": "8742",
			"issued_by": "2742",
		}
	],
	"sheet_total": None,
	"unclear": ["rows[0].fleet_no", "rows[0].opening", "rows[0].issued_by"],
	"confidence": {"rows[0].opening": 0.49, "rows[0].closing": 1.0, "rows[0].total_litres": 1.0},
	"more_rows": False,
}

CAPTURED_06567 = {
	"location": "Klipfontein",
	"asset_name": "IS0126",
	"diesel_receipt_tank": "Klipfontein-KLP Main Tank",
	"date_time_diesel_receipt": "2026-11-26 16:46:47",
	"bowser_plant_hours_km": 6193,
	"open_reading_ltrs": 29699417.0,
	"close_reading_ltrs": 29708844.0,
	"employee_name": "2742",
	"diesel_receipt": "06567",
}


def read(**row_changes):
	s = copy.deepcopy(READ_06567)
	s["rows"][0].update(row_changes)
	return s


class ParsingTests(unittest.TestCase):
	def test_numbers(self):
		cases = {
			"29699417": 29699417.0,
			"29 699 417": 29699417.0,
			"-29699417": 29699417.0,
			"9427.8": 9427.8,
			"9427,8": 9427.8,
			"9,427.8": 9427.8,
			"": None,
			None: None,
			"1.2.3": None,
		}
		for text, expected in cases.items():
			with self.subTest(text=text):
				self.assertEqual(rs.parse_number(text), expected)

	def test_receipt_number(self):
		self.assertEqual(rs.parse_receipt_number("106567"), ("06567", None))  # printed 'I' read as '1'
		self.assertEqual(rs.parse_receipt_number("I 06567"), ("06567", None))
		self.assertEqual(rs.parse_receipt_number("6567"), ("06567", None))
		value, warning = rs.parse_receipt_number("9906567")
		self.assertEqual(value, "06567")
		self.assertIn("last 5 digits", warning)
		self.assertEqual(rs.parse_receipt_number(None), (None, None))

	def test_dates_are_day_first(self):
		for text in ("26/11/2026", "26-11-2026", "26.11.2026", "26/11/26", "2026-11-26"):
			with self.subTest(text=text):
				self.assertEqual(rs.parse_date(text), date(2026, 11, 26))
		self.assertEqual(rs.parse_date("03/04/2026"), date(2026, 4, 3))
		self.assertIsNone(rs.parse_date("yesterday"))

	def test_times(self):
		for text in ("16H39", "16h39", "16:39", "1639", "16.39"):
			with self.subTest(text=text):
				self.assertEqual(rs.parse_time(text), (16, 39))
		self.assertIsNone(rs.parse_time("25H00"))


class NormaliseTests(unittest.TestCase):
	def test_sheet_06567(self):
		result = rs.normalise(READ_06567, TODAY)
		f = result.fields
		self.assertEqual(f["diesel_receipt"].value, "06567")
		self.assertEqual(f["bowser_plant_hours_km"].value, 6193)
		self.assertEqual(f["close_reading_ltrs"].value, 29708844)
		# Opening was unclear and doesn't add up: worked out from closing - total, 0.8 L from the truth.
		self.assertEqual(f["open_reading_ltrs"].value, 29699416.2)
		self.assertEqual(f["open_reading_ltrs"].status, "check")
		self.assertLess(abs(f["open_reading_ltrs"].value - CAPTURED_06567["open_reading_ltrs"]), 1)
		self.assertTrue(any("worked out as closing - total = 29699416.2" in n for n in result.notes))
		self.assertFalse(any("e+" in m for m in result.notes + result.warnings), "no scientific notation for clerks")
		# Date unreadable: left for the clerk, with the time mentioned.
		self.assertEqual(f["date_time_diesel_receipt"].status, "missing")
		self.assertTrue(any("16:39" in w for w in result.warnings))

	def test_doubtful_closing_is_worked_out(self):
		s = read(closing="29708344")
		s["unclear"] = ["rows[0].closing"]
		f = rs.normalise(s, TODAY).fields
		self.assertEqual(f["close_reading_ltrs"].value, round(29699647 + 9427.8, 1))
		self.assertEqual(f["close_reading_ltrs"].status, "check")

	def test_misread_without_a_doubtful_suspect_flags_both(self):
		s = read(opening="29699417", closing="29708344")
		s["unclear"] = []
		result = rs.normalise(s, TODAY)
		self.assertEqual(result.fields["open_reading_ltrs"].status, "check")
		self.assertEqual(result.fields["close_reading_ltrs"].status, "check")
		self.assertIn("out by 500", result.warnings[-1])

	def test_readings_that_add_up_are_trusted(self):
		s = read(opening="29699417")
		s["unclear"] = []
		result = rs.normalise(s, TODAY)
		self.assertEqual(result.fields["open_reading_ltrs"].status, "ok")
		self.assertTrue(any("within 1 L" in n for n in result.notes))

	def test_unreadable_opening_is_worked_out(self):
		f = rs.normalise(read(opening=None), TODAY).fields
		self.assertEqual(f["open_reading_ltrs"].value, 29699416.2)

	def test_closing_below_opening(self):
		s = read(opening="29708844", closing="29699417")
		s["unclear"] = []
		self.assertIn("lower than opening", rs.normalise(s, TODAY).warnings[-1])

	def test_readable_date(self):
		s = copy.deepcopy(READ_06567)
		s["date"] = "26/11/2026"
		field = rs.normalise(s, TODAY).fields["date_time_diesel_receipt"]
		self.assertEqual((field.value, field.status), ("2026-11-26 16:39:00", "ok"))

	def test_more_rows_and_empty_rows(self):
		s = copy.deepcopy(READ_06567)
		s["more_rows"] = True
		self.assertTrue(any("more than one" in w for w in rs.normalise(s, TODAY).warnings))
		empty = rs.normalise({"rows": [{}], "unclear": []}, TODAY)
		self.assertTrue(any("Nothing could be read" in w for w in empty.warnings))


class MatchingTests(unittest.TestCase):
	BOWSERS = [("IS0126", "IS0126"), ("IS0127", "IS0127"), ("IS0026", "IS0026"), ("ISB031", "ISB031")]

	def test_fleet_number_from_digits(self):
		m = rs.match_fleet_number("562126", self.BOWSERS)  # letters read as junk digits
		self.assertEqual((m.name, m.method), ("IS0126", "suffix"))

	def test_fleet_number_prefers_longest_ending(self):
		self.assertEqual(rs.match_fleet_number("5026", self.BOWSERS).name, "IS0026")
		self.assertEqual(rs.match_fleet_number("9031", self.BOWSERS).name, "ISB031")

	def test_two_digit_ending_is_not_confident(self):
		m = rs.match_fleet_number("31", self.BOWSERS)
		self.assertEqual((m.name, m.method), ("ISB031", "short_suffix"))

	def test_fleet_number_no_match(self):
		self.assertIsNone(rs.match_fleet_number("999", self.BOWSERS).name)
		self.assertIsNone(rs.match_fleet_number("", self.BOWSERS).name)

	def test_employee_numbers_need_an_exact_match(self):
		employees = [("2741",), ("2742",), ("2743",)]
		self.assertEqual(rs.match_record("2742", employees, loose=False).name, "2742")
		self.assertIsNone(rs.match_record("8742", employees, loose=False).name)
		self.assertIsNone(rs.match_record("274", employees, loose=False).name)

	def test_one_digit_away(self):
		self.assertEqual(rs.one_digit_away("8742", ["2742", "2743", "1234"]), ["2742"])
		self.assertEqual(rs.one_digit_away("2740", ["2742", "2743"]), ["2742", "2743"])
		self.assertEqual(rs.one_digit_away("87421", ["2742"]), [])

	def test_site_initials(self):
		sites = [("Klipfontein East", "Klipfontein East"), ("Gwab", "Gwab")]
		self.assertEqual(rs.match_record("K/E", sites, allow_initials=True).name, "Klipfontein East")
		self.assertIsNone(rs.match_record("K/E", sites).name)


# ---------------------------------------------------------------------------
# diesel_receipt.py against a stand-in for frappe, seeded with the records
# behind the receipt captured for sheet 06567.
# ---------------------------------------------------------------------------


class Row(dict):
	__getattr__ = dict.get


def install_fake_frappe(db):
	frappe = types.ModuleType("frappe")
	frappe._ = lambda s: s
	frappe.whitelist = lambda *a, **k: (lambda fn: fn)
	frappe.session = types.SimpleNamespace(user="clerk@example.com")

	def matches(row, filters):
		for key, cond in (filters or {}).items():
			if isinstance(cond, list):
				op, val = cond
				if op == "!=" and row.get(key) == val:
					return False
				if op == "in" and row.get(key) not in val:
					return False
			elif row.get(key) != cond:
				return False
		return True

	def get_all(doctype, filters=None, fields=None, pluck=None, order_by=None, limit=None, **_):
		rows = [r for r in db.get(doctype, []) if matches(r, filters)]
		if order_by and order_by.endswith("desc"):
			rows = list(reversed(rows))  # rows are stored oldest first
		rows = rows[:limit] if limit else rows
		if pluck:
			return [r.get(pluck) for r in rows]
		return [Row({f: r.get(f) for f in (fields or ["name"])}) for r in rows]

	class PermissionError(Exception):
		pass

	def get_list(doctype, **kwargs):
		if doctype in db.get("_no_access", []):
			raise PermissionError(doctype)
		return get_all(doctype, **kwargs)

	frappe.PermissionError = PermissionError
	frappe.clear_messages = lambda: None
	frappe.get_list = get_list
	frappe.get_all = get_all
	frappe.get_meta = lambda doctype: types.SimpleNamespace(has_field=lambda f: f == "employee_number")

	model = types.ModuleType("frappe.model")
	document = types.ModuleType("frappe.model.document")
	document.Document = object
	utils = types.ModuleType("frappe.utils")
	utils.getdate = lambda *a: TODAY
	sys.modules.update({"frappe": frappe, "frappe.model": model, "frappe.model.document": document, "frappe.utils": utils})

	# Fresh import each time so the module binds to this test's fake frappe.
	name = "is_production.production.doctype.diesel_receipt.diesel_receipt"
	sys.modules.pop(name, None)
	return importlib.import_module(name)


DB = {
	"Asset": [
		{"name": "IS0126", "asset_name": "IS0126", "location": "Klipfontein", "asset_category": "Diesel Bowsers", "docstatus": 1},
		{"name": "IS0127", "asset_name": "IS0127", "location": "Gwab", "asset_category": "Diesel Bowsers", "docstatus": 1},
		{"name": "ADT126", "asset_name": "ADT126", "location": "Klipfontein", "asset_category": "ADT", "docstatus": 1},
	],
	"Location": [{"name": "Klipfontein", "location_name": "Klipfontein"}, {"name": "Gwab", "location_name": "Gwab"}],
	"Diesel Site Tank Setup": [
		{"name": "Klipfontein-KLP Main Tank", "location": "Klipfontein", "docstatus": 1},
		{"name": "Gwab-Main", "location": "Gwab", "docstatus": 1},
		{"name": "Gwab-Second", "location": "Gwab", "docstatus": 1},
	],
	"Employee": [
		{"name": "2741", "employee_name": "Operator A", "employee_number": "2741", "status": "Active"},
		{"name": "2742", "employee_name": "Operator B", "employee_number": "2742", "status": "Active"},
		{"name": "2743", "employee_name": "Operator C", "employee_number": "2743", "status": "Active"},
	],
	# Earlier receipts: who operates where, and how long readings are.
	"Diesel Receipt": [
		{"name": "Klipfontein-2026-11-20 08:00:00", "diesel_receipt": "06500", "location": "Klipfontein", "employee_name": "2742",
		 "close_reading_ltrs": 29690000.0, "docstatus": 1, "owner": "clerk@example.com"},
		{"name": "Gwab-2026-11-21 08:00:00", "diesel_receipt": "06510", "location": "Gwab", "employee_name": "2743",
		 "close_reading_ltrs": 10500000.0, "docstatus": 1, "owner": "clerk@example.com"},
	],
}


class FrappeGlueTests(unittest.TestCase):
	def setUp(self):
		self.saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.model", "frappe.model.document", "frappe.utils")}
		self.db = copy.deepcopy(DB)
		self.module = install_fake_frappe(self.db)

	def tearDown(self):
		for key, mod in self.saved.items():
			if mod is None:
				sys.modules.pop(key, None)
			else:
				sys.modules[key] = mod

	def suggest(self, s=READ_06567, docname=None):
		return self.module.build_suggestions(copy.deepcopy(s), docname)

	def test_sheet_06567_lands_close_to_what_was_captured(self):
		out = self.suggest()
		f = {k: (v["value"], v["status"]) for k, v in out["fields"].items()}
		self.assertEqual(f["location"], ("Klipfontein", "ok"))
		self.assertEqual(f["asset_name"], ("IS0126", "ok"))
		self.assertEqual(f["diesel_receipt_tank"], ("Klipfontein-KLP Main Tank", "ok"))
		self.assertEqual(f["bowser_plant_hours_km"], (6193, "ok"))
		self.assertEqual(f["close_reading_ltrs"], (29708844.0, "ok"))
		self.assertEqual(f["diesel_receipt"], ("06567", "ok"))
		# Wrong or unreadable on the sheet: filled in close, or left blank, and flagged.
		self.assertEqual(f["open_reading_ltrs"], (29699416.2, "check"))
		self.assertEqual(f["employee_name"], ("2742", "check"))
		self.assertEqual(f["date_time_diesel_receipt"][1], "missing")

		right = [k for k, v in CAPTURED_06567.items() if f[k][0] == v]
		close = [k for k in ("open_reading_ltrs",) if abs(f[k][0] - CAPTURED_06567[k]) < 1]
		self.assertEqual(len(right) + len(close), 8, "8 of 9 fields right or within 1 L; only the date is left to type")

	def test_operator_one_digit_from_a_known_operator(self):
		out = self.suggest(read(received_by="8742", issued_by=None))
		self.assertEqual((out["fields"]["employee_name"]["value"], out["fields"]["employee_name"]["status"]), ("2742", "check"))
		self.assertTrue(any("one digit away" in n for n in out["notes"]))

	def test_operator_who_never_did_a_receipt_is_flagged(self):
		out = self.suggest(read(received_by="2741", issued_by=None))
		self.assertEqual(out["fields"]["employee_name"]["status"], "check")
		self.assertTrue(any("not done a diesel receipt before" in n for n in out["notes"]))

	def test_known_operator_read_clearly_is_ok(self):
		out = self.suggest(read(received_by="2742"))
		self.assertEqual(out["fields"]["employee_name"]["status"], "ok")

	def test_unmatched_operator(self):
		out = self.suggest(read(received_by="9999", issued_by="9998"))
		self.assertEqual(out["fields"]["employee_name"]["status"], "missing")

	def test_site_falls_back_to_clerks_last_receipt(self):
		self.db["Diesel Receipt"].append(dict(self.db["Diesel Receipt"][1], name="latest", diesel_receipt="06520"))
		out = self.suggest(read(fleet_no="999"))  # no such bowser
		self.assertEqual(out["fields"]["location"]["value"], "Gwab")
		self.assertEqual(out["fields"]["location"]["status"], "check")

	def test_site_with_several_tanks_leaves_tank_blank(self):
		out = self.suggest(read(fleet_no="127"))
		self.assertEqual(out["fields"]["location"]["value"], "Gwab")
		self.assertIsNone(out["fields"]["diesel_receipt_tank"]["value"])

	def test_only_bowsers_are_matched(self):
		self.assertEqual(self.suggest(read(fleet_no="ADT126"))["fields"]["asset_name"]["value"], "IS0126")  # by number, among bowsers

	def test_duplicate_bowser_records_settled_by_past_receipts(self):
		# On the live site three assets end in 126 (IS0126 KLP, ISO126, IS0126).
		for name in ("IS0126 KLP", "ISO126"):
			self.db["Asset"].append({"name": name, "asset_name": name, "location": "Klipfontein", "asset_category": "Diesel Bowsers", "docstatus": 1})
		self.db["Diesel Receipt"][0]["asset_name"] = "IS0126"
		out = self.suggest()
		self.assertEqual((out["fields"]["asset_name"]["value"], out["fields"]["asset_name"]["status"]), ("IS0126", "ok"))
		self.assertEqual(out["fields"]["location"]["value"], "Klipfontein")
		self.assertTrue(any("used on past receipts" in n for n in out["notes"]))

	def test_duplicate_bowser_records_without_history_stay_blank(self):
		self.db["Asset"].append({"name": "ISO126", "asset_name": "ISO126", "location": "Klipfontein", "asset_category": "Diesel Bowsers", "docstatus": 1})
		out = self.suggest()
		self.assertIsNone(out["fields"]["asset_name"]["value"])
		self.assertTrue(any("could be any of" in w for w in out["warnings"]))

	def test_no_access_to_employees_still_fills_the_rest(self):
		self.db["_no_access"] = ["Employee"]
		out = self.suggest()
		self.assertIsNone(out["fields"]["employee_name"]["value"])
		self.assertEqual(out["fields"]["asset_name"]["value"], "IS0126")
		self.assertTrue(any("access to Employee" in w for w in out["warnings"]))

	def test_duplicate_receipt_number(self):
		self.db["Diesel Receipt"].append({"name": "Klipfontein-2026-11-26 16:46:47", "diesel_receipt": "06567", "docstatus": 1})
		self.assertTrue(any("already been captured" in w for w in self.suggest()["warnings"]))
		again = self.suggest(docname="Klipfontein-2026-11-26 16:46:47")
		self.assertFalse(any("already been captured" in w for w in again["warnings"]))

	def test_hints_from_recent_receipts(self):
		self.assertEqual(self.module.reading_hints(), {"reading_digits": 8, "employee_digits": 4})


# ---------------------------------------------------------------------------
# The image reader, on a drawn test sheet (and the real scan if available)
# ---------------------------------------------------------------------------


def _reader_available():
	try:
		import cv2  # noqa: F401
		import pytesseract

		pytesseract.get_tesseract_version()
		return True
	except Exception:
		return False


@unittest.skipUnless(_reader_available(), "needs opencv, pytesseract and the tesseract-ocr package")
class SheetReaderTests(unittest.TestCase):
	HINTS = {"reading_digits": 8, "employee_digits": 4}

	@classmethod
	def setUpClass(cls):
		import cv2

		import make_sheet

		from is_production.production.doctype.diesel_receipt import sheet_reader

		cls.cv2, cls.make, cls.sr = cv2, make_sheet, sheet_reader

	def check_values(self, out):
		row = out["rows"][0]
		self.assertEqual(out["receipt_number"], "106567")
		self.assertEqual(out["date"], "26/11/2026")
		expected = dict(zip(self.sr.DIGIT_COLUMNS, ["126", "6193", "29699417", "29708844", "9427.8", "16H39", "2742", "2742"]))
		self.assertEqual({k: row[k] for k in expected}, expected)

	def test_pdf_turned_like_the_scanner(self):
		self.check_values(self.sr.read_sheet(self.make.as_pdf(self.make.draw_sheet()), "sheet.pdf", self.HINTS))

	def test_any_orientation(self):
		for turn in (None, self.cv2.ROTATE_90_CLOCKWISE, self.cv2.ROTATE_180):
			with self.subTest(turn=turn):
				self.check_values(self.sr.read_sheet(self.make.as_png(self.make.draw_sheet(rotate=turn)), "sheet.png", self.HINTS))

	def test_wrong_digit_count_hint_is_overruled_by_the_total(self):
		# Live site: recent receipts have 6-digit meters, this sheet has 8.
		for hint in (6, 7, None):
			with self.subTest(hint=hint):
				out = self.sr.read_sheet(self.make.as_pdf(self.make.draw_sheet()), "sheet.pdf", {"reading_digits": hint, "employee_digits": 4})
				self.assertEqual((out["rows"][0]["opening"], out["rows"][0]["closing"]), ("29699417", "29708844"))

	def test_slightly_tilted_photo(self):
		page = self.make.draw_sheet()
		h, w = page.shape[:2]
		m = self.cv2.getRotationMatrix2D((w / 2, h / 2), 3, 1.0)
		tilted = self.cv2.warpAffine(page, m, (w, h), borderValue=(255, 255, 255))
		out = self.sr.read_sheet(self.make.as_png(tilted), "photo.png", self.HINTS)
		self.assertEqual(out["rows"][0]["closing"], "29708844")

	def test_second_row_is_noticed(self):
		second = ["", "127", "6200", "29708844", "29710000", "1156", "17H05", "2743", "2743"]
		out = self.sr.read_sheet(self.make.as_png(self.make.draw_sheet(second_row=second)), "sheet.png", self.HINTS)
		self.assertTrue(out["more_rows"])

	def test_not_a_diesel_sheet(self):
		with self.assertRaises(self.sr.SheetError):
			self.sr.read_sheet(self.make.as_png(self.make.draw_sheet()[:300]), "scrap.png")
		with self.assertRaises(self.sr.SheetError):
			self.sr.read_sheet(b"", "empty.png")
		with self.assertRaises(self.sr.SheetError):
			self.sr.read_sheet(b"not an image", "notes.txt")

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_06567"), "set DIESEL_SHEET_06567 to the real scan's path")
	def test_real_sheet_06567(self):
		with open(os.environ["DIESEL_SHEET_06567"], "rb") as f:
			content = f.read()
		for hints in (self.HINTS, {"reading_digits": 6, "employee_digits": 4}):  # 6: what the live site suggested
			out = self.sr.read_sheet(content, "06567.pdf", hints)
			for key in ("receipt_number", "rows", "unclear"):
				self.assertEqual(out[key], READ_06567[key], (key, hints))


if __name__ == "__main__":
	unittest.main()
