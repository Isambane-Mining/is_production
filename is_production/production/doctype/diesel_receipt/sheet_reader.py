# Copyright (c) 2026, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Find the parts of a scanned Daily Diesel Sheet that the form needs.

Handwriting is not read (it's too varied to trust). Instead, for a Daily Diesel Sheet:
1. load_page: PDF or photo -> colour image at about 300 dpi, slight tilt removed.
2. find_table: the table's long lines (OpenCV); the page is turned until
   Tesseract finds the printed column headings, and each column is identified
   by its heading.
3. The printed red serial number is read by Tesseract (print reads reliably).
4. Each handwritten cell of every filled-in row, the date and the serial number
   are cut out as small images, shown beside their fields so the clerk can type
   from them. The row with the widest TOTAL is suggested as the receipt's row.

A printed bulk delivery ticket (no table) is read line by line instead.

Needs: numpy, opencv-python-headless, pytesseract (+ the tesseract-ocr
system package), pypdfium2 for PDFs, Pillow.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass

import cv2
import numpy as np

DPI = 300
TARGET_LONG_SIDE = 3300  # A4 at 300 dpi
CROP_HEIGHT = 110  # px; crops are scaled to this height for the form
ROW_IMAGE_HEIGHT = 56  # px; row strips for choosing a row (shown at this size: keep in step with diesel_receipt.css)
TICKET_LINE_HEIGHT = 60  # px; a printed line of a delivery ticket
MAX_ROWS = 15  # filled-in rows looked at on one sheet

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
	if lines is None:
		return page
	angles = []
	for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):  # OpenCV 4 and 5 shapes differ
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
	horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 8, 1)))
	vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 12)))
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
	above = table.page[: table.ys[0], offset:]
	b, g, r = (above[:, :, i].astype(int) for i in range(3))
	red = ((r - np.maximum(g, b)) > 40) & (r > 120)
	if red.sum() < 50:
		return None, None
	n, labels, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8), 8)
	big = sorted((i for i in range(1, n) if stats[i][4] > 30), key=lambda i: stats[i][0])
	if not big:
		return None, None
	# Keep the right-most group of red marks (a wide gap separates it from anything else).
	gap = max(60, table.page.shape[1] // 40)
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
	return (max(digits, key=len) if digits else None), (y0, y1, x0 + offset, x1 + offset)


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
				# The label is 5 characters ("DATE:"); Tesseract may glue the handwriting onto it.
				left = data["left"][i] + int(data["width"][i] * 5 / max(len(word), 5))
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
	"""Read a scanned Daily Diesel Sheet, or a printed bulk delivery ticket.

	Returns {"kind": "sheet" | "ticket",
	         "receipt_number": "106567" or None,
	         "crops": {name: image data URL} for the whole document (serial, date; all of a ticket),
	         "rows": [{column: image data URL}] for each filled-in row of a sheet,
	         "row_images": [image data URL of each whole row],
	         "row": index of the row this receipt is probably for,
	         "ticket": {field: text} printed on a ticket}.
	"""
	page = load_page(content, filename)
	try:
		table = find_table(page)
	except SheetError:
		ticket = read_ticket(page)
		if ticket:
			return ticket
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


def _text_lines(gray: np.ndarray) -> list[tuple[str, tuple[int, int, int, int]]]:
	"""Tesseract's lines of text, each with its box (top, bottom, left, right)."""
	import pytesseract

	try:
		data = pytesseract.image_to_data(gray, config="--psm 4", output_type=pytesseract.Output.DICT)
	except pytesseract.TesseractNotFoundError as exc:
		raise SheetError("Tesseract is not installed on the server (sudo apt install tesseract-ocr).") from exc
	lines = {}
	for i, word in enumerate(data["text"]):
		if not word.strip():
			continue
		key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
		x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
		if key in lines:
			text, (t, b, l, r) = lines[key]
			lines[key] = (f"{text} {word}", (min(t, y), max(b, y + h), min(l, x), max(r, x + w)))
		else:
			lines[key] = (word, (y, y + h, x, x + w))
	return list(lines.values())


def read_ticket(page: np.ndarray) -> dict | None:
	"""A printed bulk delivery ticket: every value is printed, so Tesseract reads it."""
	for turn in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
		upright = page if turn is None else cv2.rotate(page, turn)
		lines = _text_lines(cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY))
		text = " ".join(t for t, _ in lines).upper()
		if "DELIVERY" not in text or "TOTAL" not in text:
			continue
		values, crops = {}, {}
		for line, (top, bottom, left, right) in lines:
			for key, pattern in TICKET_FIELDS.items():
				if key not in values and (m := re.search(pattern, line.upper())):
					values[key] = m.group(1)
					crops[key] = crop_image(upright, top, bottom, left, right, pad=(bottom - top) // 2, height=TICKET_LINE_HEIGHT)
		if len(values) >= 3:
			return {
				"kind": "ticket",
				"receipt_number": values.get("receipt_number"),
				"ticket": values,
				"crops": {k: v for k, v in crops.items() if v},
				"rows": [],
				"row_images": [],
				"row": 0,
			}
	return None
