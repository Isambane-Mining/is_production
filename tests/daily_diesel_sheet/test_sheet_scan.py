"""Tests for filling in a Daily Diesel Sheet from its scan.

Run without a bench:  python -m unittest discover -s tests/daily_diesel_sheet

Handwriting isn't read. The scan gives the printed sheet number(s) and crops of
the handwritten parts; history gives the rest. HISTORY below is made up, shaped
like the live site's: sheet books belong to a site and bowser (046xx Gwab IS0127,
042xx Klipfontein IS0126, 017xx Kriel IS0124), Kriel's clerks type the printed I
as a 1 (101725), Uitgevallen records cover two sheets (02540/02541), and Excavo's
books at Bankfontein have their own numbers (2478x).

To also run the reader on real scans (kept out of this public repo):
    DAILY_SHEET_04668=/path/04668.pdf DAILY_SHEET_04206=/path/04206.pdf \\
    DAILY_SHEET_101725=/path/101725.pdf DAILY_SHEET_24785=/path/02_BNK.pdf \\
    DAILY_SHEET_02548=/path/02548.pdf \\
        python -m unittest discover -s tests/daily_diesel_sheet
"""

import copy
import importlib
import itertools
import os
import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

MODULE = "is_production.production.doctype.daily_diesel_sheet.daily_diesel_sheet"


def sheet(ref, site, bowser, operator, day, shift="Day", name=None, owner="clerk@example.com", closing=None):
	return {
		"name": name or f"{site}-{bowser}-{day}-{shift}-{ref}",
		"daily_diesel_sheet_ref": ref,
		"location": site,
		"asset_name": bowser,
		"employee_name": operator,
		"shift": shift,
		"daily_sheet_date": day,
		"creation": f"{day} 12:00:00",
		"docstatus": 1,
		"owner": owner,
		"_closing": closing,
	}


# Oldest first.
HISTORY = [
	sheet("04650", "Gwab", "IS0127", "9101", "2026-11-28", closing=1_226_000.0),
	sheet("04655", "Gwab", "IS0127", "9101", "2026-11-30", closing=1_229_100.5),
	sheet("04660", "Gwab", "IS0127", "9101", "2026-12-02", closing=1_231_000.0),
	sheet("04661", "Gwab", "IS0127", "9102", "2026-12-02", "Night", closing=1_231_900.0),
	sheet("04666", "Gwab", "IS0127", "9101", "2026-12-05", closing=1_233_000.0),
	sheet("04667", "Gwab", "IS0127", "9101", "2026-12-05", "Night", closing=1_234_567.8),
	sheet("05101", "Gwab", "IS077 KLP", "9103", "2026-12-04", closing=12_000.0),
	sheet("04200", "Klipfontein", "IS0126", "9104", "2026-12-01", closing=700_000.0),
	sheet("04203", "Klipfontein", "IS0126", "9104", "2026-12-04", closing=701_500.0),
	sheet("04205", "Klipfontein", "IS0126", "9104", "2026-12-07", closing=703_020.5),
	sheet("101720", "Kriel Rehabilitation", "IS0124", "9105", "2026-11-30", closing=2_390_000.0),
	sheet("101722", "Kriel Rehabilitation", "IS0124", "9105", "2026-12-02", closing=2_396_000.0),
	sheet("101724", "Kriel Rehabilitation", "IS0124", "9105", "2026-12-03", closing=2_400_100.4),
	sheet("24782", "Bankfontein", "EX603", "9106", "2026-11-26", closing=449_000.0),
	sheet("24783", "Bankfontein", "EX603", "9106", "2026-11-27", closing=449_600.0),
	sheet("24784", "Bankfontein", "EX603", "9106", "2026-11-30", closing=450_210.0),
	sheet("02540/02541", "Uitgevallen", "EX611", "9107", "2026-12-03", "Morning", closing=51_000.0),
	sheet("02542", "Uitgevallen", "EX611", "9108", "2026-12-03", "Night", closing=51_235.0),
]


class Row(dict):
	__getattr__ = dict.get


