"""Bell Data Health: how healthy the Bell IoT (Fleetm@tic) data is, and how it compares with the paper records.

Read-only. Bell data is pulled by the Engineering app (API Bell Settings):
  * Bell Operating Hours Reading      cumulative hour meter at each shift boundary (SAST)
  * Bell Results                      fleet snapshots: load count, idle hours, hour meter (UTC)
  * Bell Equipment Fuel Consumption   fuel used in the 24 h before measurement_timestamp (SAST)

get_report_data() gathers paper records and Bell data as plain dicts; the rules
in "Health rules" below use no Frappe calls, so they're unit tested without a site
(tests/bell_data_health/).

Vocabulary
----------
* reading      - one Bell measurement of cumulative counters (any subset of
  operating_hours, idle_hours, load_count) at its own Bell timestamp. The
  Engineering app pulls the hour meter at every shift boundary.
* shift unit   - one machine on one shift (asset, date, shift, start, end).
* IoT value for a shift = counter(shift end) - counter(shift start), where the
  counter at a moment is linearly interpolated between the readings either side.
* confidence   - how well readings pin down the counter at each boundary:
    exact      a reading at the boundary, or bracketing readings <= exact_span_h apart
               or one within near_exact_h of it
    estimated  a reading within near_h, or bracketing readings <= estimate_span_h apart
    poor       otherwise (not used for shift-level agreement)
    none       no reading on one side of a boundary
* diesel       - Bell reports fuel used in the 24 h before a measurement; those
  windows are summed without overlap and compared with diesel issued on the
  same operational days.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import add_days, date_diff, flt, get_datetime, getdate, now_datetime

ROLES = ("System Manager", "Production Manager", "Production User", "Engineering Manager", "Engineering User", "Auditor")


@frappe.whitelist()
def get_report(location, from_date, to_date):
	frappe.only_for(ROLES)
	return get_report_data(location, from_date, to_date)


# ---------------------------------------------------------------------------
# Gathering paper records and Bell data
# ---------------------------------------------------------------------------

SAST = ZoneInfo("Africa/Johannesburg")
UTC = ZoneInfo("UTC")
BELL_SETTINGS = "API Bell Settings"
DOWN_KEYWORDS = ("breakdown", "down", "repair", "workshop", "unavailable", "not available")
SHIFTS = {"2x12Hour": ("Day", "Night"), "3x8Hour": ("Morning", "Afternoon", "Night")}
FALLBACK_HOURS = {("3x8Hour", "Morning"): (6, 14), ("3x8Hour", "Afternoon"): (14, 22), ("3x8Hour", "Night"): (22, 30),
                  ("2x12Hour", "Day"): (6, 18), ("2x12Hour", "Night"): (18, 30)}
MAX_DAYS = 93
_GALLON = 3.785411784


def _local(value, naive_tz=SAST):
	"""Stored Bell timestamp -> naive SAST, matching Engineering's machine_iot_bell.local_datetime."""
	if not value:
		return None
	stamp = value if isinstance(value, datetime) else get_datetime(value)
	if stamp.tzinfo is None:
		stamp = stamp.replace(tzinfo=naive_tz)
	return stamp.astimezone(SAST).replace(tzinfo=None)


