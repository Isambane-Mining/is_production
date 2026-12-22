"""Draw test Daily Diesel Sheets with known values.

The real scans contain employee numbers and signatures, so they stay out of this
(public) repository. This draws an Isambane-style sheet: SITE above the table, a
SHIFT/DATE box, the bowser written beside the red serial, and up to 25 rows, turned
90 degrees like the scanner produces. Options reproduce what real scans did:
tilt (photocopies 0.4-1.3 degrees off), faint_line (row lines too faint to find,
sheet 04668), joined_closing (a closing reading written as one joined-up stroke),
bend (paper that isn't flat: the right half lies lower), blank (rows skipped by the clerk)
and crossed_out (a pen stroke through the unused rows).
"""

import io

import cv2
import numpy as np

HEADINGS = [
	"EQUIPMENT",
	"FLEET No.",
	"HOURS/KM",
	"OPENING",
	"CLOSING",
	"TOTAL LITERS",
	"TIME",
	"RECEIVED BY",
	"ISSUED BY",
]
OTHER_HEADINGS = [
	"DATE",
	"TIME",
	"OPENING",
	"CLOSING",
	"LITER",
	"FLEET NO",
	"VEHICLE",
	"ENGINE",
	"ACTIVITY",
	"PLACE",
	"DRIVER",
	"SIGNED",
]
WIDTHS = (390, 246, 303, 303, 321, 321, 321, 330, 436)  # as printed, in proportion
PRINTED_ROWS = 25
BLACK, PINK = (0, 0, 0), (110, 110, 235)  # BGR
PLAIN, SCRIPT = cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX


def row_values(i: int) -> list[str]:
	"""Made-up row i: each opening is the closing above it."""
	opening = 703020.5 + 350.5 * i
	return [
		"DOZER",
		f"IS0{333 + i}",
		f"{8631 + 97 * i}",
		f"{opening:.1f}",
		f"{opening + 350.5:.1f}",
		"350.5",
		f"0{6 + i // 6}H{(13 * i) % 60:02d}",
		f"{9110 + i}",
		"9104",
	]


def _table(
	page,
	headings,
	rows,
	line,
	faint_line=(),
	joined_closing=None,
	top=520,
	row_h=75,
	values=row_values,
	widths=None,
	blank=(),
	crossed_out=False,
):
	left, right = 90, 3200
	shares = np.cumsum([0, *widths]) if widths else np.arange(len(headings) + 1)
	xs = (left + (right - left) * shares / shares[-1]).astype(int)
	ys = [top, top + 80] + [top + 80 + row_h * (i + 1) for i in range(PRINTED_ROWS)]
	for k, y in enumerate(ys):
		if k - 2 in faint_line:  # the line under that row
			continue
		cv2.line(page, (left, y), (right, y), BLACK, line)
	for x in xs:
		cv2.line(page, (int(x), ys[0]), (int(x), ys[-1]), BLACK, line)
	for i, heading in enumerate(headings):
		cv2.putText(page, heading, (int(xs[i]) + 15, ys[0] + 55), PLAIN, 1.05, BLACK, 3)
	if crossed_out:
		cv2.line(page, (right - 100, ys[1 + rows] + 20), (left + 100, ys[-1] - 20), BLACK, 4)
	for r in range(rows):
		if r in blank:
			continue
		base = ys[1 + r] + 58
		for c, text in enumerate(values(r)):
			if joined_closing == r and headings[c] == "CLOSING":
				# One joined-up stroke across the cell, as a hurried closing reading is written.
				x = np.arange(int(xs[c]) + 20, int(xs[c + 1]) - 20)
				pts = np.stack([x, base - 20 + (14 * np.sin(x / 9.0)).astype(int)], axis=1)
				cv2.polylines(page, [pts.astype(np.int32)], False, BLACK, 4)
				continue
			cv2.putText(page, text, (int(xs[c]) + 20, base), SCRIPT, 1.6, BLACK, 3)


