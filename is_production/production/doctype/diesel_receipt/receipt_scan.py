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
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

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
			"sheet": {k: v for k, v in self.sheet.items() if k != "probs"},  # probabilities stay on the server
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
	probs = sheet.get("probs") or {}
	time_status = flag("time")
	if not hm and (picked := choose_time(probs.get("time"))):
		hm, time_status = picked[0], "check"
	date_status = None
	picked = choose_date(probs.get("date"), today) if not day or abs((day - today).days) > DATE_WINDOW_DAYS else None
	if picked and picked[1].margin >= CLEAR_WIN:  # a close second means it's a guess: leave it blank
		day, date_status = picked[0], picked[1].status
		result.notes.append(f"Date worked out as {day:%d/%m/%Y}, the closest fit to the handwriting among recent dates.")
	if not day:
		result.fields["date_time_diesel_receipt"] = FieldValue(None, read_as, "missing")
		result.warnings.append("Could not read the date; please enter it." + (f" The time reads as {hm[0]:02d}:{hm[1]:02d}." if hm else ""))
	else:
		status = date_status or flag("date")
		if time_status == "check":
			status = "check"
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
	refine_readings(result)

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
# Choosing the most likely valid value
# ---------------------------------------------------------------------------
#
# The reader gives, for every handwritten digit, a probability for each of
# 0-9. Rather than trusting the most likely digit on its own, these functions
# score each value that is actually possible (a real bowser number, a date in
# the last few weeks, readings that add up to the total) and pick the best.
# A score is a "cost": -log(probability), averaged over the digits, so 0 is a
# perfect fit and about 9 is a digit the network was sure was something else.

FLOOR = 1e-4  # a digit the network gave ~0% still costs only -log(1e-4) = 9.2
GOOD_FIT = 1.0  # mean cost per digit below which a value is trusted (OK)
POOR_FIT = 3.5  # above this the value is not used at all
CLEAR_WIN = 1.0  # the best value must beat the runner-up by this much to be OK
DATE_WINDOW_DAYS = 62  # how far back a sheet's date may be


def _cost(row, digit: int) -> float:
	return -math.log(max(row[digit], FLOOR))


def fit(probs: list, text: str, align: str = "right") -> float | None:
	"""Mean cost of reading `text` from the digit probabilities.

	align="right" lines `text` up with the last digits (a fleet number after
	its letters), "left" with the first.
	"""
	digits = [int(ch) for ch in str(text) if ch.isdigit()]
	if not digits or not probs or len(digits) > len(probs):
		return None
	rows = probs[-len(digits):] if align == "right" else probs[: len(digits)]
	return sum(_cost(r, d) for r, d in zip(rows, digits)) / len(digits)


@dataclass
class Choice:
	value: str
	cost: float
	margin: float  # how much worse the runner-up fits

	@property
	def status(self) -> str:
		return "ok" if self.cost <= GOOD_FIT and self.margin >= CLEAR_WIN else "check"


def choose(probs: list, candidates, align: str = "right") -> Choice | None:
	"""The candidate that best fits the digits, or None if none fits well enough."""
	scored = sorted((c, v) for v in dict.fromkeys(candidates) if (c := fit(probs, v, align)) is not None)
	if not scored or scored[0][0] > POOR_FIT:
		return None
	margin = scored[1][0] - scored[0][0] if len(scored) > 1 else math.inf
	return Choice(scored[0][1], scored[0][0], margin)


def choose_date(date_probs: list, today: date) -> tuple[date, Choice] | None:
	"""Most likely date in the last DATE_WINDOW_DAYS days, from the day and month digits.

	date_probs: the date read as 10 symbols (DD-MM-YYYY) and as 8 (DDMMYYYY).
	"""
	best = None
	for probs, separators in zip(date_probs or [], ((2, 5), ())):
		if not probs or len(probs["p"]) != 8 + len(separators):
			continue
		digits = [row for i, row in enumerate(probs["p"]) if i not in separators]
		# Score day and month only: every recent date shares the year, so its
		# digits can't pick between them and only add noise.
		days = {f"{d:%d%m}": d for d in (today - timedelta(days=k) for k in range(-1, DATE_WINDOW_DAYS))}
		choice = choose(digits[:4], list(days), align="left")
		if choice and (best is None or choice.cost < best[1].cost):
			best = (days[choice.value], choice)
	return best


def choose_time(probs: dict | None) -> tuple[tuple[int, int], Choice] | None:
	"""Most likely time of day: the first two digits are hours, the last two minutes."""
	if not probs or len(probs["p"]) < 4:
		return None
	rows = probs["p"][:2] + probs["p"][-2:]
	choice = choose(rows, [f"{h:02d}{m:02d}" for h in range(24) for m in range(60)], align="left")
	if not choice:
		return None
	return (int(choice.value[:2]), int(choice.value[2:])), choice


