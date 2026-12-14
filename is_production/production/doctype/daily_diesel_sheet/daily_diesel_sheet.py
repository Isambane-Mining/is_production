# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Daily Diesel Sheet, and filling one in from the scanned sheet.

The clerk attaches the scan and scan_daily_sheet() suggests values for the form.
Nothing is saved; the clerk reviews the suggestions. Handwriting is not read, so:

1. Reading the scan (controllers/diesel_sheet_scan.py): every page's printed
   serial number is read, and the handwritten parts are cut out as small images
   to show beside their fields: SITE, SHIFT, DATE, the corner where the bowser is
   written, and every cell of every filled-in row.

2. Suggesting values from history: sheet books go to one site and bowser at a time
   and are used in order, so the sheets numbered around this one say which site
   and bowser it's from, and roughly when. That bowser's last sheet gives the first
   row's opening reading (each row then opens where the one above closed).

Checked against the rico site's 2026 sheets: where the nearby sheets agree, the
site is right 95% of the time and the bowser 91%; where they don't, the guess is
mostly wrong, so the site is left for the clerk. A bowser's sheets continue each
other's readings about two times in three, so that opening is always a "check".
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import frappe
from frappe import _
from frappe.model.document import Document

from is_production.production.controllers.diesel_sheet_scan import (
	SheetError,
	load_scan_packages,
	read_daily_sheets,
)


class DailyDieselSheet(Document):
	pass


HISTORY_LIMIT = 20000  # past sheets looked at to learn sites, bowsers, operators and shifts
NEIGHBOURHOOD = 50  # sheets this close in number are probably from the same book
RECENT = 30  # a site's latest sheets, for what's usual there now
# Sheet numbers are reused: Uitgevallen's books ran 01675-01775 to June 2026, Koppie's from
# July, Kriel's 017xx now. On rico, voting on sheets from the last 60 days put 1057 of 1092
# sheets at the right site and none at a wrong one; all history, 807 right and 44 wrong.
BOOK_DAYS = 60
SHIFT_ORDER = {"Day": 0, "Morning": 0, "Afternoon": 1, "Night": 2, "Night Shift": 2}


@dataclass
class FieldValue:
	value: object = None
	read_as: str | None = None  # what was read off the sheet
	status: str = "ok"  # ok | check | missing | type (type it from the scan)
	note: str | None = None  # where the suggestion came from, when that's worth saying

	def to_dict(self):
		return {"value": self.value, "read_as": self.read_as, "status": self.status, "note": self.note}


@dataclass
class ScanResult:
	fields: dict[str, FieldValue] = field(default_factory=dict)
	opening: FieldValue = field(default_factory=lambda: FieldValue(status="type"))  # first row's opening
	warnings: list[str] = field(default_factory=list)  # needs a human look
	notes: list[str] = field(default_factory=list)  # informational
	crops: dict[str, str] = field(default_factory=dict)  # header parts of the scan, as image data URLs
	rows: list[dict[str, str]] = field(default_factory=list)  # every filled-in row: {column: image}
	row_images: list[str] = field(default_factory=list)  # each whole row

	def to_dict(self):
		return {
			"fields": {k: v.to_dict() for k, v in self.fields.items()},
			"opening": self.opening.to_dict(),
			"warnings": self.warnings,
			"notes": self.notes,
			"crops": self.crops,
			"rows": self.rows,
			"row_images": self.row_images,
		}


@frappe.whitelist()
def scan_daily_sheet(file_url: str, docname: str | None = None) -> dict:
	"""Read the attached Daily Diesel Sheet scan and suggest values for the form."""
	frappe.has_permission("Daily Diesel Sheet", "write", throw=True)

	file_doc = frappe.get_doc("File", {"file_url": file_url})
	file_doc.check_permission("read")
	content = file_doc.get_content()
	if isinstance(content, str):  # Frappe decodes files that happen to be valid UTF-8
		content = content.encode()

	try:
		load_scan_packages()
	except ImportError as exc:
		frappe.throw(_("Scanning needs extra Python packages on the server: {0}").format(exc))

	try:
		sheets = read_daily_sheets(content, file_doc.file_name or file_url)
	except SheetError as exc:
		frappe.throw(str(exc), title=_("Could not read the scan"))

	ours = [s for s in sheets if not s.get("other_layout")]
	if not ours:
		frappe.throw(
			_(
				"This is another company's diesel sheet layout (DATE, TIME, OPENING... DRIVER NAME), "
				"which can't be read yet. Please type the form from the scan."
			),
			title=_("Sheet layout not supported yet"),
		)
	return build_suggestions(ours, docname)


