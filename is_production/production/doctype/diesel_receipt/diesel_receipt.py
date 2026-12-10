# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Diesel Receipt, and filling one in from a scanned diesel sheet.

The clerk attaches the scan and scan_receipt() suggests values for the form.
Nothing is saved; the clerk reviews the suggestions. Handwriting is not read
(it's too varied to trust), so this works in two steps:

1. Reading the scan (OpenCV + Tesseract, see "Reading the scanned sheet"):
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

import base64
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

import frappe
from frappe import _
from frappe.model.document import Document

cv2 = None  # OpenCV and numpy, set by load_scan_packages()
np = None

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
	fields["diesel_receipt"] = FieldValue(number, raw, "missing" if not number else ("check" if warning else "ok"))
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


# ---------------------------------------------------------------------------
# Reading the scanned sheet
# ---------------------------------------------------------------------------

DPI = 300
TARGET_LONG_SIDE = 3300  # A4 at 300 dpi
CROP_HEIGHT = 110  # px; crops are scaled to this height for the form
ROW_IMAGE_HEIGHT = 56  # px; row strips for choosing a row (shown at this size: keep in step with .diesel-scan-row in dashboards.css)
TICKET_LINE_HEIGHT = 60  # px; a printed line of a delivery ticket
MAX_ROWS = 15  # filled-in rows looked at on one sheet
LINE_THICKEN = 5  # px; lets slightly tilted or bowed grid lines count as lines

# Column headings as printed, in their usual order.
COLUMNS = {
	"equipment": ("EQUIPMENT",),
	"fleet_no": ("FLEET",),
	"hours_km": ("HOURS", "KM"),
	"opening": ("OPENING",),
	"closing": ("CLOSING",),
	"total_litres": ("TOTAL", "LITERS", "LITRES"),
	"time": ("TIME",),
	"received_by": ("RECEIVED",),
	"issued_by": ("ISSUED",),
}
HANDWRITTEN_COLUMNS = ("fleet_no", "hours_km", "opening", "closing", "total_litres", "time", "received_by", "issued_by")


def load_scan_packages() -> None:
	"""Import OpenCV and numpy for scanning. Raises ImportError if they're missing."""
	global cv2, np
	if cv2 is None:
		import cv2 as _cv2
		import numpy as _np

		cv2, np = _cv2, _np


class SheetError(Exception):
	"""Raised with a message that is safe to show to the user."""


# ---------------------------------------------------------------------------
# Loading and orienting the page
# ---------------------------------------------------------------------------


def load_page(content: bytes, filename: str = "") -> np.ndarray:
	"""PDF (first page) or image -> BGR array with the long side ~TARGET_LONG_SIDE px."""
	if not content:
		raise SheetError("The attached file is empty.")
	from PIL import Image, ImageOps, UnidentifiedImageError

	try:
		if content[:5] == b"%PDF-" or filename.lower().endswith(".pdf"):
			import pypdfium2 as pdfium

			pdf = pdfium.PdfDocument(content)
			if len(pdf) == 0:
				raise SheetError("The PDF has no pages.")
			image = pdf[0].render(scale=DPI / 72).to_pil()
		else:
			image = ImageOps.exif_transpose(Image.open(io.BytesIO(content)))  # phone photos
	except (UnidentifiedImageError, OSError, pdfium_error()) as exc:
		raise SheetError(f"Could not open {filename or 'the file'} as an image or PDF.") from exc

	page = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
	scale = TARGET_LONG_SIDE / max(page.shape[:2])
	if abs(scale - 1) > 0.05:
		page = cv2.resize(page, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
	return deskew(page)


def pdfium_error():
	try:
		import pypdfium2 as pdfium

		return pdfium.PdfiumError
	except (ImportError, AttributeError):
		return OSError


def deskew(page: np.ndarray) -> np.ndarray:
	"""Straighten a page tilted by up to ~10 degrees, using the table's long lines."""
	gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
	edges = cv2.Canny(gray, 50, 150)
	lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=300, minLineLength=max(gray.shape) // 4, maxLineGap=10)
	# No lines: OpenCV 5.0 returns None, 5.1 an empty array (which gave a NaN tilt that blanked the page).
	lines = np.asarray(lines if lines is not None else [], dtype=np.int32).reshape(-1, 4)  # 4 and 5 shapes differ
	if not len(lines):
		return page
	angles = []
	for x1, y1, x2, y2 in lines:
		a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
		a = (a + 45) % 90 - 45  # deviation from the nearest axis
		angles.append(a)
	tilt = float(np.median(angles))
	if abs(tilt) < 0.3 or abs(tilt) > 10:
		return page
	h, w = gray.shape
	m = cv2.getRotationMatrix2D((w / 2, h / 2), tilt, 1.0)
	return cv2.warpAffine(page, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))


# ---------------------------------------------------------------------------
# Finding the table
# ---------------------------------------------------------------------------


@dataclass
class Table:
	page: np.ndarray  # BGR, upright
	gray: np.ndarray
	ink: np.ndarray  # handwriting/print only, grid lines removed (white on black)
	ys: list[int]  # horizontal line positions, top to bottom
	xs: list[int]  # vertical line positions of the main table, left to right
	header: int  # index into ys of the heading row's top line
	columns: dict[str, int]  # column name -> index into xs


def _line_positions(mask: np.ndarray, axis: int, min_fraction: float) -> list[int]:
	profile = mask.sum(axis=axis) / 255
	idx = np.where(profile > min_fraction * mask.shape[axis])[0]
	if not len(idx):
		return []
	return [int(g.mean()) for g in np.split(idx, np.where(np.diff(idx) > 5)[0] + 1) if len(g)]


def _grid(gray: np.ndarray):
	bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15)
	h, w = bw.shape
	# Thicken lines across their length first: a line tilted or bowed by a fraction
	# of a degree (sheets 04663, 04203) then still runs unbroken through the band.
	thick = LINE_THICKEN
	along = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (1, thick)))
	down = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (thick, 1)))
	horiz = cv2.morphologyEx(along, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 8, 1)))
	vert = cv2.morphologyEx(down, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 12)))
	ys = _line_positions(horiz, 1, 0.3)
	xs = _line_positions(vert, 0, 0.3)
	ink = cv2.subtract(bw, cv2.dilate(cv2.bitwise_or(horiz, vert), np.ones((3, 3), np.uint8)))
	return ys, xs, ink


