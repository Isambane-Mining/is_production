"""Tests for reading scanned diesel sheets into Diesel Receipts.

Run without a bench:  python -m unittest discover -s tests/diesel_receipt

fixtures/read_06567.json and read_04669.json are exactly what sheet_reader
read off two real scans (kept out of this public repo): the best-guess text
plus each digit's probabilities. Much of the best guess is wrong in the ways
handwriting goes wrong (04669's writer loops their 2s, which the network reads
as 9s with near-certainty). CAPTURED_* are what clerks captured for those
sheets. The tests check the form lands on the captured values where it can,
and flags or leaves blank what it can't.

To also run the reader on the real scans:
    DIESEL_SHEET_06567=/path/06567.pdf DIESEL_SHEET_04669=/path/04669.pdf \\
        python -m unittest discover -s tests/diesel_receipt
"""

import copy
import importlib
import json
import os
import sys
import types
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from is_production.production.doctype.diesel_receipt import receipt_scan as rs  # noqa: E402

TODAY = date(2026, 12, 8)
READ_06567 = json.loads((HERE / "fixtures" / "read_06567.json").read_text())
READ_04669 = json.loads((HERE / "fixtures" / "read_04669.json").read_text())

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
CAPTURED_04669 = {
	"location": "Gwab",
	"asset_name": "IS0127",
	"diesel_receipt_tank": "Gwab-North Diesel Bay",
	"date_time_diesel_receipt": "2026-12-06 13:08:37",
	"bowser_plant_hours_km": 45015,
	"open_reading_ltrs": 29943210.0,
	"close_reading_ltrs": 29950420.0,
	"employee_name": "2771",
	"diesel_receipt": "04669",
}


def read(sheet=READ_06567, **row_changes):
	s = copy.deepcopy(sheet)
	s["rows"][0].update(row_changes)
	return s


def one_hot(digits: str, sure=0.97):
	"""Digit probabilities that read `digits` with the given confidence."""
	rest = (1 - sure) / 9
	return [[sure if d == int(ch) else rest for d in range(10)] for ch in digits]


class ParsingTests(unittest.TestCase):
	def test_numbers(self):
		cases = {"29699417": 29699417.0, "29 699 417": 29699417.0, "-29699417": 29699417.0, "9427.8": 9427.8, "9427,8": 9427.8,
				 "9,427.8": 9427.8, "": None, None: None, "1.2.3": None}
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

	def test_dates_and_times(self):
		for text in ("26/11/2026", "26-11-2026", "26.11.2026", "26/11/26", "2026-11-26"):
			self.assertEqual(rs.parse_date(text), date(2026, 11, 26), text)
		for text in ("16H39", "16h39", "16:39", "1639", "16.39"):
			self.assertEqual(rs.parse_time(text), (16, 39), text)
		self.assertIsNone(rs.parse_time("27H71"))


