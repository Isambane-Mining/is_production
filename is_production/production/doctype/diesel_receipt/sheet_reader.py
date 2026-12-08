# Copyright (c) 2026, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Read a scanned Daily Diesel Sheet with plain image processing (no AI service).

Steps:
1. load_page: PDF or photo -> colour image at about 300 dpi, slight tilt removed.
2. find the table: long horizontal and vertical lines (OpenCV). The page is
   turned until Tesseract finds the printed column headings, and each column
   is identified by its heading.
3. handwritten cells: grid lines are erased, the ink is cut into single digits
   and each digit is classified by a small neural network trained on MNIST
   handwritten digits (weights in digit_model.npz, run with numpy).
4. the printed red serial number: red pixels isolated, read by Tesseract.

Only digits are read. Letters (site, equipment, the "IS" of a fleet number)
are left for the form to work out from the database.

Every digit has a confidence between 0 and 1. Fields with a digit below
LOW_CONFIDENCE are listed in `unclear`, which the form shows as "Check".

Needs: numpy, opencv-python-headless, pytesseract (+ the tesseract-ocr
system package), pypdfium2 for PDFs, Pillow.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import cv2
import numpy as np

DPI = 300
TARGET_LONG_SIDE = 3300  # A4 at 300 dpi
LOW_CONFIDENCE = 0.8
READING_LENGTHS = range(5, 10)  # digit counts tried for meter readings
MODEL_PATH = Path(__file__).with_name("digit_model.npz")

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
DIGIT_COLUMNS = ("fleet_no", "hours_km", "opening", "closing", "total_litres", "time", "received_by", "issued_by")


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
# Reading handwritten digits
# ---------------------------------------------------------------------------

_MODEL = None


def _classify(batch: np.ndarray) -> np.ndarray:
	"""(n, 784) images in 0..1 -> (n, 10) probabilities. A 784-256-10 network."""
	global _MODEL
	if _MODEL is None:
		_MODEL = dict(np.load(MODEL_PATH))
	m = _MODEL
	hidden = np.maximum(batch @ m["W1"] + m["b1"], 0)
	z = hidden @ m["W2"] + m["b2"]
	p = np.exp(z - z.max(axis=1, keepdims=True))
	return p / p.sum(axis=1, keepdims=True)


