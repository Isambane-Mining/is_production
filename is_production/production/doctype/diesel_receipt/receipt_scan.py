# Copyright (c) 2026, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Work out a Diesel Receipt's likely values from its receipt number and history.

The printed receipt number is the one thing read off the sheet. Receipt books
go to one site at a time and are used in order, so the receipts numbered
around this one say which site it's from and roughly when; that site's recent
receipts say which bowser, tank and operator are usual there.

No frappe imports, so this can be tested without a bench. `history` is a list
of past receipts (newest first), each with the Diesel Receipt fields
diesel_receipt, location, asset_name, diesel_receipt_tank, employee_name and
date_time_diesel_receipt. The Frappe side is in diesel_receipt.py.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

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
	crops: dict[str, str] = field(default_factory=dict)  # handwritten cells as image data URLs

	def to_dict(self):
		return {
			"fields": {k: v.to_dict() for k, v in self.fields.items()},
			"warnings": self.warnings,
			"notes": self.notes,
			"crops": self.crops,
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