def sheet_history(docname: str | None = None) -> list:
	"""Every sheet captured so far (submitted or draft), newest first."""
	sheets = frappe.get_all(
		"Daily Diesel Sheet",
		filters={"docstatus": ["<", 2], "name": ["!=", docname or ""]},
		fields=[
			"name",
			"daily_diesel_sheet_ref",
			"location",
			"asset_name",
			"employee_name",
			"shift",
			"daily_sheet_date",
			"creation",
		],
		order_by="daily_sheet_date desc, creation desc",
		limit=HISTORY_LIMIT,
	)
	return sorted(sheets, key=_sheet_order, reverse=True)


def _sheet_order(sheet) -> tuple:
	"""Oldest to newest: by date, then shift (Day before Night), then when it was captured."""
	return (
		str(sheet.get("daily_sheet_date") or ""),
		SHIFT_ORDER.get(sheet.get("shift"), 0),
		str(sheet.get("creation") or ""),
	)


def build_suggestions(sheets: list[dict], docname: str | None = None) -> dict:
	"""Turn what was read off the sheet(s) (serial numbers, crops) into suggested values."""
	result = ScanResult(crops=dict(sheets[0].get("crops") or {}))
	for sheet in sheets:
		result.rows.extend(sheet.get("rows") or [])
		result.row_images.extend(sheet.get("row_images") or [])
	fields = result.fields
	history = sheet_history(docname)

	# 1. Serial number(s): printed, so read reliably. One record can cover several sheets.
	numbers, raws = [], []
	for sheet in sheets:
		raw = sheet.get("receipt_number")
		number, warning = parse_serial(raw)
		if warning:
			result.warnings.append(warning)
		if number is not None and number not in numbers:
			numbers.append(number)
			raws.append(raw)
	if not numbers:
		result.warnings.append(_("Could not read the sheet number; please type it from the scan."))
	if len(sheets) > 1:
		result.notes.append(
			_("The file has {0} sheets; their {1} rows are all in the table.").format(
				len(sheets), len(result.rows)
			)
		)

	# 2. Site: the site of the sheets numbered around this one, when they agree.
	# The books in use now: sheets from the last BOOK_DAYS, unless none are numbered nearby.
	recent = recent_sheets(history)
	book = recent if _neighbours(numbers, recent) else history
	site, sure, candidates = site_by_number(numbers, book)
	if site and sure:
		fields["location"] = FieldValue(site)
	elif candidates:
		# Nearby numbers disagree: on rico that guess was wrong six times in seven.
		site = None
		fields["location"] = FieldValue(None, status="missing")
		result.notes.append(
			_("Sheets numbered near this one are from {0}; choose the site from the scan.").format(
				", ".join(candidates)
			)
		)
	else:
		site = _my_last_site()
		fields["location"] = FieldValue(site, status="check" if site else "missing")
		if site:
			result.notes.append(
				_(
					"No sheets numbered near this one yet; site set to {0}, the site of your last sheet."
				).format(site)
			)

	fields["daily_diesel_sheet_ref"] = FieldValue(
		format_ref(numbers, site, history) if numbers else None,
		" / ".join(str(r) for r in raws) or None,
		"ok" if numbers else "missing",
	)

	if site:
		# 3. Bowser: the one the nearby sheets of this site are for; else the usual one there.
		bowser, sure_bowser = vote(_neighbours(numbers, book, site), "asset_name")
		if not sure_bowser:
			usual_bowser, only = usual(history, site, "asset_name")
			bowser = usual_bowser or bowser
			sure_bowser = only
		fields["asset_name"] = FieldValue(bowser, status="ok" if bowser and sure_bowser else "check")
		if bowser and not sure_bowser:
			result.notes.append(
				_("Bowser {0} is the one used most at {1} lately; check it against the scan.").format(
					bowser, site
				)
			)

		# 4. Operator: the usual one for that bowser at that site.
		active = set(_records(result, "Employee", filters={"status": "Active"}, pluck="name")) or None
		match = {"asset_name": bowser} if bowser else {}
		operator, only = usual(history, site, "employee_name", allowed=active, **match)
		if not operator and match:
			operator, only = usual(history, site, "employee_name", allowed=active)
		fields["employee_name"] = FieldValue(operator, status="ok" if only else "check")

		# 5. Shift: only where the site works one shift.
		shift, only = usual(history, site, "shift")
		fields["shift"] = FieldValue(shift if only else None, status="ok" if shift and only else "type")

		# 6. First row's opening: where the bowser's last sheet closed.
		if bowser:
			result.opening = last_closing(bowser, history)

	# 7. Date: from the sheets either side of this one in its book.
	day, how = estimate_date(numbers, book, site)
	fields["daily_sheet_date"] = FieldValue(
		f"{day:%Y-%m-%d}" if day else None, status="check" if day else "type"
	)
	if how:
		result.notes.append(how + " " + _("Correct the date from the scan if needed."))

	# The site's whole history, or with no site only recent sheets: old books of other
	# companies reused these numbers.
	warn_if_duplicate(result, numbers, site, history if site else recent)
	return result.to_dict()


