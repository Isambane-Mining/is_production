# Copyright (c) 2026, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Turn what sheet_reader read off a Daily Diesel Sheet into Diesel Receipt values.

Cleans numbers, dates and times, cross-checks the meter readings against the
sheet's total, and matches handwritten numbers to records. Anything doubtful
is marked "check" (or "missing") with a reason, so the clerk knows where to look.

No frappe imports, so it can be tested without a bench. The Frappe side is in
diesel_receipt.py.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, datetime

# Opening/closing readings are whole litres, but the written total sometimes
# carries a decimal (sheet 06567: readings give 9427, total says 9427.8).
READING_TOLERANCE_LTRS = 1.0

# Which sheet column fills "Diesel Operator" (the other is the fallback).
OPERATOR_COLUMN = "received_by"
OTHER_OPERATOR_COLUMN = "issued_by"

RECEIPT_NUMBER_LENGTH = 5  # matches the doctype's Data field length


@dataclass
class FieldValue:
	value: object = None
	read_as: str | None = None  # what was read off the sheet
	status: str = "ok"  # ok | check | missing

	def to_dict(self):
		return {"value": self.value, "read_as": self.read_as, "status": self.status}


@dataclass
class ScanResult:
	fields: dict[str, FieldValue] = field(default_factory=dict)
	lookups: dict[str, str | None] = field(default_factory=dict)  # link fields still to resolve
	warnings: list[str] = field(default_factory=list)  # needs a human look
	notes: list[str] = field(default_factory=list)  # informational
	sheet: dict = field(default_factory=dict)  # raw read, for debugging

	def to_dict(self):
		return {
			"fields": {k: v.to_dict() for k, v in self.fields.items()},
			"warnings": self.warnings,
			"notes": self.notes,
			"sheet": self.sheet,
		}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_number(text) -> float | None:
	"""'29 699 417' -> 29699417.0, '9427,8' -> 9427.8, '-2969' -> 2969.0.

	Meter readings are never negative, so a leading dash is treated as a
	stray pen mark (sheet 06567 has a tick in front of the opening reading).
	"""
	if text is None:
		return None
	s = re.sub(r"[\s']", "", str(text))
	if "," in s and "." in s:
		s = s.replace(",", "")
	elif s.count(",") == 1:
		s = s.replace(",", ".")
	s = re.sub(r"[^0-9.]", "", s)
	if s.count(".") > 1 or s in ("", "."):
		return None
	return float(s)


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


_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%Y-%m-%d", "%Y/%m/%d")


def parse_date(text) -> date | None:
	if not text:
		return None
	s = re.sub(r"\s+", "", str(text))
	for fmt in _DATE_FORMATS:
		try:
			return datetime.strptime(s, fmt).date()
		except ValueError:
			continue
	return None


def parse_time(text) -> tuple[int, int] | None:
	"""'16H39', '16:39', '16h39', '1639', '16.39' -> (16, 39)."""
	if not text:
		return None
	m = re.fullmatch(r"(\d{1,2})\s*[hH:.;\s]?\s*(\d{2})", str(text).strip())
	if not m:
		return None
	hour, minute = int(m.group(1)), int(m.group(2))
	if hour > 23 or minute > 59:
		return None
	return hour, minute


def _fmt(x) -> str:
	"""29699416.2 -> '29699416.2', 9427.0 -> '9427' (':g' would print 2.96994e+07)."""
	return f"{x:.1f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------
# Normalising
# ---------------------------------------------------------------------------


