"""Draw a test Daily Diesel Sheet with known values.

The real scans contain employee numbers and signatures, so they stay out of
this (public) repository. This draws the same layout with a script font for
the "handwriting", turned 90 degrees like the scanner produces.
"""

import io

import cv2
import numpy as np

HEADINGS = ["EQUIPMENT", "FLEET No.", "HOURS/KM", "OPENING", "CLOSING", "TOTAL LITERS", "TIME", "RECEIVED BY", "ISSUED BY"]

VALUES = {
	"receipt": "I 06567",
	"date": "26/11/2026",
	"row": ["", "126", "6193", "29699417", "29708844", "9427.8", "16H39", "2742", "2742"],
}


# One colour per column (BGR), so a test can tell which column a crop came from.
# Eight hues evenly round the colour wheel (OpenCV hue 0-179); EQUIPMENT stays black.
COLUMN_HUES = [None] + [i * 22 for i in range(8)]
COLUMN_COLOURS = [(0, 0, 0)] + [
	tuple(int(c) for c in cv2.cvtColor(np.uint8([[[hue, 255, 200]]]), cv2.COLOR_HSV2BGR)[0, 0]) for hue in COLUMN_HUES[1:]
]


def draw_sheet(values=VALUES, rotate=cv2.ROTATE_90_COUNTERCLOCKWISE, second_row=None, coloured=False) -> np.ndarray:
	w, h = 3300, 2550
	page = np.full((h, w, 3), 255, np.uint8)
	black, pink = (0, 0, 0), (110, 110, 235)  # BGR
	plain, script = cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX

	cv2.putText(page, values["receipt"], (2650, 220), plain, 2.2, pink, 6)
	cv2.putText(page, "DAILY DIESEL SHEET", (1100, 300), plain, 2.0, black, 5)

	# SHIFT / DATE box
	left, right = 90, 3200
	cv2.rectangle(page, (left, 380), (right, 470), black, 4)
	cv2.putText(page, "SHIFT:", (110, 445), plain, 1.4, black, 3)
	cv2.putText(page, "DATE:", (2150, 445), plain, 1.4, black, 3)
	cv2.putText(page, values["date"], (2320, 450), script, 2.0, black, 4)

	# Table: heading row + 15 rows
	xs = np.linspace(left, right, len(HEADINGS) + 1).astype(int)
	ys = [520, 600] + [600 + 75 * (i + 1) for i in range(15)]
	for y in ys:
		cv2.line(page, (left, y), (right, y), black, 4)
	for x in xs:
		cv2.line(page, (x, ys[0]), (x, ys[-1]), black, 4)
	for i, heading in enumerate(HEADINGS):
		cv2.putText(page, heading, (int(xs[i]) + 20, 575), plain, 1.15, black, 3)
	for r, row in enumerate([values["row"], second_row]):
		for i, text in enumerate(row or []):
			colour = COLUMN_COLOURS[i] if coloured else black
			cv2.putText(page, text, (int(xs[i]) + 25, ys[1 + r] + 60), script, 2.0, colour, 4)

	return cv2.rotate(page, rotate) if rotate is not None else page


def as_png(page: np.ndarray) -> bytes:
	return cv2.imencode(".png", page)[1].tobytes()


def as_pdf(page: np.ndarray) -> bytes:
	from PIL import Image

	buf = io.BytesIO()
	Image.fromarray(cv2.cvtColor(page, cv2.COLOR_BGR2RGB)).save(buf, format="PDF", resolution=300)
	return buf.getvalue()


TICKET = [
	"BULK DELIVERY TICKET",
	"",
	"PROUDLY SERVED BY:",
	"TEST PETROLEUM",
	"",
	"DELIVERY NO.    38",
	"VEHICLE NO.     1",
	"",
	"DATE            03/12/26",
	"START TIME      18:55",
	"END TIME        19:28",
	"",
	"PRESET          13000L",
	"DELIVERED       11014L",
	"",
	"OPENING TOTAL   3324011L",
	"CLOSING TOTAL   3335025L",
]


def draw_ticket(lines=TICKET, rotate=None) -> np.ndarray:
	"""A printed bulk delivery ticket, small in the middle of an A4 scan."""
	page = np.full((3508, 2480, 3), 255, np.uint8)
	for i, line in enumerate(lines):
		cv2.putText(page, line, (900, 1200 + i * 55), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2)
	return cv2.rotate(page, rotate) if rotate is not None else page


if __name__ == "__main__":
	cv2.imwrite("test_sheet.png", draw_sheet())