class ChoosingTests(unittest.TestCase):
	"""Picking the most likely valid value from digit probabilities."""

	def test_fit_and_choose(self):
		probs = one_hot("158197")
		self.assertAlmostEqual(rs.fit(probs, "197"), rs.fit(probs, "8197"), places=6)
		self.assertEqual(rs.choose(probs, ["126", "197", "15"]).value, "197")
		self.assertIsNone(rs.choose(probs, ["444"]))  # nothing fits: no answer rather than a bad one

	def test_choose_flags_close_calls(self):
		probs = one_hot("2742")
		probs[0] = [0.0] * 10
		probs[0][2], probs[0][8] = 0.5, 0.5  # 2742 or 8742?
		self.assertEqual(rs.choose(probs, ["2742", "8742"]).status, "check")
		self.assertEqual(rs.choose(one_hot("2742"), ["2742", "8742"]).status, "ok")

	def test_fleet_number(self):
		self.assertEqual(rs.fleet_number("IS0127"), "127")
		self.assertEqual(rs.fleet_number("M15 M TANK"), "15")
		self.assertEqual(rs.fleet_number("IS0126 KLP"), "126")

	def test_fit_record(self):
		records = {"126": ["IS0126"], "127": ["IS0127"], "15": ["M15 M TANK"]}
		# Sheet 04669: the 2 in IS0127 read as 9 with near-certainty. 127 still fits best.
		m = rs.fit_record(READ_04669["probs"]["fleet_no"], records)
		self.assertEqual((m.name, m.confident), ("IS0127", False))
		m = rs.fit_record(READ_06567["probs"]["fleet_no"], records)
		self.assertEqual((m.name, m.confident), ("IS0126", True))
		self.assertEqual(rs.fit_record(READ_06567["probs"]["fleet_no"], {"126": ["IS0126", "ISO126"]}).method, "ambiguous")

	def test_date_only_when_clear(self):
		day, choice = rs.choose_date(READ_04669["probs"]["date"], TODAY)
		self.assertEqual(day, date(2026, 12, 6))
		self.assertGreaterEqual(choice.margin, rs.CLEAR_WIN)
		_, choice = rs.choose_date(READ_06567["probs"]["date"], TODAY)
		self.assertLess(choice.margin, rs.CLEAR_WIN)  # a coin toss: normalise leaves it blank

	def test_readings_that_add_up(self):
		# Sheet 06567: opening misread (29699647); the total pins down the right digits.
		solved = rs.solve_readings(READ_06567["probs"]["readings"], 9427.8)
		self.assertEqual((solved["opening"], solved["closing"]), ("29699417", "29708844"))

	def test_readings_need_history_for_leading_digits(self):
		# Sheet 04669: 2s read as 9s. The sum fixes all but the leading digit...
		solved = rs.solve_readings(READ_04669["probs"]["readings"], 7210)
		self.assertEqual((solved["opening"][1:], solved["closing"][1:]), ("9943210", "9950420"))
		# ...which the meter's last reading settles.
		solved = rs.solve_readings(READ_04669["probs"]["readings"], 7210, reference="29936000")
		self.assertEqual((solved["opening"], solved["closing"]), ("29943210", "29950420"))
		self.assertTrue(solved["used_reference"])

	def test_reference_does_not_pin_digits_that_change(self):
		# 29,699,417 -> 29,708,844 crosses 297...; only the first two digits are pinned.
		solved = rs.solve_readings(READ_06567["probs"]["readings"], 9427.8, reference="29708844")
		self.assertEqual((solved["opening"], solved["closing"]), ("29699417", "29708844"))

	def test_subtraction_with_borrow(self):
		readings = {8: {"opening": {"p": one_hot("29999990")}, "closing": {"p": one_hot("30000010")}}}
		solved = rs.solve_readings(readings, 20)
		self.assertEqual((solved["opening"], solved["closing"]), ("29999990", "30000010"))


class NormaliseTests(unittest.TestCase):
	def test_sheet_06567(self):
		result = rs.normalise(READ_06567, TODAY)
		f = result.fields
		self.assertEqual((f["diesel_receipt"].value, f["diesel_receipt"].status), ("06567", "ok"))
		self.assertEqual((f["bowser_plant_hours_km"].value, f["bowser_plant_hours_km"].status), (6193, "ok"))
		self.assertEqual((f["open_reading_ltrs"].value, f["open_reading_ltrs"].status), (29699417.0, "check"))
		self.assertEqual((f["close_reading_ltrs"].value, f["close_reading_ltrs"].status), (29708844.0, "ok"))
		self.assertEqual(f["date_time_diesel_receipt"].status, "missing")
		self.assertTrue(any("16:39" in w for w in result.warnings))
		self.assertFalse(any("e+" in m for m in result.notes + result.warnings), "no scientific notation for clerks")

	def test_sheet_04669_without_history(self):
		f = rs.normalise(READ_04669, TODAY).fields
		self.assertEqual(f["date_time_diesel_receipt"].value[:10], "2026-12-06")
		self.assertEqual(f["date_time_diesel_receipt"].status, "check")
		self.assertEqual(f["bowser_plant_hours_km"].value, 45015)
		self.assertEqual(f["open_reading_ltrs"].status, "check")

	def test_payload_leaves_probabilities_on_the_server(self):
		self.assertNotIn("probs", rs.normalise(READ_06567, TODAY).to_dict()["sheet"])

	def test_without_probabilities_the_simple_checks_still_run(self):
		s = read(opening="29699647")
		s.pop("probs")
		result = rs.normalise(s, TODAY)
		self.assertEqual(result.fields["open_reading_ltrs"].value, 29699416.2)  # closing - total
		self.assertEqual(result.fields["open_reading_ltrs"].status, "check")

	def test_closing_below_opening(self):
		s = read(opening="29708844", closing="29699417")
		s.pop("probs")
		s["unclear"] = []
		self.assertIn("lower than opening", rs.normalise(s, TODAY).warnings[-1])

	def test_more_rows_and_empty_rows(self):
		s = copy.deepcopy(READ_06567)
		s["more_rows"] = True
		self.assertTrue(any("more than one" in w for w in rs.normalise(s, TODAY).warnings))
		self.assertTrue(any("Nothing could be read" in w for w in rs.normalise({"rows": [{}], "unclear": []}, TODAY).warnings))


