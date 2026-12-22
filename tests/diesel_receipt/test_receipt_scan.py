"""Tests for suggesting Diesel Receipt values from a scanned diesel sheet.

Run without a bench:  python -m unittest discover -s tests/diesel_receipt

Handwriting isn't read. The scan gives the printed receipt number and crops of
the handwritten cells; history gives the rest. HISTORY below is shaped like
the live site's: receipt books belong to sites (065xx Klipfontein, 046xx
Gwab), Gwab has two bowsers and two tanks, and some receipt numbers hold junk.

To also run the reader on the real scans (kept out of this public repo):
    DIESEL_SHEET_06567=/path/06567.pdf DIESEL_SHEET_04669=/path/04669.pdf \\
    DIESEL_SHEET_06339=/path/06339.pdf DIESEL_TICKET_38=/path/ticket-38.pdf \\
    DIESEL_SHEET_04663=/path/04663.pdf DIESEL_SHEET_04203=/path/04203.pdf \\
    DIESEL_SHEET_05293=/path/05293.pdf DIESEL_CONTROL_14088=/path/14088.pdf \\
        python -m unittest discover -s tests/diesel_receipt
"""

import base64
import copy
import importlib
import os
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

def receipt(number, site, bowser, tank, operator, when, name=None, owner="clerk@example.com"):
	return {
		"name": name or f"{site}-{when}", "diesel_receipt": number, "location": site, "asset_name": bowser,
		"diesel_receipt_tank": tank, "employee_name": operator, "date_time_diesel_receipt": datetime.fromisoformat(when),
		"docstatus": 1, "owner": owner,
	}


