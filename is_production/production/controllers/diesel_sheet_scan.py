# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Reading scanned diesel paperwork: shared by Diesel Receipt and Daily Diesel Sheet.

Handwriting is not read (it's too varied to trust). A Daily Diesel Sheet's table
is found by its long lines and printed column headings, the printed serial number
is read, and every handwritten cell of each filled-in row is cut out as a small
image to show beside its field. Printed bulk delivery tickets and Diesel Delivery
Control Sheets (no table) are read by their printed text instead.

No Frappe calls here. Needs numpy, opencv-python-headless, pytesseract (+ the
tesseract-ocr system package), pypdfium2 for PDFs, and Pillow; OpenCV and numpy
are imported on the first scan, so a server without them can still open forms.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass

cv2 = None  # OpenCV and numpy, set by load_scan_packages()
np = None

DPI = 300
TARGET_LONG_SIDE = 3300  # A4 at 300 dpi
CROP_HEIGHT = 110  # px; crops are scaled to this height for the form
ROW_IMAGE_HEIGHT = 56  # px; row strips for choosing a row (shown at this size: keep in step with .diesel-scan-row in dashboards.css)
TICKET_LINE_HEIGHT = 60  # px; a printed line of a delivery ticket
MAX_ROWS = 60  # rows looked at on one sheet (a full sheet has about 25)
MAX_PAGES = 6  # pages of a PDF read for a Daily Diesel Sheet (one record can cover several sheets)
LINE_THICKEN = 5  # px; lets slightly tilted or bowed grid lines count as lines
STRAIGHTEN_MAX = 4  # degrees; how far straighten() looks either way
HEADER_CROP_HEIGHT = 150  # px; the corner of the sheet where the bowser is written
HEADER_FIELD_WIDTH = 0.32  # of the page width; how much of SITE:/SHIFT: and the writing after them is shown

# Headings only another company's sheet has (Silver Lake Trading's, used at Uitgevallen:
# DATE, TIME, OPENING, CLOSING, LITER, REGISTRATION / FLEET NO, VEHICLE TYPE, ENGINE HOURS...).
OTHER_LAYOUT_HEADINGS = ("DRIVER", "ENGINE", "VEHICLE", "REGIS")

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
HANDWRITTEN_COLUMNS = (
	"fleet_no",
	"hours_km",
	"opening",
	"closing",
	"total_litres",
	"time",
	"received_by",
	"issued_by",
)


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
	return load_pages(content, filename, limit=1)[0]


def load_pages(content: bytes, filename: str = "", limit: int = MAX_PAGES) -> list[np.ndarray]:
	"""Every page of a PDF (up to `limit`), or the one image, as load_page() returns them."""
	if not content:
		raise SheetError("The attached file is empty.")
	from PIL import Image, ImageOps, UnidentifiedImageError

	try:
		if content[:5] == b"%PDF-" or filename.lower().endswith(".pdf"):
			import pypdfium2 as pdfium

			pdf = pdfium.PdfDocument(content)
			if len(pdf) == 0:
				raise SheetError("The PDF has no pages.")
			images = [pdf[i].render(scale=DPI / 72).to_pil() for i in range(min(len(pdf), limit))]
		else:
			images = [ImageOps.exif_transpose(Image.open(io.BytesIO(content)))]  # phone photos
	except (UnidentifiedImageError, OSError, pdfium_error()) as exc:
		raise SheetError(f"Could not open {filename or 'the file'} as an image or PDF.") from exc

	pages = []
	for image in images:
		page = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
		scale = TARGET_LONG_SIDE / max(page.shape[:2])
		if abs(scale - 1) > 0.05:
			page = cv2.resize(
				page, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
			)
		pages.append(deskew(page))
	return pages


def pdfium_error():
	try:
		import pypdfium2 as pdfium

		return pdfium.PdfiumError
	except ImportError, AttributeError:
		return OSError


def deskew(page: np.ndarray) -> np.ndarray:
	"""Straighten a page tilted by up to ~10 degrees, using the table's long lines."""
	gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
	edges = cv2.Canny(gray, 50, 150)
	lines = cv2.HoughLinesP(
		edges, 1, np.pi / 720, threshold=300, minLineLength=max(gray.shape) // 4, maxLineGap=10
	)
	# No lines: OpenCV 5.0 returns None, 5.1 an empty array (which gave a NaN tilt that blanked the page).
	# OpenCV 4 and 5 shapes differ, hence the reshape.
	lines = np.asarray(lines if lines is not None else [], dtype=np.int32).reshape(-1, 4)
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


def straighten(page: np.ndarray) -> np.ndarray:
	"""Turn an upright page by the fraction of a degree that lines its rows of ink up best.

	Photocopied sheets (04206, 101725, 24785) are 0.4-1.3 degrees off, with grid
	lines too broken for deskew() to measure. Rows of ink are sharpest (the
	row sums vary most) when they run straight across.
	"""
	gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
	small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
	bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10)
	h, w = bw.shape

	def sharpness(angle: float) -> float:
		m = cv2.getRotationMatrix2D((w / 2, h / 2), float(angle), 1.0)
		rows = cv2.warpAffine(bw, m, (w, h)).sum(axis=1, dtype=np.float64)
		return float(np.square(rows).sum())

	best = max(np.arange(-STRAIGHTEN_MAX, STRAIGHTEN_MAX + 0.01, 0.5), key=sharpness)
	best = float(max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharpness))
	if abs(best) < 0.1:
		return page
	h, w = page.shape[:2]
	m = cv2.getRotationMatrix2D((w / 2, h / 2), best, 1.0)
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
	other_layout: bool = False  # another company's sheet (see OTHER_LAYOUT_HEADINGS)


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
		raise SheetError(
			"Tesseract is not installed on the server (sudo apt install tesseract-ocr)."
		) from exc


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