class MatchingTests(unittest.TestCase):
	BOWSERS = [("IS0126", "IS0126"), ("IS0127", "IS0127"), ("IS0026", "IS0026"), ("ISB031", "ISB031")]

	def test_fleet_number_from_digits_text(self):
		self.assertEqual(rs.match_fleet_number("562126", self.BOWSERS).name, "IS0126")
		self.assertEqual(rs.match_fleet_number("5026", self.BOWSERS).name, "IS0026")
		self.assertEqual(rs.match_fleet_number("31", self.BOWSERS).method, "short_suffix")
		self.assertFalse(rs.match_fleet_number("31", self.BOWSERS).confident)

	def test_employee_numbers_need_an_exact_match(self):
		employees = [("2741",), ("2742",), ("2743",)]
		self.assertEqual(rs.match_record("2742", employees, loose=False).name, "2742")
		self.assertIsNone(rs.match_record("8742", employees, loose=False).name)

	def test_site_initials(self):
		sites = [("Klipfontein East", "Klipfontein East"), ("Gwab", "Gwab")]
		self.assertEqual(rs.match_record("K/E", sites, allow_initials=True).name, "Klipfontein East")
		self.assertIsNone(rs.match_record("K/E", sites).name)


# ---------------------------------------------------------------------------
# diesel_receipt.py against a stand-in for frappe, seeded like the live site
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
				if op == "<" and not (row.get(key) is not None and row.get(key) < val):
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


def bowser(name, location):
	return {"name": name, "asset_name": name, "location": location, "asset_category": "Diesel Bowsers", "docstatus": 1}


def receipt(name, number, location, tank, bowser_name, operator, opening, closing, when):
	return {"name": name, "diesel_receipt": number, "location": location, "diesel_receipt_tank": tank, "asset_name": bowser_name,
			"employee_name": operator, "open_reading_ltrs": opening, "close_reading_ltrs": closing,
			"date_time_diesel_receipt": when, "docstatus": 1, "owner": "clerk@example.com"}