def _to_mnist(digit: np.ndarray, stroke: float) -> np.ndarray:
	"""Crop of one digit (white on black) -> 28x28 in MNIST's style."""
	ys, xs = np.nonzero(digit)
	digit = digit[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
	k = int(round(max(digit.shape) / 20 * 2.2 - stroke))  # thicken thin pen to MNIST's stroke
	if k > 1:
		digit = cv2.dilate(digit, np.ones((k, k), np.uint8))
	h, w = digit.shape
	s = 20 / max(h, w)
	digit = cv2.resize(digit, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
	out = np.zeros((28, 28), np.float32)
	h, w = digit.shape
	out[(28 - h) // 2 : (28 - h) // 2 + h, (28 - w) // 2 : (28 - w) // 2 + w] = digit
	mo = cv2.moments(out)
	if mo["m00"]:
		shift = np.float32([[1, 0, 14 - mo["m10"] / mo["m00"]], [0, 1, 14 - mo["m01"] / mo["m00"]]])
		out = cv2.warpAffine(out, shift, (28, 28))
	return np.clip(out / 255.0, 0, 1)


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


def _split(profile, a, b, k):
	"""Cut columns a..b into k pieces, each cut at the thinnest column near its ideal spot."""
	cuts, w = [a], b - a
	for j in range(1, k):
		ideal = a + w * j // k
		window = max(2, w // (3 * k))
		lo, hi = max(cuts[-1] + 2, ideal - window), min(b - 2, ideal + window)
		cuts.append(lo + int(np.argmin(profile[lo:hi])) if hi > lo else ideal)
	return list(zip(cuts, cuts[1:] + [b]))


def _shear(ink: np.ndarray, shear: float) -> np.ndarray:
	h = ink.shape[0]
	pad = int(abs(shear) * h) + 2
	wide = cv2.copyMakeBorder(ink, 0, 0, pad, pad, cv2.BORDER_CONSTANT, value=0)
	m = np.float32([[1, shear, -shear * h / 2], [0, 1, 0]])
	return cv2.warpAffine(wide, m, (wide.shape[1], h), flags=cv2.INTER_NEAREST)


def writing_slant(inks: list[np.ndarray]) -> float:
	"""The writer's slant, estimated once from all the cells of a row.

	Slant is a habit of the writer, so one estimate over the whole row is far
	steadier than one per cell. Upright strokes stack ink into fewer columns, so
	the shear whose column profile is most peaked (sum of squares) wins.
	"""
	inks = [i for i in inks if i is not None and i.any()]
	if not inks:
		return 0.0
	h = max(i.shape[0] for i in inks)
	row = np.hstack([cv2.copyMakeBorder(i, 0, h - i.shape[0], 20, 20, cv2.BORDER_CONSTANT, value=0) for i in inks])

	def peakedness(img):
		return float(((img > 0).sum(axis=0).astype(float) ** 2).sum())

	scores = {round(float(sh), 2): peakedness(_shear(row, sh)) for sh in np.linspace(-0.6, 0.6, 13)}
	best = max(scores, key=scores.get)
	return best if scores[best] > scores[0.0] * 1.03 else 0.0  # ignore noise around upright


def _mean_log_confidence(ink, profile, a, b, k, stroke) -> float:
	pieces = [_to_mnist(ink[:, pa:pb], stroke) for pa, pb in _split(profile, a, b, k) if ink[:, pa:pb].any()]
	if not pieces:
		return -np.inf
	return float(np.mean(np.log(_classify(np.stack(pieces).reshape(len(pieces), -1)).max(axis=1) + 1e-9)))


def classify_cell(ink: np.ndarray, n: int | None = None, slant: float = 0.0) -> tuple[np.ndarray, set[int]]:
	"""Cut a cell's handwriting into digits and classify each one.

	Returns a (digits, 10) array of probabilities, and the positions with a
	decimal point before them.

	`n` is the expected number of digits, if known: touching digits are then
	split and broken ones joined to reach it. `slant` straightens slanted
	writing first (see writing_slant).
	"""
	rows = np.where(ink.any(axis=1))[0]
	if not len(rows):
		return np.zeros((0, 10)), set()
	if slant:
		ink = _shear(ink, slant)
	th = rows[-1] - rows[0] + 1  # text height
	dist = cv2.distanceTransform((ink > 0).astype(np.uint8), cv2.DIST_L2, 3)
	stroke = max(1.0, float(np.median(dist[ink > 0])) * 2)
	profile = (ink > 0).sum(axis=0)
	edges = np.flatnonzero(np.diff(np.r_[0, (profile > 0).astype(int), 0]))

	marks, dots = [], set()
	for a, b in zip(edges[::2], edges[1::2]):
		sy = np.where(ink[:, a:b].any(axis=1))[0]
		if sy[-1] - sy[0] < th * 0.3 and b - a < th * 0.3:  # small mark
			if sy[-1] > rows[0] + th * 0.6:
				dots.add(len(marks))  # low down: a decimal point
			continue
		marks.append((a, b))
	if not marks:
		return np.zeros((0, 10)), set()

	widths = np.array([b - a for a, b in marks], float)
	counts = np.maximum(1, np.round(widths / (0.62 * th))).astype(int)
	if not n:
		# Handwriting varies: a run could be one wide digit or two narrow ones.
		# Where the two width guesses disagree, keep whichever reads more confidently.
		for idx, (a, b) in enumerate(marks):
			options = {int(counts[idx]), max(1, int(round((b - a) / (0.5 * th))))}
			if len(options) > 1:
				counts[idx] = max(options, key=lambda k: _mean_log_confidence(ink, profile, a, b, k, stroke))
	else:
		while counts.sum() < n:  # touching digits: give the widest run another digit
			counts[np.argmax(widths / (counts + 1))] += 1
		while counts.sum() > n and len(marks) > 1:
			if counts.max() > 1:
				counts[np.argmax(np.where(counts > 1, -widths / counts, -np.inf))] -= 1
			else:  # a digit drawn in two strokes: join the narrowest neighbouring pair
				j = int(np.argmin(widths[:-1] + widths[1:]))
				marks[j] = (marks[j][0], marks[j + 1][1])
				del marks[j + 1]
				widths = np.array([b - a for a, b in marks], float)
				counts = np.ones(len(marks), int)
				dots = {d - (d > j) for d in dots}

	pieces, dot_before = [], set()
	for idx, ((a, b), k) in enumerate(zip(marks, counts)):
		if idx in dots and pieces:
			dot_before.add(len(pieces))
		for pa, pb in _split(profile, a, b, k):
			if ink[:, pa:pb].any():
				pieces.append(_to_mnist(ink[:, pa:pb], stroke))
	if not pieces:
		return np.zeros((0, 10)), set()

	return _classify(np.stack(pieces).reshape(len(pieces), -1)), dot_before


def read_digits(ink: np.ndarray, n: int | None = None, slant: float = 0.0) -> tuple[str, list[float]]:
	"""Best guess at a cell's digits, with each digit's confidence."""
	probs, dot_before = classify_cell(ink, n, slant)
	text = ""
	for i, p in enumerate(probs):
		if i in dot_before:
			text += "."
		text += str(int(p.argmax()))
	return text, [round(float(p.max()), 2) for p in probs]


# ---------------------------------------------------------------------------
# The sheet
# ---------------------------------------------------------------------------


def read_receipt_number(table: Table) -> str | None:
	"""The serial number is printed in red above the table."""
	top = table.page[: table.ys[0]]
	b, g, r = (top[:, :, i].astype(int) for i in range(3))
	red = ((r - np.maximum(g, b)) > 40) & (r > 120)
	if red.sum() < 50:
		return None
	n, labels, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8), 8)
	big = [i for i in range(1, n) if stats[i][4] > 30]
	if not big:
		return None
	# the serial number is the widest cluster of red marks on one line
	x0 = min(stats[i][0] for i in big)
	y0 = min(stats[i][1] for i in big)
	x1 = max(stats[i][0] + stats[i][2] for i in big)
	y1 = max(stats[i][1] + stats[i][3] for i in big)
	text = np.where(red[y0:y1, x0:x1], 0, 255).astype(np.uint8)
	text = cv2.erode(text, np.ones((2, 2), np.uint8))
	text = cv2.copyMakeBorder(text, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
	digits = re.findall(r"\d{4,7}", _ocr(text, "--psm 7 -c tessedit_char_whitelist=I0123456789").replace("I", "1"))
	return max(digits, key=len) if digits else None


def date_ink(table: Table) -> np.ndarray | None:
	"""The handwriting next to the printed 'DATE:' label above the table."""
	import pytesseract

	top, bottom = table.ys[0], table.ys[table.header]
	if bottom - top < 20:
		return None
	data = pytesseract.image_to_data(table.gray[top:bottom], config="--psm 11", output_type=pytesseract.Output.DICT)
	for i, word in enumerate(data["text"]):
		word = word.strip()
		if not word.upper().startswith("DATE"):
			continue
		# The label is 5 characters ("DATE:"); Tesseract may glue the handwriting onto it.
		left = data["left"][i] + int(data["width"][i] * 5 / max(len(word), 5))
		rows = [y for y in table.ys if top <= y <= bottom]
		r0, r1 = rows[0], rows[1] if len(rows) > 1 else bottom
		return _strip_guide_line(cell_ink(table, r0, r1, left, table.xs[-1]))
	return None


def read_date(ink: np.ndarray | None, slant: float = 0.0) -> tuple[str | None, float]:
	"""Best-guess reading of the date as DD/MM/YYYY, if the digits make a date."""
	if ink is None or not ink.any():
		return None, 0.0
	for n in (10, 8):  # with or without the two separators
		text, conf = read_digits(ink, n, slant)
		text = text.replace(".", "")
		if len(text) != n:
			continue
		digits = text[:2] + text[3:5] + text[6:] if n == 10 else text
		try:
			day = date(int(digits[4:8]), int(digits[2:4]), int(digits[:2]))
		except ValueError:
			continue
		if 2000 <= day.year <= 2100:
			return f"{day:%d/%m/%Y}", min(conf)
	return None, 0.0


def _strip_guide_line(ink: np.ndarray) -> np.ndarray:
	"""Remove a dashed or dotted guide line under handwriting, if there is one.

	Only acts when there are at least four short flat pieces along the bottom,
	so the flat base of a '2' is not mistaken for a guide line.
	"""
	rows = np.where(ink.any(axis=1))[0]
	if not len(rows):
		return ink
	text_height = rows[-1] - rows[0] + 1
	low = rows[-1] - text_height // 4
	flat = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(8, ink.shape[0] // 8), 1)))
	flat[:low] = 0
	n, labels, stats, _ = cv2.connectedComponentsWithStats(flat, 8)
	dashes = [i for i in range(1, n) if stats[i][3] <= max(3, text_height * 0.12)]
	if len(dashes) < 4:
		return ink
	return cv2.subtract(ink, np.isin(labels, dashes).astype(np.uint8) * 255)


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


def read_sheet(content: bytes, filename: str = "", hints: dict | None = None) -> dict:
	"""Read the first filled-in row of a Daily Diesel Sheet.

	hints (optional, from the database):
	    reading_digits:  usual number of digits in a meter reading, e.g. 8
	    employee_digits: usual length of an employee number, e.g. 4

	Returns the same shape receipt_scan.normalise() expects.
	"""
	hints = hints or {}
	table = find_table(load_page(content, filename))
	row_top = table.header + 1
	if row_top + 1 >= len(table.ys):
		raise SheetError("Found the headings but no rows below them.")
	top, bottom = table.ys[row_top], table.ys[row_top + 1]

	def ink_of(column):
		c = table.columns.get(column)
		return None if c is None else cell_ink(table, top, bottom, table.xs[c], table.xs[c + 1])

	inks = {col: ink_of(col) for col in DIGIT_COLUMNS}
	slant = writing_slant(list(inks.values()))
	reads = {col: read_digits(ink, slant=slant) if ink is not None else ("", []) for col, ink in inks.items()}

	reads["opening"], reads["closing"] = _best_readings(inks, reads, hints.get("reading_digits"), slant)
	for col in ("received_by", "issued_by"):
		if hints.get("employee_digits") and reads[col][0] and len(reads[col][0]) != hints["employee_digits"]:
			reads[col] = read_digits(inks[col], hints["employee_digits"], slant)

	row, confidence, unclear = {"equipment": None}, {}, []
	for col, (text, conf) in reads.items():
		row[col] = text or None
		if conf:
			confidence[f"rows[0].{col}"] = min(conf)
			if min(conf) < LOW_CONFIDENCE:
				unclear.append(f"rows[0].{col}")
	row["time"] = _as_time(row["time"])

	receipt_number = read_receipt_number(table)
	ink_date = date_ink(table)
	sheet_date, date_conf = read_date(ink_date, slant)
	if sheet_date and date_conf < LOW_CONFIDENCE:
		unclear.append("date")

	# Per-digit probabilities, so the form can choose the most likely of the
	# values that are actually possible (a real bowser, a real date, readings
	# that add up to the total) instead of trusting each digit on its own.
	def probs(ink, n=None):
		if ink is None or not ink.any():
			return None
		p, dots = classify_cell(ink, n, slant)
		return {"p": np.round(p, 4).tolist(), "dots": sorted(dots)}

	digit_probs = {col: probs(inks[col]) for col in ("fleet_no", "total_litres", "time", "received_by", "issued_by")}
	if hints.get("employee_digits"):
		for col in ("received_by", "issued_by"):
			digit_probs[col] = probs(inks[col], hints["employee_digits"]) or digit_probs[col]
	digit_probs["readings"] = {
		n: {"opening": probs(inks["opening"], n), "closing": probs(inks["closing"], n)} for n in READING_LENGTHS
	}
	digit_probs["date"] = [probs(ink_date, 10), probs(ink_date, 8)]

	return {
		"receipt_number": receipt_number,
		"site": None,  # handwritten letters are not read; the form uses the bowser's site
		"shift": None,
		"date": sheet_date,
		"rows": [row],
		"sheet_total": None,
		"unclear": unclear,
		"confidence": confidence,
		"more_rows": _row_is_filled(table, row_top + 1),
		"slant": slant,
		"probs": digit_probs,
	}


def _number(text) -> float | None:
	try:
		return float(text) if text and text.count(".") <= 1 and text.strip(".") else None
	except ValueError:
		return None


def _best_readings(inks: dict, reads: dict, hint: int | None, slant: float):
	"""Pick how many digits the opening and closing readings have.

	Touching digits make the count uncertain, so try each likely count (5 to 9,
	the database's usual count, and each reading's own count) and keep
	the pair where closing - opening comes closest to the sheet's total, which
	is short and reads reliably. Without a total, keep the most confident pair.
	"""
	total = _number(reads["total_litres"][0])
	options = [(reads["opening"], reads["closing"])]
	lengths = {hint} | set(READING_LENGTHS) | {len(reads[c][0].replace(".", "")) for c in ("opening", "closing") if reads[c][0]}
	for n in sorted(x for x in lengths if x):
		pair = tuple(read_digits(inks[c], n, slant) if inks[c] is not None else ("", []) for c in ("opening", "closing"))
		options.append(pair)

	def rank(pair):
		(o_text, o_conf), (c_text, c_conf) = pair
		confidence = float(np.mean(o_conf + c_conf)) if o_conf + c_conf else 0.0
		o, c = _number(o_text), _number(c_text)
		if total is None or o is None or c is None:
			return (0.0, -confidence)
		gap = abs(c - o - total)
		return (round(float(np.log10(1 + gap)), 1), -confidence)  # near-equal gaps: more confident wins

	return min(options, key=rank)


def _as_time(digits: str | None) -> str | None:
	"""'16439' or '161439' (16H39 with the H read as digits) or '1639' -> '16H39'."""
	if not digits:
		return None
	digits = digits.replace(".", "")
	if len(digits) >= 5:  # the H (or a colon) was read as one or two digits
		return f"{digits[:2]}H{digits[-2:]}"
	if len(digits) in (3, 4):
		return f"{digits[:-2]}H{digits[-2:]}"
	return digits
