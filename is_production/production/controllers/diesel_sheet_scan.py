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
import time
from collections import Counter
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
LINE_DRIFT = 8  # px; how far a grid line may wander to either side and still be one line
CELL_EDGE = 6  # px; the part of a cell next to its lines, where the lines themselves show
FAINT = 160  # grey; a scan whose darkest hundredth is lighter than this is too faint as it is
SURE_FIT = 0.02  # how far off column widths may be, on average, to be sure which column is which
# Reading several poor pages could take longer than the server lets a request run (120 s):
HARDER_SECONDS = 30  # pages get the extra tries for a poor scan until this long after the start
STOP_SECONDS = 65  # and after this the rest is left to the clerk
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
# The other company's columns in their printed order, by the name of ours they stand for.
OTHER_COLUMNS = (
	"date",
	"time",
	"opening",
	"closing",
	"total_litres",
	"fleet_no",
	"vehicle",
	"hours_km",
	"activity",
	"place",
	"received_by",
	"signature",
)
# How wide the columns are printed, for scans whose headings can't be read (only the
# proportions count): on our sheets and Excavo's, and on the other company's.
COLUMN_WIDTHS = dict(zip(COLUMNS, (390, 246, 303, 303, 321, 321, 321, 330, 436), strict=True))
OTHER_COLUMN_WIDTHS = dict(
	zip(OTHER_COLUMNS, (225, 148, 222, 230, 112, 222, 202, 264, 231, 195, 272, 325), strict=True)
)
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


class NoTableError(SheetError):
	"""The page has no table that can be found: a poor scan, or something else altogether."""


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
	return cv2.warpAffine(page, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def _straightening(page: np.ndarray) -> np.ndarray:
	"""The turn, of a fraction of a degree, that lines an upright page's rows of ink up best.

	Photocopied sheets (04206, 101725, 24785) are 0.4-1.3 degrees off, with grid
	lines too broken for deskew() to measure. Rows of ink are sharpest (the
	row sums vary most) when they run straight across.
	"""
	gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
	small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
	bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10)
	h, w = bw.shape

	def sharpness(angle: float) -> float:
		m = cv2.getRotationMatrix2D((w / 2, h / 2), float(angle), 1.0)
		rows = cv2.warpAffine(bw, m, (w, h)).sum(axis=1, dtype=np.float64)
		return float(np.square(rows).sum())

	best = max(np.arange(-STRAIGHTEN_MAX, STRAIGHTEN_MAX + 0.01, 0.5), key=sharpness)
	best = float(max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharpness))
	h, w = page.shape[:2]
	return np.vstack([cv2.getRotationMatrix2D((w / 2, h / 2), best, 1.0), [0, 0, 1]])


def _warp(page: np.ndarray, matrix: np.ndarray) -> np.ndarray:
	h, w = page.shape[:2]
	return cv2.warpPerspective(page, matrix, (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


# ---------------------------------------------------------------------------
# Finding the table
# ---------------------------------------------------------------------------


@dataclass
class Table:
	page: np.ndarray  # BGR, upright
	gray: np.ndarray
	ink: np.ndarray  # handwriting/print only, grid lines removed (white on black)
	lines: np.ndarray  # the grid lines that were removed (white on black)
	dark: np.ndarray  # everything dark, lines and all (white on black)
	ys: list[int]  # horizontal line positions, top to bottom
	xs: list[int]  # vertical line positions of the main table, left to right
	header: int  # index into ys of the heading row's top line
	columns: dict[str, int]  # column name -> index into xs
	other_layout: bool = False  # another company's sheet (see OTHER_LAYOUT_HEADINGS)
	poor: bool = False  # the headings couldn't be read: columns placed by their widths


def _line_positions(mask: np.ndarray, axis: int, min_fraction: float) -> list[int]:
	"""Where the lines in `mask` are. A bowed line's pieces lie a few pixels apart: they count
	together, as one line (they were read as two, a few pixels apart, or missed altogether)."""
	size = 2 * LINE_DRIFT + 1
	near = cv2.dilate(mask, np.ones((size, 1) if axis == 1 else (1, size), np.uint8))
	idx = np.where(near.sum(axis=axis) / 255 > min_fraction * mask.shape[axis])[0]
	if not len(idx):
		return []
	ink = mask.sum(axis=axis, dtype=np.float64)
	groups = np.split(idx, np.where(np.diff(idx) > 5)[0] + 1)
	return [int(np.average(g, weights=ink[g])) for g in groups if ink[g].any()]


def _line_masks(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
	"""Everything dark on the page, and the long horizontal and vertical lines in it."""
	bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15)
	h, w = bw.shape
	# Thicken lines across their length first: a line tilted or bowed by a fraction
	# of a degree (sheets 04663, 04203) then still runs unbroken through the band.
	thick = LINE_THICKEN
	along = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (1, thick)))
	down = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (thick, 1)))
	horiz = cv2.morphologyEx(along, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 8, 1)))
	vert = cv2.morphologyEx(down, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 12)))
	return bw, horiz, vert