def _my_last_site() -> str | None:
	mine = frappe.get_all(
		"Daily Diesel Sheet",
		filters={"owner": frappe.session.user, "docstatus": ["<", 2]},
		pluck="location",
		order_by="creation desc",
		limit=1,
	)
	return (mine or [None])[0]


def _records(result, doctype: str, **kwargs) -> list:
	"""frappe.get_list, but a user without access gets a warning instead of a failed scan."""
	try:
		return frappe.get_list(doctype, **kwargs)
	except frappe.PermissionError:
		frappe.clear_messages()
		result.warnings.append(
			_("You don't have access to {0} records, so that field was not suggested.").format(_(doctype))
		)
		return []


def last_closing(bowser: str, history: list) -> FieldValue:
	"""The closing reading on the bowser's latest sheet: where this sheet's first row opens."""
	last = next((s for s in history if s.get("asset_name") == bowser), None)
	if not last:
		return FieldValue(None, status="type")
	closing = frappe.get_all(
		"Daily Diesel Entries",
		filters={"parent": last["name"], "parenttype": "Daily Diesel Sheet"},
		pluck="close_reading",
		order_by="idx desc",
		limit=1,
	)
	if not closing or not closing[0]:
		return FieldValue(None, status="type")
	which = ", ".join(
		str(v)
		for v in (
			last.get("daily_diesel_sheet_ref"),
			_format_date(last.get("daily_sheet_date")),
			last.get("shift"),
		)
		if v
	)
	return FieldValue(
		closing[0],
		status="check",
		note=_("Where {0}'s last sheet ({1}) closed. Check it against the scan's first row.").format(
			bowser, which
		),
	)


def warn_if_duplicate(result: ScanResult, numbers: list[int], site: str | None, history: list) -> None:
	if not numbers:
		return
	existing = [
		s["name"]
		for s in history
		if set(ref_numbers(s.get("daily_diesel_sheet_ref"))) & set(numbers)
		and (not site or s.get("location") == site)
	]
	if existing:
		result.fields["daily_diesel_sheet_ref"].status = "check"
		result.warnings.append(
			_("Sheet number {0} has already been captured: {1}.").format(
				result.fields["daily_diesel_sheet_ref"].value, ", ".join(existing[:5])
			)
		)


# ---------------------------------------------------------------------------
# Sheet numbers
# ---------------------------------------------------------------------------
# A sheet's serial is printed "I 04668" (Isambane books) or "24785" (Excavo books).
# Clerks type it as 04668, 104668 (the I read as 1: Kriel's habit) or I 04668 (Plot 22),
# and a record covering two sheets as "02540/02541". Numbers are compared as ints.

SERIAL_LENGTH = 5


def parse_serial(text) -> tuple[int | None, str | None]:
	"""What the scan read -> (number, warning). '104668', 'I 04668' and '4668' are all 4668."""
	if not text:
		return None, None
	digits = re.sub(r"\D", "", str(text))
	if not digits:
		return None, _("Sheet number '{0}' has no digits.").format(text)
	if len(digits) == SERIAL_LENGTH + 1 and digits[0] == "1":
		return int(digits[1:]), None
	if len(digits) > SERIAL_LENGTH:
		return int(digits[-SERIAL_LENGTH:]), _(
			"Sheet number read as '{0}'; using the last {1} digits."
		).format(text, SERIAL_LENGTH)
	return int(digits), None


def ref_numbers(ref) -> list[int]:
	"""The sheet numbers in a captured reference: '02540/02541' -> [2540, 2541], '101725' -> [1725]."""
	out = []
	for group in re.findall(r"\d+", str(ref or "")):
		if len(group) == SERIAL_LENGTH + 1 and group[0] == "1":
			group = group[1:]
		if 3 <= len(group) <= SERIAL_LENGTH:
			out.append(int(group))
	return out


def ref_style(site: str | None, history: list) -> str:
	"""How the site's clerks write sheet numbers: '5' (04668), '1+5' (104668) or 'I' (I 04668)."""
	styles = Counter()
	for s in history:
		if site and s.get("location") != site:
			continue
		ref = str(s.get("daily_diesel_sheet_ref") or "").strip()
		if re.fullmatch(r"1\d{5}", ref):
			styles["1+5"] += 1
		elif re.fullmatch(r"I\s?\d{5}", ref, re.IGNORECASE):
			styles["I"] += 1
		elif re.fullmatch(r"\d{5}", ref):
			styles["5"] += 1
		if sum(styles.values()) >= RECENT:
			break
	return styles.most_common(1)[0][0] if styles else "5"


