"""Optional calendar-day rain context; never reads a provider or alters production metrics."""
from datetime import timedelta
from math import isfinite

import frappe
from frappe.utils import getdate, nowdate


def load_calendar_rainfall(site, first, last):
    """Read only completed days from the site-scoped saved LAB archive."""
    if getattr(frappe.local, "site", None) != "juan.isambane.co.za":
        return {}
    roles = {"System Manager", "Production Manager", "Production User"}
    try:
        if not roles.intersection(frappe.get_roles()) or not frappe.has_permission("Hourly Production", "read"):
            return {}
        if not frappe.get_list("Location", filters={"name": site}, fields=["name"], limit_page_length=1):
            return {}
        last = min(last, getdate(nowdate()) - timedelta(days=1))
        if first > last:
            return {}
        from is_production.production.controllers.weather_archive import stored_history_for_report
        rows = stored_history_for_report(site, first, last) or []
    except (ValueError, frappe.PermissionError):
        # Invalid or inaccessible configuration must not blank the productivity report.
        return {}
    except Exception as exc:
        # Weather is optional. Don't log site settings, coordinate values or raw records.
        frappe.logger(__name__).warning("Saved rainfall unavailable (%s)", type(exc).__name__)
        return {}

    amounts = {}
    first_day, last_day = first.isoformat(), last.isoformat()
    for row in rows:
        key = row.get("date")
        try:
            amount = float(row.get("rain"))
        except (TypeError, ValueError, OverflowError):
            continue
        if isinstance(key, str) and first_day <= key <= last_day and isfinite(amount) and amount >= 0:
            amounts[key] = amount
    return amounts


def _add_hours(hours, date, start_hour, amounts):
    for index, hour in enumerate(hours):
        # Excavator availability has labels only, but shares the same 06:00 operational start.
        calendar_date = str(hour["start"])[:10] if hour.get("start") else (
            date + timedelta(days=(start_hour + index) // 24)
        ).isoformat()
        hour["rainfall_date"] = calendar_date
        hour["rainfall_mm"] = amounts.get(calendar_date)


def with_historical_rainfall(data, site, first, last):
    rows = data.get("rows")
    if not rows:
        return data
    amounts = load_calendar_rainfall(site, getdate(first), getdate(last) + timedelta(days=1))
    for row in rows:
        row["rainfall_mm"] = amounts.get(str(row["date"]))
        _add_hours(row["cells"], getdate(row["date"]), 6, amounts)
    return data


def with_shift_rainfall(data, site, date, shift):
    amounts = load_calendar_rainfall(site, date, date + timedelta(days=shift == "Night"))
    data["rainfall_mm"] = amounts.get(date.isoformat())
    _add_hours(data["hours"], date, 18 if shift == "Night" else 6, amounts)
    return data