def _table_on(upright: np.ndarray) -> Table | None:
	"""The table of an upright page: its grid, heading row and columns."""
	gray = cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY)
	ys, xs, ink = _grid(gray)
	if len(ys) < 3 or len(xs) < 4:
		return None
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
			other = any(k in text for k in OTHER_LAYOUT_HEADINGS)
			ys = _even_rows(ys, i)
			return Table(upright, gray, ink, ys, xs, i, _fill_columns(columns, len(xs) - 1), other)
	return None


def _even_rows(ys: list[int], header: int) -> list[int]:
	"""Put back row lines the line search missed (a faint line on photocopied sheet 04668
	made two rows one). The rows under the headings are all the same height, so a gap
	of about two or three rows gets lines spaced evenly across it."""
	body = ys[header + 1 :]
	if len(body) < 4:
		return ys
	height = float(np.median(np.diff(body)))
	out = list(ys[: header + 2])
	for y in body[1:]:
		gap = y - out[-1]
		n = round(gap / height)
		if 2 <= n <= 3 and abs(gap - n * height) < 0.25 * height:
			out.extend(int(out[-1] + gap * k / n) for k in range(1, n))
		out.append(y)
	return out


def find_table(page: np.ndarray) -> Table:
	"""Turn the page until the printed headings are found, and map the columns."""
	if page.shape[0] > page.shape[1]:  # the sheet is landscape
		turns = [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE]
	else:
		turns = [None, cv2.ROTATE_180]

	for turn in turns:
		upright = page if turn is None else cv2.rotate(page, turn)
		# As scanned first; then straightened, for photocopies a little off straight.
		table = _table_on(upright) or _table_on(straighten(upright))
		if table:
			return table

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
	keep = [
		i for i in range(1, n) if stats[i][4] >= 15 and offset <= stats[i][1] + stats[i][3] / 2 <= offset + rh
	]
	specks = [i for i in keep if stats[i][2] < rh * 0.15 and stats[i][3] < rh * 0.15]
	if len(specks) >= 4:  # a dotted guide line, not decimal points
		keep = [i for i in keep if i not in specks]
	return np.isin(labels, keep).astype(np.uint8) * 255