# Oldest first; receipt_history() returns newest first.
HISTORY = [
	receipt("92801", "M15", "M15 M TANK", "M15-Main", "2743", "2026-11-01 08:00:00"),
	receipt("08:15", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-02 08:00:00"),  # junk number
	receipt("04610", "Gwab", "IS0126 KLP", "Gwab-South Diesel Bay", "2771", "2026-11-10 08:00:00"),
	receipt("06540", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-12 08:00:00"),
	receipt("06551", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-16 08:00:00"),
	receipt("06560", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-20 08:00:00"),
	receipt("06575", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2741", "2026-11-30 08:00:00"),
	receipt("04640", "Gwab", "IS0127", "Gwab-North Diesel Bay", "2771", "2026-11-25 08:00:00"),
	receipt("04655", "Gwab", "IS0127", "Gwab-North Diesel Bay", "2771", "2026-11-28 08:00:00"),
	receipt("04660", "Gwab", "IS0127", "Gwab-North Diesel Bay", "2771", "2026-12-01 08:00:00"),
	receipt("04675", "Gwab", "IS0127", "Gwab-North Diesel Bay", "2743", "2026-12-08 08:00:00"),
	# Delivery tickets keep their own short numbers; these are Uitgevallen's.
	receipt("30", "Uitgevallen", "UIT Main Tank", "Uitgevallen-UITGEVALLEN MAIN TANK", "2416", "2026-11-20 08:00:00"),
	receipt("35", "Uitgevallen", "UIT Main Tank", "Uitgevallen-UITGEVALLEN MAIN TANK", "2416", "2026-11-27 08:00:00"),
	receipt("41", "Uitgevallen", "UIT Main Tank", "Uitgevallen-UITGEVALLEN MAIN TANK", "2416", "2026-12-06 08:00:00"),
]


def newest_first(history=HISTORY):
	return sorted(history, key=lambda r: r["date_time_diesel_receipt"], reverse=True)


class ReceiptNumberTests(unittest.TestCase):
	def test_parse(self):
		self.assertEqual(rs.parse_receipt_number("106567"), ("06567", None))  # printed 'I' read as '1'
		self.assertEqual(rs.parse_receipt_number("I 06567"), ("06567", None))
		self.assertEqual(rs.parse_receipt_number("6567"), ("06567", None))
		value, warning = rs.parse_receipt_number("9906567")
		self.assertEqual(value, "06567")
		self.assertIn("last 5 digits", warning)
		self.assertEqual(rs.parse_receipt_number(None), (None, None))

	def test_site_from_neighbouring_receipts(self):
		h = newest_first()
		self.assertEqual(rs.site_by_receipt_number("06567", h), ("Klipfontein", True))
		self.assertEqual(rs.site_by_receipt_number("04669", h), ("Gwab", True))
		self.assertEqual(rs.site_by_receipt_number("55555", h), (None, False))  # no book nearby
		self.assertEqual(rs.site_by_receipt_number(None, h), (None, False))

	def test_mixed_books_are_not_sure(self):
		extra = [receipt(n, "Gwab", "IS0127", "Gwab-North Diesel Bay", "2771", "2026-11-21 08:00:00") for n in ("06562", "06563")]
		self.assertEqual(rs.site_by_receipt_number("06567", newest_first(HISTORY + extra)), ("Klipfontein", False))  # 4 of 6


class DateTests(unittest.TestCase):
	def test_between_two_receipts(self):
		day, how = rs.estimate_date("06567", newest_first(), "Klipfontein")
		# 06560 on 20 Nov 08:00, 06575 on 30 Nov 08:00: 7/15 of the way -> 25 Nov (the real date was 26 Nov)
		self.assertEqual(day, date(2026, 11, 25))
		self.assertIn("06560", how)
		self.assertIn("06575", how)

	def test_one_side_only(self):
		h = newest_first([r for r in HISTORY if r["diesel_receipt"] != "04675"])
		day, how = rs.estimate_date("04669", h, "Gwab")
		self.assertEqual(day, date(2026, 12, 1))
		self.assertIn("04660", how)

	def test_book_out_of_order_gives_no_guess(self):
		h = newest_first(HISTORY + [receipt("06570", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-01 09:00:00")])
		self.assertEqual(rs.estimate_date("06567", h, "Klipfontein"), (None, None))

	def test_nothing_nearby(self):
		self.assertEqual(rs.estimate_date("55555", newest_first()), (None, None))
		self.assertEqual(rs.estimate_date("08:15", newest_first()), (None, None))


class TicketTests(unittest.TestCase):
	def test_datetime(self):
		self.assertEqual(rs.ticket_datetime("03/12/26", "18:55"), datetime(2026, 12, 3, 18, 55))
		self.assertEqual(rs.ticket_datetime("03/12/2026", "18.55"), datetime(2026, 12, 3, 18, 55))
		self.assertEqual(rs.ticket_datetime("03/12/26", None), datetime(2026, 12, 3))
		self.assertIsNone(rs.ticket_datetime("yesterday", "18:55"))

	def test_readings_add_up(self):
		self.assertEqual(rs.ticket_readings("3324011", "3335025", "11014"), (3324011.0, 3335025.0, True))

	def test_unit_l_read_as_1(self):
		# OCR read "3335025L" as "33350251": dropping the 1 makes the totals add up.
		self.assertEqual(rs.ticket_readings("3324011", "33350251", "11014"), (3324011.0, 3335025.0, True))

	def test_misread_is_flagged(self):
		o, c, ok = rs.ticket_readings("3324011", "3335925", "11014")
		self.assertEqual((o, c, ok), (3324011.0, 3335925.0, False))
		self.assertEqual(rs.ticket_readings(None, None, None), (None, None, False))


class UsualTests(unittest.TestCase):
	def test_usual_at_site(self):
		h = newest_first()
		self.assertEqual(rs.usual(h, "Klipfontein", "asset_name"), ("IS0126", True))
		self.assertEqual(rs.usual(h, "Gwab", "asset_name"), ("IS0127", False))  # IS0126 KLP too
		self.assertEqual(rs.usual(h, "Gwab", "diesel_receipt_tank", asset_name="IS0127"), ("Gwab-North Diesel Bay", True))
		self.assertEqual(rs.usual(h, "Klipfontein", "employee_name", allowed={"2742"}), ("2742", True))
		self.assertEqual(rs.usual(h, "Nowhere", "asset_name"), (None, False))

	def test_only_recent_receipts_count(self):
		old = [receipt(f"{70000 + i}", "M15", "OLD BOWSER", "M15-Main", "2743", f"2026-01-{1 + i % 28:02d} 08:00:00") for i in range(50)]
		new = [receipt(f"{71000 + i}", "M15", "NEW BOWSER", "M15-Main", "2743", f"2026-11-{1 + i % 28:02d} 08:00:00") for i in range(rs.RECENT)]
		self.assertEqual(rs.usual(newest_first(old + new), "M15", "asset_name"), ("NEW BOWSER", True))


# ---------------------------------------------------------------------------
# diesel_receipt.py against a stand-in for frappe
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
				if (op == "!=" and row.get(key) == val) or (op == "<" and not (row.get(key) is not None and row.get(key) < val)):
					return False
			elif row.get(key) != cond:
				return False
		return True

	def get_all(doctype, filters=None, fields=None, pluck=None, order_by=None, limit=None, **_):
		rows = [r for r in db.get(doctype, []) if matches(r, filters)]
		if order_by and order_by.startswith("date_time_diesel_receipt"):
			rows.sort(key=lambda r: r.get("date_time_diesel_receipt"), reverse=order_by.endswith("desc"))
		elif order_by and order_by.endswith("desc"):
			rows = list(reversed(rows))  # stored oldest first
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

	model = types.ModuleType("frappe.model")
	document = types.ModuleType("frappe.model.document")
	document.Document = object
	sys.modules.update({"frappe": frappe, "frappe.model": model, "frappe.model.document": document})

	# Fresh import each time so the module binds to this test's fake frappe.
	name = "is_production.production.doctype.diesel_receipt.diesel_receipt"
	sys.modules.pop(name, None)
	return importlib.import_module(name)


# The scan helpers in diesel_receipt.py make no Frappe calls; any stand-in will do.
rs = install_fake_frappe({})


DB = {
	"Diesel Site Tank Setup": [
		{"name": "Klipfontein-KLP Main Tank", "location": "Klipfontein", "docstatus": 1},
		{"name": "Gwab-North Diesel Bay", "location": "Gwab", "docstatus": 1},
		{"name": "Gwab-South Diesel Bay", "location": "Gwab", "docstatus": 1},
		{"name": "M15-Main", "location": "M15", "docstatus": 1},
		{"name": "Uitgevallen-UITGEVALLEN MAIN TANK", "location": "Uitgevallen", "docstatus": 1},
	],
	"Employee": [{"name": n, "status": "Active"} for n in ("2416", "2741", "2742", "2743", "2771")],
	"Diesel Receipt": copy.deepcopy(HISTORY),
}

CROP = "data:image/jpeg;base64,/9j/AAAA"
SCAN_06567 = {"kind": "sheet", "receipt_number": "106567", "crops": {"date": CROP}, "rows": [{"opening": CROP, "closing": CROP}], "row": 0}
SCAN_04669 = {"kind": "sheet", "receipt_number": "104669", "crops": {}, "rows": [{}], "row": 0}
# The PTA Petroleum ticket captured as receipt 38.
TICKET_38 = {
	"kind": "ticket", "receipt_number": "38", "crops": {"opening": CROP}, "rows": [], "row": 0,
	"ticket": {"receipt_number": "38", "date": "03/12/26", "time": "18:55", "total_litres": "11014", "opening": "3324011", "closing": "3335025"},
}


class FrappeGlueTests(unittest.TestCase):
	def setUp(self):
		self.saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.model", "frappe.model.document")}
		self.db = copy.deepcopy(DB)
		self.module = install_fake_frappe(self.db)

	def tearDown(self):
		for key, mod in self.saved.items():
			if mod is None:
				sys.modules.pop(key, None)
			else:
				sys.modules[key] = mod

	def suggest(self, scan=SCAN_06567, docname=None):
		out = self.module.build_suggestions(copy.deepcopy(scan), docname)
		return out, {k: (v["value"], v["status"]) for k, v in out["fields"].items()}

	def test_sheet_06567(self):
		out, f = self.suggest()
		self.assertEqual(f["diesel_receipt"], ("06567", "ok"))
		self.assertEqual(f["location"], ("Klipfontein", "ok"))
		self.assertEqual(f["asset_name"], ("IS0126", "ok"))  # the only bowser used there lately
		self.assertEqual(f["diesel_receipt_tank"], ("Klipfontein-KLP Main Tank", "ok"))
		self.assertEqual(f["employee_name"], ("2742", "check"))  # usual, but 2741 also does receipts there
		self.assertEqual(f["date_time_diesel_receipt"], ("2026-11-25 00:00:00", "check"))
		for typed in ("bowser_plant_hours_km", "open_reading_ltrs", "close_reading_ltrs"):
			self.assertEqual(f[typed], (None, "type"))
		self.assertEqual((out["crops"], out["rows"], out["row"]), (SCAN_06567["crops"], SCAN_06567["rows"], 0))
		self.assertEqual(out["warnings"], [])

	def test_sheet_04669(self):
		out, f = self.suggest(SCAN_04669)
		self.assertEqual(f["location"], ("Gwab", "ok"))
		self.assertEqual(f["asset_name"], ("IS0127", "check"))  # IS0126 KLP is also used at Gwab
		self.assertEqual(f["diesel_receipt_tank"], ("Gwab-North Diesel Bay", "check"))  # usual with IS0127
		self.assertEqual(f["employee_name"][0], "2771")
		self.assertEqual(f["date_time_diesel_receipt"][0], "2026-12-05 00:00:00")  # real date: 6 Dec
		self.assertTrue(any("most at Gwab" in n for n in out["notes"]))

	def test_no_receipt_number_falls_back_to_clerks_last_site(self):
		out, f = self.suggest({"receipt_number": None, "crops": {}})
		self.assertEqual(f["diesel_receipt"], (None, "missing"))
		self.assertEqual(f["location"], ("Uitgevallen", "check"))  # the clerk's latest receipt
		self.assertEqual(f["date_time_diesel_receipt"], (None, "type"))
		self.assertTrue(any("receipt number" in w for w in out["warnings"]))

	def test_inactive_operators_are_not_suggested(self):
		self.db["Employee"] = [e for e in self.db["Employee"] if e["name"] != "2742"]
		_, f = self.suggest()
		self.assertEqual(f["employee_name"][0], "2741")

	def test_no_access_to_employees_still_suggests_the_rest(self):
		self.db["_no_access"] = ["Employee"]
		out, f = self.suggest()
		self.assertEqual(f["employee_name"][0], "2742")  # from history, unchecked against Employee
		self.assertEqual(f["asset_name"][0], "IS0126")
		self.assertTrue(any("access to Employee" in w for w in out["warnings"]))

	def test_duplicate_receipt_number(self):
		self.db["Diesel Receipt"].append(receipt("06567", "Klipfontein", "IS0126", "Klipfontein-KLP Main Tank", "2742", "2026-11-26 16:46:47", name="dup"))
		out, f = self.suggest()
		self.assertEqual(f["diesel_receipt"], ("06567", "check"))
		self.assertTrue(any("already been captured" in w for w in out["warnings"]))
		out, _ = self.suggest(docname="dup")  # re-reading that same receipt
		self.assertFalse(any("already been captured" in w for w in out["warnings"]))

	def test_several_rows(self):
		"""Sheet 06339: five filled rows, the receipt is row 3 (the bowser refill)."""
		scan = dict(SCAN_06567, rows=[{"total_litres": CROP}] * 5, row_images=[CROP] * 5, row=2)
		out, _ = self.suggest(scan)
		self.assertEqual((len(out["rows"]), out["row"]), (5, 2))
		self.assertTrue(any("5 filled-in rows" in n and "row 3" in n for n in out["notes"]))

	def test_delivery_ticket_38(self):
		"""Matches what the clerk captured for the PTA Petroleum ticket."""
		out, f = self.suggest(TICKET_38)
		self.assertEqual(f["diesel_receipt"], ("38", "ok"))  # as printed, not 00038
		self.assertEqual(f["location"], ("Uitgevallen", "ok"))  # tickets 30, 35, 41 are Uitgevallen's
		self.assertEqual(f["asset_name"], ("UIT Main Tank", "ok"))
		self.assertEqual(f["diesel_receipt_tank"], ("Uitgevallen-UITGEVALLEN MAIN TANK", "ok"))
		self.assertEqual(f["employee_name"], ("2416", "ok"))
		self.assertEqual(f["date_time_diesel_receipt"], ("2026-12-03 18:55:00", "ok"))  # printed: exact
		self.assertEqual(f["open_reading_ltrs"], (3324011.0, "ok"))
		self.assertEqual(f["close_reading_ltrs"], (3335025.0, "ok"))
		self.assertEqual(f["bowser_plant_hours_km"], (None, "type"))
		self.assertEqual(out["warnings"], [])

	def test_control_sheet(self):
		"""A Diesel Delivery Control Sheet: number printed, readings typed from the crops."""
		scan = {"kind": "control_sheet", "receipt_number": "04667", "crops": {"opening": CROP}, "rows": [], "row": 0}
		out, f = self.suggest(scan)
		self.assertEqual(f["diesel_receipt"], ("04667", "ok"))
		self.assertEqual(f["location"][0], "Gwab")  # 046xx
		self.assertEqual(f["open_reading_ltrs"], (None, "type"))
		self.assertTrue(any("Reading Before" in n and "Reading After" in n for n in out["notes"]))

	def test_delivery_ticket_that_does_not_add_up(self):
		scan = copy.deepcopy(TICKET_38)
		scan["ticket"]["closing"] = "3335925"
		out, f = self.suggest(scan)
		self.assertEqual(f["close_reading_ltrs"][1], "check")
		self.assertTrue(any("don't add up" in w for w in out["warnings"]))


# ---------------------------------------------------------------------------
# The image reader, on a drawn test sheet (and the real scans if available)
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
	@classmethod
	def setUpClass(cls):
		import cv2
		import numpy as np

		import make_sheet

		from is_production.production.controllers import diesel_sheet_scan as sr

		sr.load_scan_packages()
		cls.cv2, cls.np, cls.make, cls.sr = cv2, np, make_sheet, sr

	def image(self, data_url):
		raw = base64.b64decode(data_url.split(",", 1)[1])
		return self.cv2.imdecode(self.np.frombuffer(raw, self.np.uint8), self.cv2.IMREAD_COLOR)

	def column_of(self, data_url):
		"""Which column's ink colour a crop shows. Grid lines and printed headings
		are black or grey, so only clearly coloured pixels count."""
		img = self.image(data_url).astype(int)
		coloured = (img.max(axis=2) - img.min(axis=2)) > 60
		if not coloured.any():
			return None
		mean = self.np.uint8([[img[coloured].mean(axis=0)]])
		hue = int(self.cv2.cvtColor(mean, self.cv2.COLOR_BGR2HSV)[0, 0, 0])
		hues = self.make.COLUMN_HUES
		return min(range(1, len(hues)), key=lambda i: min(abs(hue - hues[i]), 180 - abs(hue - hues[i])))

	def check_crops(self, out):
		"""Every handwritten column's crop shows that column's ink."""
		self.assertEqual(out["receipt_number"], "106567")
		row = out["rows"][out["row"]]
		for i, key in enumerate(self.sr.HANDWRITTEN_COLUMNS, start=1):  # column 0 is EQUIPMENT
			self.assertEqual(self.column_of(row[key]), i, key)
		self.assertTrue({"date", "receipt_number"} <= set(out["crops"]), sorted(out["crops"]))

	def test_pdf_turned_like_the_scanner(self):
		self.check_crops(self.sr.read_sheet(self.make.as_pdf(self.make.draw_sheet(coloured=True)), "sheet.pdf"))

	def test_any_orientation(self):
		for turn in (None, self.cv2.ROTATE_90_CLOCKWISE, self.cv2.ROTATE_180):
			with self.subTest(turn=turn):
				self.check_crops(self.sr.read_sheet(self.make.as_png(self.make.draw_sheet(rotate=turn, coloured=True)), "sheet.png"))

	def test_cropped_scan_keeps_columns_in_place(self):
		"""Sheet 04669's scan lost the EQUIPMENT column; values must still go to the right fields."""
		page = self.make.draw_sheet(rotate=None, coloured=True)[:, 400:]
		self.check_crops(self.sr.read_sheet(self.make.as_png(page), "sheet.png"))

	def test_slightly_tilted_photo(self):
		page = self.make.draw_sheet(coloured=True)
		h, w = page.shape[:2]
		m = self.cv2.getRotationMatrix2D((w / 2, h / 2), 3, 1.0)
		self.check_crops(self.sr.read_sheet(self.make.as_png(self.cv2.warpAffine(page, m, (w, h), borderValue=(255, 255, 255))), "photo.png"))

	def test_thin_lines_tilted_too_little_to_straighten(self):
		"""Sheets 04663 and 04203: thin grid lines a fraction of a degree off straight."""
		page = self.make.draw_sheet(rotate=None, coloured=True, line=2)
		h, w = page.shape[:2]
		m = self.cv2.getRotationMatrix2D((w / 2, h / 2), 0.25, 1.0)
		tilted = self.cv2.warpAffine(page, m, (w, h), borderValue=(255, 255, 255))
		self.check_crops(self.sr.read_sheet(self.make.as_png(tilted), "sheet.png"))

	def test_no_lines_for_deskew(self):
		"""OpenCV 5.1's HoughLinesP returns an empty array, not None, when it finds no lines."""
		from unittest import mock

		page = self.make.draw_sheet(rotate=None)
		for empty in (None, self.np.empty((0, 1, 4), self.np.int32), self.np.empty((0, 4), self.np.int32)):
			with self.subTest(empty=None if empty is None else empty.shape):
				with mock.patch.object(self.sr.cv2, "HoughLinesP", return_value=empty):
					self.assertIs(self.sr.deskew(page), page)

	def test_black_serial(self):
		"""A black-and-white phone scan (CamScanner) prints the serial black, not pink."""
		out = self.sr.read_sheet(self.make.as_png(self.make.draw_sheet(serial_colour=(40, 40, 40))), "sheet.png")
		self.assertEqual(out["receipt_number"], "106567")
		self.assertIn("receipt_number", out["crops"])

	def test_control_sheet(self):
		boxes = self.sr.CONTROL_SHEET_BOXES
		for turn in (None, self.cv2.ROTATE_90_CLOCKWISE):
			with self.subTest(turn=turn):
				out = self.sr.read_sheet(self.make.as_png(self.make.draw_control_sheet(boxes, rotate=turn)), "control.png")
				self.assertEqual((out["kind"], out["receipt_number"]), ("control_sheet", "14088"))
				for i, key in enumerate(boxes, start=1):
					self.assertEqual(self.column_of(out["crops"][key]), i, key)

	def test_crops_are_small(self):
		out = self.sr.read_sheet(self.make.as_pdf(self.make.draw_sheet()), "sheet.pdf")
		self.assertLess(sum(len(v) for v in out["crops"].values()), 200_000)
		self.assertTrue(all(v.startswith("data:image/jpeg;base64,") for v in out["crops"].values()))

	def test_several_rows_suggest_the_largest_total(self):
		"""Like sheet 06339: vehicle refuels (two digits) and a bowser refill (five)."""
		values = copy.deepcopy(self.make.VALUES)
		values["row"][5] = "64"
		second = ["", "127", "6200", "29708844", "29720845", "12001", "17H05", "2743", "2743"]
		out = self.sr.read_sheet(self.make.as_png(self.make.draw_sheet(values, second_row=second)), "sheet.png")
		self.assertEqual((len(out["rows"]), len(out["row_images"]), out["row"]), (2, 2, 1))
		one = self.sr.read_sheet(self.make.as_png(self.make.draw_sheet()), "sheet.png")
		self.assertEqual((len(one["rows"]), one["row"]), (1, 0))

	def test_delivery_ticket(self):
		for turn in (None, self.cv2.ROTATE_90_CLOCKWISE):
			with self.subTest(turn=turn):
				out = self.sr.read_sheet(self.make.as_png(self.make.draw_ticket(rotate=turn)), "ticket.png")
				self.assertEqual(out["kind"], "ticket")
				self.assertEqual(out["ticket"], {
					"receipt_number": "38", "date": "03/12/26", "time": "18:55",
					"total_litres": "11014", "opening": "3324011", "closing": "3335025",
				})
				self.assertTrue({"opening", "closing", "date", "time", "receipt_number", "total_litres"} <= set(out["crops"]))

	def test_not_a_diesel_sheet(self):
		scrap = self.sr.read_sheet(self.make.as_png(self.make.draw_sheet()[:300]), "scrap.png")
		self.assertEqual((scrap["poor"], scrap["rows"]), (True, []))  # poor, but no error
		for content, name in ((b"", "empty.png"), (b"not an image", "notes.txt")):
			with self.assertRaises(self.sr.SheetError):
				self.sr.read_sheet(content, name)

	def _real(self, env, number, rows=1, row=0):
		with open(os.environ[env], "rb") as f:
			out = self.sr.read_sheet(f.read(), "sheet.pdf")
		self.assertEqual((out["kind"], out["receipt_number"]), ("sheet", number))
		self.assertEqual(set(out["crops"]), {"date", "receipt_number"})
		self.assertEqual((len(out["rows"]), out["row"]), (rows, row))
		self.assertEqual(set(out["rows"][row]), set(self.sr.HANDWRITTEN_COLUMNS))

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_06567"), "set DIESEL_SHEET_06567 to the real scan's path")
	def test_real_sheet_06567(self):
		self._real("DIESEL_SHEET_06567", "106567")

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_04669"), "set DIESEL_SHEET_04669 to the real scan's path")
	def test_real_sheet_04669(self):
		self._real("DIESEL_SHEET_04669", "104669")

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_06339"), "set DIESEL_SHEET_06339 to the real scan's path")
	def test_real_sheet_06339(self):
		self._real("DIESEL_SHEET_06339", "106339", rows=5, row=2)  # row 3: the D/Bowser refill

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_04663"), "set DIESEL_SHEET_04663 to the real scan's path")
	def test_real_sheet_04663(self):
		self._real("DIESEL_SHEET_04663", "104663")  # grid lines slightly tilted

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_04203"), "set DIESEL_SHEET_04203 to the real scan's path")
	def test_real_sheet_04203(self):
		self._real("DIESEL_SHEET_04203", "104203")  # faint, slightly bowed grid lines

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_05293"), "set DIESEL_SHEET_05293 to the real scan's path")
	def test_real_sheet_05293(self):
		self._real("DIESEL_SHEET_05293", "105293")  # black-and-white phone scan: serial printed black

	@unittest.skipUnless(os.environ.get("DIESEL_CONTROL_14088"), "set DIESEL_CONTROL_14088 to the real scan's path")
	def test_real_control_sheet_14088(self):
		with open(os.environ["DIESEL_CONTROL_14088"], "rb") as f:
			out = self.sr.read_sheet(f.read(), "control.pdf")
		self.assertEqual((out["kind"], out["receipt_number"]), ("control_sheet", "14088"))
		self.assertEqual(set(out["crops"]), set(self.sr.CONTROL_SHEET_BOXES) | {"receipt_number"})

	@unittest.skipUnless(os.environ.get("DIESEL_TICKET_38"), "set DIESEL_TICKET_38 to the real ticket's path")
	def test_real_ticket_38(self):
		with open(os.environ["DIESEL_TICKET_38"], "rb") as f:
			out = self.sr.read_sheet(f.read(), "ticket.pdf")
		self.assertEqual(out["kind"], "ticket")
		self.assertEqual(out["ticket"], TICKET_38["ticket"])


if __name__ == "__main__":
	unittest.main()