def _as_time(value):
	if isinstance(value, time):
		return value
	if isinstance(value, timedelta):
		seconds = int(value.total_seconds()) % 86400
		return time(seconds // 3600, seconds % 3600 // 60, seconds % 60)
	try:
		return time.fromisoformat(str(value).zfill(8))
	except (TypeError, ValueError):
		return None


def _litres(value, units):
	try:
		from engineering.controllers.bell_fuel_history import litres
		return litres(value, units)
	except Exception:
		number = flt(value)
		return number * _GALLON if str(units or "").lower().startswith("gal") else number


def _settings_config():
	"""Bell Data Health Settings override the engine defaults; blank keeps the default."""
	settings = frappe.get_single("Bell Data Health Settings")
	cfg = {}
	for key in DEFAULTS:
		value = settings.get(key)
		if value is None or value == "" or (flt(value) == 0 and not key.endswith("_tol_abs")):
			continue
		cfg[key] = flt(value)
	return settings, cfg


def _down_statuses(settings):
	statuses = frappe.get_all("Pre-Use Status", fields=["name", "pre_use_avail_status"])
	labels = {str(s.name): (s.pre_use_avail_status or str(s.name)) for s in statuses}
	configured = [line.strip().lower() for line in (settings.unavailable_statuses or "").splitlines() if line.strip()]
	down = set()
	for name, label in labels.items():
		text = label.lower()
		if configured:
			if name.lower() in configured or text in configured:
				down.add(name)
		elif any(word in text for word in DOWN_KEYWORDS):
			down.add(name)
	return labels, down


def _category(day):
	return "Weekday" if day.weekday() < 5 else "Saturday" if day.weekday() == 5 else "Sunday"


def _shift_windows(location, from_date, to_date, bell_schedule):
	"""Shift windows per day: the site's Bell schedule (what Bell pulls are aligned to),
	else the Monthly Production Planning shift system with standard times."""
	plans = frappe.get_all("Monthly Production Planning",
		filters={"location": location, "prod_month_start_date": ["<=", to_date],
		         "prod_month_end_date": [">=", from_date]},
		fields=["prod_month_start_date", "prod_month_end_date", "shift_system"], order_by="modified desc")

	def system_for(day):
		for plan in plans:
			if getdate(plan.prod_month_start_date) <= day <= getdate(plan.prod_month_end_date):
				return plan.shift_system or "2x12Hour"
		return "2x12Hour"

	now = now_datetime()
	windows, day = [], getdate(from_date)
	while day <= getdate(to_date):
		rows = [r for r in bell_schedule if r["day_of_week"] == _category(day)]
		if rows:
			for row in rows:
				start = datetime.combine(day, row["shift_start"])
				end = datetime.combine(day, row["shift_end"])
				if end <= start:
					end += timedelta(days=1)
				windows.append((day, row["shift"], start, end))
		else:
			system = system_for(day)
			for shift in SHIFTS.get(system, SHIFTS["2x12Hour"]):
				first, last = FALLBACK_HOURS[(system, shift)]
				base = datetime.combine(day, time())
				windows.append((day, shift, base + timedelta(hours=first), base + timedelta(hours=last)))
		day = add_days(day, 1)
	return [w for w in windows if w[2] < now]


def _bell_config(location):
	if not frappe.db.exists("DocType", BELL_SETTINGS):
		return None
	bell = frappe.get_single(BELL_SETTINGS)
	schedule = []
	for row in bell.get("operating_hours_schedule") or []:
		start, end = _as_time(row.shift_start), _as_time(row.shift_end)
		if row.enabled and row.site == location and start and end and row.shift in ("Day", "Night"):
			schedule.append({"day_of_week": row.day_of_week, "shift": row.shift, "shift_start": start, "shift_end": end})
	mappings = [r for r in bell.get("machine_mappings") or []]
	return {
		"doc": bell, "schedule": schedule,
		"mapped": {r.asset: r for r in mappings if r.asset},
		"unmapped": [r.equipment_id or r.pin or r.serial_number for r in mappings if not r.asset],
		"setup": {
			"bell_installed": True,
			"enabled": bool(bell.enabled),
			"schedule_enabled": bool(bell.get("operating_hours_schedule_enabled")),
			"site_schedule_rows": len(schedule),
			"fuel_enabled": bool(bell.get("fuel_consumption_enabled")),
			"last_sync": bell.get("last_operating_hours_sync") or bell.get("last_sync_timestamp"),
			"last_sync_status": bell.get("last_operating_hours_status") or bell.get("last_sync_status"),
			"last_sync_message": bell.get("last_operating_hours_message") or bell.get("last_sync_message"),
			"bell_machines": len(mappings),
		},
	}


def get_report_data(location, from_date, to_date):
	from_date, to_date = getdate(from_date), getdate(to_date)
	if to_date < from_date:
		frappe.throw("The end date is before the start date.")
	if date_diff(to_date, from_date) + 1 > MAX_DAYS:
		frappe.throw(f"Choose at most {MAX_DAYS} days.")

	settings, cfg = _settings_config()
	period_start = get_datetime(f"{from_date} 06:00:00")
	period_end = get_datetime(f"{add_days(to_date, 1)} 06:00:00")
	pad_start, pad_end = period_start - timedelta(days=2), period_end + timedelta(days=2)
	bell = _bell_config(location)
	base = {"location": location, "from_date": from_date, "to_date": to_date,
	        "setup": {**((bell or {}).get("setup") or {"bell_installed": False}),
	                  "unmapped_machines": (bell or {}).get("unmapped", [])}}
	if not bell or not bell["mapped"]:
		return {**base, "empty": True}

	# --- Pre-Use Hours (paper engine hours + availability) -----------------
	sheets = frappe.get_all("Pre-Use Hours",
		filters={"location": location, "shift_date": ["between", [from_date, to_date]], "docstatus": ["<", 2]},
		fields=["name", "shift_date", "shift"])
	sheet_key = {s.name: (getdate(s.shift_date), s.shift) for s in sheets}
	site_worked = set(sheet_key.values())
	paper_rows = {}
	if sheets:
		for row in frappe.get_all("Pre-use Assets",
				filters={"parenttype": "Pre-Use Hours", "parent": ["in", list(sheet_key)]},
				fields=["parent", "asset_name", "eng_hrs_start", "eng_hrs_end", "pre_use_avail_status"],
				order_by="idx asc"):
			paper_rows.setdefault((row.asset_name, *sheet_key[row.parent]), row)

	# --- which Bell machines belong in this site's report -------------------
	mapped = list(bell["mapped"])
	at_site = set(frappe.get_all("Asset", filters={"name": ["in", mapped], "location": location}, pluck="name"))
	at_site |= {key[0] for key in paper_rows if key[0] in bell["mapped"]}
	at_site |= set(frappe.get_all("Bell Operating Hours Reading", filters={
		"asset": ["in", mapped], "site": location, "shift_date": ["between", [from_date, to_date]]}, pluck="asset"))
	if not at_site:
		return {**base, "empty": True}
	assets = sorted(at_site)
	info = {a.name: a for a in frappe.get_all("Asset", filters={"name": ["in", assets]},
	                                            fields=["name", "asset_name", "item_name"])}
	machines = sorted(({"asset": a, "plant_no": (info.get(a) or {}).get("asset_name") or a,
	                    "model": bell["mapped"][a].model or (info.get(a) or {}).get("item_name")} for a in assets),
	                  key=lambda m: m["plant_no"])
	status_labels, down = _down_statuses(settings)
	windows = _shift_windows(location, from_date, to_date, bell["schedule"])

	# --- Hourly Production loads, placed by hour slot ------------------------
	hp_docs = frappe.get_all("Hourly Production",
		filters={"location": location, "prod_date": ["between", [from_date, add_days(to_date, 1)]], "docstatus": ["<", 2]},
		fields=["name", "prod_date", "shift", "hour_slot"])
	hour_of = {}
	for doc in hp_docs:
		try:
			hour = int(str(doc.hour_slot)[:2])
		except ValueError:
			continue
		moment = get_datetime(f"{doc.prod_date} {hour:02d}:30:00")
		if doc.shift == "Night" and hour < 12:
			moment += timedelta(days=1)
		hour_of[doc.name] = moment
	loads_by_hour = defaultdict(float)
	if hour_of:
		for row in frappe.get_all("Truck Loads",
				filters={"parenttype": "Hourly Production", "parent": ["in", list(hour_of)],
				         "asset_name_truck": ["in", assets]},
				fields=["parent", "asset_name_truck", "loads"]):
			loads_by_hour[(row.asset_name_truck, hour_of[row.parent])] += flt(row.loads)
	hour_moments = sorted(set(hour_of.values()))

	def loads_in(asset, start, end):
		moments = [m for m in hour_moments if start <= m < end]
		return bool(moments), sum(loads_by_hour.get((asset, m), 0) for m in moments)

	# --- shift units ------------------------------------------------------------
	units = []
	for machine in machines:
		asset = machine["asset"]
		for day, shift, start, end in windows:
			row = paper_rows.get((asset, day, shift))
			status = str(row.pre_use_avail_status) if row and row.pre_use_avail_status else None
			recorded_loads, loads = loads_in(asset, start, end)
			units.append({
				"asset": asset, "date": day, "shift": shift, "start": start, "end": end,
				"shift_hours": (end - start).total_seconds() / 3600,
				"site_worked": (day, shift) in site_worked, "recorded": row is not None,
				"eng_start": flt(row.eng_hrs_start) if row else None,
				"eng_end": flt(row.eng_hrs_end) if row else None,
				"status": status_labels.get(status, status) if status else None,
				"unavailable": status in down if status else False,
				"loads": loads, "loads_recorded": recorded_loads,
			})

	# --- Diesel issued (Daily Diesel Sheet) -----------------------------------
	diesel_rows = []
	diesel_sheets = frappe.get_all("Daily Diesel Sheet",
		filters={"location": location, "daily_sheet_date": ["between", [from_date, to_date]], "docstatus": ["<", 2]},
		fields=["name", "daily_sheet_date"])
	sheet_date = {s.name: getdate(s.daily_sheet_date) for s in diesel_sheets}
	if sheet_date:
		for row in frappe.get_all("Daily Diesel Entries",
				filters={"parenttype": "Daily Diesel Sheet", "parent": ["in", list(sheet_date)], "asset_name": ["in", assets]},
				fields=["parent", "asset_name", "litres_issued"]):
			diesel_rows.append({"asset": row.asset_name, "date": sheet_date[row.parent], "litres": flt(row.litres_issued)})

	# --- Bell hour meter at shift boundaries ------------------------------------
	readings = defaultdict(dict)  # asset -> {(time, field): value}
	failed = defaultdict(list)
	for r in frappe.get_all("Bell Operating Hours Reading",
			filters={"asset": ["in", assets]},
			or_filters={"shift_end": ["between", [pad_start, pad_end]],
			            "source_measurement_timestamp": ["between", [pad_start, pad_end]]},
			fields=["asset", "operating_hours", "source_measurement_timestamp", "shift_end", "import_status",
			        "import_failed", "import_error", "duplicate_of", "measurement_conflict", "superseded_by"]):
		if r.duplicate_of or r.measurement_conflict or r.superseded_by:
			continue
		measured = _local(r.source_measurement_timestamp)
		if r.import_status == "Success" and not r.import_failed and measured and r.operating_hours is not None:
			readings[r.asset][(measured, "operating_hours")] = flt(r.operating_hours)
		elif r.import_status in ("Failed", "No Hours") or r.import_failed:
			failed[r.asset].append({"time": _local(r.shift_end), "error": r.import_error})

	# --- Bell fleet snapshots: loads, idle hours and extra hour-meter points ----
	for r in frappe.get_all("Bell Results",
			filters={"asset": ["in", assets], "fleet_snapshot_timestamp": ["between", [pad_start, pad_end]]},
			fields=["asset", "operating_hours", "operating_hours_timestamp", "idle_hours", "idle_hours_timestamp",
			        "load_count", "load_count_timestamp"]):
		for field in ("operating_hours", "idle_hours", "load_count"):
			stamp = _local(r.get(f"{field}_timestamp"), UTC)
			if stamp and r.get(field) is not None:
				readings[r.asset].setdefault((stamp, field), flt(r.get(field)))

	readings_by_asset = {}
	for asset, values in readings.items():
		by_time = defaultdict(dict)
		for (stamp, field), value in values.items():
			by_time[stamp][field] = value
		readings_by_asset[asset] = [{"reading_time": t, **fields} for t, fields in sorted(by_time.items())]
	for asset, items in failed.items():
		have = {r["reading_time"] for r in readings_by_asset.get(asset, []) if "operating_hours" in r}
		failed[asset] = [f for f in items if f["time"] and f["time"] not in have]

	# --- Bell fuel used, 24 h windows -------------------------------------------
	fuel_windows = defaultdict(dict)
	for r in frappe.get_all("Bell Equipment Fuel Consumption",
			filters={"asset": ["in", assets], "import_status": "Success", "superseded_by": ["is", "not set"],
			         "measurement_timestamp": ["between", [period_start, period_end + timedelta(days=1)]]},
			fields=["asset", "fuel_consumed", "fuel_units", "measurement_timestamp", "record_type", "import_failed"]):
		if r.record_type == "Retrieval Attempt" or r.import_failed or r.fuel_consumed is None:
			continue
		end = _local(r.measurement_timestamp)
		litres = _litres(r.fuel_consumed, r.fuel_units)
		previous = fuel_windows[r.asset].get(end)
		fuel_windows[r.asset][end] = litres if previous is None or abs(previous - litres) < 0.5 else None
	fuel_windows_by_asset = {a: [{"end": e, "litres": v} for e, v in ends.items() if v is not None]
	                         for a, ends in fuel_windows.items()}

	report = build_report(
		machines=machines, shift_units=units, readings_by_asset=readings_by_asset,
		diesel_rows=diesel_rows, period_start=period_start,
		period_end=min(period_end, max(now_datetime(), period_start)), now=now_datetime(), config=cfg,
		fuel_windows_by_asset=fuel_windows_by_asset, failed_pulls_by_asset=dict(failed))
	return {**base, **report, "empty": False}


# ---------------------------------------------------------------------------
# Health rules (no Frappe calls)
# ---------------------------------------------------------------------------

DEFAULTS = {
	"hours_tol_pct": 10.0, "hours_tol_abs": 0.5,
	"loads_tol_pct": 10.0, "loads_tol_abs": 2.0,
	"diesel_tol_pct": 15.0, "diesel_tol_abs": 50.0,
	"meter_drift_tol": 1.0,          # hours between paper meter and Bell meter
	"continuity_tol": 0.5,           # start meter vs previous shift's end meter
	"min_running_hours": 0.5,        # engine hours that count as "the machine ran"
	"stale_after_hours": 26.0,
	"max_loads_ph": 30.0,
	"exact_span_h": 2.0,
	"estimate_span_h": 8.0,
	"near_exact_h": 0.25,
	"near_h": 1.5,
	"boundary_match_min": 1.0,       # a pull within this many minutes counts as "at" the boundary
}

COUNTERS = ("operating_hours", "idle_hours", "load_count")
SEVERITY_ORDER = {"critical": 0, "serious": 1, "warning": 2}
_CONFIDENCE_RANK = {"exact": 0, "estimated": 1, "poor": 2, "none": 3}


def _hours(delta: timedelta) -> float:
	return delta.total_seconds() / 3600.0


def _pct(part, whole):
	return round(100.0 * part / whole, 1) if whole else None


def _r(value, digits=1):
	return None if value is None else round(value, digits)


# ---------------------------------------------------------------------------
# Counter interpolation
# ---------------------------------------------------------------------------

def counter_at(readings: list[dict], field: str, moment: datetime, cfg: dict):
	"""Return (value, confidence) for a cumulative counter at `moment`."""
	before = after = None
	for reading in readings:  # readings are sorted by reading_time
		if reading.get(field) is None:
			continue
		ts = reading["reading_time"]
		if ts <= moment:
			before = reading
		if ts >= moment:
			after = reading
			break
	if before is None or after is None:
		# One-sided: accept a reading close enough to the moment that little
		# work can have happened in between (the latest shift has nothing after).
		only = before or after
		if only is None:
			return None, "none"
		distance = abs(_hours(moment - only["reading_time"]))
		if distance <= cfg["near_exact_h"]:
			return float(only[field]), "exact"
		if distance <= cfg["near_h"]:
			return float(only[field]), "estimated"
		return None, "none"
	if before is after:
		return float(before[field]), "exact"
	span = _hours(after["reading_time"] - before["reading_time"])
	fraction = _hours(moment - before["reading_time"]) / span if span else 0.0
	value = before[field] + (after[field] - before[field]) * fraction
	nearest = min(_hours(moment - before["reading_time"]), _hours(after["reading_time"] - moment))
	if span <= cfg["exact_span_h"] or nearest <= cfg["near_exact_h"]:
		confidence = "exact"
	elif span <= cfg["estimate_span_h"] or nearest <= cfg["near_h"]:
		confidence = "estimated"
	else:
		confidence = "poor"
	return float(value), confidence


def counter_delta(readings, field, start, end, cfg, previous_end=None):
	"""Counter change over start..end.

	previous_end: end of the machine's previous scheduled shift. When the start
	has no nearby reading (Bell pulls only at shift ends, so a shift that starts
	after an off-shift gap has none), the previous shift's end reading stands in
	for it, as long as no other reading falls in the gap. That is "estimated":
	work done off-shift in the gap would be credited to this shift.
	"""
	a, conf_a = counter_at(readings, field, start, cfg)
	if conf_a not in ("exact", "estimated") and previous_end and previous_end < start:
		prior, conf_prior = counter_at(readings, field, previous_end, cfg)
		between = [r for r in readings if r.get(field) is not None and previous_end < r["reading_time"] < start]
		if prior is not None and conf_prior == "exact" and not between:
			a, conf_a = prior, "estimated"
	b, conf_b = counter_at(readings, field, end, cfg)
	confidence = max(conf_a, conf_b, key=_CONFIDENCE_RANK.get)
	if a is None or b is None:
		return None, confidence
	return b - a, confidence


# ---------------------------------------------------------------------------
# IoT health
# ---------------------------------------------------------------------------

def clean_readings(readings):
	"""Drop isolated bad counter values (a glitch, a reset for one message).

	A value is an outlier when its neighbours agree with each other but it
	does not sit between them. Returns (cleaned copies, [(reading, field, value)]).
	"""
	cleaned = [dict(r) for r in readings]
	outliers = []
	for field in COUNTERS:
		idx = [i for i, r in enumerate(cleaned) if r.get(field) is not None]
		for k in range(1, len(idx) - 1):
			prev, cur, nxt = (cleaned[idx[k - 1]][field], cleaned[idx[k]][field], cleaned[idx[k + 1]][field])
			if prev is None or nxt is None or nxt < prev:
				continue
			if cur < prev - 1e-6 or cur > nxt + 1e-6:
				outliers.append((readings[idx[k]], field, cur))
				cleaned[idx[k]][field] = None
	return cleaned, outliers


def iot_health(readings, period_start, period_end, now, cfg, expected_moments=(), failed_pulls=()):
	"""Coverage, validity and freshness of one machine's Bell readings.

	Coverage: of the shift-end moments in the period that have passed, how many
	have an hour-meter reading at that moment. Validity: each counter's series
	checked on its own (they arrive with different timestamps).
	"""
	issues = []
	cleaned, outliers = clean_readings(readings)
	period_outliers = [o for o in outliers if period_start <= o[0]["reading_time"] < period_end]
	for reading, field, value in period_outliers:
		issues.append({"severity": "warning", "measure": "IoT validity", "time": reading["reading_time"],
		               "message": f"Ignored a bad {field.replace('_', ' ')} value ({value:g}) at "
		                          f"{reading['reading_time']:%d %b %H:%M}"})

	hours_series = [r for r in cleaned if r.get("operating_hours") is not None]
	cutoff = min(now, period_end)
	expected = sorted({m for m in expected_moments if period_start < m <= cutoff})
	tolerance = timedelta(minutes=cfg["boundary_match_min"])
	stamps = [r["reading_time"] for r in hours_series]
	received = [m for m in expected if any(abs(ts - m) <= tolerance for ts in stamps)]
	coverage = len(received) / len(expected) if expected else None

	pairs = valid_pairs = 0
	longest_gap = 0.0
	for field in COUNTERS:
		series = [r for r in cleaned if r.get(field) is not None and r["reading_time"] < period_end]
		for prev, cur in zip(series, series[1:]):
			if cur["reading_time"] < period_start:
				continue
			elapsed = _hours(cur["reading_time"] - prev["reading_time"])
			if field == "operating_hours":
				longest_gap = max(longest_gap, elapsed)
			pairs += 1
			problems = _pair_problems(field, prev[field], cur[field], elapsed, cfg)
			for problem in problems:
				issues.append({"severity": "serious", "measure": "IoT validity",
				               "time": cur["reading_time"], "message": problem})
			valid_pairs += not problems
	pairs += len(period_outliers)  # each ignored value counts as an invalid reading
	in_period = [r for r in readings if period_start <= r["reading_time"] < period_end]
	validity = valid_pairs / pairs if pairs else (1.0 if in_period else 0.0)

	last = max((r["reading_time"] for r in readings), default=None)
	age = _hours(now - last) if last else None
	fresh = age is not None and age <= cfg["stale_after_hours"]

	if not in_period:
		issues.append({"severity": "critical", "measure": "IoT coverage", "time": None,
		               "message": "No Bell readings received in this period"})
	elif coverage is not None and coverage < 0.9:
		issues.append({"severity": "serious", "measure": "IoT coverage", "time": None,
		               "message": f"Bell hour meter pulled at {len(received)} of {len(expected)} shift ends"})
	if longest_gap > 26:
		issues.append({"severity": "warning", "measure": "IoT coverage", "time": None,
		               "message": f"No Bell hour-meter reading for {longest_gap:.0f} h at one point"})
	if last and not fresh:
		issues.append({"severity": "serious", "measure": "IoT freshness", "time": last,
		               "message": f"Last Bell reading is {age:.0f} h old"})
	failed_in_period = [f for f in failed_pulls if f.get("time") and period_start <= f["time"] < period_end]
	for failure in failed_in_period[:20]:
		issues.append({"severity": "warning", "measure": "IoT coverage", "time": failure["time"],
		               "message": f"Bell pull failed for {failure['time']:%d %b %H:%M}: {failure.get('error') or 'no reason given'}"})

	cov_for_score = coverage if coverage is not None else (1.0 if in_period else 0.0)
	score = 100.0 * (0.5 * cov_for_score + 0.4 * validity + 0.1 * (1.0 if fresh else 0.0))
	return {
		"readings": len(received), "expected_readings": len(expected), "failed_pulls": len(failed_in_period),
		"coverage_pct": _r(coverage * 100) if coverage is not None else None, "validity_pct": _r(validity * 100),
		"pairs": pairs, "valid_pairs": valid_pairs,
		"last_reading": last, "age_hours": _r(age), "fresh": fresh,
		"longest_gap_hours": _r(longest_gap), "score": _r(score),
	}, issues


def _pair_problems(field, a, b, elapsed, cfg):
	label = field.replace("_", " ")
	if b < a - 1e-6:
		return [f"Bell {label} went backwards ({a:g} → {b:g})"]
	delta = b - a
	if field in ("operating_hours", "idle_hours") and elapsed >= 0 and delta > elapsed + 0.25:
		return [f"Bell {label} advanced {delta:.1f} h in {elapsed:.1f} h of clock time"]
	if field == "load_count" and elapsed > 0 and delta / elapsed > cfg["max_loads_ph"]:
		return [f"{delta:.0f} Bell loads in {elapsed:.1f} h is implausible"]
	return []


def fuel_by_day(windows, period_start, period_end):
	"""Non-overlapping 24 h fuel windows inside the period -> {operational date: litres}.

	A window ending at E covers E-24h..E; it is credited to the operational day
	(06:00-06:00) holding most of it.
	"""
	slack = timedelta(hours=1)
	usable = sorted((w for w in windows if w["end"] - timedelta(hours=24) >= period_start - slack
	                 and w["end"] <= period_end + slack and w.get("litres") is not None),
	                key=lambda w: w["end"])
	days, last_end = {}, None
	for window in usable:
		if last_end and window["end"] < last_end + timedelta(hours=23):
			continue  # overlaps a window already counted
		day = (window["end"] - timedelta(hours=18)).date()
		days[day] = days.get(day, 0.0) + window["litres"]
		last_end = window["end"]
	return days


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------

def _within(paper, iot, tol_pct, tol_abs):
	diff = paper - iot
	if abs(diff) <= tol_abs:
		return True
	base = max(abs(iot), abs(paper))
	return base > 0 and abs(diff) / base * 100 <= tol_pct


def _diff_pct(paper, iot):
	if paper is None or iot is None:
		return None
	base = abs(iot) if iot else abs(paper)
	return _r((paper - iot) / base * 100) if base else 0.0


def build_report(*, machines, shift_units, readings_by_asset, diesel_rows,
                 period_start, period_end, now, config=None, fuel_windows_by_asset=None,
                 failed_pulls_by_asset=None):
	"""Assemble the full health report.

	machines: [{asset, plant_no, model}]
	shift_units: [{asset, date, shift, start, end, shift_hours, site_worked,
	    recorded, eng_start, eng_end, working_hours, status, unavailable,
	    loads, loads_recorded}]  - one per machine per shift instance in the period
	readings_by_asset: {asset: [reading dicts sorted by reading_time]}
	diesel_rows: [{asset, date, litres}]  - diesel issued (paper)
	fuel_windows_by_asset: {asset: [{end, litres}]}  - Bell fuel used in the 24 h before `end`
	failed_pulls_by_asset: {asset: [{time, error}]}
	"""
	fuel_windows_by_asset = fuel_windows_by_asset or {}
	failed_pulls_by_asset = failed_pulls_by_asset or {}
	cfg = {**DEFAULTS, **(config or {})}
	issues = []
	units_by_asset = defaultdict(list)
	for unit in sorted(shift_units, key=lambda u: (u["asset"], u["start"])):
		units_by_asset[unit["asset"]].append(unit)
	diesel_by_asset = defaultdict(float)
	diesel_by_asset_day = defaultdict(float)
	for row in diesel_rows:
		diesel_by_asset[row["asset"]] += row["litres"] or 0
		diesel_by_asset_day[(row["asset"], row["date"])] += row["litres"] or 0

	measures = {name: {"compared": 0, "within": 0, "paper_total": 0.0, "iot_total": 0.0}
	            for name in ("hours", "loads", "availability")}
	machine_rows = []
	daily = defaultdict(lambda: defaultdict(float))
	confidence_counts = defaultdict(int)
	pooled = defaultdict(float)

	for machine in machines:
		asset = machine["asset"]
		label = machine.get("plant_no") or asset
		raw_readings = readings_by_asset.get(asset, [])
		readings, _ = clean_readings(raw_readings)  # comparisons use the cleaned series
		units = units_by_asset.get(asset, [])

		iot, iot_issues = iot_health(raw_readings, period_start, period_end, now, cfg,
		                             expected_moments=[u["end"] for u in units],
		                             failed_pulls=failed_pulls_by_asset.get(asset, []))
		for issue in iot_issues:
			issues.append({**issue, "asset": asset, "machine": label, "date": None, "shift": None})
		pooled["iot_readings"] += iot["readings"]
		pooled["iot_expected"] += iot["expected_readings"]
		pooled["iot_pairs"] += iot["pairs"]
		pooled["iot_valid_pairs"] += iot["valid_pairs"]
		pooled["iot_fresh"] += 1 if iot["fresh"] else 0

		paper = {"expected": 0, "recorded": 0, "checked": 0, "valid": 0}
		hours = {"compared": 0, "within": 0, "paper": 0.0, "iot": 0.0}
		loads = {"compared": 0, "within": 0, "paper": 0.0, "iot": 0.0}
		avail = {"compared": 0, "agree": 0}
		drifts = []
		previous_recorded = None

		previous_end = None
		for unit in units:
			ctx = {"asset": asset, "machine": label, "date": unit["date"], "shift": unit["shift"]}
			iot_h, conf = counter_delta(readings, "operating_hours", unit["start"], unit["end"], cfg, previous_end)
			confidence_counts[conf] += 1
			usable = conf in ("exact", "estimated") and iot_h is not None
			ran = usable and iot_h >= cfg["min_running_hours"]
			day = daily[unit["date"]]
			day["units"] += 1
			if usable:
				day["iot_units"] += 1

			# --- paper completeness / validity -----------------------------
			expected = unit["site_worked"] or ran
			has_meters = unit["recorded"] and bool(unit["eng_start"]) and bool(unit["eng_end"])
			if expected:
				paper["expected"] += 1
				day["paper_expected"] += 1
				if has_meters:
					paper["recorded"] += 1
					day["paper_recorded"] += 1
				elif not unit["site_worked"]:
					issues.append({**ctx, "severity": "critical", "measure": "Paper completeness", "time": unit["start"],
					               "message": f"Engine ran {iot_h:.1f} h but the site has no Pre-Use Hours sheet for this shift"})
				elif not unit["recorded"]:
					sev = "critical" if ran else "serious"
					extra = f" although the engine ran {iot_h:.1f} h" if ran else ""
					issues.append({**ctx, "severity": sev, "measure": "Paper completeness", "time": unit["start"],
					               "message": f"Machine missing from the Pre-Use Hours sheet{extra}"})
				else:
					issues.append({**ctx, "severity": "serious", "measure": "Paper completeness", "time": unit["start"],
					               "message": "Engine hours start or end not captured"})

			if expected and not has_meters:
				previous_recorded = None  # the gap is already reported; don't blame the next shift for it
			if has_meters:
				paper["checked"] += 1
				problems = []
				worked = unit["eng_end"] - unit["eng_start"]
				if worked < 0:
					problems.append(f"Negative working hours ({worked:.1f})")
				elif worked > unit["shift_hours"] + 0.1:
					problems.append(f"{worked:.1f} working hours in a {unit['shift_hours']:g} h shift")
				if previous_recorded and abs(unit["eng_start"] - previous_recorded["eng_end"]) > cfg["continuity_tol"]:
					problems.append(
						f"Start meter {unit['eng_start']:g} does not follow the previous shift's end {previous_recorded['eng_end']:g}")
				for problem in problems:
					issues.append({**ctx, "severity": "serious", "measure": "Paper validity", "time": unit["start"],
					               "message": problem})
				if not problems:
					paper["valid"] += 1
				previous_recorded = unit

			# --- engine hours agreement ------------------------------------
			if has_meters and usable:
				paper_h = unit["eng_end"] - unit["eng_start"]
				ok = _within(paper_h, iot_h, cfg["hours_tol_pct"], cfg["hours_tol_abs"])
				hours["compared"] += 1
				hours["within"] += ok
				hours["paper"] += paper_h
				hours["iot"] += iot_h
				day["paper_hours"] += paper_h
				day["iot_hours"] += iot_h
				if not ok:
					issues.append({**ctx, "severity": "serious", "measure": "Engine hours", "time": unit["start"],
					               "message": f"Paper {paper_h:.1f} h vs Bell {iot_h:.1f} h ({paper_h - iot_h:+.1f} h)"})
				meter, meter_conf = counter_at(readings, "operating_hours", unit["start"], cfg)
				if meter is not None and meter_conf == "exact":
					drifts.append((unit, unit["eng_start"] - meter))

			# --- loads agreement -------------------------------------------
			iot_l, l_conf = counter_delta(readings, "load_count", unit["start"], unit["end"], cfg, previous_end)
			if unit.get("loads_recorded") and iot_l is not None and l_conf in ("exact", "estimated"):
				paper_l = float(unit.get("loads") or 0)
				ok = _within(paper_l, iot_l, cfg["loads_tol_pct"], cfg["loads_tol_abs"])
				loads["compared"] += 1
				loads["within"] += ok
				loads["paper"] += paper_l
				loads["iot"] += iot_l
				day["paper_loads"] += paper_l
				day["iot_loads"] += iot_l
				if not ok:
					issues.append({**ctx, "severity": "serious", "measure": "Loads", "time": unit["start"],
					               "message": f"Paper {paper_l:.0f} loads vs Bell {iot_l:.0f} loads"})

			# --- availability agreement ------------------------------------
			if unit["recorded"] and unit.get("status") and usable:
				avail["compared"] += 1
				paper_worked = (unit["eng_end"] - unit["eng_start"]) if has_meters else None
				if unit["unavailable"] and ran:
					issues.append({**ctx, "severity": "serious", "measure": "Availability", "time": unit["start"],
					               "message": f"Recorded as '{unit['status']}' but the engine ran {iot_h:.1f} h"})
				elif (not unit["unavailable"] and paper_worked is not None
				      and paper_worked >= cfg["min_running_hours"] and not ran):
					issues.append({**ctx, "severity": "serious", "measure": "Availability", "time": unit["start"],
					               "message": f"Paper shows {paper_worked:.1f} h worked but Bell shows the engine off"})
				else:
					avail["agree"] += 1
			previous_end = unit["end"]

		# --- meter drift: a constant offset is a calibration matter, a
		#     single shift far from that offset is a capture error ---------
		drift_median = median(d for _, d in drifts) if drifts else None
		if drift_median is not None and abs(drift_median) > cfg["meter_drift_tol"]:
			issues.append({"asset": asset, "machine": label, "date": None, "shift": None, "time": None,
			               "severity": "warning", "measure": "Meter drift",
			               "message": f"Paper hour meter runs {drift_median:+.1f} h from the Bell meter on average"})
		for unit, drift in drifts:
			if abs(drift - drift_median) > cfg["meter_drift_tol"]:
				issues.append({"asset": asset, "machine": label, "date": unit["date"], "shift": unit["shift"],
				               "time": unit["start"], "severity": "warning", "measure": "Meter drift",
				               "message": f"Start meter {unit['eng_start']:g} is {drift - drift_median:+.1f} h off the Bell meter"})

		# --- diesel: Bell 24 h fuel windows vs diesel issued on the same days -
		#     (compared over the period: issue days rarely match burn days)
		iot_days = fuel_by_day(fuel_windows_by_asset.get(asset, []), period_start, period_end)
		has_paper = any(a == asset for a, _ in diesel_by_asset_day)
		paper_fuel = sum(diesel_by_asset_day.get((asset, d), 0.0) for d in iot_days) if iot_days else None
		iot_fuel = sum(iot_days.values()) if iot_days else None
		diesel = {"paper": _r(paper_fuel, 0) if has_paper else None, "iot": _r(iot_fuel, 0), "days": len(iot_days),
		          "diff_pct": _diff_pct(paper_fuel, iot_fuel) if has_paper else None, "within": None}
		if iot_days and has_paper:
			diesel["within"] = _within(paper_fuel, iot_fuel, cfg["diesel_tol_pct"], cfg["diesel_tol_abs"])
			if not diesel["within"]:
				issues.append({"asset": asset, "machine": label, "date": None, "shift": None, "time": None,
				               "severity": "serious", "measure": "Diesel",
				               "message": f"Diesel issued {paper_fuel:,.0f} L vs Bell fuel used {iot_fuel:,.0f} L "
				                          f"over {len(iot_days)} day(s)"})
		elif iot_days and iot_fuel > cfg["diesel_tol_abs"]:
			issues.append({"asset": asset, "machine": label, "date": None, "shift": None, "time": None,
			               "severity": "serious", "measure": "Diesel",
			               "message": f"Bell shows {iot_fuel:,.0f} L used but no diesel issues are recorded for this machine"})
		for (a, d), litres in diesel_by_asset_day.items():
			if a == asset:
				daily[d]["paper_diesel"] += litres
		for d, litres in iot_days.items():
			daily[d]["iot_diesel"] += litres

		paper_completeness = paper["recorded"] / paper["expected"] if paper["expected"] else None
		paper_validity = paper["valid"] / paper["checked"] if paper["checked"] else None
		paper_score = None
		if paper_completeness is not None:
			paper_score = 100 * (0.5 * paper_completeness + 0.5 * (paper_validity if paper_validity is not None else 0))
		for key in ("expected", "recorded", "checked", "valid"):
			pooled[f"paper_{key}"] += paper[key]

		for name, bucket, agree_key in (("hours", hours, "within"), ("loads", loads, "within")):
			measures[name]["compared"] += bucket["compared"]
			measures[name]["within"] += bucket[agree_key]
			measures[name]["paper_total"] += bucket["paper"]
			measures[name]["iot_total"] += bucket["iot"]
		measures["availability"]["compared"] += avail["compared"]
		measures["availability"]["within"] += avail["agree"]

		machine_rows.append({
			"asset": asset, "machine": label, "model": machine.get("model"),
			"iot": iot,
			"paper": {"expected": paper["expected"], "recorded": paper["recorded"],
			          "completeness_pct": _r(paper_completeness * 100) if paper_completeness is not None else None,
			          "validity_pct": _r(paper_validity * 100) if paper_validity is not None else None,
			          "score": _r(paper_score)},
			"hours": {"compared": hours["compared"], "agree_pct": _pct(hours["within"], hours["compared"]),
			          "paper": _r(hours["paper"]), "iot": _r(hours["iot"]),
			          "diff_pct": _diff_pct(hours["paper"], hours["iot"]) if hours["compared"] else None,
			          "meter_drift": _r(drift_median)},
			"loads": {"compared": loads["compared"], "agree_pct": _pct(loads["within"], loads["compared"]),
			          "paper": _r(loads["paper"], 0), "iot": _r(loads["iot"], 0),
			          "diff_pct": _diff_pct(loads["paper"], loads["iot"]) if loads["compared"] else None},
			"diesel": diesel,
			"availability": {"compared": avail["compared"], "agree_pct": _pct(avail["agree"], avail["compared"]),
			                 "mismatches": avail["compared"] - avail["agree"]},
		})

	# --- diesel pooled measure --------------------------------------------
	diesel_rows_compared = [m["diesel"] for m in machine_rows if m["diesel"]["within"] is not None]
	measures["diesel"] = {
		"compared": len(diesel_rows_compared),
		"within": sum(1 for d in diesel_rows_compared if d["within"]),
		"paper_total": sum(d["paper"] or 0 for d in diesel_rows_compared),
		"iot_total": sum(d["iot"] or 0 for d in diesel_rows_compared),
		"unit": "machine-period", "days": sum(m["diesel"]["days"] for m in machine_rows if m["diesel"]["within"] is not None),
	}
	for name, m in measures.items():
		m.setdefault("unit", "machine-shift")
		m["agree_pct"] = _pct(m["within"], m["compared"])
		m["paper_total"] = _r(m["paper_total"], 1)
		m["iot_total"] = _r(m["iot_total"], 1)
		m["diff_pct"] = _diff_pct(m["paper_total"], m["iot_total"]) if m["compared"] and name != "availability" else None

	# --- headline scores ---------------------------------------------------
	iot_cov = pooled["iot_readings"] / pooled["iot_expected"] if pooled["iot_expected"] else 0.0
	iot_val = pooled["iot_valid_pairs"] / pooled["iot_pairs"] if pooled["iot_pairs"] else (1.0 if pooled["iot_readings"] else 0.0)
	iot_fresh = pooled["iot_fresh"] / len(machines) if machines else 0.0
	paper_comp = pooled["paper_recorded"] / pooled["paper_expected"] if pooled["paper_expected"] else None
	paper_val = pooled["paper_valid"] / pooled["paper_checked"] if pooled["paper_checked"] else None
	agree_values = [m["agree_pct"] for m in measures.values() if m["agree_pct"] is not None]

	total_units = sum(confidence_counts.values())
	shift_level_ok = total_units and (confidence_counts["exact"] + confidence_counts["estimated"]) / total_units >= 0.5

	summary = {
		"machines": len(machines),
		"shift_units": total_units,
		"iot_score": _r(100 * (0.5 * iot_cov + 0.4 * iot_val + 0.1 * iot_fresh)) if machines else None,
		"iot_coverage_pct": _r(iot_cov * 100), "iot_validity_pct": _r(iot_val * 100),
		"iot_fresh_machines": int(pooled["iot_fresh"]),
		"paper_score": _r(100 * (0.5 * paper_comp + 0.5 * (paper_val or 0))) if paper_comp is not None else None,
		"paper_completeness_pct": _r(paper_comp * 100) if paper_comp is not None else None,
		"paper_validity_pct": _r(paper_val * 100) if paper_val is not None else None,
		"agreement_score": _r(sum(agree_values) / len(agree_values)) if agree_values else None,
		"confidence": {k: confidence_counts[k] for k in ("exact", "estimated", "poor", "none")},
		"shift_level_ok": bool(shift_level_ok),
	}

	issues.sort(key=lambda i: (SEVERITY_ORDER[i["severity"]], str(i.get("date") or ""), i.get("machine") or ""))
	issue_counts = {sev: sum(1 for i in issues if i["severity"] == sev) for sev in SEVERITY_ORDER}

	daily_rows = []
	for day in sorted(daily):
		d = daily[day]
		daily_rows.append({
			"date": day,
			"iot_coverage_pct": _pct(d["iot_units"], d["units"]),
			"paper_completeness_pct": _pct(d["paper_recorded"], d["paper_expected"]),
			"paper_hours": _r(d["paper_hours"]), "iot_hours": _r(d["iot_hours"]),
			"paper_loads": _r(d["paper_loads"], 0), "iot_loads": _r(d["iot_loads"], 0),
			"paper_diesel": _r(d["paper_diesel"], 0), "iot_diesel": _r(d["iot_diesel"], 0),
		})

	return {
		"summary": summary, "measures": measures, "machines": machine_rows,
		"daily": daily_rows, "issues": issues, "issue_counts": issue_counts,
		"config": cfg,
	}