def install_fake_frappe(db):
	frappe = types.ModuleType("frappe")
	frappe._ = lambda s: s
	frappe.whitelist = lambda *a, **k: lambda fn: fn
	frappe.session = types.SimpleNamespace(user="clerk@example.com")

	def matches(row, filters):
		for key, cond in (filters or {}).items():
			if isinstance(cond, list):
				op, val = cond
				if (op == "!=" and row.get(key) == val) or (
					op == "<" and not (row.get(key) is not None and row.get(key) < val)
				):
					return False
			elif row.get(key) != cond:
				return False
		return True

	def entries():
		for s in db["Daily Diesel Sheet"]:
			if s.get("_closing") is not None:
				yield {
					"parent": s["name"],
					"parenttype": "Daily Diesel Sheet",
					"idx": 1,
					"close_reading": s["_closing"],
				}

	def get_all(doctype, filters=None, fields=None, pluck=None, order_by=None, limit=None, **_):
		source = list(entries()) if doctype == "Daily Diesel Entries" else db.get(doctype, [])
		rows = [r for r in source if matches(r, filters)]
		if order_by and order_by.endswith("desc"):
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
	sys.modules.pop(MODULE, None)  # fresh import, bound to this fake frappe
	return importlib.import_module(MODULE)


DB = {
	"Daily Diesel Sheet": copy.deepcopy(HISTORY),
	"Employee": [
		{"name": n, "status": "Active"}
		for n in ("9106", "9107", "9108", "9105", "9103", "9104", "9102", "9101")
	],
}

CROP = "data:image/jpeg;base64,/9j/AAAA"


def scan(*serials, rows=3, crops=None):
	"""What read_daily_sheets() returns: one dict per page."""
	return [
		{
			"kind": "sheet",
			"other_layout": False,
			"receipt_number": serial,
			"crops": crops
			if crops is not None
			else {"receipt_number": CROP, "date": CROP, "top_right": CROP},
			"rows": [{"opening": CROP, "closing": CROP}] * rows,
			"row_images": [CROP] * rows,
			"row": 0,
		}
		for serial in serials
	]


class FakeFrappeTestCase(unittest.TestCase):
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

	def suggest(self, pages, docname=None):
		out = self.module.build_suggestions(copy.deepcopy(pages), docname)
		return out, {k: (v["value"], v["status"]) for k, v in out["fields"].items()}


class SheetNumberTests(FakeFrappeTestCase):
	def test_parse_serial(self):
		parse = self.module.parse_serial
		self.assertEqual(parse("104668"), (4668, None))  # printed 'I' read as '1'
		self.assertEqual(parse("I 04668"), (4668, None))
		self.assertEqual(parse("24785"), (24785, None))  # Excavo books: no I
		self.assertEqual(parse("4668"), (4668, None))
		self.assertEqual(parse(None), (None, None))
		number, warning = parse("9904668")
		self.assertEqual(number, 4668)
		self.assertIn("last 5 digits", warning)

	def test_ref_numbers(self):
		refs = self.module.ref_numbers
		self.assertEqual(refs("02540/02541"), [2540, 2541])
		self.assertEqual(refs("03109 and 03110"), [3109, 3110])
		self.assertEqual(refs("101725"), [1725])
		self.assertEqual(refs("I 05024"), [5024])
		self.assertEqual(refs("I05029"), [5029])
		self.assertEqual(refs("08:15"), [])  # junk
		self.assertEqual(refs(None), [])

	def test_written_the_way_the_site_writes_them(self):
		fmt, h = self.module.format_ref, HISTORY[::-1]
		self.assertEqual(fmt([4668], "Gwab", h), "04668")
		self.assertEqual(fmt([1725], "Kriel Rehabilitation", h), "101725")
		self.assertEqual(fmt([2548, 2549], "Uitgevallen", h), "02548/02549")
		self.assertEqual(
			fmt(
				[5030], "Plot 22 Workshop", [*h, sheet("I 05029", "Plot 22 Workshop", "X", "1", "2026-12-01")]
			),
			"I 05030",
		)
		self.assertEqual(fmt([77], None, []), "00077")