def crop_image(
	image: np.ndarray, top: int, bottom: int, left: int, right: int, pad: int = 0, height: int = CROP_HEIGHT
) -> str | None:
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
	part = cv2.resize(
		part, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
	)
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
	digits = re.findall(
		r"\d{4,7}", _ocr(text, "--psm 7 -c tessedit_char_whitelist=I0123456789").replace("I", "1")
	)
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
		data = pytesseract.image_to_data(
			table.gray[top:bottom], config=mode, output_type=pytesseract.Output.DICT
		)
		for i, word in enumerate(data["text"]):
			word = word.strip()
			if word.upper().startswith("DATE"):
				# Start at the label itself: Tesseract often glues the handwriting onto
				# "DATE:", and guessing where the label ends cut dates short (04203).
				left = data["left"][i]
				rows = [y for y in table.ys if top <= y <= bottom]
				return rows[0], rows[1] if len(rows) > 1 else bottom, left, table.xs[-1]
	return None


FILLED_COLUMNS = ("fleet_no", "hours_km", "opening", "closing", "total_litres", "time")


def _marks(table: Table, row: int, column: str) -> int:
	"""Digit-sized marks in a cell. A crossing-out line is one long mark, so it doesn't count."""
	c = table.columns.get(column)
	if c is None or row + 1 >= len(table.ys):
		return 0
	top, bottom = table.ys[row], table.ys[row + 1]
	ink = cell_ink(table, top, bottom, table.xs[c], table.xs[c + 1])
	n, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
	rh = bottom - top
	return sum(1 for i in range(1, n) if rh * 0.3 < stats[i][3] < rh * 1.2 and stats[i][2] < rh * 1.5)


def _row_is_filled(table: Table, row: int) -> bool:
	"""Several digit-sized marks in the CLOSING cell, or some in three of the number columns.

	Joined-up writing ("3898681-5" on sheet 04668) can be one or two long marks,
	so a row whose CLOSING looks empty still counts when the cells beside it are written in.
	"""
	if _marks(table, row, "closing") >= 3:
		return True
	return sum(1 for column in FILLED_COLUMNS if _marks(table, row, column) >= 1) >= 3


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


def read_daily_sheets(content: bytes, filename: str = "") -> list[dict]:
	"""Every Daily Diesel Sheet in a file (one per PDF page), as read_daily_sheet() returns
	them with header=True. Pages without a sheet (a blank back) are left out."""
	load_scan_packages()
	sheets, error = [], None
	for page in load_pages(content, filename):
		try:
			table = find_table(page)
		except SheetError as exc:
			error = exc
			continue
		# Strips to CLOSING: TOTAL LITERS and TIME aren't needed to tell its rows apart.
		sheets.append(read_daily_sheet(table, header=True, strip_to="closing"))
	if not sheets:
		raise error or SheetError("No diesel sheet found in this file.")
	return sheets


def _label(gray: np.ndarray, prefix: str) -> tuple[int, int, int, int] | None:
	"""Where a printed label such as "SITE:" is in `gray`: (top, bottom, left, right)."""
	import pytesseract

	if gray.shape[0] < 20 or gray.shape[1] < 20:
		return None
	for mode in ("--psm 11", "--psm 6"):
		data = pytesseract.image_to_data(gray, config=mode, output_type=pytesseract.Output.DICT)
		for i, word in enumerate(data["text"]):
			if re.sub(r"[^A-Z]", "", word.upper()).startswith(prefix):
				x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
				return y, y + h, x, x + w
	return None


