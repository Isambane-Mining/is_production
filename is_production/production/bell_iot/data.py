"""Gather paper records and the Engineering app's Bell data for the Bell Data Health page.

Read-only. Bell data is pulled by the Engineering app (API Bell Settings):
  * Bell Operating Hours Reading      cumulative hour meter at each shift boundary (SAST)
  * Bell Results                      fleet snapshots: load count, idle hours, hour meter (UTC)
  * Bell Equipment Fuel Consumption   fuel used in the 24 h before measurement_timestamp (SAST)
The rules live in health_engine.py; this module turns records into plain dicts.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import add_days, date_diff, flt, get_datetime, getdate, now_datetime

from is_production.production.bell_iot import health_engine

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
	for key in health_engine.DEFAULTS:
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

	report = health_engine.build_report(
		machines=machines, shift_units=units, readings_by_asset=readings_by_asset,
		diesel_rows=diesel_rows, period_start=period_start,
		period_end=min(period_end, max(now_datetime(), period_start)), now=now_datetime(), config=cfg,
		fuel_windows_by_asset=fuel_windows_by_asset, failed_pulls_by_asset=dict(failed))
	return {**base, **report, "empty": False}