def _slopes(mask: np.ndarray) -> tuple[float, float]:
	"""How far the lines in `mask` (horizontal ones) climb per pixel: at the middle of the page,
	and how much that changes per pixel further down (a photo taken at an angle)."""
	n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
	at, slopes = [], []
	for i in range(1, n):
		x, y, w, h, _area = stats[i]
		if w < mask.shape[1] // 6 or h > w // 10:
			continue
		rows, cols = np.nonzero(labels[y : y + h, x : x + w] == i)
		at.append(y + h / 2 - mask.shape[0] / 2)
		slopes.append(np.polyfit(cols, rows, 1)[0])
	return _fit_slopes(at, slopes)


def _steep_slopes(gray: np.ndarray) -> tuple[float, float]:
	"""_slopes() for a page photographed at a steep angle, whose lines are too far off to be
	found as rows of dark pixels: from its straight edges instead."""
	h, w = gray.shape
	edges = cv2.Canny(gray, 30, 100)
	found = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=80, minLineLength=w // 8, maxLineGap=8)
	at, slopes = [], []
	# No lines: None or an empty array, depending on the OpenCV version (see deskew()).
	for x1, y1, x2, y2 in np.asarray(found if found is not None else [], dtype=np.int32).reshape(-1, 4):
		if abs(y2 - y1) < 0.3 * abs(x2 - x1):
			slope = (y2 - y1) / (x2 - x1)
			at.append((y1 + y2) / 2 - slope * ((x1 + x2) / 2 - w / 2) - h / 2)
			slopes.append(slope)
	return _fit_slopes(at, slopes)


def _fit_slopes(at: list[float], slopes: list[float]) -> tuple[float, float]:
	if len(at) < 6:
		return (float(np.median(slopes)) if slopes else 0.0), 0.0
	at, slopes = np.array(at), np.array(slopes)
	for _ in range(2):  # the second time without the odd ones out
		change, middle = np.polyfit(at, slopes, 1)
		miss = np.abs(slopes - middle - change * at)
		keep = miss <= 2 * np.median(miss) + 1e-4
		at, slopes = at[keep], slopes[keep]
	return float(middle), float(change)