def header_crops(table: Table, date_box: tuple[int, int, int, int] | None) -> dict[str, str]:
	"""The handwritten SITE and SHIFT, and the top-right corner where the bowser is written.

	Isambane and Excavo sheets print SITE: above the table, SHIFT: at the left of the
	box that holds DATE:, and the bowser goes beside the serial, top right.
	"""
	crops = {}
	top, w = table.ys[0], table.page.shape[1]
	# Not table.xs[0]: scans often lose the table's left edge (and EQUIPMENT with it).
	left = 0
	width = int(w * HEADER_FIELD_WIDTH)
	# The SHIFT/DATE box: the band between the first line and the next, when it's above the headings.
	box = (table.ys[0], table.ys[1]) if table.header >= 1 else None
	if date_box:
		box = date_box[:2]
	line = (box[1] - box[0]) if box else (table.ys[table.header + 1] - table.ys[table.header])

	# SITE: is written just above the table. Found by its label; if Tesseract misses
	# the label, the line above the box.
	above = max(top - 3 * line, 0)
	site = _label(table.gray[above:top, : w // 2], "SITE")
	if site:
		# Site names are written large, rising well above the printed label.
		t, b, x, _ = site
		size = b - t
		crops["site"] = crop_image(
			table.page, above + max(t - 2 * size, 0), above + b + size // 2, x, x + width
		)
	elif top > line:
		crops["site"] = crop_image(table.page, max(top - int(2.4 * line), 0), top, left, left + width)

	if box:
		t, b = box
		shift = _label(table.gray[t:b, left : left + w // 2], "SHIFT")
		x = left + (shift[2] if shift else 0)
		crops["shift"] = crop(table, t, b, x, x + width)

	if top > 40:
		crops["top_right"] = crop_image(table.page, 0, top, w * 11 // 20, w, height=HEADER_CROP_HEIGHT)
	return {k: v for k, v in crops.items() if v}


def read_daily_sheet(table: Table, header: bool = False, strip_to: str = "time") -> dict:
	"""A sheet's serial, date and filled-in rows; with header=True also its SITE, SHIFT
	and bowser corner (Daily Diesel Sheet only: it costs a few more OCR passes).

	Row strips run from FLEET No. to `strip_to`: TIME for Diesel Receipt's row picker
	(TOTAL tells a bowser refill from vehicle refuels), CLOSING for Daily Diesel Sheet."""
	first = table.header + 1
	if first + 1 >= len(table.ys):
		raise SheetError("Found the headings but no rows below them.")

	# Without the equipment and signature columns, a strip is narrower, so readable at a
	# fitting size.
	c0, c1 = table.columns.get("fleet_no"), table.columns.get(strip_to)
	strip = (
		(table.xs[c0], table.xs[c1 + 1])
		if c0 is not None and c1 is not None and c1 >= c0
		else (table.xs[0], table.xs[-1])
	)

	# Rows down to the last filled one. Carry on past a row that looks empty (it may be
	# joined-up writing); stop at two empty rows in a row.
	last, empty = first, 0
	for r in range(first + 1, min(len(table.ys) - 1, first + MAX_ROWS)):
		if _row_is_filled(table, r):
			last, empty = r, 0
		else:
			empty += 1
			if empty == 2:
				break

	rows, row_images, widths = [], [], []
	for r in range(first, last + 1):
		top, bottom = table.ys[r], table.ys[r + 1]
		cells = {
			col: crop(table, top, bottom, table.xs[c], table.xs[c + 1])
			for col, c in table.columns.items()
			if col in HANDWRITTEN_COLUMNS
		}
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
	if header:
		crops.update(header_crops(table, date_box))

	return {
		"kind": "sheet",
		"other_layout": table.other_layout,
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
		raise SheetError(
			"Tesseract is not installed on the server (sudo apt install tesseract-ocr)."
		) from exc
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
				crops[key] = crop_image(
					upright, top, bottom, left, right, pad=(bottom - top) // 2, height=TICKET_LINE_HEIGHT
				)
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
		crops[key] = crop_image(
			upright, box_top, box_bottom, left + int(x0 * unit), left + int(x1 * unit), pad=0
		)

	# The red "No." is above the title, on the right.
	number, box = _red_number(upright[:top, left + unit // 2 :], upright.shape[1])
	if box:
		y0, y1, x0, x1 = box
		crops["receipt_number"] = crop_image(
			upright, y0, y1, x0 + left + unit // 2, x1 + left + unit // 2, pad=30
		)
	return {
		"kind": "control_sheet",
		"receipt_number": number,
		"crops": {k: v for k, v in crops.items() if v},
		"rows": [],
		"row_images": [],
		"row": 0,
	}