# Like the live site (from its receipt history): receipt books belong to sites
# (065xx Klipfontein, 046xx Gwab); duplicate bowser records (IS0126, ISO126,
# IS0126 KLP, the last one used at Gwab); bowsers whose Asset location is out
# of date (IS077); a two-digit "M15 M TANK"; two tanks at Gwab; and most
# recent meters having 6 digits.
DB = {
	"Asset": [
		bowser("IS0126", "Klipfontein"), bowser("ISO126", "Klipfontein"), bowser("IS0126 KLP", "Gwab"),
		bowser("IS0127", "Gwab"), bowser("M15 M TANK", "M15"), bowser("IS077", "Klipfontein"),
		{"name": "ADT126", "asset_name": "ADT126", "location": "Klipfontein", "asset_category": "ADT", "docstatus": 1},
	],
	"Location": [{"name": n, "location_name": n} for n in ("Klipfontein", "Gwab", "M15")],
	"Diesel Site Tank Setup": [
		{"name": "Klipfontein-KLP Main Tank", "location": "Klipfontein", "docstatus": 1},
		{"name": "Gwab-North Diesel Bay", "location": "Gwab", "docstatus": 1},
		{"name": "Gwab-South Diesel Bay", "location": "Gwab", "docstatus": 1},
		{"name": "M15-Main", "location": "M15", "docstatus": 1},
		{"name": "M15-Second", "location": "M15", "docstatus": 1},
	],
	"Employee": [{"name": n, "employee_name": f"Operator {n}", "employee_number": n, "status": "Active"} for n in ("2741", "2742", "2743", "2771")],
	"Diesel Receipt": [
		receipt("M15-1", "92801", "M15", "M15-Main", "M15 M TANK", "2743", 412000.0, 415000.0, "2026-11-01 08:00:00"),
		receipt("M15-2", "92802", "M15", "M15-Main", "IS077", "2743", 415000.0, 418500.0, "2026-11-02 08:00:00"),
		receipt("M15-3", "92803", "M15", "M15-Main", "IS077", "2743", 418500.0, 421000.0, "2026-11-03 08:00:00"),
		receipt("Gwab-KLP", "04610", "Gwab", "Gwab-South Diesel Bay", "IS0126 KLP", "2771", 1000.0, 2000.0, "2026-11-10 08:00:00"),
		receipt("Klipfontein-1", "06540", "Klipfontein", "Klipfontein-KLP Main Tank", "IS0126", "2742", 29660000.0, 29670000.0, "2026-11-18 08:00:00"),
		receipt("Klipfontein-2", "06551", "Klipfontein", "Klipfontein-KLP Main Tank", "IS0126", "2742", 29670000.0, 29680000.0, "2026-11-19 08:00:00"),
		receipt("Klipfontein-3", "06560", "Klipfontein", "Klipfontein-KLP Main Tank", "IS0126", "2742", 29680000.0, 29690000.0, "2026-11-20 08:00:00"),
		receipt("Gwab-1", "04640", "Gwab", "Gwab-North Diesel Bay", "IS0127", "2771", 29910000.0, 29920000.0, "2026-11-29 08:00:00"),
		receipt("Gwab-2", "04655", "Gwab", "Gwab-North Diesel Bay", "IS0127", "2771", 29920000.0, 29930000.0, "2026-11-30 08:00:00"),
		receipt("Gwab-3", "04660", "Gwab", "Gwab-North Diesel Bay", "IS0127", "2771", 29930000.0, 29936000.0, "2026-12-01 08:00:00"),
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

	def fields(self, out):
		return {k: (v["value"], v["status"]) for k, v in out["fields"].items()}

	def test_sheet_06567(self):
		f = self.fields(self.suggest())
		self.assertEqual(f["location"], ("Klipfontein", "ok"))
		self.assertEqual(f["asset_name"], ("IS0126", "ok"))  # three records end in 126; past receipts pick
		self.assertEqual(f["diesel_receipt_tank"], ("Klipfontein-KLP Main Tank", "ok"))
		self.assertEqual(f["open_reading_ltrs"], (29699417.0, "check"))
		self.assertEqual(f["close_reading_ltrs"], (29708844.0, "ok"))
		self.assertEqual(f["employee_name"], ("2742", "check"))
		self.assertEqual(f["date_time_diesel_receipt"][1], "missing")
		right = sum(f[k][0] == v for k, v in CAPTURED_06567.items())
		self.assertEqual(right, 8, "everything but the date, which is left blank")

	def test_sheet_04669(self):
		"""The sheet that came out all wrong at first: neat handwriting, 2s read as 9s."""
		out = self.suggest(READ_04669)
		f = self.fields(out)
		self.assertEqual(f["location"], ("Gwab", "ok"))  # receipts 046xx are Gwab's
		self.assertEqual(f["asset_name"], ("IS0127", "check"))  # 158197 read; of Gwab's bowsers 127 fits best, but a digit disagrees
		self.assertEqual(f["diesel_receipt_tank"], ("Gwab-North Diesel Bay", "check"))  # usual tank for IS0127
		self.assertEqual(f["bowser_plant_hours_km"], (45015, "ok"))
		self.assertEqual(f["open_reading_ltrs"][0], 29943210.0)
		self.assertEqual(f["close_reading_ltrs"][0], 29950420.0)
		self.assertEqual(f["employee_name"][0], "2771")
		self.assertEqual(f["diesel_receipt"], ("04669", "ok"))
		self.assertEqual(f["date_time_diesel_receipt"][0][:10], "2026-12-06")
		self.assertTrue(any("last reading (29936000)" in n for n in out["notes"]))
		right = sum(f[k][0] == v for k, v in CAPTURED_04669.items() if k != "date_time_diesel_receipt")
		self.assertEqual(right, 8, "everything; only the time (10H41 read as 10H11) is off")

	def test_receipt_number_outweighs_a_weak_bowser_match(self):
		s = read(READ_04669, fleet_no="45015")  # what the shifted columns produced: only "15" matches M15 M TANK
		s["probs"]["fleet_no"] = None
		out = self.suggest(s)
		f = self.fields(out)
		self.assertEqual(f["location"][0], "Gwab")  # 046xx
		self.assertEqual(f["location"][1], "check")  # but the bowser disagrees, so check both
		self.assertTrue(any("usually at M15" in n for n in out["notes"]))

	def test_stale_asset_location(self):
		"""IS077's Asset says Klipfontein; its receipts are all at M15."""
		s = read(READ_06567, fleet_no="077")
		s["receipt_number"] = None
		s["probs"]["fleet_no"] = {"p": one_hot("077"), "dots": []}
		f = self.fields(self.suggest(s))
		self.assertEqual(f["asset_name"][0], "IS077")
		self.assertEqual(f["location"][0], "M15")

	def test_site_from_receipt_numbers(self):
		self.assertEqual(self.module.site_by_receipt_number("06567", self.module.receipt_history()), ("Klipfontein", True))
		self.assertEqual(self.module.site_by_receipt_number("04669", self.module.receipt_history()), ("Gwab", True))  # 04640, 04655, 04660
		self.assertEqual(self.module.site_by_receipt_number("55555", self.module.receipt_history()), (None, False))
		self.assertEqual(self.module.site_by_receipt_number("08:15", self.module.receipt_history()), (None, False))

	def test_operator_closest_known_operator(self):
		s = read(received_by="8742", issued_by=None)
		f = self.fields(self.suggest(s))
		self.assertEqual(f["employee_name"], ("2742", "check"))

	def test_operator_who_never_did_a_receipt_is_flagged(self):
		out = self.suggest(read(received_by="2741", issued_by=None))
		self.assertEqual(out["fields"]["employee_name"]["status"], "check")
		self.assertTrue(any("not done a diesel receipt before" in n for n in out["notes"]))

	def test_unmatched_operator(self):
		s = read(received_by="9999", issued_by="9998")
		s["probs"]["received_by"] = s["probs"]["issued_by"] = {"p": one_hot("9999"), "dots": []}
		self.assertEqual(self.suggest(s)["fields"]["employee_name"]["status"], "missing")

	def test_site_falls_back_to_clerks_last_receipt(self):
		s = read(fleet_no="999")
		s["receipt_number"] = None
		s["probs"]["fleet_no"] = {"p": one_hot("999"), "dots": []}
		f = self.fields(self.suggest(s))
		self.assertEqual(f["location"], ("Gwab", "check"))  # clerk's most recent receipt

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
		self.assertEqual(self.module.reading_hints()["employee_digits"], 4)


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
	HINTS = {"reading_digits": 8, "employee_digits": 4}
	LIVE_HINTS = {"reading_digits": 6, "employee_digits": 4}  # what the live site suggests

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

	def test_wrong_digit_count_hint(self):
		for hint in (6, 7, None):
			with self.subTest(hint=hint):
				out = self.sr.read_sheet(self.make.as_pdf(self.make.draw_sheet()), "sheet.pdf", {"reading_digits": hint, "employee_digits": 4})
				self.assertEqual((out["rows"][0]["opening"], out["rows"][0]["closing"]), ("29699417", "29708844"))

	def test_cropped_scan_keeps_columns_in_place(self):
		"""Sheet 04669's scan lost the EQUIPMENT column and every value shifted one column."""
		page = self.make.draw_sheet(rotate=None)
		cropped = page[:, 400:]  # cut off the left border and most of EQUIPMENT
		out = self.sr.read_sheet(self.make.as_png(cropped), "sheet.png", self.HINTS)
		self.assertEqual(out["rows"][0]["hours_km"], "6193")
		self.assertEqual(out["rows"][0]["closing"], "29708844")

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
		for content, name in ((self.make.as_png(self.make.draw_sheet()[:300]), "scrap.png"), (b"", "empty.png"), (b"not an image", "notes.txt")):
			with self.assertRaises(self.sr.SheetError):
				self.sr.read_sheet(content, name)

	def _real(self, env, fixture):
		with open(os.environ[env], "rb") as f:
			out = self.sr.read_sheet(f.read(), "sheet.pdf", self.LIVE_HINTS)
		for key in ("receipt_number", "rows", "unclear"):
			self.assertEqual(out[key], fixture[key], key)

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_06567"), "set DIESEL_SHEET_06567 to the real scan's path")
	def test_real_sheet_06567(self):
		self._real("DIESEL_SHEET_06567", READ_06567)

	@unittest.skipUnless(os.environ.get("DIESEL_SHEET_04669"), "set DIESEL_SHEET_04669 to the real scan's path")
	def test_real_sheet_04669(self):
		self._real("DIESEL_SHEET_04669", READ_04669)


if __name__ == "__main__":
	unittest.main()