def format_ref(numbers: list[int], site: str | None, history: list) -> str:
	"""Sheet number(s) written the way this site's clerks write them, '/' between sheets."""
	style = ref_style(site, history)
	pattern = {"1+5": "1{:05d}", "I": "I {:05d}"}.get(style, "{:05d}")
	return "/".join(pattern.format(n) for n in numbers)


# ---------------------------------------------------------------------------
# Suggesting values from history
# ---------------------------------------------------------------------------
# `history` is a list of past sheets (newest first), each with the Daily Diesel
# Sheet fields name, daily_diesel_sheet_ref, location, asset_name, employee_name,
# shift, daily_sheet_date and creation. No Frappe calls here: the data comes from
# sheet_history().


def recent_sheets(history: list) -> list:
	"""Sheets dated within BOOK_DAYS of the newest one: the books in use now."""
	days = [d for s in history if (d := _day(s.get("daily_sheet_date")))]
	if not days:
		return history
	since = max(days) - timedelta(days=BOOK_DAYS)
	return [s for s in history if (d := _day(s.get("daily_sheet_date"))) and d >= since]


def _neighbours(numbers: list[int], history: list, site: str | None = None) -> list:
	"""Past sheets numbered within NEIGHBOURHOOD of these: [(distance, number, sheet)]."""
	out = []
	for s in history:
		if site and s.get("location") != site:
			continue
		for k in ref_numbers(s.get("daily_diesel_sheet_ref")):
			gaps = [abs(k - n) for n in numbers if k != n]
			if gaps and min(gaps) <= NEIGHBOURHOOD:
				out.append((min(gaps), k, s))
				break
	return out


def vote(neighbours: list, fieldname: str) -> tuple[str | None, bool]:
	"""The most common value among the neighbours: (value, sure). Sure when at least 3
	neighbours have a value and 80% of them agree."""
	counts = Counter(s.get(fieldname) for _, _, s in neighbours if s.get(fieldname))
	if not counts:
		return None, False
	value, votes = counts.most_common(1)[0]
	return value, votes >= 3 and votes / sum(counts.values()) >= 0.8


def site_by_number(numbers: list[int], history: list) -> tuple[str | None, bool, list[str]]:
	"""The site of the sheets numbered around this one: (site, sure, every site seen nearby)."""
	near = _neighbours(numbers, history)
	site, sure = vote(near, "location")
	candidates = [
		s for s, _ in Counter(s.get("location") for _, _, s in near if s.get("location")).most_common()
	]
	return site, sure, candidates


def usual(history: list, site: str, fieldname: str, allowed=None, **match) -> tuple[str | None, bool]:
	"""The most common `fieldname` among the site's RECENT latest sheets: (value, only_one).
	`match` narrows the sheets (e.g. asset_name="IS0127"); `allowed` limits the answers."""
	recent = [
		s for s in history if s.get("location") == site and all(s.get(k) == v for k, v in match.items())
	][:RECENT]
	counts = Counter(v for s in recent if (v := s.get(fieldname)) and (allowed is None or v in allowed))
	if not counts:
		return None, False
	return counts.most_common(1)[0][0], len(counts) == 1


def _day(value) -> date | None:
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value)[:10]) if value else None
	except ValueError:
		return None


def _format_date(value) -> str:
	day = _day(value)
	return f"{day:%d-%m-%Y}" if day else ""


def estimate_date(numbers: list[int], history: list, site: str | None) -> tuple[date | None, str | None]:
	"""When this sheet was probably written, from the site's sheets either side of it in
	the same book (books are used in order). Returns (date, explanation).

	Only the site's own sheets: other companies' books reuse the same numbers."""
	if not numbers or not site:
		return None, None
	n = numbers[0]
	book = [
		(k, d) for _, k, s in _neighbours(numbers, history, site) if (d := _day(s.get("daily_sheet_date")))
	]
	before = max((b for b in book if b[0] < n), default=None, key=lambda b: b[0])
	after = min((b for b in book if b[0] > n), default=None, key=lambda b: b[0])
	if before and after:
		if after[1] < before[1]:  # this stretch of the book wasn't used in date order
			return None, None
		share = (n - before[0]) / (after[0] - before[0])
		guess = before[1] + (after[1] - before[1]) * share
		return guess, _("Date estimated from sheets {0:05d} ({1}) and {2:05d} ({3}).").format(
			before[0], f"{before[1]:%d/%m/%Y}", after[0], f"{after[1]:%d/%m/%Y}"
		)
	nearest = before or after
	if nearest:
		return nearest[1], _("Date estimated from sheet {0:05d}, dated {1}.").format(
			nearest[0], f"{nearest[1]:%d/%m/%Y}"
		)
	return None, None
