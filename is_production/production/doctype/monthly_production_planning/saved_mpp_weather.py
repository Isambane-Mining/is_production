"""Read-only, site-scoped planned shift weather from the LAB forecast archive."""

from datetime import date, datetime, time, timedelta
from math import isfinite

import frappe
from frappe.utils import get_datetime, now_datetime

from is_production.production.controllers.weather_archive import scheduled_forecast_for_report
from is_production.production.controllers.weather_archive_data import rainfall, snapshot_view

# These are the Production shift clock windows, not paid/working-hour estimates.
# MPP saves only the number of planned hours, not clock times for breaks or short shifts.
SHIFT_WINDOWS = {
    "2x12Hour": (("day", 6, 18), ("night", 18, 30)),
    "3x8Hour": (("morning", 6, 14), ("afternoon", 14, 22), ("night", 22, 30)),
}
HORIZON = 14


def _forecast_dates(records, today):
    by_date = {}
    for row in records if isinstance(records, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            day = date.fromisoformat(row["date"])
        except (KeyError, ValueError, TypeError):
            continue
        if not today <= day < today + timedelta(days=HORIZON):
            continue
        # Duplicates are ambiguous; never sum or silently choose one of them.
        by_date[day] = None if day in by_date else row
    return by_date


def _weather_for_window(first, last, forecasts):
    # Normalized calendar-day arrays index interval STARTS: index 23 is
    # 23:00–00:00 (provider timestamp 00:00 on the following date).
    hours = [first + timedelta(hours=i) for i in range((last - first) // timedelta(hours=1))]
    days = list(dict.fromkeys(hour.date() for hour in hours))
    records = {day: forecasts.get(day) for day in days}
    if any(row is None for row in records.values()):
        return {"state": "unavailable"}

    calendar = []
    for day, row in records.items():
        chance = rainfall(row.get("chance"))
        calendar.append(dict(date=day.isoformat(), rain=rainfall(row.get("rain")),
                             chance=chance if chance is not None and chance <= 100 else None))

    # Accept a daily-only snapshot as dated context, not a shift amount.
    if all(row.get("hourly") is None for row in records.values()):
        if all(row["rain"] is not None for row in calendar):
            return dict(state="daily", calendar=calendar)
        return {"state": "unavailable"}

    totals = []
    for hour in hours:
        amounts = records[hour.date()].get("hourly")
        if not isinstance(amounts, list) or len(amounts) != 24:
            return {"state": "unavailable"}
        amount = rainfall(amounts[hour.hour])
        if amount is None:
            return {"state": "unavailable"}
        totals.append(amount)
    total = rainfall(sum(totals))
    if total is None:
        return {"state": "unavailable"}
    return dict(state="hourly", rain=round(total, 3),
                calendar=[dict(date=row["date"], chance=row["chance"]) for row in calendar])


def overlay(plan, records, saved_at, now):
    """Return only upcoming scheduled shifts; never mutate the plan or child rows."""
    if saved_at is None or saved_at > now:
        status = "unavailable"
    elif snapshot_view([], now.date(), HORIZON, saved_at, now)["stale"]:
        status = "stale"
    else:
        status = None
    forecasts = _forecast_dates(records, now.date()) if status is None else {}
    output = {}
    for row in plan.month_prod_days or []:
        try:
            day = date.fromisoformat(str(row.get("shift_start_date")))
        except ValueError:
            continue
        midnight = datetime.combine(day, time())
        for shift, left, right in SHIFT_WINDOWS.get(plan.shift_system, ()):
            field = f"shift_{shift}_hours"
            try:
                planned = float(row.get(field) or 0)
            except (TypeError, ValueError):
                continue
            start, end = midnight + timedelta(hours=left), midnight + timedelta(hours=right)
            if not isfinite(planned) or planned <= 0 or start <= now:
                continue
            weather = {"state": status} if status else _weather_for_window(start, end, forecasts)
            output.setdefault(day.isoformat(), {})[field] = dict(
                start=start.isoformat(" ", timespec="minutes"),
                end=end.isoformat(" ", timespec="minutes"),
                planned_hours=planned,
                **weather,
            )
    return output


@frappe.whitelist(methods=["GET"])
def get_saved_mpp_weather(plan_name: str):
    """Expose forecasts only for a readable saved plan at a readable Location."""
    if getattr(frappe.local, "site", None) != "juan.isambane.co.za":
        return {"enabled": False}
    frappe.has_permission("Monthly Production Planning", "read", throw=True)
    plan = frappe.get_doc("Monthly Production Planning", plan_name)
    plan.check_permission("read")
    site = plan.location
    if plan.docstatus == 2 or not site or not frappe.has_permission("Location", "read") or not frappe.get_list(
        "Location", filters={"name": site}, fields=["name"], limit_page_length=1
    ):
        return {"enabled": False}

    now = now_datetime()  # LAB runs in Africa/Johannesburg, as does the archive.
    stored_at, rows = None, []
    try:
        source, records, stamp = scheduled_forecast_for_report(site, now.date(), HORIZON) or (None, [], None)
        if source == "visual_crossing" and stamp:
            stored_at, rows = get_datetime(stamp), records
    except (frappe.DoesNotExistError, ValueError, TypeError, OverflowError):
        # Malformed/missing settings or archive data must not block the MPP grid.
        pass
    return dict(enabled=True, site=site, shift_system=plan.shift_system,
                saved_at=stored_at.isoformat(" ", timespec="minutes") if stored_at else None,
                rows=overlay(plan, rows, stored_at, now))
