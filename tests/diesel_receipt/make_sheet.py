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


def draw_sheet(
	values=VALUES, rotate=cv2.ROTATE_90_COUNTERCLOCKWISE, second_row=None, coloured=False, serial_colour=None, line=4
) -> np.ndarray:
	"""serial_colour: BGR of the printed serial (pink by default; black as on a
	black-and-white scan). line: grid line thickness in px."""
	w, h = 3300, 2550
	page = np.full((h, w, 3), 255, np.uint8)
	black, pink = (0, 0, 0), (110, 110, 235)  # BGR
	plain, script = cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX

	cv2.putText(page, values["receipt"], (2650, 220), plain, 2.2, serial_colour or pink, 6)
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
		cv2.line(page, (left, y), (right, y), black, line)
	for x in xs:
		cv2.line(page, (x, ys[0]), (x, ys[-1]), black, line)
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


CONTROL_VALUES = {
	"date": "03/12/2026",
	"site": "Test Site",
	"time": "11H17",
	"fleet_no": "AB 124",
	"closing": "2222049.9",
	"hours_km": "14047",
	"opening": "2214635.7",
	"total_litres": "7413.9",
}


def draw_control_sheet(boxes: dict, values=CONTROL_VALUES, rotate=None) -> np.ndarray:
	"""A Diesel Delivery Control Sheet: the printed title, a red No. above it on the
	right, and each box (positions as in `boxes`, in title widths from the title's
	top-left) handwritten in its own colour (COLUMN_COLOURS[1:], in box order)."""
	page = np.full((3508, 2480, 3), 255, np.uint8)
	black, pink = (0, 0, 0), (110, 110, 235)
	plain, script = cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX
	title = "Diesel Delivery Control Sheet"
	(width, height), _ = cv2.getTextSize(title, plain, 1.8, 5)
	x, baseline = 1000, 420
	top = baseline - height
	cv2.putText(page, title, (x, baseline), plain, 1.8, black, 5)
	cv2.putText(page, "No.", (x + int(0.55 * width), top - 90), plain, 1.4, black, 4)
	cv2.putText(page, "14088", (x + int(0.7 * width), top - 90), plain, 2.0, pink, 5)
	cv2.putText(page, "Delivered from Truck", (x - int(0.75 * width), top + int(1.7 * width)), plain, 1.2, black, 3)
	for i, (key, (x0, y0, x1, y1)) in enumerate(boxes.items()):
		left, right = x + int(x0 * width), x + int(x1 * width)
		box_top, box_bottom = top + int(y0 * width), top + int(y1 * width)
		cv2.rectangle(page, (left, box_top), (right, box_bottom), black, 2)
		scale = 0.6 * (box_bottom - box_top) / 30
		(tw, _), _ = cv2.getTextSize(values[key], script, scale, 3)
		scale *= min(1.0, 0.9 * (right - left) / tw)
		cv2.putText(page, values[key], (left + 8, box_bottom - (box_bottom - box_top) // 4), script, scale, COLUMN_COLOURS[i + 1], 3)
	return cv2.rotate(page, rotate) if rotate is not None else page


if __name__ == "__main__":
	cv2.imwrite("test_sheet.png", draw_sheet())