def normalise(sheet: dict, today: date) -> ScanResult:
	"""Turn the sheet read into Diesel Receipt field values.

	Link fields (bowser, site, operator) are left in `lookups` because matching
	them needs the database; see resolve_links in diesel_receipt.py.
	"""
	result = ScanResult(sheet=sheet)
	unclear = set(sheet.get("unclear") or [])
	row = (sheet.get("rows") or [{}])[0] or {}

	def flag(key: str) -> str:
		return "check" if key in unclear or f"rows[0].{key}" in unclear else "ok"

	if not any(row.get(k) for k in ("fleet_no", "opening", "closing")):
		result.warnings.append("Nothing could be read in the first row of the table.")
	if sheet.get("more_rows"):
		result.warnings.append("The sheet has more than one filled-in row; only the first was read.")

	# Receipt number
	raw = sheet.get("receipt_number")
	number, warning = parse_receipt_number(raw)
	result.fields["diesel_receipt"] = FieldValue(number, raw, "missing" if not number else ("check" if warning else flag("receipt_number")))
	if warning:
		result.warnings.append(warning)
	elif not number:
		result.warnings.append("Could not read the receipt number.")

	# Date + time -> one Datetime
	raw_date, raw_time = sheet.get("date"), row.get("time")
	day, hm = parse_date(raw_date), parse_time(raw_time)
	read_as = " ".join(x for x in (raw_date, raw_time) if x) or None
	if not day:
		result.fields["date_time_diesel_receipt"] = FieldValue(None, read_as, "missing")
		result.warnings.append("Could not read the date; please enter it." + (f" The time reads as {hm[0]:02d}:{hm[1]:02d}." if hm else ""))
	else:
		status = flag("date")
		if not hm:
			hm, status = (0, 0), "check"
			result.warnings.append("Could not read the time; set to 00:00.")
		if abs((day - today).days) > 31:
			status = "check"
			result.warnings.append(f"The date {day:%d/%m/%Y} is more than a month from today. Check it was read correctly.")
		value = datetime(day.year, day.month, day.day, hm[0], hm[1]).strftime("%Y-%m-%d %H:%M:%S")
		result.fields["date_time_diesel_receipt"] = FieldValue(value, read_as, status)

	# Hours / km (Int field)
	hours = parse_number(row.get("hours_km"))
	result.fields["bowser_plant_hours_km"] = FieldValue(
		int(round(hours)) if hours is not None else None, row.get("hours_km"), flag("hours_km") if hours is not None else "missing"
	)

	# Readings, cross-checked against the written total
	opening, closing, total = (parse_number(row.get(k)) for k in ("opening", "closing", "total_litres"))
	result.fields["open_reading_ltrs"] = FieldValue(opening, row.get("opening"), flag("opening") if opening is not None else "missing")
	result.fields["close_reading_ltrs"] = FieldValue(closing, row.get("closing"), flag("closing") if closing is not None else "missing")
	check_readings(result, opening, closing, total, doubtful={k for k in ("opening", "closing", "total_litres") if flag(k) == "check"})

	# Link fields: matched against the database later
	result.lookups = {
		"asset_name": row.get("fleet_no"),
		"location": sheet.get("site"),
		"employee_name": row.get(OPERATOR_COLUMN),
		"other_operator": row.get(OTHER_OPERATOR_COLUMN),
		"operator_unclear": flag(OPERATOR_COLUMN) == "check",
	}
	return result


def check_readings(result: ScanResult, opening, closing, total, doubtful: set[str] = frozenset()) -> None:
	"""closing - opening should equal the sheet's total.

	When they disagree and exactly one of the three was read with low
	confidence, that one is recalculated from the other two (and flagged).
	Otherwise both readings are flagged.
	"""
	open_f, close_f = result.fields["open_reading_ltrs"], result.fields["close_reading_ltrs"]

	# A reading that could not be read at all can still be worked out.
	if total is not None and (opening is None) != (closing is None):
		if opening is None:
			open_f.value, open_f.status = round(closing - total, 1), "check"
			result.notes.append(f"Opening reading worked out as closing - total = {_fmt(open_f.value)}.")
		else:
			close_f.value, close_f.status = round(opening + total, 1), "check"
			result.notes.append(f"Closing reading worked out as opening + total = {_fmt(close_f.value)}.")
		return
	if opening is None or closing is None:
		return

	dispensed = closing - opening
	gap = abs(dispensed - total) if total is not None else 0
	if dispensed >= 0 and gap <= READING_TOLERANCE_LTRS:
		if gap:
			result.notes.append(f"Readings give {_fmt(dispensed)} L; the sheet's total says {_fmt(total)} L (within {READING_TOLERANCE_LTRS:g} L).")
		return

	if total is not None and len(doubtful) == 1:
		(which,) = doubtful
		if which == "opening":
			open_f.value, open_f.status = round(closing - total, 1), "check"
			result.notes.append(f"Opening reading was unclear (read as {_fmt(opening)}); worked out as closing - total = {_fmt(open_f.value)}.")
			return
		if which == "closing":
			close_f.value, close_f.status = round(opening + total, 1), "check"
			result.notes.append(f"Closing reading was unclear (read as {_fmt(closing)}); worked out as opening + total = {_fmt(close_f.value)}.")
			return
		if dispensed >= 0:  # only the total is doubtful, and it isn't a form field
			result.notes.append(f"The sheet's total was unclear; the readings give {_fmt(dispensed)} L.")
			return

	open_f.status = close_f.status = "check"
	if dispensed < 0:
		result.warnings.append(f"Closing reading ({_fmt(closing)}) is lower than opening ({_fmt(opening)}). One of them was probably misread.")
	else:
		result.warnings.append(
			f"Readings give {_fmt(dispensed)} L but the sheet's total says {_fmt(total)} L "
			f"(out by {_fmt(gap)} L). Check the opening and closing readings."
		)