def draw(
	rows=8,
	serial="I 04206",
	tilt=0.0,
	line=4,
	faint_line=(),
	joined_closing=None,
	rotate=cv2.ROTATE_90_COUNTERCLOCKWISE,
	bend=0,
	blank=(),
	crossed_out=False,
) -> np.ndarray:
	"""An Isambane-style Daily Diesel Sheet with `rows` filled-in rows."""
	w, h = 3300, 2550
	page = np.full((h, w, 3), 255, np.uint8)

	cv2.putText(page, serial, (2650, 200), PLAIN, 2.2, PINK, 6)
	cv2.putText(page, "IS 0126", (2150, 210), SCRIPT, 2.0, BLACK, 4)  # the bowser, handwritten
	cv2.putText(page, "END DIP:", (2150, 290), PLAIN, 1.2, BLACK, 3)
	cv2.putText(page, "SITE:", (110, 320), PLAIN, 1.4, BLACK, 3)
	cv2.putText(page, "Klipfontein", (260, 315), SCRIPT, 2.0, BLACK, 4)

	cv2.rectangle(page, (90, 380), (3200, 470), BLACK, line)
	cv2.putText(page, "SHIFT:", (110, 445), PLAIN, 1.4, BLACK, 3)
	cv2.putText(page, "A (Day)", (280, 450), SCRIPT, 2.0, BLACK, 4)
	cv2.putText(page, "DAILY DIESEL SHEET", (1150, 445), PLAIN, 1.8, BLACK, 5)
	cv2.putText(page, "DATE:", (2150, 445), PLAIN, 1.4, BLACK, 3)
	cv2.putText(page, "08/12/2026", (2320, 450), SCRIPT, 2.0, BLACK, 4)

	_table(
		page,
		HEADINGS,
		rows,
		line,
		faint_line,
		joined_closing,
		blank=blank,
		crossed_out=crossed_out,
		widths=WIDTHS,
	)

	if bend:  # px the right half lies lower, going down over the middle fifth
		x, y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
		drop = bend * np.clip((x / w - 0.4) / 0.2, 0, 1)
		page = cv2.remap(
			page, x, (y - drop).astype(np.float32), cv2.INTER_LINEAR, borderValue=(255, 255, 255)
		)

	if tilt:
		m = cv2.getRotationMatrix2D((w / 2, h / 2), tilt, 1.0)
		page = cv2.warpAffine(page, m, (w, h), borderValue=(255, 255, 255))
	return cv2.rotate(page, rotate) if rotate is not None else page


def draw_other_layout(rows=6) -> np.ndarray:
	"""Another company's sheet (Silver Lake Trading's, used at Uitgevallen): different columns."""
	page = np.full((2550, 3300, 3), 255, np.uint8)
	cv2.putText(page, "DAILY DIESEL SHEET", (2300, 150), PLAIN, 1.6, BLACK, 4)
	cv2.putText(page, "No 02548", (2500, 260), PLAIN, 1.6, BLACK, 3)
	cv2.putText(page, "OPENING DIP:", (110, 420), PLAIN, 1.4, BLACK, 3)

	def values(r):
		return [
			"06.12.26",
			f"10:{10 * r:02d}",
			f"{69235 + 40 * r}",
			f"{69275 + 40 * r}",
			"40",
			f"IS {181 + r}",
			"ADT",
			f"{18393 + r}",
			"Hards",
			"Pit 4",
			"Driver",
			"DA",
		]

	_table(page, OTHER_HEADINGS, rows, 4, values=values)
	return page


def as_png(page: np.ndarray) -> bytes:
	return cv2.imencode(".png", page)[1].tobytes()


def as_pdf(pages) -> bytes:
	"""One page or a list of pages as a PDF, like a scanner's."""
	from PIL import Image

	pages = pages if isinstance(pages, list) else [pages]
	images = [Image.fromarray(cv2.cvtColor(p, cv2.COLOR_BGR2RGB)) for p in pages]
	buf = io.BytesIO()
	images[0].save(buf, format="PDF", resolution=300, save_all=True, append_images=images[1:])
	return buf.getvalue()