def straighten(page: np.ndarray, steep: bool = False) -> np.ndarray:
	"""Turn an upright page so that the table's own lines run straight across and straight down.

	A scan a quarter of a degree off is too little for deskew(), but moves a row line 13 px
	over the width of the sheet. Across and down are corrected apart, and so are the two ends
	of the page: a photo is taken at an angle, and a sheet can go through the scanner skew.
	"""
	# Angles are measured at half size: as good, and four times as quick.
	half = np.diag([0.5, 0.5, 1.0])
	small = cv2.resize(page, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
	matrix = np.eye(3)
	if steep:
		gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
		squaring = _squaring(small.shape, _steep_slopes(gray), _steep_slopes(gray.T))
		matrix = matrix if squaring is None else squaring
	else:
		matrix = _straightening(small)
	for _ in range(4):  # at a steep angle only some of the lines are long enough at first
		_, horiz, vert = _line_masks(cv2.cvtColor(_warp(small, matrix), cv2.COLOR_BGR2GRAY))
		squaring = _squaring(small.shape, _slopes(horiz), _slopes(vert.T))
		if squaring is None:
			break
		matrix = squaring @ matrix
	# From the scan itself in one go: every resampling blurs the writing a little.
	return _warp(page, np.linalg.inv(half) @ matrix @ half)


def _squaring(
	shape: tuple, across_by: tuple[float, float], down_by: tuple[float, float]
) -> np.ndarray | None:
	"""What makes lines with these slopes run square, or None when they (nearly) do."""
	(across, across_change), (down, down_change) = across_by, down_by
	h, w = shape[:2]
	# Two lines across and two down, near the edges of the page: as they run, and as they should.
	square = [(x, y) for y in (h * 0.1, h * 0.9) for x in (w * 0.1, w * 0.9)]
	corners = []
	for x, y in square:
		climb = across + across_change * (y - h / 2)
		lean = down + down_change * (x - w / 2)
		cross_y = (y + climb * (x - w / 2 - lean * h / 2)) / (1 - climb * lean)
		corners.append((x + lean * (cross_y - h / 2), cross_y))
	if np.abs(np.subtract(corners, square)).max() < 1:
		return None
	return cv2.getPerspectiveTransform(np.float32(corners), np.float32(square))


def _grid(gray: np.ndarray):
	bw, horiz, vert = _line_masks(gray)
	ys = _line_positions(horiz, 1, 0.3)
	xs = _line_positions(vert, 0, 0.3)
	ink = cv2.subtract(bw, cv2.dilate(cv2.bitwise_or(horiz, vert), np.ones((3, 3), np.uint8)))
	return ys, xs, ink, bw


def _without_line_pieces(ink: np.ndarray, ys: list[int], xs: list[int]) -> np.ndarray:
	"""Rub out what is left of the grid lines: broken or faint stretches, too short to be found
	as lines, lie along one. Left in, they are taken for writing."""
	if len(ys) < 3:
		return ink
	row = int(np.median(np.diff(ys)))
	near = np.zeros_like(ink)
	for y in ys:
		near[max(y - LINE_DRIFT, 0) : y + LINE_DRIFT + 1] = 255
	# Longer than any pen stroke that runs along a line (the bar of a 7 or a T).
	pieces = cv2.morphologyEx(
		cv2.bitwise_and(ink, near), cv2.MORPH_OPEN, np.ones((1, max(row, 20)), np.uint8)
	)
	near[:] = 0
	for x in xs:
		near[:, max(x - LINE_DRIFT, 0) : x + LINE_DRIFT + 1] = 255
	# Nearly a row high: a 1 written against the line is shorter.
	pieces |= cv2.morphologyEx(
		cv2.bitwise_and(ink, near), cv2.MORPH_OPEN, np.ones((max(int(row * 0.8), 20), 1), np.uint8)
	)
	return cv2.subtract(ink, cv2.dilate(pieces, np.ones((5, 5), np.uint8)))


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


def _other_columns(found: dict[str, int], n_cells: int) -> dict[str, int]:
	"""The other company's columns. Its small two-line headings are often misread, but the order
	is printed: the headings that were read say together where the first column is."""
	starts = Counter(c - OTHER_COLUMNS.index(name) for name, c in found.items() if name in OTHER_COLUMNS)
	start = starts.most_common(1)[0][0] if starts else 0
	return {name: start + k for k, name in enumerate(OTHER_COLUMNS) if 0 <= start + k < n_cells}


def _table_on(upright: np.ndarray) -> Table | None:
	"""The table of an upright page: its grid, heading row and columns."""
	gray = cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY)
	ys, xs, ink, dark = _grid(gray)
	if len(ys) < 3 or len(xs) < 4:
		return None
	for i in range(min(len(ys) - 1, 6)):  # the heading row is near the top
		band = gray[ys[i] : ys[i + 1], xs[0] : xs[-1]]
		if band.shape[0] < 10:
			continue
		# Again without the grid lines if need be: they put Tesseract off on some scans.
		clean = 255 - ink[ys[i] : ys[i + 1], xs[0] : xs[-1]]
		tries = [(band, "--psm 6"), (clean, "--psm 6")]
		if band.shape[0] > 1.5 * np.median(np.diff(ys)):  # headings of two or three small lines
			tries.append((clean, "--psm 11"))
		for part, mode in tries:
			text = _ocr(part, mode).upper()
			found = [name for name, keys in COLUMNS.items() if any(k in text for k in keys)]
			if len(found) >= 3:
				break
		if len(found) >= 3:
			columns = {}
			for c in range(len(xs) - 1):
				cell = np.s_[ys[i] : ys[i + 1], xs[c] : xs[c + 1]]
				name = _heading_of(_ocr(gray[cell])) or _heading_of(_ocr(255 - ink[cell]))
				if name and name not in columns:
					columns[name] = c
			other = any(k in text for k in OTHER_LAYOUT_HEADINGS)
			columns = (_other_columns if other else _fill_columns)(columns, len(xs) - 1)
			return _build_table(upright, (ys, xs, ink, dark), i, columns, other)
	return None


