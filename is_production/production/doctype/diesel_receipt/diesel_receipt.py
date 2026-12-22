# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Diesel Receipt, and filling one in from a scanned diesel sheet.

The clerk attaches the scan and scan_receipt() suggests values for the form.
Nothing is saved; the clerk reviews the suggestions. Handwriting is not read
(it's too varied to trust), so this works in two steps:

1. Reading the scan (OpenCV + Tesseract, in controllers/diesel_sheet_scan.py):
   for a Daily Diesel Sheet, the table is found by its long lines and printed
   column headings, the printed red serial number is read, and every
   handwritten cell of each filled-in row is cut out as a small image to show
   beside its field. The row with the widest TOTAL is suggested as the
   receipt's row. A printed bulk delivery ticket (no table) is read line by
   line instead.

2. Suggesting values (see "Suggesting values from history"): receipt books go
   to one site at a time and are used in order, so the receipts numbered around
   this one say which site it's from and roughly when; that site's recent
   receipts say which bowser, tank and operator are usual there.

Scanning needs numpy, opencv-python-headless, pytesseract (+ the tesseract-ocr
system package), pypdfium2 for PDFs, and Pillow. OpenCV and numpy are imported
on the first scan, so a server without them can still open and save receipts.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

import frappe
from frappe import _
from frappe.model.document import Document

from is_production.production.controllers.diesel_sheet_scan import SheetError, load_scan_packages, read_sheet

HISTORY_LIMIT = 20000  # past receipts looked at to learn sites, bowsers, tanks and operators

# Fields the clerk types from the scan (handwriting isn't read).
TYPED_FROM_SCAN = ("bowser_plant_hours_km", "open_reading_ltrs", "close_reading_ltrs")


class DieselReceipt(Document):
	pass


@frappe.whitelist()
def scan_receipt(file_url: str, docname: str | None = None) -> dict:
	"""Read the attached diesel sheet and suggest values for the form.

	Nothing is saved: the form shows the suggestions for the clerk to review,
	with the handwritten parts of the scan beside the fields they belong to.
	"""
	frappe.has_permission("Diesel Receipt", "write", throw=True)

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
		sheet = read_sheet(content, file_doc.file_name or file_url)
	except SheetError as exc:
		frappe.throw(str(exc), title=_("Could not read the scan"))

	return build_suggestions(sheet, docname)


def receipt_history(docname: str | None = None) -> list:
	"""Every receipt captured so far (submitted or draft), newest first."""
	return frappe.get_all(
		"Diesel Receipt",
		filters={"docstatus": ["<", 2], "name": ["!=", docname or ""]},
		fields=["diesel_receipt", "location", "asset_name", "diesel_receipt_tank", "employee_name", "date_time_diesel_receipt"],
		order_by="date_time_diesel_receipt desc",
		limit=HISTORY_LIMIT,
	)


def build_suggestions(sheet: dict, docname: str | None = None) -> dict:
	"""Turn what was read off the sheet (receipt number, crops) into suggested values."""
	rows = sheet.get("rows") or []
	result = ScanResult(
		crops=sheet.get("crops") or {}, rows=rows, row_images=sheet.get("row_images") or [], row=sheet.get("row") or 0
	)
	fields = result.fields
	history = receipt_history(docname)
	if sheet.get("poor"):
		result.warnings.append(
			_("Poor quality scan: what could be read is filled in and shown. Please type the rest from the scan.")
		)
	ticket = sheet.get("ticket") if sheet.get("kind") == "ticket" else None

	# 1. Receipt number: printed, so read reliably. A ticket's delivery number is kept as printed.
	raw = sheet.get("receipt_number")
	if ticket:
		number, warning = (re.sub(r"\D", "", raw or "") or None), None
		result.notes.append(_("Read from a printed bulk delivery ticket."))
	else:
		number, warning = parse_receipt_number(raw)
	if sheet.get("kind") == "control_sheet":
		result.notes.append(
			_(
				"Diesel Delivery Control Sheet: the Opening Reading is the truck's Reading Before, "
				"the Closing Reading its Reading After."
			)
		)
	unsure = warning or sheet.get("poor")
	fields["diesel_receipt"] = FieldValue(number, raw, "missing" if not number else ("check" if unsure else "ok"))
	if warning:
		result.warnings.append(warning)
	elif not number:
		result.warnings.append(_("Could not read the receipt number; please type it from the scan."))
	if len(rows) > 1:
		result.notes.append(
			_("The sheet has {0} filled-in rows; the scan shown is row {1}, the one with the largest total. Choose another row below if this receipt is for a different one.").format(
				len(rows), result.row + 1
			)
		)

	# 2. Site: the site of the receipts numbered around this one.
	site, sure = site_by_receipt_number(number, history)
	if site:
		fields["location"] = FieldValue(site, None, "ok" if sure else "check")
		if not sure:
			result.notes.append(_("Site {0}: from receipts numbered near this one, but those come from more than one site.").format(site))
	else:
		last = [r for r in history if r.get("location")]
		mine = frappe.get_all(
			"Diesel Receipt", filters={"owner": frappe.session.user, "docstatus": ["<", 2]}, pluck="location", order_by="creation desc", limit=1
		)
		site = (mine or [None])[0] or (last[0]["location"] if last else None)
		fields["location"] = FieldValue(site, None, "check" if site else "missing")
		if site:
			result.notes.append(_("No receipts numbered near this one yet; site set to {0}, the site of your last receipt.").format(site))
		else:
			result.warnings.append(_("Could not work out the site; please choose it."))

	if site:
		# 3. Bowser, tank and operator: what's usual at that site.
		bowser, only = usual(history, site, "asset_name")
		fields["asset_name"] = FieldValue(bowser, None, "ok" if only else "check")
		if bowser and not only:
			result.notes.append(_("Bowser {0} is the one used most at {1} lately; check it against the scan.").format(bowser, site))

		tanks = _records(result, "Diesel Site Tank Setup", filters={"location": site, "docstatus": ["!=", 2]}, pluck="name")
		if len(tanks) == 1:
			fields["diesel_receipt_tank"] = FieldValue(tanks[0], None, "ok")
		else:
			tank, _only = usual(history, site, "diesel_receipt_tank", allowed=set(tanks), asset_name=bowser)
			if not tank:
				tank, _only = usual(history, site, "diesel_receipt_tank", allowed=set(tanks))
			fields["diesel_receipt_tank"] = FieldValue(tank, None, "check" if tank else "missing")
			if tank:
				result.notes.append(_("{0} has {1} tanks; {2} is the one usually used with this bowser.").format(site, len(tanks), tank))

		active = set(_records(result, "Employee", filters={"status": "Active"}, pluck="name")) or None
		operator, only = usual(history, site, "employee_name", allowed=active)
		fields["employee_name"] = FieldValue(operator, None, "ok" if only else "check")
		if operator and not only:
			result.notes.append(_("Operator {0} does most receipts at {1}; check it against the scan.").format(operator, site))

	# 4. Date: printed on a ticket; on a sheet, from the receipts either side of this one in its book.
	when = ticket_datetime(ticket.get("date"), ticket.get("time")) if ticket else None
	day, how = (None, None) if when else estimate_date(number, history, site)
	if when:
		fields["date_time_diesel_receipt"] = FieldValue(f"{when:%Y-%m-%d %H:%M:00}", f"{ticket.get('date')} {ticket.get('time') or ''}".strip(), "ok")
	elif day:
		fields["date_time_diesel_receipt"] = FieldValue(f"{day:%Y-%m-%d} 00:00:00", None, "check")
		result.notes.append(how + " " + _("Correct the date if needed and type the time from the scan."))
	else:
		fields["date_time_diesel_receipt"] = FieldValue(None, None, "type")

	# 5. Readings: printed on a ticket (checked against the delivered litres); typed from a sheet.
	for fieldname in TYPED_FROM_SCAN:
		fields[fieldname] = FieldValue(None, None, "type")
	if ticket:
		opening, closing, adds_up = ticket_readings(ticket.get("opening"), ticket.get("closing"), ticket.get("total_litres"))
		status = "ok" if adds_up else "check"
		if opening is not None:
			fields["open_reading_ltrs"] = FieldValue(opening, ticket.get("opening"), status)
		if closing is not None:
			fields["close_reading_ltrs"] = FieldValue(closing, ticket.get("closing"), status)
		if not adds_up and opening is not None and closing is not None:
			result.warnings.append(
				_("The ticket's totals don't add up to its delivered litres ({0}); check the readings against the scan.").format(ticket.get("total_litres"))
			)

	warn_if_duplicate(result, docname)
	return result.to_dict()


def _records(result, doctype: str, **kwargs) -> list:
	"""frappe.get_list, but a user without access gets a warning instead of a failed scan."""
	try:
		return frappe.get_list(doctype, **kwargs)
	except frappe.PermissionError:
		frappe.clear_messages()
		result.warnings.append(_("You don't have access to {0} records, so that field was not suggested.").format(_(doctype)))
		return []


def warn_if_duplicate(result: ScanResult, docname: str | None = None) -> None:
	number = result.fields["diesel_receipt"].value
	if not number:
		return
	existing = frappe.get_all(
		"Diesel Receipt", filters={"diesel_receipt": number, "docstatus": ["!=", 2], "name": ["!=", docname or ""]}, pluck="name"
	)
	if existing:
		result.fields["diesel_receipt"].status = "check"
		result.warnings.append(_("Receipt number {0} has already been captured: {1}.").format(number, ", ".join(existing)))


# ---------------------------------------------------------------------------
# Suggesting values from history
# ---------------------------------------------------------------------------

# `history` is a list of past receipts (newest first), each with the Diesel
# Receipt fields diesel_receipt, location, asset_name, diesel_receipt_tank,
# employee_name and date_time_diesel_receipt. No Frappe calls here: the data
# comes from receipt_history().

RECEIPT_NUMBER_LENGTH = 5  # matches the doctype's Data field length
RECEIPT_NEIGHBOURHOOD = 50  # receipts this close in number are probably from the same book
RECENT = 30  # a site's latest receipts, for what's usual there now


@dataclass
class FieldValue:
	value: object = None
	read_as: str | None = None  # what was read off the sheet
	status: str = "ok"  # ok | check | missing | type (type it from the scan)

	def to_dict(self):
		return {"value": self.value, "read_as": self.read_as, "status": self.status}


@dataclass
class ScanResult:
	fields: dict[str, FieldValue] = field(default_factory=dict)
	warnings: list[str] = field(default_factory=list)  # needs a human look
	notes: list[str] = field(default_factory=list)  # informational
	crops: dict[str, str] = field(default_factory=dict)  # parts of the scan as image data URLs (whole document)
	rows: list[dict[str, str]] = field(default_factory=list)  # a sheet's filled-in rows: {column: image}
	row_images: list[str] = field(default_factory=list)  # each whole row, for choosing one
	row: int = 0  # the row this receipt is probably for

	def to_dict(self):
		return {
			"fields": {k: v.to_dict() for k, v in self.fields.items()},
			"warnings": self.warnings,
			"notes": self.notes,
			"crops": self.crops,
			"rows": self.rows,
			"row_images": self.row_images,
			"row": self.row,
		}


def parse_receipt_number(text) -> tuple[str | None, str | None]:
	"""'I 06567' or '106567' -> ('06567', None). Returns (value, warning).

	The serial is printed as 'I 06567'; OCR reads the 'I' as '1', so a
	six-digit number starting with 1 is the normal case, not an error.
	"""
	if not text:
		return None, None
	digits = re.sub(r"\D", "", str(text))
	if not digits:
		return None, f"Receipt number '{text}' has no digits."
	if len(digits) == RECEIPT_NUMBER_LENGTH + 1 and digits[0] == "1":
		return digits[1:], None
	if len(digits) > RECEIPT_NUMBER_LENGTH:
		return digits[-RECEIPT_NUMBER_LENGTH:], f"Receipt number read as '{text}'; using the last {RECEIPT_NUMBER_LENGTH} digits."
	return digits.zfill(RECEIPT_NUMBER_LENGTH), None


def _number(text) -> int | None:
	"""A receipt number as an int; None for entries like '08:15' or 'D47'."""
	text = str(text or "").strip()
	return int(text) if text.isdigit() else None


def _when(value) -> datetime | None:
	if isinstance(value, datetime):
		return value
	if isinstance(value, date):
		return datetime(value.year, value.month, value.day)
	try:
		return datetime.fromisoformat(str(value)) if value else None
	except ValueError:
		return None


def _neighbours(number, history, site=None):
	"""Past receipts numbered within RECEIPT_NEIGHBOURHOOD of `number`: [(number, receipt)]."""
	n = _number(number)
	if n is None:
		return []
	return [
		(k, r)
		for r in history
		if (k := _number(r.get("diesel_receipt"))) is not None
		and k != n
		and abs(k - n) <= RECEIPT_NEIGHBOURHOOD
		and (site is None or r.get("location") == site)
	]


def site_by_receipt_number(number, history) -> tuple[str | None, bool]:
	"""The site of the receipts numbered around this one. Returns (site, sure):
	sure when at least 3 nearby receipts and 80% of them agree."""
	near = Counter(r["location"] for _, r in _neighbours(number, history) if r.get("location"))
	if not near:
		return None, False
	site, votes = near.most_common(1)[0]
	return site, votes >= 3 and votes / sum(near.values()) >= 0.8


def estimate_date(number, history, site=None) -> tuple[date | None, str | None]:
	"""When this receipt was probably written, from the receipts either side of
	it in the same book (books are used in order). Returns (date, explanation)."""
	n = _number(number)
	book = [(k, when) for k, r in _neighbours(number, history, site) if (when := _when(r.get("date_time_diesel_receipt")))]
	before = max((b for b in book if b[0] < n), default=None, key=lambda b: b[0])
	after = min((b for b in book if b[0] > n), default=None, key=lambda b: b[0])
	if before and after:
		if after[1] < before[1]:  # this stretch of the book wasn't used in date order
			return None, None
		share = (n - before[0]) / (after[0] - before[0])
		guess = before[1] + (after[1] - before[1]) * share
		return guess.date(), (
			f"Date estimated from receipts {before[0]:05d} ({before[1]:%d/%m/%Y}) and {after[0]:05d} ({after[1]:%d/%m/%Y})."
		)
	nearest = before or after
	if nearest:
		return nearest[1].date(), f"Date estimated from receipt {nearest[0]:05d}, dated {nearest[1]:%d/%m/%Y}."
	return None, None


def usual(history, site, fieldname, allowed=None, **match) -> tuple[str | None, bool]:
	"""The most common `fieldname` among the site's RECENT latest receipts.

	`match` narrows the receipts further (e.g. asset_name="IS0127"); `allowed`
	limits the answers (e.g. active employees). Returns (value, only_one): only_one
	when nothing else was used there recently, so the guess is probably right.
	"""
	recent = [r for r in history if r.get("location") == site and all(r.get(k) == v for k, v in match.items())][:RECENT]
	counts = Counter(v for r in recent if (v := r.get(fieldname)) and (allowed is None or v in allowed))
	if not counts:
		return None, False
	return counts.most_common(1)[0][0], len(counts) == 1


# ---------------------------------------------------------------------------
# Printed bulk delivery tickets
# ---------------------------------------------------------------------------

_TICKET_DATE_FORMATS = ("%d/%m/%y", "%d/%m/%Y", "%d-%m-%y", "%d-%m-%Y", "%d.%m.%y", "%d.%m.%Y")


def ticket_datetime(date_text, time_text) -> datetime | None:
	"""'03/12/26' + '18:55' -> 2026-12-03 18:55 (South African day-first dates)."""
	day = None
	for fmt in _TICKET_DATE_FORMATS:
		try:
			day = datetime.strptime(str(date_text or "").strip(), fmt)
			break
		except ValueError:
			continue
	if not day:
		return None
	m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", str(time_text or "").strip())
	if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
		return day.replace(hour=int(m.group(1)), minute=int(m.group(2)))
	return day


def _litres(text) -> list[float]:
	"""A printed litre figure, plus the reading with a trailing '1' dropped
	(OCR sometimes reads the unit 'L' as '1': 3335025L -> 33350251)."""
	digits = re.sub(r"[^\d]", "", str(text or ""))
	if not digits:
		return []
	options = [float(digits)]
	if len(digits) > 1 and digits.endswith("1"):
		options.append(float(digits[:-1]))
	return options


def ticket_readings(opening, closing, delivered) -> tuple[float | None, float | None, bool]:
	"""Opening and closing totals from a ticket, and whether closing - opening
	equals the printed delivered litres (then all three were read right)."""
	for o in _litres(opening):
		for c in _litres(closing):
			for d in _litres(delivered):
				if abs(c - o - d) < 1:
					return o, c, True
	o, c = (_litres(opening) or [None])[0], (_litres(closing) or [None])[0]
	return o, c, False