def solve_readings(readings: dict, total: float, reference: str | None = None) -> dict | None:
	"""The most likely opening and closing readings whose difference is the total.

	Works right to left with a borrow, like subtraction by hand: at each digit,
	every (opening, closing) pair that gives the total's digit is considered,
	and the cheapest combination wins. A confidently misread digit (this
	writer's looped 2 read as 9) is overruled when the sum needs it.

	readings: {digit count: {"opening": probs, "closing": probs}} from the reader.
	reference: an earlier reading from the same meter. Its leading digits
	hardly change between receipts, so the first few digits are pulled
	towards it (subtraction can't tell 29950420 - 29943210 from 99950420 - 99943210).
	"""
	best = None
	counts = {int(n) for n in (readings or {})}
	if reference and len(reference) in counts:
		counts = {len(reference)}  # same meter, same number of digits
	for n, pair in (readings or {}).items():
		n = int(n)
		p_open, p_close = (pair or {}).get("opening"), (pair or {}).get("closing")
		if n not in counts or not p_open or not p_close or len(p_open["p"]) != n or len(p_close["p"]) != n:
			continue
		ref = reference if reference and len(reference) == n else None
		for t in sorted({math.floor(total), math.ceil(total)}):
			target = str(int(t)).zfill(n)
			if len(target) > n:
				continue
			solved = _subtract(p_open["p"], p_close["p"], [int(d) for d in target], ref)
			if solved:
				cost = solved[0] / (2 * n)
				if best is None or cost < best["cost"]:
					best = {"opening": solved[1], "closing": solved[2], "cost": cost, "total": t, "used_reference": solved[3]}
	return best


def _subtract(p_open, p_close, target, ref, prefix_weight: float = 10.0):
	"""Cheapest digits with closing - opening = target. Returns (cost, opening, closing, used_ref)."""
	n = len(target)
	prefix = max(0, n - 6)  # leading digits that a meter keeps for weeks (they change every million litres)

	def prior(i, d):
		return prefix_weight if ref and i < prefix and d != int(ref[i]) else 0.0

	states = {0: (0.0, "", "")}  # borrow -> (cost, opening digits, closing digits)
	for i in reversed(range(n)):
		nxt = {}
		for borrow, (cost, o_s, c_s) in states.items():
			for o in range(10):
				co = cost + _cost(p_open[i], o) + prior(i, o)
				for c in range(10):
					diff = c - o - borrow
					if diff % 10 != target[i]:
						continue
					nb = 1 if diff < 0 else 0
					total = co + _cost(p_close[i], c) + prior(i, c)
					if nb not in nxt or total < nxt[nb][0]:
						nxt[nb] = (total, str(o) + o_s, str(c) + c_s)
		states = nxt
	if 0 not in states:
		return None
	cost, o_s, c_s = states[0]
	used_ref = bool(ref) and any(
		o_s[i] != _top(p_open[i]) or c_s[i] != _top(p_close[i]) for i in range(prefix)
	)
	return cost, o_s, c_s, used_ref


def _top(row) -> str:
	return str(max(range(10), key=lambda d: row[d]))


def refine_readings(result: "ScanResult", reference: str | None = None) -> None:
	"""Replace the readings with the most likely pair that adds up to the total.

	Run by normalise() without a reference, and again by the form once it
	knows the bowser/tank and can look up that meter's last reading.
	"""
	sheet = result.sheet
	row = (sheet.get("rows") or [{}])[0] or {}
	total = parse_number(row.get("total_litres"))
	readings = (sheet.get("probs") or {}).get("readings")
	if total is None or not readings:
		return
	solved = solve_readings(readings, total, reference)
	if not solved or solved["cost"] > POOR_FIT:
		return
	open_f, close_f = result.fields["open_reading_ltrs"], result.fields["close_reading_ltrs"]
	new_open, new_close = float(solved["opening"]), float(solved["closing"])
	changed = new_open != parse_number(row.get("opening")) or new_close != parse_number(row.get("closing"))
	if new_open == open_f.value and new_close == close_f.value and not changed:
		return

	# Replace whatever the simpler cross-check said about these readings.
	result.notes[:] = [n for n in result.notes if "reading" not in n.lower()]
	result.warnings[:] = [w for w in result.warnings if "reading" not in w.lower()]
	for f, new, key in ((open_f, new_open, "opening"), (close_f, new_close, "closing")):
		as_read = parse_number(row.get(key))
		unclear = f"rows[0].{key}" in (sheet.get("unclear") or [])
		f.value = new
		f.status = "ok" if new == as_read and not unclear else "check"  # changed or shaky: check it
	if changed:
		result.notes.append(
			f"Readings adjusted so closing - opening = {_fmt(solved['total'])} L, the sheet's total"
			f" (read as {row.get('opening')} / {row.get('closing')})."
		)
	if solved["used_reference"]:
		result.notes.append(f"Leading digits taken from this meter's last reading ({reference}).")


# ---------------------------------------------------------------------------
# Matching handwriting to records
# ---------------------------------------------------------------------------

# Characters that handwriting confuses with digits.
_LOOKALIKES = str.maketrans({"O": "0", "U": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


@dataclass
class Match:
	name: str | None
	method: str  # exact | lookalike | fit | suffix | short_suffix | history | initials | contains | fuzzy | ambiguous | none
	candidates: list[str] = field(default_factory=list)
	sure: bool | None = None  # set by methods with their own measure of confidence

	@property
	def confident(self) -> bool:
		if self.sure is not None:
			return self.sure
		return self.method in ("exact", "lookalike", "suffix", "history")


def fleet_number(label) -> str:
	"""The number part of a fleet number: 'IS0127' -> '127', 'M15 M TANK' -> '15'."""
	groups = re.findall(r"\d+", str(label or ""))
	return groups[-1].lstrip("0") if groups else ""


def fit_record(probs: dict | None, records: dict[str, list[str]]) -> Match:
	"""Pick the record whose number best fits the handwritten digits.

	records: {number: [record names with that number]}.
	"""
	if not probs or not records:
		return Match(None, "none")
	choice = choose(probs["p"], [n for n in records if len(n) >= 2], align="right")
	if not choice:
		return Match(None, "none")
	names = records[choice.value]
	if len(names) > 1:
		return Match(None, "ambiguous", names[:5])
	return Match(names[0], "fit", sure=choice.status == "ok")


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