# ---------------------------------------------------------------------------
# Matching handwriting to records
# ---------------------------------------------------------------------------

# Characters that handwriting confuses with digits.
_LOOKALIKES = str.maketrans({"O": "0", "U": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


@dataclass
class Match:
	name: str | None
	method: str  # exact | lookalike | suffix | short_suffix | history | initials | contains | fuzzy | ambiguous | none
	candidates: list[str] = field(default_factory=list)

	@property
	def confident(self) -> bool:
		return self.method in ("exact", "lookalike")


def _canon(text) -> str:
	return re.sub(r"[^0-9A-Z]", "", str(text or "").upper())


def _initials(text) -> str:
	return "".join(word[0] for word in re.findall(r"[A-Za-z0-9]+", str(text or ""))).upper()


def _unique(names, method) -> Match | None:
	names = list(dict.fromkeys(names))
	if len(names) == 1:
		return Match(names[0], method)
	if len(names) > 1:
		return Match(None, "ambiguous", names[:5])
	return None


def match_record(
	written, records: list[tuple[str, ...]], allow_initials: bool = False, loose: bool = True, fuzzy_cutoff: float = 0.75
) -> Match:
	"""Find the record whose name or label matches written text.

	`records` is a list of (name, label, label, ...) tuples; the first item is
	what goes in the Link field. Strategies run from strict to loose and stop
	at the first that gives exactly one record. With loose=False only exact
	and look-alike matches count (use for employee numbers, where a near
	miss is a different person).
	"""
	target = _canon(written)
	if not target or not records:
		return Match(None, "none")

	folded = target.translate(_LOOKALIKES)
	labelled = [(r[0], [_canon(x) for x in r if x], [_initials(x) for x in r if x]) for r in records]

	strategies = [
		("exact", lambda labels, inits: target in labels),
		("lookalike", lambda labels, inits: folded in [x.translate(_LOOKALIKES) for x in labels]),
	]
	if loose:
		strategies += [
			("initials", lambda labels, inits: allow_initials and target in inits),
			("contains", lambda labels, inits: len(target) >= 3 and any(target in x or (len(x) >= 3 and x in target) for x in labels)),
		]
	for method, test in strategies:
		found = _unique([name for name, labels, inits in labelled if test(labels, inits)], method)
		if found:
			return found
	if not loose:
		return Match(None, "none")

	scored = []
	for name, labels, _ in labelled:
		score = max(difflib.SequenceMatcher(None, folded, x.translate(_LOOKALIKES)).ratio() for x in labels)
		if score >= fuzzy_cutoff:
			scored.append((score, name))
	scored.sort(reverse=True)
	if len(scored) == 1 or (len(scored) > 1 and scored[0][0] - scored[1][0] >= 0.1):
		return Match(scored[0][1], "fuzzy")
	if scored:
		return Match(None, "ambiguous", [n for _, n in scored[:5]])
	return Match(None, "none")


def match_fleet_number(read_digits, records: list[tuple[str, ...]]) -> Match:
	"""Match a fleet number from the digits read off the sheet.

	Only digits are read, so the letters of 'IS0126' come out as junk digits
	('562126'). The number part is reliable, so match on the record whose
	number (leading zeros dropped) is the longest ending of what was read.
	"""
	read = re.sub(r"\D", "", str(read_digits or ""))
	if len(read) < 2:
		return Match(None, "none")
	best_len, hits = 0, []
	for record in records:
		for label in record:
			groups = re.findall(r"\d+", str(label or ""))
			number = groups[-1].lstrip("0") if groups else ""
			if len(number) >= 2 and read.endswith(number):
				if len(number) > best_len:
					best_len, hits = len(number), [record[0]]
				elif len(number) == best_len:
					hits.append(record[0])
	# Three or more matching digits is solid; two could easily be chance.
	return _unique(hits, "suffix" if best_len >= 3 else "short_suffix") or Match(None, "none")


def one_digit_away(read, candidates: list[str]) -> list[str]:
	"""Candidates with the same length that differ from `read` in exactly one digit."""
	read = str(read or "")
	return [c for c in candidates if len(c) == len(read) and sum(a != b for a, b in zip(c, read)) == 1]