def _build_table(
	upright: np.ndarray, grid: tuple, header: int, columns: dict[str, int], other: bool
) -> Table:
	"""The table of a page, once its heading row (ys[header]) and columns are known."""
	ys, xs, ink, dark = grid
	ys = _even_rows(ys, header)
	ink = _without_line_pieces(ink, ys, xs)
	# Above the headings only the SHIFT/DATE box belongs to the table, not the page's edge.
	row = ys[header + 1] - ys[header]
	box = [] if other else [y for y in ys[:header] if y > ys[header] - 3 * row]
	if len(box) == 1 and ys[header] - box[0] < 0.8 * row:
		box.insert(0, max(box[0] - row, 0))  # only its bottom line was found
	return Table(
		page=upright,
		gray=cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY),
		ink=ink,
		lines=cv2.dilate(cv2.subtract(dark, ink), np.ones((3, 3), np.uint8)),
		dark=dark,
		ys=box + ys[header:],
		xs=xs,
		header=len(box),
		columns=columns,
		other_layout=other,
	)


def _columns_by_width(xs: list[int]) -> tuple[float, dict[str, int], bool] | None:
	"""Which column is which, from their widths: (how far off, columns, other company's layout)."""
	cells = np.diff(xs)
	best = None
	for widths, other in ((COLUMN_WIDTHS, False), (OTHER_COLUMN_WIDTHS, True)):
		for start in range(-3, len(cells) - 5):
			columns = {name: start + k for k, name in enumerate(widths) if 0 <= start + k < len(cells)}
			if len(columns) < 6:
				continue
			ratios = np.array([cells[c] / widths[name] for name, c in columns.items()])
			# Without the worst one: a scan often loses part of the first column.
			off = float(np.sort(np.abs(ratios / np.median(ratios) - 1))[:-1].mean())
			if off < 0.05 and (best is None or off < best[0]):
				best = off, columns, other
	return best


def _guess_table(upright: np.ndarray) -> tuple[float, Table] | None:
	"""The table of a poor scan, from its lines alone: (how far off its columns are, table)."""
	ys, xs, ink, dark = _grid(cv2.cvtColor(upright, cv2.COLOR_BGR2GRAY))
	found = _columns_by_width(xs)
	if len(ys) < 5 or not found:
		return None
	off, columns, other = found
	gaps = np.diff(ys)
	row = int(np.median(gaps))
	even = np.abs(gaps - row) < 0.15 * row
	first = next((i for i in range(len(even) - 2) if even[i : i + 3].all()), None)
	if first is None:
		return None
	# On our sheets the headings are as high as a row, just below the SHIFT/DATE box.
	if other or not first or gaps[first - 1] > 0.8 * row:
		ys, first = [ys[first] - row, *ys[first:]], 0
	table = _build_table(upright, (ys, xs, ink, dark), first, columns, other)
	table.poor = True
	return off, table


def _even_rows(ys: list[int], header: int) -> list[int]:
	"""Put back row lines the line search missed (a faint line on photocopied sheet 04668
	made two rows one). The rows under the headings are all the same height, so a gap
	of a whole number of rows gets lines spaced evenly across it."""
	body = ys[header + 1 :]
	if len(body) < 4:
		return ys
	height = float(np.median(np.diff(body)))
	out = list(ys[: header + 2])
	for at, y in enumerate(body[1:], start=1):
		gap = y - out[-1]
		n = round(gap / height)
		if n == 0:  # not a row: a line drawn through the writing
			continue
		whole = abs(gap - n * height) < 0.25 * height
		more_rows = (np.abs(np.diff(body[at:]) - height) < 0.25 * height).sum() >= 2
		if n > 3 and not (whole and more_rows):  # below the table: the boxes at the foot of the sheet
			break
		if n > 1 and whole:
			out.extend([int(y - gap + gap * k / n) for k in range(1, n)])
		out.append(y)
	return out


def _upright_turns(page: np.ndarray) -> list:
	"""The ways up a page can be: the sheet is landscape."""
	if page.shape[0] > page.shape[1]:
		return [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE]
	return [None, cv2.ROTATE_180]


def _turned(page: np.ndarray, turn: int | None) -> np.ndarray:
	return page if turn is None else cv2.rotate(page, turn)