class SuggestionTests(FakeFrappeTestCase):
	def test_gwab_04668(self):
		"""Shaped like sheet 04668 (values made up): Gwab, IS0127, two bowsers and two shifts there."""
		out, f = self.suggest(scan("104668", rows=8))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("04668", "ok"))
		self.assertEqual(f["location"], ("Gwab", "ok"))
		self.assertEqual(f["asset_name"], ("IS0127", "ok"))  # its book's bowser, though Gwab has two
		self.assertEqual(f["employee_name"], ("9101", "check"))  # 9102 also did a night shift
		self.assertEqual(f["shift"], (None, "type"))  # Gwab works Day and Night
		self.assertEqual(f["daily_sheet_date"], ("2026-12-05", "check"))  # nearest: 04667, 5 Dec
		self.assertEqual((out["opening"]["value"], out["opening"]["status"]), (1_234_567.8, "check"))
		self.assertIn("04667", out["opening"]["note"])
		self.assertEqual((len(out["rows"]), len(out["row_images"])), (8, 8))
		self.assertEqual(out["warnings"], [])

	def test_kriel_keeps_its_leading_1(self):
		out, f = self.suggest(scan("101725"))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("101725", "ok"))
		self.assertEqual(f["location"], ("Kriel Rehabilitation", "ok"))
		self.assertEqual(f["shift"], ("Day", "ok"))  # the only shift seen there
		self.assertEqual(f["employee_name"], ("9105", "ok"))
		self.assertEqual(out["opening"]["value"], 2_400_100.4)

	def test_old_books_with_the_same_numbers_are_ignored(self):
		"""101725 on rico: Uitgevallen's book used 01675-01775 a year earlier (01725 too), and
		Koppie's book reused 01675+; Kriel's book is the one in use now."""
		old = [
			sheet(f"{n:05d}", "Uitgevallen", "EX601", "9107", f"2025-12-{1 + (n - 1700) // 4:02d}")
			for n in range(1700, 1740)
		]
		old += [sheet(f"{n:05d}", "Koppie", "IS063", "9109", "2026-07-25") for n in range(1680, 1690)]
		self.db["Daily Diesel Sheet"] = old + self.db["Daily Diesel Sheet"]
		out, f = self.suggest(scan("101725"))
		self.assertEqual(f["location"], ("Kriel Rehabilitation", "ok"))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("101725", "ok"))
		self.assertEqual(f["asset_name"][0], "IS0124")
		self.assertEqual(f["daily_sheet_date"], ("2026-12-03", "check"))  # from Kriel's 101724, not 2025
		self.assertFalse(
			any("already been captured" in w for w in out["warnings"])
		)  # not Uitgevallen's 01725

	def test_old_books_are_used_when_nothing_recent_is_nearby(self):
		self.db["Daily Diesel Sheet"] = [
			sheet(f"{n:05d}", "Uitgevallen", "EX601", "9107", "2025-12-01") for n in range(1600, 1610)
		] + self.db["Daily Diesel Sheet"]
		_, f = self.suggest(scan("101605"))  # nothing recent within 50
		self.assertEqual(f["location"], ("Uitgevallen", "ok"))

	def test_excavo_bankfontein(self):
		out, f = self.suggest(scan("24785"))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("24785", "ok"))
		self.assertEqual(
			(f["location"][0], f["asset_name"][0], f["employee_name"][0]), ("Bankfontein", "EX603", "9106")
		)
		self.assertEqual(out["opening"]["value"], 450_210.0)

	def test_two_sheets_in_one_file(self):
		"""Uitgevallen-style: one record for two sheets, their rows one after the other."""
		history = [
			sheet(f"{n:05d}", "Klipfontein", "IS0126", "9104", f"2026-12-{n - 4200:02d}")
			for n in range(4201, 4205)
		]
		self.db["Daily Diesel Sheet"].extend(history)
		out, f = self.suggest(scan("104206", "104207", rows=18))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("04206/04207", "ok"))
		self.assertEqual(len(out["rows"]), 36)
		self.assertTrue(any("2 sheets" in n for n in out["notes"]))

	def test_nearby_sheets_disagree_so_the_site_is_left_for_the_clerk(self):
		self.db["Daily Diesel Sheet"] += [
			sheet(f"{n:05d}", "Koppie", "IS063", "9109", "2026-12-01") for n in (4670, 4671)
		]
		out, f = self.suggest(scan("104669"))
		self.assertEqual(f["location"], (None, "missing"))
		self.assertNotIn("asset_name", f)
		self.assertTrue(any("Gwab" in n and "Koppie" in n for n in out["notes"]))
		self.assertEqual(out["opening"]["status"], "type")

	def test_no_sheets_nearby_falls_back_to_the_clerks_last_site(self):
		_, f = self.suggest(scan("155555"))
		self.assertEqual(f["location"], ("Uitgevallen", "check"))  # the clerk's latest sheet
		self.assertEqual(f["daily_sheet_date"], (None, "type"))

	def test_no_number(self):
		out, f = self.suggest(scan(None))
		self.assertEqual(f["daily_diesel_sheet_ref"], (None, "missing"))
		self.assertTrue(any("sheet number" in w for w in out["warnings"]))

	def test_duplicate(self):
		out, f = self.suggest(scan("104667"))
		self.assertEqual(f["daily_diesel_sheet_ref"], ("04667", "check"))
		self.assertTrue(any("already been captured" in w for w in out["warnings"]))
		name = HISTORY[5]["name"]
		out, _ = self.suggest(scan("104667"), docname=name)  # re-reading that same sheet
		self.assertFalse(any("already been captured" in w for w in out["warnings"]))

	def test_duplicate_inside_a_two_sheet_record(self):
		out, _ = self.suggest(scan("102541"))
		self.assertTrue(any("02540/02541" in w for w in out["warnings"]))

	def test_inactive_operator_is_not_suggested(self):
		self.db["Employee"] = [e for e in self.db["Employee"] if e["name"] != "9101"]
		_, f = self.suggest(scan("104668"))
		self.assertEqual(f["employee_name"][0], "9102")

	def test_no_access_to_employees_still_suggests_the_rest(self):
		self.db["_no_access"] = ["Employee"]
		out, f = self.suggest(scan("104668"))
		self.assertEqual(f["employee_name"][0], "9101")
		self.assertTrue(any("access to Employee" in w for w in out["warnings"]))

	def test_the_last_sheet_is_the_latest_shift(self):
		"""Day and Night sheets of one date: the Night sheet is the later one."""
		out, _ = self.suggest(scan("104662"))
		self.assertEqual(out["opening"]["value"], 1_234_567.8)  # 04667, 5 Dec Night