def _ocr(image, config="--psm 7") -> str:
	import pytesseract

	try:
		return pytesseract.image_to_string(image, config=config)
	except pytesseract.TesseractNotFoundError as exc:
		raise SheetError("Tesseract is not installed on the server (sudo apt install tesseract-ocr).") from exc


def _heading_of(text: str) -> str | None:
	words = re.sub(r"[^A-Z ]", " ", text.upper()).split()
	for name, keys in COLUMNS.items():
		if any(k in words or any(w.startswith(k[:5]) for w in words) for k in keys):
			return name
	return None


def _fill_columns(found: dict[str, int], n_cells: int) -> dict[str, int]:
	"""Keep the columns whose headings were read; place a missing one only
	where its neighbour in the usual order says it must be.

	Scans are often cropped (sheet 04669 lost its EQUIPMENT column and gained
	a stray edge line), so the cell count alone can't be trusted.
	"""
	names = list(COLUMNS)
	columns = dict(found)
	for _ in range(len(names)):  # repeat so gaps fill in from both sides
		for k, name in enumerate(names):
			if name in columns:
				continue
			guess = None
			if k > 0 and names[k - 1] in columns:
				guess = columns[names[k - 1]] + 1
			elif k + 1 < len(names) and names[k + 1] in columns:
				guess = columns[names[k + 1]] - 1
			if guess is not None and 0 <= guess < n_cells and guess not in columns.values():
				columns[name] = guess
	return columns