def _even_light(page: np.ndarray) -> np.ndarray:
	"""A faint, dark or unevenly lit page as dark writing on white paper."""
	gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
	paper = cv2.medianBlur(
		cv2.dilate(cv2.resize(gray, None, fx=0.25, fy=0.25), np.ones((7, 7), np.uint8)), 21
	)
	paper = cv2.resize(paper, gray.shape[::-1])
	even = cv2.divide(page, cv2.merge([paper] * 3), scale=255)
	dark = float(np.percentile(even, 1))
	return np.clip((even.astype(np.float32) - dark) * (255 / max(255 - dark, 1)), 0, 255).astype(np.uint8)


def find_table(page: np.ndarray, try_harder: bool = True) -> Table:
	"""Turn the page until the printed headings are found, and map the columns.

	On a poor scan, or half a one, try harder: every way up, evenly lit and as if photographed
	at a steep angle. If the headings still can't be read, the lines alone have to do."""
	faint = np.percentile(cv2.cvtColor(page, cv2.COLOR_BGR2GRAY), 1) > FAINT
	if faint:
		page = _even_light(page)
	turns = _upright_turns(page)
	pages = [straighten(_turned(page, turn)) for turn in turns]
	for upright in pages:
		if table := _table_on(upright):
			table.poor = bool(faint)
			return table

	if try_harder:
		better = _even_light(page)
		every_way = (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE)
		pages = [straighten(_turned(better, turn), steep=True) for turn in every_way] + pages
	guesses = sorted((g for upright in pages if (g := _guess_table(upright))), key=lambda guess: guess[0])
	if try_harder:
		# Reading is slow: where the columns fit well, only that way up.
		sure = guesses and guesses[0][0] < SURE_FIT and len(guesses[0][1].columns) >= 8
		likely = [guesses[0][1].page] if sure else pages[: len(every_way)]
		for upright in likely:
			if table := _table_on(upright):
				table.poor = True
				return table
	if guesses:
		return guesses[0][1]
	raise NoTableError("No diesel sheet table found on this page.")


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


def _line_near(table: Table, y: int, left: int, right: int) -> int:
	"""Where the line at `y` really runs between `left` and `right`: paper bends, most of all near
	the edge of a photographed sheet."""
	reach = 3 * LINE_DRIFT
	start = max(y - reach, 0)
	band = table.dark[start : y + reach + 1, left + CELL_EDGE : right - CELL_EDGE]
	if not band.size:
		return y
	across = cv2.dilate(band, np.ones((3, 1), np.uint8)).mean(axis=1) / 255
	rows = np.where(across >= max(0.6, across.max() * 0.9))[0]
	if not len(rows):
		return y
	return start + int(rows[np.argmin(np.abs(rows + start - y))])