# ---------------------------------------------------------------------------
# The image reader, on drawn sheets (and the real scans if available)
# ---------------------------------------------------------------------------


def _reader_available():
	try:
		import cv2
		import pytesseract

		pytesseract.get_tesseract_version()
		return True
	except Exception:
		return False


@unittest.skipUnless(_reader_available(), "needs opencv, pytesseract and the tesseract-ocr package")
class DailySheetReaderTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		sys.modules.setdefault("frappe", types.ModuleType("frappe"))
		import make_daily_sheet

		from is_production.production.controllers import diesel_sheet_scan as sr

		sr.load_scan_packages()
		cls.make, cls.sr = make_daily_sheet, sr

	def read(self, content, name="sheet.png"):
		return self.sr.read_daily_sheets(content, name)

	def test_every_row_and_the_header(self):
		pages = self.read(self.make.as_png(self.make.draw(rows=18)))
		self.assertEqual(len(pages), 1)
		page = pages[0]
		self.assertEqual(page["receipt_number"], "104206")
		self.assertEqual(len(page["rows"]), 18)  # more than the old 15-row limit
		self.assertEqual(set(page["crops"]), {"receipt_number", "date", "site", "shift", "top_right"})
		self.assertFalse(page["other_layout"])

	def test_row_strips_run_from_fleet_to_closing(self):
		"""Daily Diesel Sheet's strips stop at CLOSING (four columns); Diesel Receipt's still
		run to TIME (six), for telling a bowser refill by its TOTAL."""
		import base64

		import cv2
		import numpy as np

		def width(data_url):
			raw = np.frombuffer(base64.b64decode(data_url.split(",", 1)[1]), np.uint8)
			return cv2.imdecode(raw, cv2.IMREAD_COLOR).shape[1]

		content = self.make.as_png(self.make.draw(rows=3))
		daily = self.read(content)[0]["row_images"][0]
		receipt = self.sr.read_sheet(content, "sheet.png")["row_images"][0]
		self.assertAlmostEqual(width(daily) / width(receipt), 4 / 6, delta=0.05)

	def test_photocopy_a_degree_off_straight(self):
		pages = self.read(self.make.as_png(self.make.draw(rows=12, tilt=1.1, line=2)))
		self.assertEqual((pages[0]["receipt_number"], len(pages[0]["rows"])), ("104206", 12))

	def test_a_row_line_too_faint_to_find(self):
		"""Sheet 04668: one faint row line made two rows into one."""
		pages = self.read(self.make.as_png(self.make.draw(rows=8, faint_line=(2,))))
		self.assertEqual(len(pages[0]["rows"]), 8)

	def test_joined_up_closing_reading(self):
		"""A row whose CLOSING is one joined-up stroke still counts: in the middle of the
		sheet (the rows after it are read too) and as the last row."""
		for joined in (1, 5):
			with self.subTest(joined=joined):
				pages = self.read(self.make.as_png(self.make.draw(rows=6, joined_closing=joined)))
				self.assertEqual(len(pages[0]["rows"]), 6)

	def test_two_page_pdf(self):
		content = self.make.as_pdf([self.make.draw(rows=16), self.make.draw(rows=5, serial="I 04207")])
		pages = self.read(content, "sheets.pdf")
		self.assertEqual([p["receipt_number"] for p in pages], ["104206", "104207"])
		self.assertEqual([len(p["rows"]) for p in pages], [16, 5])

	def test_blank_back_page_is_skipped(self):
		import numpy as np

		blank = np.full((2550, 3300, 3), 255, np.uint8)
		pages = self.read(self.make.as_pdf([self.make.draw(rows=4), blank]), "sheets.pdf")
		self.assertEqual(len(pages), 1)

	def test_two_row_lines_in_a_row_too_faint_to_find(self):
		pages = self.read(self.make.as_png(self.make.draw(rows=9, faint_line=(3, 4))))
		self.assertEqual(len(pages[0]["rows"]), 9)

	def test_bent_paper_does_not_double_the_row_lines(self):
		"""Kriel's scans: half of each row line lay lower, so it was read as two lines."""
		page = self.sr.load_page(self.make.as_png(self.make.draw(rows=10, bend=15)))
		table = self.sr.find_table(page)
		self.assertEqual(len(table.ys) - table.header - 2, self.make.PRINTED_ROWS)
		self.assertEqual(len(self.sr.read_daily_sheet(table)["rows"]), 10)

	def test_rows_below_a_gap_are_shown_and_blank_or_crossed_out_ones_are_not(self):
		"""Plot 22's clerks skip lines; others draw a line through the rows they didn't use."""
		pages = self.read(self.make.as_png(self.make.draw(rows=12, blank=(0, 1, 5, 6, 7), crossed_out=True)))
		self.assertEqual(len(pages[0]["rows"]), 7)

	def test_a_cell_is_cut_out_without_its_lines_or_the_next_rows(self):
		import base64

		import cv2
		import numpy as np

		content = self.make.as_png(self.make.draw(rows=6, blank=(2,), bend=10))
		table = self.sr.find_table(self.sr.load_page(content))
		column = table.columns["closing"]
		row = table.header + 3  # the blank one, writing above and below it
		cut = self.sr.crop(table, table.ys[row], table.ys[row + 1], table.xs[column], table.xs[column + 1])
		raw = np.frombuffer(base64.b64decode(cut.split(",", 1)[1]), np.uint8)
		self.assertGreater(cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE).min(), 200)

	def test_another_companys_layout(self):
		page = self.read(self.make.as_png(self.make.draw_other_layout(rows=6)))[0]
		self.assertTrue(page["other_layout"])
		self.assertEqual(page["receipt_number"], "102548")
		self.assertEqual(len(page["rows"]), 6)
		self.assertEqual(
			set(page["rows"][0]),
			{"fleet_no", "hours_km", "opening", "closing", "total_litres", "time", "received_by"},
		)
		self.assertEqual(set(page["crops"]), {"receipt_number", "date", "top_right"})

	def test_poor_scans_give_what_can_be_used(self):
		"""Never an error that sends the clerk back to the scanner."""
		import cv2
		import numpy as np

		sheet = self.make.draw(rows=8, rotate=None)
		h, w = sheet.shape[:2]
		corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
		angled = np.float32([[w * 0.12, h * 0.07], [w * 0.96, 0], [w, h], [0, h * 0.94]])
		pages = {
			"no headings": (sheet[600:], 8),
			"half the sheet": (sheet[:, : w * 55 // 100], 8),
			"faint": ((255 - (255 - sheet.astype(int)) * 0.16).astype(np.uint8), 8),
			"at an angle": (
				cv2.warpPerspective(
					sheet, cv2.getPerspectiveTransform(corners, angled), (w, h), borderValue=(120, 130, 140)
				),
				8,
			),
			"the top only": (sheet[:510], 0),
			"nothing on it": (np.full((h, w, 3), 255, np.uint8), 0),
		}
		for name, (page, rows) in pages.items():
			with self.subTest(name):
				found = self.read(self.make.as_png(page))
				self.assertEqual((len(found), len(found[0]["rows"])), (1, rows))
				self.assertTrue(found[0]["poor"] or name == "at an angle")
				if name == "the top only":
					self.assertEqual(found[0]["receipt_number"], "104206")
					self.assertLessEqual({"receipt_number", "date", "shift"}, set(found[0]["crops"]))

	def _real(self, env, number, rows):
		with open(os.environ[env], "rb") as f:
			pages = self.read(f.read(), "sheet.pdf")
		self.assertEqual(pages[0]["receipt_number"], number)
		self.assertEqual(len(pages[0]["rows"]), rows)
		self.assertEqual(set(pages[0]["crops"]), {"receipt_number", "date", "site", "shift", "top_right"})

	@unittest.skipUnless(os.environ.get("DAILY_SHEET_04668"), "set DAILY_SHEET_04668 to the real scan's path")
	def test_real_04668(self):
		self._real("DAILY_SHEET_04668", "104668", 8)  # a faint row line, joined-up digits

	@unittest.skipUnless(os.environ.get("DAILY_SHEET_04206"), "set DAILY_SHEET_04206 to the real scan's path")
	def test_real_04206(self):
		self._real("DAILY_SHEET_04206", "104206", 18)  # 18 rows, ~1 degree off

	@unittest.skipUnless(
		os.environ.get("DAILY_SHEET_101725"), "set DAILY_SHEET_101725 to the real scan's path"
	)
	def test_real_101725(self):
		self._real("DAILY_SHEET_101725", "101725", 15)  # 1.3 degrees off

	@unittest.skipUnless(os.environ.get("DAILY_SHEET_24785"), "set DAILY_SHEET_24785 to the real scan's path")
	def test_real_24785(self):
		self._real("DAILY_SHEET_24785", "24785", 3)  # Excavo's sheet

	@unittest.skipUnless(os.environ.get("DAILY_SHEET_02548"), "set DAILY_SHEET_02548 to the real scan's path")
	def test_real_02548(self):
		with open(os.environ["DAILY_SHEET_02548"], "rb") as f:
			self.assertTrue(self.read(f.read(), "sheet.pdf")[0]["other_layout"])  # Silver Lake's layout


if __name__ == "__main__":
	unittest.main()