def find_table(page: np.ndarray) -> Table:
	"""Turn the page until the printed headings are found, and map the columns."""
	if page.shape[0] > page.shape[1]:  # the sheet is landscape
		turns = [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE]
	else:
		turns = [None, cv2.ROTATE_180]

	for turn in turns:
		upright = page if turn is None else cv2.rotate(page, turn)
		gray = cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY)
		ys, xs, ink = _grid(gray)
		if len(ys) < 3 or len(xs) < 4:
			continue
		for i in range(min(len(ys) - 1, 6)):  # the heading row is near the top
			band = gray[ys[i] : ys[i + 1], xs[0] : xs[-1]]
			if band.shape[0] < 10:
				continue
			text = _ocr(band, "--psm 6").upper()
			found = [name for name, keys in COLUMNS.items() if any(k in text for k in keys)]
			if len(found) >= 3:
				columns = {}
				for c in range(len(xs) - 1):
					name = _heading_of(_ocr(gray[ys[i] : ys[i + 1], xs[c] : xs[c + 1]]))
					if name and name not in columns:
						columns[name] = c
				return Table(upright, gray, ink, ys, xs, i, _fill_columns(columns, len(xs) - 1))

	raise SheetError(
		"Could not find the diesel sheet table in this file. Use a straight, well-lit scan or photo of the whole sheet."
	)


# ---------------------------------------------------------------------------
# The parts of the sheet
# ---------------------------------------------------------------------------