def crop(table: Table, top: int, bottom: int, left: int, right: int, height: int = CROP_HEIGHT) -> str | None:
	"""A cell of the sheet, for showing beside a field, without the grid lines round it or
	what is written in the next cells. Handwriting pokes over the lines, so there is a margin,
	with only the strokes in it that belong to this cell."""
	h, w = table.gray.shape
	if bottom - top < 5 or right - left < 5:
		return None
	top, bottom = _line_near(table, top, left, right), _line_near(table, bottom, left, right)
	pad = (bottom - top) // 4
	y0, y1, x0, x1 = max(top - pad, 0), min(bottom + pad, h), max(left - pad, 0), min(right + pad, w)
	ink = table.ink[y0:y1, x0:x1].copy()
	for y in (top - y0, bottom - y0):
		ink[max(y - 3, 0) : y + 4] = 0
	# Taking out the grid lines cut the strokes that cross them: join those up again.
	ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((9, 5), np.uint8))
	inside = np.zeros(ink.shape, bool)
	inside[top + CELL_EDGE - y0 : bottom - CELL_EDGE - y0, left + CELL_EDGE - x0 : right - CELL_EDGE - x0] = (
		True
	)
	n, labels, stats, centres = cv2.connectedComponentsWithStats(ink, 8)
	own, stray = [], []
	for i in range(1, n):
		_x, y, _w, tall, _area = stats[i]
		low = min(y + tall, bottom - y0) - max(y, top - y0)  # how much of its height is in this row
		if inside[int(centres[i][1]), int(centres[i][0])]:
			# A speck at the very top is the foot of a stroke in the row above; a decimal point is lower.
			speck = tall < (bottom - top) * 0.15 and y + tall < top - y0 + (bottom - top) * 0.25
			(stray if speck else own).append(i)
		elif low < tall * 0.35:
			stray.append(i)

	def around(marks: list[int]) -> np.ndarray:
		return cv2.dilate(np.isin(labels, marks).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0

	strokes = around(own)
	part = table.page[y0:y1, x0:x1].copy()
	paper = np.median(part[inside], axis=0) if inside.any() else 255
	lines = table.lines[y0:y1, x0:x1] > 0
	part[~strokes & (~inside | lines | around(stray))] = paper
	return crop_image(part, 0, part.shape[0], 0, part.shape[1], height=height)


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
	# Groups of red marks, a wide gap between them; the serial is the right-most one that reads
	# as a number (a stamp or the edge of the page can be red too).
	gap = max(60, page_width // 40)
	groups = [[big[0]]]
	for i in big[1:]:
		right = max(stats[k][0] + stats[k][2] for k in groups[-1])
		if stats[i][0] - right > gap:
			groups.append([])
		groups[-1].append(i)
	for group in reversed(groups):
		x0 = min(stats[i][0] for i in group)
		y0 = min(stats[i][1] for i in group)
		x1 = max(stats[i][0] + stats[i][2] for i in group)
		y1 = max(stats[i][1] + stats[i][3] for i in group)
		text = np.where(red[y0:y1, x0:x1], 0, 255).astype(np.uint8)
		text = cv2.erode(text, np.ones((2, 2), np.uint8))
		text = cv2.copyMakeBorder(text, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
		digits = re.findall(
			r"\d{4,7}", _ocr(text, "--psm 7 -c tessedit_char_whitelist=I0123456789").replace("I", "1")
		)
		if digits:
			return max(digits, key=len), (y0, y1, x0, x1)
	return None, None


def _black_serial(table: Table, offset: int) -> tuple[str | None, tuple[int, int, int, int] | None]:
	"""The serial when it isn't red: black-and-white scans (CamScanner) print it black.

	Read the top right above the table for "I 05293": an I (often read as 1) and
	five digits, or five digits starting with 0. Handwritten dips have fewer digits.
	"""
	import pytesseract

	above = table.gray[: table.ys[0], offset:]
	if above.shape[0] < 20:
		return None, None
	# The other company's number is in a printed box, which can hide it from Tesseract.
	dark = cv2.adaptiveThreshold(above, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15)
	box = cv2.morphologyEx(
		cv2.dilate(dark, np.ones((LINE_THICKEN, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, 100), np.uint8)
	)
	unboxed = above.copy()
	unboxed[cv2.dilate(box, np.ones((3, 3), np.uint8)) > 0] = 255
	for image, mode in ((above, "--psm 11"), (above, "--psm 6"), (unboxed, "--psm 6"), (unboxed, "--psm 11")):
		data = pytesseract.image_to_data(image, config=mode, output_type=pytesseract.Output.DICT)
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
	# The label couldn't be read (writing over it): it is printed above RECEIVED BY.
	column = table.columns.get("received_by")
	if column is None or table.other_layout or table.header < 1:
		return None
	return top, table.ys[1], table.xs[column], table.xs[-1]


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
	Not OPENING: Kriel's clerks carry the last closing over to the next, unused, row.

	Joined-up writing ("3898681-5" on sheet 04668) can be one or two long marks,
	so a row whose CLOSING looks empty still counts when the cells beside it are written in.
	"""
	if table.other_layout and sum(_marks(table, row, column) > 0 for column in OTHER_COLUMNS) < 8:
		return False  # "Total issued", written across a few cells of an empty row
	if _marks(table, row, "closing") >= 3:
		return True
	marks = [n for column in FILLED_COLUMNS if (n := _marks(table, row, column))]
	# One mark in each cell is a line drawn through the unused rows, not writing.
	return len(marks) >= 3 and sum(marks) >= len(marks) + 2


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
	except NoTableError:
		return read_printed_form(page) or read_poor_page(page) or _sheet_parts()
	return read_daily_sheet(table)


def read_daily_sheets(content: bytes, filename: str = "") -> list[dict]:
	"""Every Daily Diesel Sheet in a file (one per PDF page), as read_daily_sheet() returns
	them with header=True. Pages without a sheet (a blank back) are left out."""
	load_scan_packages()
	sheets, start = [], time.monotonic()
	for page in load_pages(content, filename):
		spent = time.monotonic() - start
		if spent > STOP_SECONDS:
			sheets.append(_sheet_parts())
			continue
		try:
			table = find_table(page, try_harder=spent < HARDER_SECONDS)
		except NoTableError:
			sheets += [parts] if (parts := read_poor_page(page)) else []
			continue
		# Strips to CLOSING: TOTAL LITERS and TIME aren't needed to tell its rows apart.
		sheets.append(read_daily_sheet(table, header=True, strip_to="closing"))
	return sheets or [_sheet_parts()]


def _sheet_parts(number: str | None = None, crops: dict[str, str] | None = None) -> dict:
	"""What read_daily_sheet() returns, for a scan too poor to find the table on."""
	return {
		"kind": "sheet",
		"poor": True,
		"other_layout": False,
		"receipt_number": number,
		"crops": crops or {},
		"rows": [],
		"row_images": [],
		"row": 0,
	}


def read_poor_page(page: np.ndarray) -> dict | None:
	"""What can still be used of a page without a table that can be found: its serial number and
	the writing after SITE:, SHIFT: and DATE:. None when there is nothing (a blank back)."""
	import pytesseract

	best = None
	for turn in _upright_turns(page):
		upright = _turned(page, turn)
		h, w = upright.shape[:2]
		top = upright[: max(h // 2, w // 4)]  # all of it when only the top of the sheet was scanned
		number, box = _red_number(top[:, w // 2 :], w)
		crops = {}
		if number:
			y0, y1, x0, x1 = box
			crops["receipt_number"] = crop_image(top, y0, y1, x0 + w // 2, x1 + w // 2, pad=40)
		data = pytesseract.image_to_data(
			cv2.cvtColor(top, cv2.COLOR_BGR2GRAY), config="--psm 11", output_type=pytesseract.Output.DICT
		)
		for i, word in enumerate(data["text"]):
			x, y, tall = data["left"][i], data["top"][i], data["height"][i]
			serial = re.fullmatch(r"[I1l|](\d{5})|(0\d{4})", word.strip())
			if serial and not number and x > w // 2:
				number = "1" + (serial.group(1) or serial.group(2))
				crops["receipt_number"] = crop_image(top, y, y + tall, x, x + data["width"][i], pad=40)
			label = re.sub(r"[^A-Z]", "", word.upper())
			for name in ("site", "shift", "date"):
				if label.startswith(name.upper()) and name not in crops:
					right = x + int(w * HEADER_FIELD_WIDTH)
					crops[name] = crop_image(top, max(y - 2 * tall, 0), y + 2 * tall, x, right)
		crops = {k: v for k, v in crops.items() if v}
		if crops and (best is None or len(crops) > len(best["crops"])):
			best = _sheet_parts(number, crops)
	return best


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
	if table.other_layout:  # has no SITE or SHIFT; the bowser is written at the top, in the middle
		corner = (
			crop_image(table.page, 0, top, w * 3 // 10, w, height=HEADER_CROP_HEIGHT) if top > 40 else None
		)
		return {"top_right": corner} if corner else {}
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
		raise NoTableError("Found the headings but no rows below them.")

	# Without the equipment and signature columns, a strip is narrower, so readable at a
	# fitting size.
	c0, c1 = table.columns.get("fleet_no"), table.columns.get(strip_to)
	strip = (
		(table.xs[c0], table.xs[c1 + 1])
		if c0 is not None and c1 is not None and c1 >= c0
		else (table.xs[0], table.xs[-1])
	)

	# Every written row, with the blank ones left out: clerks skip lines between days or after
	# a "Start dip" note, and each row shown is matched to a row of the form's table.
	body = range(first, min(len(table.ys) - 1, first + MAX_ROWS))
	written = [r for r in body if _row_is_filled(table, r)] or ([] if table.poor else [first])

	rows, row_images, widths = [], [], []
	for r in written:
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
	if table.other_layout and written and "date" in table.columns:  # the date is written on every row
		c, r = table.columns["date"], written[0]
		date_box = table.ys[r], table.ys[r + 1], table.xs[c], table.xs[c + 1]
	if date_box:
		crops["date"] = crop(table, *date_box)
	if header:
		crops.update(header_crops(table, date_box))

	return {
		"kind": "sheet",
		"poor": table.poor,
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