def cell_ink(table: Table, top: int, bottom: int, left: int, right: int) -> np.ndarray:
	"""Handwriting belonging to one cell. Strokes may poke over the row lines,
	so a margin is included, but only marks centred inside the row are kept."""
	rh = bottom - top
	pad = rh // 3
	crop = table.ink[max(top - pad, 0) : bottom + pad, left + 4 : right - 4]
	crop = cv2.morphologyEx(crop, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
	n, labels, stats, _ = cv2.connectedComponentsWithStats(crop, 8)
	offset = min(pad, top)
	keep = [i for i in range(1, n) if stats[i][4] >= 15 and offset <= stats[i][1] + stats[i][3] / 2 <= offset + rh]
	specks = [i for i in keep if stats[i][2] < rh * 0.15 and stats[i][3] < rh * 0.15]
	if len(specks) >= 4:  # a dotted guide line, not decimal points
		keep = [i for i in keep if i not in specks]
	return np.isin(labels, keep).astype(np.uint8) * 255


def crop_image(image: np.ndarray, top: int, bottom: int, left: int, right: int, pad: int = 0, height: int = CROP_HEIGHT) -> str | None:
	"""Part of an image as a small JPEG data URL, scaled to `height` px."""
	h, w = image.shape[:2]
	inner_top, inner_bottom = top, bottom
	top, bottom = max(top - pad, 0), min(bottom + pad, h)
	left, right = max(left - pad // 2, 0), min(right + pad // 2, w)
	if bottom - top < 5 or right - left < 5:
		return None
	part = image[top:bottom, left:right].copy()
	# Fade the margin, so the row or line in question stands out from its neighbours.
	above, below = inner_top - top, bottom - inner_bottom
	for band in (part[:above], part[part.shape[0] - below :] if below > 0 else part[:0]):
		band[:] = (band.astype(np.float32) * 0.35 + 255 * 0.65).astype(np.uint8)
	scale = height / part.shape[0]
	part = cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
	ok, jpeg = cv2.imencode(".jpg", part, [cv2.IMWRITE_JPEG_QUALITY, 80])
	return "data:image/jpeg;base64," + base64.b64encode(jpeg.tobytes()).decode("ascii") if ok else None


def crop(table: Table, top: int, bottom: int, left: int, right: int, height: int = CROP_HEIGHT) -> str | None:
	"""A cell of the sheet, for showing beside a field. Handwriting pokes over
	the row lines, so a faded margin above and below is kept."""
	return crop_image(table.page, top, bottom, left, right, pad=(bottom - top) // 4, height=height)


def find_receipt_number(table: Table) -> tuple[str | None, tuple[int, int, int, int] | None]:
	"""The serial number printed in red, top right above the table: (digits, box).

	Only the right half is searched: the Isambane logo on the left is red too.
	"""
	offset = table.page.shape[1] // 2
	number, box = _red_number(table.page[: table.ys[0], offset:], table.page.shape[1])
	if not number:
		return _black_serial(table, offset)
	y0, y1, x0, x1 = box
	return number, (y0, y1, x0 + offset, x1 + offset)


def _red_number(region: np.ndarray, page_width: int) -> tuple[str | None, tuple[int, int, int, int] | None]:
	"""A number printed in red in `region` (BGR): (digits, box within the region)."""
	b, g, r = (region[:, :, i].astype(int) for i in range(3))
	red = ((r - np.maximum(g, b)) > 40) & (r > 120)
	if red.sum() < 50:
		return None, None
	n, _labels, stats, _centroids = cv2.connectedComponentsWithStats(red.astype(np.uint8), 8)
	big = sorted((i for i in range(1, n) if stats[i][4] > 30), key=lambda i: stats[i][0])
	if not big:
		return None, None
	# Keep the right-most group of red marks (a wide gap separates it from anything else).
	gap = max(60, page_width // 40)
	for k in range(len(big) - 1, 0, -1):
		prev_right = max(stats[i][0] + stats[i][2] for i in big[:k])
		if stats[big[k]][0] - prev_right > gap:
			big = big[k:]
			break
	x0 = min(stats[i][0] for i in big)
	y0 = min(stats[i][1] for i in big)
	x1 = max(stats[i][0] + stats[i][2] for i in big)
	y1 = max(stats[i][1] + stats[i][3] for i in big)
	text = np.where(red[y0:y1, x0:x1], 0, 255).astype(np.uint8)
	text = cv2.erode(text, np.ones((2, 2), np.uint8))
	text = cv2.copyMakeBorder(text, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
	digits = re.findall(r"\d{4,7}", _ocr(text, "--psm 7 -c tessedit_char_whitelist=I0123456789").replace("I", "1"))
	return (max(digits, key=len), (y0, y1, x0, x1)) if digits else (None, None)


def _black_serial(table: Table, offset: int) -> tuple[str | None, tuple[int, int, int, int] | None]:
	"""The serial when it isn't red: black-and-white scans (CamScanner) print it black.

	Read the top right above the table for "I 05293": an I (often read as 1) and
	five digits, or five digits starting with 0. Handwritten dips have fewer digits.
	"""
	import pytesseract

	above = table.gray[: table.ys[0], offset:]
	if above.shape[0] < 20:
		return None, None
	for mode in ("--psm 11", "--psm 6"):
		data = pytesseract.image_to_data(above, config=mode, output_type=pytesseract.Output.DICT)
		for i, word in enumerate(data["text"]):
			m = re.fullmatch(r"[I1l|](\d{5})|(0\d{4})", word.strip())
			if m:
				x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
				return "1" + (m.group(1) or m.group(2)), (y, y + h, x + offset, x + w + offset)
	return None, None


def find_date_box(table: Table) -> tuple[int, int, int, int] | None:
	"""Where the date is handwritten: after the printed 'DATE:' label above the table."""
	import pytesseract

	top, bottom = table.ys[0], table.ys[table.header]
	if bottom - top < 20:
		return None
	# Sparse-text mode usually finds the label; on some crops only block mode does.
	for mode in ("--psm 11", "--psm 6"):
		data = pytesseract.image_to_data(table.gray[top:bottom], config=mode, output_type=pytesseract.Output.DICT)
		for i, word in enumerate(data["text"]):
			word = word.strip()
			if word.upper().startswith("DATE"):
				# Start at the label itself: Tesseract often glues the handwriting onto
				# "DATE:", and guessing where the label ends cut dates short (04203).
				left = data["left"][i]
				rows = [y for y in table.ys if top <= y <= bottom]
				return rows[0], rows[1] if len(rows) > 1 else bottom, left, table.xs[-1]
	return None


def _row_is_filled(table: Table, row: int) -> bool:
	"""Several digit-sized marks in the CLOSING cell. A crossing-out line is one long mark."""
	c = table.columns.get("closing")
	if c is None or row + 1 >= len(table.ys):
		return False
	top, bottom = table.ys[row], table.ys[row + 1]
	ink = cell_ink(table, top, bottom, table.xs[c], table.xs[c + 1])
	n, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
	rh = bottom - top
	return sum(1 for i in range(1, n) if rh * 0.3 < stats[i][3] < rh * 1.2 and stats[i][2] < rh * 1.5) >= 3


def _ink_width(table: Table, row: int, column: str) -> int:
	"""How wide the handwriting in a cell is: a rough stand-in for how many digits."""
	c = table.columns.get(column)
	if c is None:
		return 0
	ink = cell_ink(table, table.ys[row], table.ys[row + 1], table.xs[c], table.xs[c + 1])
	cols = np.where(ink.any(axis=0))[0]
	return int(cols[-1] - cols[0]) if len(cols) else 0


def read_sheet(content: bytes, filename: str = "") -> dict:
	"""Read a scanned Daily Diesel Sheet, a printed bulk delivery ticket, or a
	Diesel Delivery Control Sheet.

	Returns {"kind": "sheet" | "ticket" | "control_sheet",
	         "receipt_number": "106567" or None,
	         "crops": {name: image data URL} for the whole document (serial, date; all of a ticket
	                  or control sheet),
	         "rows": [{column: image data URL}] for each filled-in row of a sheet,
	         "row_images": [image data URL of each whole row],
	         "row": index of the row this receipt is probably for,
	         "ticket": {field: text} printed on a ticket}.
	"""
	load_scan_packages()
	page = load_page(content, filename)
	try:
		table = find_table(page)
	except SheetError:
		printed = read_printed_form(page)
		if printed:
			return printed
		raise
	return read_daily_sheet(table)


def read_daily_sheet(table: Table) -> dict:
	first = table.header + 1
	if first + 1 >= len(table.ys):
		raise SheetError("Found the headings but no rows below them.")

	# Row strips run from FLEET No. to TIME: what tells rows apart, without the
	# equipment and signature columns (a third narrower, so readable at a fitting size).
	c0, c1 = table.columns.get("fleet_no"), table.columns.get("time")
	strip = (table.xs[c0], table.xs[c1 + 1]) if c0 is not None and c1 is not None and c1 >= c0 else (table.xs[0], table.xs[-1])

	rows, row_images, widths = [], [], []
	for r in range(first, min(len(table.ys) - 1, first + MAX_ROWS)):
		if r > first and not _row_is_filled(table, r):
			break
		top, bottom = table.ys[r], table.ys[r + 1]
		cells = {col: crop(table, top, bottom, table.xs[c], table.xs[c + 1]) for col, c in table.columns.items() if col in HANDWRITTEN_COLUMNS}
		rows.append({k: v for k, v in cells.items() if v})
		row_images.append(crop(table, top, bottom, *strip, height=ROW_IMAGE_HEIGHT))
		widths.append(_ink_width(table, r, "total_litres"))

	crops = {}
	number, number_box = find_receipt_number(table)
	if number_box:
		y0, y1, x0, x1 = number_box
		crops["receipt_number"] = crop_image(table.page, y0, y1, x0, x1, pad=40)
	date_box = find_date_box(table)
	if date_box:
		crops["date"] = crop(table, *date_box)

	return {
		"kind": "sheet",
		"receipt_number": number,
		"crops": {k: v for k, v in crops.items() if v},
		"rows": rows,
		"row_images": row_images,
		# A bowser refill is thousands of litres; vehicle refuels on the same sheet are two or three digits.
		"row": int(np.argmax(widths)) if widths else 0,
	}


# ---------------------------------------------------------------------------
# Printed bulk delivery tickets (e.g. PTA Petroleum)
# ---------------------------------------------------------------------------

TICKET_FIELDS = {
	"receipt_number": r"DELIVERY\s*N[O0][.,:]?\s*(\d+)",
	"date": r"DATE\s*[:.]?\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})",
	"time": r"START\s*TI[MH]E\s*[:.]?\s*(\d{1,2}[:.]\d{2})",
	"total_litres": r"DELIVERED\s*[:.]?\s*([\d.,]+)",
	"opening": r"OPENING\s*TOTAL\D*([\d.,]+)",
	"closing": r"CLOSING\s*TOTAL\D*([\d.,]+)",
}


def _text_lines(gray: np.ndarray) -> tuple[list, list]:
	"""Tesseract's lines and words of text, each with its box (top, bottom, left, right)."""
	import pytesseract

	try:
		data = pytesseract.image_to_data(gray, config="--psm 4", output_type=pytesseract.Output.DICT)
	except pytesseract.TesseractNotFoundError as exc:
		raise SheetError("Tesseract is not installed on the server (sudo apt install tesseract-ocr).") from exc
	lines, words = {}, []
	for i, word in enumerate(data["text"]):
		if not word.strip():
			continue
		key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
		x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
		words.append((word, (y, y + h, x, x + w), key))
		if key in lines:
			text, (t, b, l, r) = lines[key]
			lines[key] = (f"{text} {word}", (min(t, y), max(b, y + h), min(l, x), max(r, x + w)))
		else:
			lines[key] = (word, (y, y + h, x, x + w))
	return list(lines.values()), words


def read_printed_form(page: np.ndarray) -> dict | None:
	"""A page without a diesel sheet table: a printed delivery ticket or a Diesel
	Delivery Control Sheet. Turned until Tesseract finds one of their titles."""
	for turn in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
		upright = page if turn is None else cv2.rotate(page, turn)
		lines, words = _text_lines(cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY))
		text = " ".join(t for t, _ in lines).upper()
		if "CONTROL SHEET" in text:
			found = read_control_sheet(upright, words)
		elif "DELIVERY" in text and "TOTAL" in text:
			found = read_ticket(upright, lines)
		else:
			continue
		if found:
			return found
	return None


def read_ticket(upright: np.ndarray, lines: list) -> dict | None:
	"""A printed bulk delivery ticket: every value is printed, so Tesseract reads it."""
	values, crops = {}, {}
	for line, (top, bottom, left, right) in lines:
		for key, pattern in TICKET_FIELDS.items():
			if key not in values and (m := re.search(pattern, line.upper())):
				values[key] = m.group(1)
				crops[key] = crop_image(upright, top, bottom, left, right, pad=(bottom - top) // 2, height=TICKET_LINE_HEIGHT)
	if len(values) < 3:
		return None
	return {
		"kind": "ticket",
		"receipt_number": values.get("receipt_number"),
		"ticket": values,
		"crops": {k: v for k, v in crops.items() if v},
		"rows": [],
		"row_images": [],
		"row": 0,
	}


# ---------------------------------------------------------------------------
# Diesel Delivery Control Sheets (tanker deliveries to a site)
# ---------------------------------------------------------------------------

# Where each handwritten box is on the printed form, measured from the title
# "Diesel Delivery Control Sheet": (left, top, right, bottom), in title widths
# from the title's top-left corner. The form is printed, so the boxes move and
# scale with the title.
CONTROL_SHEET_BOXES = {
	"date": (0.0, 0.08, 0.49, 0.152),
	"site": (0.0, 0.157, 0.49, 0.233),
	"time": (0.49, 0.157, 1.06, 0.233),
	"fleet_no": (-0.795, 1.905, -0.535, 1.99),  # truck Reg No
	"closing": (-0.53, 1.905, -0.185, 1.99),  # Reading After
	"hours_km": (-0.18, 1.79, 0.045, 2.015),  # "K.M" written beside it
	"opening": (0.05, 1.905, 0.425, 1.99),  # Reading Before
	"total_litres": (0.665, 1.905, 0.93, 1.99),  # = litres (I)
}
CONTROL_SHEET_TITLE = ("DIESEL", "DELIVERY", "CONTROL", "SHEET")


def read_control_sheet(upright: np.ndarray, words: list) -> dict | None:
	"""Crop the handwritten boxes of a Diesel Delivery Control Sheet and read its
	red printed number (No.)."""
	title = [w for w in words if re.sub(r"[^A-Z]", "", w[0].upper()) in CONTROL_SHEET_TITLE]
	control = next((w for w in title if "CONTROL" in w[0].upper()), None)
	if not control:
		return None
	title = [w for w in title if w[2] == control[2]]  # the words of the title's own line
	top = min(b[0] for _, b, _ in title)
	left = min(b[2] for _, b, _ in title)
	unit = max(b[3] for _, b, _ in title) - left
	if unit < 100:
		return None

	crops = {}
	for key, (x0, y0, x1, y1) in CONTROL_SHEET_BOXES.items():
		box_top, box_bottom = top + int(y0 * unit), top + int(y1 * unit)
		crops[key] = crop_image(upright, box_top, box_bottom, left + int(x0 * unit), left + int(x1 * unit), pad=0)

	# The red "No." is above the title, on the right.
	number, box = _red_number(upright[: top, left + unit // 2 :], upright.shape[1])
	if box:
		y0, y1, x0, x1 = box
		crops["receipt_number"] = crop_image(upright, y0, y1, x0 + left + unit // 2, x1 + left + unit // 2, pad=30)
	return {
		"kind": "control_sheet",
		"receipt_number": number,
		"crops": {k: v for k, v in crops.items() if v},
		"rows": [],
		"row_images": [],
		"row": 0,
	}
