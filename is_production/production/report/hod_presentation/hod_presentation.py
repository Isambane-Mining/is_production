from __future__ import annotations
import binascii
from pathlib import Path
from typing import BinaryIO

from collections import defaultdict
from copy import deepcopy
from datetime import timedelta
from io import BytesIO
import base64
import importlib
import re

import frappe
from frappe import _
from frappe.utils.caching import request_cache
from frappe.utils import (
    flt,
    formatdate,
    getdate,
    get_datetime,
    get_fullname,
    now_datetime,
    time_diff_in_hours,
)

from is_production.production.report.production_performance.production_performance import (
    get_production_actuals,
)

from is_production.production.page.production_summary_dashboard.production_summary_dashboard import (
    COAL_CONVERSION,
    get_completed_production_days,
    get_mtd_coal_dynamic,
    get_monthly_plan,
)


REPORT_NAME = "HOD Presentation"
PPTX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation"
)
MAX_VALID_WORKING_HOURS = 24.0
EXCAVATOR_CATEGORY_PATTERN = "%excavat%"

DAILY_AVAILABILITY_MODULE = (
    "engineering.engineering.page.daily_availability_and_utilization_dashboard."
    "daily_availability_and_utilization_dashboard"
)

SUMMARY_TYPES = (
    "Daily Summary",
    "Average Per Machine",
    "Weekly Summary",
    "Monthly Summary",
)
MACHINE_SCOPES = (
    "Production Machines",
    "Swing/Spare Machines",
    "Include Swing/Spare",
)
INDUSTRY = "Industry Formula"
AU_TARGET_FILTERS = (
    INDUSTRY,
    "100% A & U",
    "85% A & U",
)

ASSET_OWNERSHIP_OPTIONS = (
    "Isambane & Excavo Assets",
    "Suppliers Assets",
    "All Assets",
)

DEFAULT_SUMMARY_TYPE = "Average Per Machine"
DEFAULT_MACHINE_SCOPE = "Include Swing/Spare"
DEFAULT_AU_TARGET_FILTER = INDUSTRY
DEFAULT_ASSET_OWNERSHIP = "All Assets"

AVAILABILITY_TARGET = 85.0
UTILISATION_TARGET = 80.0

AU_CATEGORIES = [
    "ADT",
    "Dozer",
    "Excavator",
]

AU_CATEGORY_TITLES = {
    "ADT": "ADT",
    "Dozer": "DOZER",
    "Excavator": "EXCAVATOR",
    "Grader": "GRADER",
    "Service Truck": "SERVICE TRUCK",
    "TLB": "TLB",
    "Water Bowser": "WATER BOWSER",
    "Diesel Bowsers": "DIESEL BOWSERS",
    "Drills": "DRILLS",
    "Loader": "LOADER",
}




def execute(filters=None):
    columns = get_columns()
    filters = frappe._dict(filters or {})

    if (
        not filters.get("end_date")
        or not filters.get("site")
    ):
        return columns, []

    (
        end_date,
        sites,
        summary_type,
        machine_scope,
        au_target_filter,
        asset_ownership,
    ) = validate_filters(filters)

    payloads = [
        get_report_payload(
            filters,
            include_au_detail=False,
            site_override=site,
        )
        for site in sites
    ]

    data = []

    for payload in payloads:
        production = payload["production"]
        excavators = payload["excavators"]
        availability = payload["availability"]

        data.append(
            {
                "site": payload["site"],
                "start_date": payload["start_date"],
                "end_date": payload["end_date"],
                "period": payload["period_label"],
                "summary_type": availability.get("summary_type"),
                "machine_scope": availability.get("machine_scope"),
                "au_target_filter": availability.get("au_target_filter"),
                "monthly_target_bcm": production.get("monthly_target_bcm", 0),
                "forecast_bcm": production.get("forecast_bcm", 0),
                "forecast_variance_bcm": production.get(
                    "forecast_variance_bcm", 0
                ),
                "waste_variance_bcm": production.get(
                    "waste_variance_bcm", 0
                ),
                "coal_variance_tons": production.get(
                    "coal_variance_tons", 0
                ),
                "actual_bcm": production.get("actual_bcm", 0),
                "actual_coal_tons": production.get(
                    "actual_coal_tons", 0
                ),
                "daily_required_bcm": production.get(
                    "daily_required_bcm", 0
                ),
                "daily_achieved_bcm": production.get(
                    "daily_achieved_bcm", 0
                ),
                "total_excavator_hours": excavators.get(
                    "total_hours",
                    0,
                ),
                "non_production_excavator_hours": excavators.get(
                    "non_production_hours",
                    0,
                ),
                "production_excavator_hours": excavators.get(
                    "production_hours",
                    0,
                ),
                "average_bcm_h": payload.get(
                    "average_bcm_h",
                    0,
                ),
                "excavator_count": excavators.get(
                    "excavator_count", 0
                ),
                "valid_hour_entries": excavators.get(
                    "valid_entry_count", 0
                ),
                "excluded_hour_entries": excavators.get(
                    "excluded_entry_count", 0
                ),
                "average_availability": availability.get("overall_availability")
                if au_target_filter == INDUSTRY else availability.get("overall_availability") or 0,
                "average_utilisation": availability.get("overall_utilisation")
                if au_target_filter == INDUSTRY else availability.get("overall_utilisation") or 0,
                "au_machine_count": availability.get(
                    "machine_count", 0
                ),
                "days_worked": production.get("days_worked", 0),
                "days_left": production.get("days_left", 0),
                "strip_ratio": production.get("strip_ratio", 0),
                "forecast_delivery_percent": production.get(
                    "forecast_delivery_percent", 0
                ),
            }
        )

    message = _(
        "Production, excavator hours, availability and utilisation "
        "are shown separately for each selected site."
    )

    chart = None

    if len(payloads) == 1:
        chart = get_availability_chart(
            payloads[0]["availability"]
        )

    return columns, data, message, chart, []






def get_columns():
    return [
        {
            "label": _("Site"),
            "fieldname": "site",
            "fieldtype": "Link",
            "options": "Location",
            "width": 145,
        },
        {
            "label": _("Period"),
            "fieldname": "period",
            "fieldtype": "Data",
            "width": 180,
        },
        {
            "label": _("A&U Summary"),
            "fieldname": "summary_type",
            "fieldtype": "Data",
            "width": 145,
        },
        {
            "label": _("Machine Scope"),
            "fieldname": "machine_scope",
            "fieldtype": "Data",
            "width": 165,
        },
        {
            "label": _("A&U Target Mode"),
            "fieldname": "au_target_filter",
            "fieldtype": "Data",
            "width": 125,
        },
        {
            "label": _("Monthly Target"),
            "fieldname": "monthly_target_bcm",
            "fieldtype": "Float",
            "precision": 0,
            "width": 125,
        },
        {
            "label": _("Forecast"),
            "fieldname": "forecast_bcm",
            "fieldtype": "Float",
            "precision": 0,
            "width": 115,
        },
        {
            "label": _("Forecast Variance"),
            "fieldname": "forecast_variance_bcm",
            "fieldtype": "Float",
            "precision": 0,
            "width": 145,
        },
        {
            "label": _("Waste Variance"),
            "fieldname": "waste_variance_bcm",
            "fieldtype": "Float",
            "precision": 0,
            "width": 135,
        },
        {
            "label": _("Coal Variance"),
            "fieldname": "coal_variance_tons",
            "fieldtype": "Float",
            "precision": 0,
            "width": 130,
        },
        {
            "label": _("Actual BCM"),
            "fieldname": "actual_bcm",
            "fieldtype": "Float",
            "precision": 0,
            "width": 115,
        },
        {
            "label": _("Actual Coal"),
            "fieldname": "actual_coal_tons",
            "fieldtype": "Float",
            "precision": 0,
            "width": 115,
        },
        {
            "label": _("Daily Required"),
            "fieldname": "daily_required_bcm",
            "fieldtype": "Float",
            "precision": 1,
            "width": 125,
        },
        {
            "label": _("Daily Achieved"),
            "fieldname": "daily_achieved_bcm",
            "fieldtype": "Float",
            "precision": 1,
            "width": 125,
        },
        {
            "label": _("Excavator Production Hours"),
            "fieldname": "production_excavator_hours",
            "fieldtype": "Float",
            "precision": 1,
            "width": 180,
        },
        {
            "label": _("Average BCM/H"),
            "fieldname": "average_bcm_h",
            "fieldtype": "Float",
            "precision": 1,
            "width": 130,
        },
        {
            "label": _("Average Availability"),
            "fieldname": "average_availability",
            "fieldtype": "Percent",
            "precision": 1,
            "width": 145,
        },
        {
            "label": _("Average Utilisation"),
            "fieldname": "average_utilisation",
            "fieldtype": "Percent",
            "precision": 1,
            "width": 145,
        },
        {
            "label": _("A&U Machines"),
            "fieldname": "au_machine_count",
            "fieldtype": "Int",
            "width": 105,
        },
        {
            "label": _("Excavators"),
            "fieldname": "excavator_count",
            "fieldtype": "Int",
            "width": 95,
        },
        {
            "label": _("Valid Hour Entries"),
            "fieldname": "valid_hour_entries",
            "fieldtype": "Int",
            "width": 130,
        },
        {
            "label": _("Excluded Entries"),
            "fieldname": "excluded_hour_entries",
            "fieldtype": "Int",
            "width": 120,
        },
        {
            "label": _("Days Worked"),
            "fieldname": "days_worked",
            "fieldtype": "Float",
            "precision": 2,
            "width": 105,
        },
        {
            "label": _("Days Left"),
            "fieldname": "days_left",
            "fieldtype": "Float",
            "precision": 2,
            "width": 90,
        },
        {
            "label": _("Strip Ratio"),
            "fieldname": "strip_ratio",
            "fieldtype": "Float",
            "precision": 1,
            "width": 95,
        },
        {
            "label": _("Forecast Delivery %"),
            "fieldname": "forecast_delivery_percent",
            "fieldtype": "Percent",
            "precision": 1,
            "width": 135,
        },
    ]


def get_latest_hod_monthly_plan(site, date):
    """Return the most recently modified matching MPP for HOD."""
    if not site or not date:
        return None

    rows = frappe.get_all(
        "Monthly Production Planning",
        filters={
            "location": site,
            "prod_month_start_date": ["<=", date],
            "prod_month_end_date": [">=", date],
        },
        fields=["name"],
        order_by="modified desc",
        limit_page_length=1,
    )

    if not rows:
        return None

    return frappe.get_doc(
        "Monthly Production Planning",
        rows[0]["name"],
    )


def get_report_payload(
    filters,
    include_au_detail=True,
    site_override=None,
):
    filters = frappe._dict(filters or {})

    (
        end_date,
        sites,
        summary_type,
        machine_scope,
        au_target_filter,
        asset_ownership,
    ) = validate_filters(filters)

    site = site_override or sites[0]
    check_hod_site_access(site)

    monthly_plan = get_latest_hod_monthly_plan(
        site,
        end_date,
    )
    if not monthly_plan:
        frappe.throw(
            _("No Monthly Production Planning record was found for {0} on {1}.").format(
                frappe.bold(site), formatdate(end_date)
            )
        )

    plan_start = getdate(
        monthly_plan.prod_month_start_date
    )
    plan_end = getdate(
        monthly_plan.prod_month_end_date
    )

    start_date = getdate(filters.start_date) if filters.get("start_date") else plan_start
    if start_date < plan_start or start_date > end_date:
        frappe.throw(_("Start Date must be between {0} and {1} for {2}.").format(
            formatdate(plan_start), formatdate(end_date), frappe.bold(site)))

    if end_date < plan_start or end_date > plan_end:
        frappe.throw(
            _("End Date must be between {0} and {1} for {2}.").format(
                frappe.bold(formatdate(plan_start)),
                frappe.bold(formatdate(plan_end)),
                frappe.bold(site),
            )
        )

    production = build_filtered_production_row(
        site=site,
        start_date=start_date,
        end_date=end_date,
        monthly_plan=monthly_plan,
    )

    excavators = get_excavator_hour_summary(
        start_date,
        end_date,
        site,
    )

    total_hours = round(
        flt(
            excavators.get("total_hours")
        ),
        1,
    )

    non_production_hours = (
        get_non_production_excavator_hours(
            start_date,
            end_date,
            site,
        )
    )

    production_hours = round(
        max(
            total_hours - non_production_hours,
            0.0,
        ),
        1,
    )

    excavators["non_production_hours"] = (
        non_production_hours
    )

    excavators["production_hours"] = (
        production_hours
    )

    truck_shovel_bcm = flt(
        production.get("truck_shovel_bcm")
    )

    average_bcm_h = (
        round(
            truck_shovel_bcm / total_hours,
            1,
        )
        if total_hours
        else 0
    )

    availability = get_availability_summary(
        start_date=start_date,
        end_date=end_date,
        site=site,
        summary_type=summary_type,
        machine_scope=machine_scope,
        au_target_filter=au_target_filter,
        asset_ownership=asset_ownership,
        include_detail=include_au_detail,
    )

    generated_at = now_datetime()

    return {
        "site": site,
        "start_date": str(start_date),
        "end_date": str(end_date),
        "period_label": _("{0} to {1}").format(
            formatdate(start_date), formatdate(end_date)
        ),
        "plan_name": monthly_plan.name,
        "plan_start_date": str(plan_start),
        "plan_end_date": str(plan_end),
        "production": production,
        "excavators": excavators,
        "average_bcm_h": average_bcm_h,
        "availability": availability,
        "generated_by": get_fullname(frappe.session.user) or frappe.session.user,
        "generated_at": generated_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


def get_filtered_bcm_summary(
    site,
    start_date,
    end_date,
):
    """Use the same production actuals as Production Performance."""
    if not site or not start_date or not end_date:
        return {
            "truck_shovel_bcm": 0.0,
            "dozing_bcm": 0.0,
            "actual_bcm": 0.0,
            "actual_coal_tons": 0.0,
            "actual_coal_bcm": 0.0,
            "actual_waste_bcm": 0.0,
        }

    actuals = get_production_actuals(
        str(getdate(start_date)),
        str(getdate(end_date)),
        site,
    )

    return {
        "truck_shovel_bcm": flt(
            actuals.get("ts_actual_bcm")
        ),
        "dozing_bcm": flt(
            actuals.get("dozing_actual_bcm")
        ),
        "actual_bcm": flt(
            actuals.get("actual_bcm")
        ),
        "actual_coal_tons": flt(
            actuals.get("coal_tons_actual")
        ),
        "actual_coal_bcm": flt(
            actuals.get("coal_bcm_actual")
        ),
        "actual_waste_bcm": flt(
            actuals.get("waste_bcm_actual")
        ),
    }


def build_filtered_production_row(
    *,
    site,
    start_date,
    end_date,
    monthly_plan,
):
    plan_start = getdate(
        monthly_plan.prod_month_start_date
    )

    plan_end = getdate(
        monthly_plan.prod_month_end_date
    )

    selected_start = max(
        getdate(start_date),
        plan_start,
    )

    selected_end = min(
        getdate(end_date),
        plan_end,
    )

    monthly_target = flt(
        monthly_plan.monthly_target_bcm
    )

    waste_bcms_planned = flt(
        monthly_plan.waste_bcms_planned
    )

    coal_tons_planned = flt(
        monthly_plan.coal_tons_planned
    )

    num_prod_days = flt(
        monthly_plan.num_prod_days
    )

    selected_worked_days = (
        get_completed_production_days(
            monthly_plan.name,
            selected_start,
            selected_end,
        )
    )

    month_to_date_worked_days = (
        get_completed_production_days(
            monthly_plan.name,
            plan_start,
            selected_end,
        )
    )

    selected_bcms = get_filtered_bcm_summary(
        site,
        selected_start,
        selected_end,
    )

    selected_truck_shovel_bcm = flt(
        selected_bcms.get("truck_shovel_bcm")
    )

    selected_dozing_bcm = flt(
        selected_bcms.get("dozing_bcm")
    )

    selected_actual_bcm = flt(
        selected_bcms.get("actual_bcm")
    )

    month_to_date_bcms = get_filtered_bcm_summary(
        site,
        plan_start,
        selected_end,
    )

    month_to_date_actual_bcm = flt(
        month_to_date_bcms.get("actual_bcm")
    )

    selected_actual_coal = flt(
        selected_bcms.get("actual_coal_tons")
    )

    selected_actual_waste = (
        selected_actual_bcm
        - (
            selected_actual_coal
            / COAL_CONVERSION
        )
    )

    selected_target_waste = (
        (
            waste_bcms_planned
            / num_prod_days
        )
        * selected_worked_days
        if num_prod_days
        else 0
    )

    selected_target_coal = (
        (
            coal_tons_planned
            / num_prod_days
        )
        * selected_worked_days
        if num_prod_days
        else 0
    )

    waste_variance = (
        selected_actual_waste
        - selected_target_waste
    )

    coal_variance = (
        selected_actual_coal
        - selected_target_coal
    )

    # --------------------------------------------------------------
    # HOD PRODUCTION HOURS
    #
    # Use the planned hours in Monthly Production Days for the
    # selected report period and MTD period.
    #
    # This correctly handles:
    #   normal 18-hour production days
    #   6-hour Sundays
    #   historical HOD report dates
    # --------------------------------------------------------------

    selected_planned_hours = 0.0
    month_to_date_planned_hours = 0.0

    for prod_day in monthly_plan.get("month_prod_days") or []:
        prod_date = getdate(prod_day.shift_start_date)

        planned_hours = (
            flt(prod_day.shift_day_hours)
            + flt(prod_day.shift_night_hours)
            + flt(prod_day.shift_morning_hours)
            + flt(prod_day.shift_afternoon_hours)
        )

        if (
            plan_start
            <= prod_date
            <= selected_end
        ):
            month_to_date_planned_hours += planned_hours

        if (
            selected_start
            <= prod_date
            <= selected_end
        ):
            selected_planned_hours += planned_hours

    total_planned_hours = flt(
        monthly_plan.total_month_prod_hours
    )

    remaining_hours = max(
        total_planned_hours
        - month_to_date_planned_hours,
        0,
    )

    month_to_date_worked_days = (
        month_to_date_planned_hours / 18.0
        if month_to_date_planned_hours > 0
        else 0
    )

    selected_equivalent_days = (
        selected_planned_hours / 18.0
        if selected_planned_hours > 0
        else 0
    )

    days_left = (
        remaining_hours / 18.0
        if remaining_hours > 0
        else 0
    )

    remaining_volume = max(
        monthly_target
        - month_to_date_actual_bcm,
        0,
    )

    # Forecast:
    # MTD BCM / MTD planned hours x total monthly planned hours
    hourly_achieved = (
        month_to_date_actual_bcm
        / month_to_date_planned_hours
        if month_to_date_planned_hours > 0
        else 0
    )

    forecast = (
        hourly_achieved
        * total_planned_hours
        if total_planned_hours > 0
        else 0
    )

    # Daily Required:
    # Remaining BCM / equivalent remaining production days
    remaining_equivalent_days = (
        remaining_hours / 18.0
    )

    daily_required = (
        remaining_volume
        / remaining_equivalent_days
        if remaining_equivalent_days > 0
        else 0
    )

    # Daily Achieved:
    # Selected period BCM / selected equivalent production days
    daily_achieved = (
        selected_actual_bcm
        / selected_equivalent_days
        if selected_equivalent_days > 0
        else 0
    )

    strip_ratio = (
        selected_actual_waste
        / selected_actual_coal
        if selected_actual_coal
        else 0
    )

    forecast_variance = (
        forecast
        - monthly_target
    )

    forecast_delivery_percent = (
        (
            forecast
            / monthly_target
        )
        * 100
        if monthly_target
        else 0
    )

    return {
        "site": site,
        "monthly_target_bcm": round(
            monthly_target,
            0,
        ),
        "forecast_bcm": round(
            forecast,
            0,
        ),
        "forecast_variance_bcm": round(
            forecast_variance,
            0,
        ),
        "waste_variance_bcm": round(
            waste_variance,
            0,
        ),
        "coal_variance_tons": round(
            coal_variance,
            0,
        ),
        "actual_bcm": round(
            selected_actual_bcm,
            0,
        ),
        "truck_shovel_bcm": round(
            selected_truck_shovel_bcm,
            0,
        ),
        "dozing_bcm": round(
            selected_dozing_bcm,
            0,
        ),
        "actual_coal_tons": round(
            selected_actual_coal,
            0,
        ),
        "daily_required_bcm": round(
            daily_required,
            1,
        ),
        "daily_achieved_bcm": round(
            daily_achieved,
            1,
        ),
        "days_worked": round(
            month_to_date_worked_days,
            2,
        ),
        "days_left": round(
            days_left,
            2,
        ),
        "strip_ratio": round(
            strip_ratio,
            1,
        ),
        "forecast_delivery_percent": round(
            forecast_delivery_percent,
            1,
        ),
    }



def parse_site_filter(value):
    if isinstance(value, (list, tuple, set)):
        raw_sites = list(value)

    elif isinstance(value, str):
        text = value.strip()

        if not text:
            raw_sites = []

        elif text.startswith("["):
            try:
                parsed = frappe.parse_json(text)

                raw_sites = (
                    parsed
                    if isinstance(parsed, list)
                    else [parsed]
                )

            except Exception:
                raw_sites = text.split(",")

        else:
            raw_sites = text.split(",")

    elif value:
        raw_sites = [value]

    else:
        raw_sites = []

    sites = []

    for item in raw_sites:
        if isinstance(item, dict):
            item = (
                item.get("value")
                or item.get("name")
                or ""
            )

        site = str(item or "").strip()

        if site and site not in sites:
            sites.append(site)

    return sites


def validate_filters(filters):
    end_date = filters.get("end_date")
    sites = parse_site_filter(filters.get("site"))

    summary_type = (
        filters.get("summary_type")
        or DEFAULT_SUMMARY_TYPE
    ).strip()

    machine_scope = (
        filters.get("machine_scope")
        or DEFAULT_MACHINE_SCOPE
    ).strip()

    au_target_filter = (
        filters.get("au_target_filter")
        or DEFAULT_AU_TARGET_FILTER
    ).strip()

    asset_ownership = (
        filters.get("asset_ownership")
        or DEFAULT_ASSET_OWNERSHIP
    ).strip()

    if not end_date:
        frappe.throw(_("End Date is required."))

    if not sites:
        frappe.throw(_("At least one Site is required."))

    end_date = getdate(end_date)

    for site in sites:
        check_hod_site_access(site)
        if not frappe.db.exists("Location", site):
            frappe.throw(
                _("Location {0} does not exist.").format(
                    frappe.bold(site)
                )
            )

    if summary_type not in SUMMARY_TYPES:
        frappe.throw(
            _("Summary Type must be one of: {0}.").format(
                ", ".join(SUMMARY_TYPES)
            )
        )

    if machine_scope not in MACHINE_SCOPES:
        frappe.throw(
            _("Machine Scope must be one of: {0}.").format(
                ", ".join(MACHINE_SCOPES)
            )
        )

    if au_target_filter not in AU_TARGET_FILTERS:
        frappe.throw(
            _("A & U Target must be one of: {0}.").format(
                ", ".join(AU_TARGET_FILTERS)
            )
        )

    if asset_ownership not in ASSET_OWNERSHIP_OPTIONS:
        frappe.throw(
            _("Asset Ownership must be one of: {0}.").format(
                ", ".join(ASSET_OWNERSHIP_OPTIONS)
            )
        )

    return (
        end_date,
        sites,
        summary_type,
        machine_scope,
        au_target_filter,
        asset_ownership,
    )


def get_excavator_hour_summary(start_date, end_date, site):
    raw_rows = frappe.db.sql(
        """
        SELECT
            p.name AS pre_use_name,
            p.shift_date,
            p.shift,
            a.asset_category,
            a.asset_name,
            a.item_name,
            a.eng_hrs_start,
            a.eng_hrs_end,
            a.working_hours
        FROM `tabPre-Use Hours` p
        INNER JOIN `tabPre-use Assets` a
            ON a.parent = p.name
        WHERE p.shift_date BETWEEN %(start_date)s AND %(end_date)s
          AND p.location = %(site)s
          AND LOWER(COALESCE(a.asset_category, '')) LIKE %(category_pattern)s
        ORDER BY
            a.asset_name,
            p.shift_date,
            p.shift
        """,
        {
            "start_date": start_date,
            "end_date": end_date,
            "site": site,
            "category_pattern": EXCAVATOR_CATEGORY_PATTERN,
        },
        as_dict=True,
    )

    daily_rows = collapse_pre_use_rows(raw_rows)
    valid_rows = []
    excluded_rows = []

    for row in daily_rows:
        working_hours = row.get("working_hours")

        if working_hours is None:
            excluded_rows.append({**row, "exclusion_reason": "Missing hours"})
            continue

        working_hours = round(flt(working_hours), 1)

        if working_hours <= 0:
            excluded_rows.append({**row, "exclusion_reason": "Hours are 0 or negative"})
            continue

        if working_hours > MAX_VALID_WORKING_HOURS:
            excluded_rows.append({**row, "exclusion_reason": "Hours exceed 24"})
            continue

        valid_rows.append({**row, "working_hours": working_hours})

    by_asset = defaultdict(
        lambda: {
            "asset_name": "",
            "item_name": "",
            "asset_category": "",
            "dates": set(),
            "valid_entries": 0,
            "total_hours": 0.0,
        }
    )

    for row in valid_rows:
        asset_name = row.get("asset_name") or _("Unknown Excavator")
        entry = by_asset[asset_name]
        entry["asset_name"] = asset_name
        entry["item_name"] = row.get("item_name") or entry["item_name"]
        entry["asset_category"] = (
            row.get("asset_category") or entry["asset_category"]
        )
        entry["dates"].add(str(row.get("shift_date")))
        entry["valid_entries"] += 1
        entry["total_hours"] += flt(row.get("working_hours"))

    breakdown = []
    for entry in by_asset.values():
        days = len(entry["dates"])
        total_hours = round(entry["total_hours"], 1)
        breakdown.append(
            {
                "asset_name": entry["asset_name"],
                "item_name": entry["item_name"],
                "asset_category": entry["asset_category"],
                "working_days": days,
                "valid_entries": entry["valid_entries"],
                "total_hours": total_hours,
                "average_hours_per_day": round(total_hours / days, 1)
                if days
                else 0,
            }
        )

    breakdown.sort(key=lambda item: (-flt(item.get("total_hours")), item["asset_name"]))

    return {
        "total_hours": round(
            sum(flt(row.get("working_hours")) for row in valid_rows), 1
        ),
        "excavator_count": len(breakdown),
        "raw_record_count": len(raw_rows),
        "collapsed_entry_count": len(daily_rows),
        "valid_entry_count": len(valid_rows),
        "excluded_entry_count": len(excluded_rows),
        "breakdown": breakdown,
        "excluded_rows": excluded_rows,
    }



def get_non_production_excavator_hours(
    start_date,
    end_date,
    site,
):
    rows = frappe.db.sql(
        """
        SELECT
            COALESCE(
                SUM(
                    COALESCE(c.hours, 0)
                ),
                0
            ) AS non_production_hours
        FROM `tabNon-Production Worked Hours` p
        INNER JOIN `tabEquipment Breakdown` c
            ON c.parent = p.name
           AND c.parenttype = 'Non-Production Worked Hours'
           AND c.parentfield = 'equipment_non_production_hours'
        WHERE p.docstatus < 2
          AND p.shift_date BETWEEN %(start_date)s
                               AND %(end_date)s
          AND p.site = %(site)s
          AND EXISTS (
              SELECT 1
              FROM `tabAsset` asset
              WHERE (
                    asset.name = c.machine
                    OR asset.asset_name = c.machine
              )
                AND LOWER(
                    COALESCE(
                        asset.asset_category,
                        ''
                    )
                ) LIKE %(category_pattern)s
          )
        """,
        {
            "start_date": start_date,
            "end_date": end_date,
            "site": site,
            "category_pattern": EXCAVATOR_CATEGORY_PATTERN,
        },
        as_dict=True,
    )

    if not rows:
        return 0.0

    return round(
        flt(
            rows[0].get(
                "non_production_hours"
            )
        ),
        1,
    )





def collapse_pre_use_rows(rows):
    """Build one working-hours entry per excavator per date.

    This mirrors the Pre-Use Report's no-shift behaviour: Day/Morning supplies the
    beginning meter and Night/Afternoon supplies the ending meter. If one side is
    unavailable, valid per-shift differences are summed as a fallback.
    """

    grouped = {}

    for row in rows:
        key = (
            row.get("asset_category"),
            row.get("asset_name"),
            row.get("shift_date"),
        )

        if key not in grouped:
            grouped[key] = {
                "asset_category": row.get("asset_category"),
                "shift_date": row.get("shift_date"),
                "asset_name": row.get("asset_name"),
                "item_name": row.get("item_name"),
                "start_hours": None,
                "end_hours": None,
                "shift_hour_candidates": [],
            }

        entry = grouped[key]

        if row.get("item_name"):
            entry["item_name"] = row.get("item_name")

        shift = (row.get("shift") or "").strip().lower()
        start_hours = row.get("eng_hrs_start")
        end_hours = row.get("eng_hrs_end")

        if shift in {"day", "morning"} and start_hours is not None:
            start_value = flt(start_hours)

            entry["start_hours"] = (
                start_value
                if entry["start_hours"] is None
                else min(entry["start_hours"], start_value)
            )

        if shift in {"night", "afternoon"} and end_hours is not None:
            end_value = flt(end_hours)

            entry["end_hours"] = (
                end_value
                if entry["end_hours"] is None
                else max(entry["end_hours"], end_value)
            )

        candidate = calculate_shift_hours(row)

        if candidate is not None:
            entry["shift_hour_candidates"].append(candidate)

    collapsed = []

    for entry in grouped.values():
        start_hours = entry.get("start_hours")
        end_hours = entry.get("end_hours")
        working_hours = None

        if start_hours is not None and end_hours is not None:
            working_hours = (
                0
                if end_hours == 0
                else round(end_hours - start_hours, 1)
            )

        elif entry["shift_hour_candidates"]:
            working_hours = round(
                sum(entry["shift_hour_candidates"]),
                1,
            )

        collapsed.append(
            {
                "asset_category": entry.get("asset_category"),
                "shift_date": entry.get("shift_date"),
                "asset_name": entry.get("asset_name"),
                "item_name": entry.get("item_name"),
                "start_hours": start_hours,
                "end_hours": end_hours,
                "working_hours": working_hours,
            }
        )

    collapsed.sort(
        key=lambda item: (
            item.get("asset_name") or "",
            str(item.get("shift_date") or ""),
        )
    )

    return collapsed


def calculate_shift_hours(row):
    start_hours = row.get("eng_hrs_start")
    end_hours = row.get("eng_hrs_end")

    if start_hours is not None and end_hours is not None:
        end_value = flt(end_hours)

        if end_value == 0:
            return 0

        return round(
            end_value - flt(start_hours),
            1,
        )

    if row.get("working_hours") is not None:
        return round(
            flt(row.get("working_hours")),
            1,
        )

    return None


def _industry_data(site, start_date, end_date, machine_scope, asset_ownership):
    scope = {
        "Include Swing/Spare": "All Machines",
        "Production + Swing/Spare Machines": "All Machines",
        "Production Machines": "Production Machines",
        "Swing/Spare Machines": "Spare Machines",
    }[machine_scope]
    ownership = "Supplier Assets" if asset_ownership == "Suppliers Assets" else asset_ownership
    return _industry_snapshot(frappe.session.user, site, str(start_date), str(end_date), scope, ownership)


@request_cache
def _industry_snapshot(user, site, start, end, scope, ownership):
    """Share one permission-checked Engine (24) snapshot per user/site/filter in this request."""
    name = "availability_and_utilisation_engine_(24)"
    engine = importlib.import_module(f"engineering.engineering.report.{name}.{name}")
    engine.check_access()
    filters = engine.validate_filters({
        "formula": INDUSTRY, "sites": [site], "from_date": start, "to_date": end,
        "asset_ownership": ownership, "machine_scope": scope,
    })
    engine_sources = engine.read_sources(filters)
    assets = engine_sources[0]
    tree, _warnings = engine.build_rows(filters, *engine_sources)
    spare_ids = engine.sources.get_spare_swing_assets(filters.from_date, filters.to_date, [site])
    spares = {a.asset_name for a in engine.filter_assets_by_scope(assets, spare_ids, "Spare Machines")}
    excluded = _hod_gauge_excluded_machine_keys(site, start, end)
    shifts = [
        r for r in tree
        if r.get("is_atomic") and r["site"] == site and r["asset_type"] in AU_CATEGORIES
        and r["fleet_number"] and r["fleet_number"].strip().casefold() not in excluded
    ]

    def metrics(rows):
        # Engine returns ratios. Aggregate hours before converting to HOD percentages.
        total = engine.total_row(rows, INDUSTRY)
        def percent(key):
            return None if total[key] is None else total[key] * 100
        return {"avail": percent("availability_percent"), "util": percent("use_of_availability_percent")}

    def averages(rows):
        return {
            "including": metrics(rows),
            "excluding": metrics([r for r in rows if r["fleet_number"] not in spares]),
            "swing": metrics([r for r in rows if r["fleet_number"] in spares]),
        }

    by_machine, by_category, by_day = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in shifts:
        category = row["asset_type"]
        by_machine[category, row["fleet_number"]].append(row)
        by_category[category].append(row)
        by_day[category, row["shift_date"]].append(row)
    machines = [
        dict(category=cat, machine=fleet, is_spare=fleet in spares, **metrics(rows))
        for (cat, fleet), rows in sorted(by_machine.items())
    ]
    hours = {}
    for category in AU_CATEGORIES:
        total = engine.total_row(by_category[category], INDUSTRY)
        hours[category] = {
            "required": total["total_hours"], "work": total["effective_working_hours"],
            "breakdown": total["breakdown_hours"], "planned": total["planned_maintenance_hours"],
        }
    fleet = {
        "formula": INDUSTRY, "machines": machines, "averages": averages(shifts),
        "category_averages": {cat: averages(by_category[cat]) for cat in AU_CATEGORIES},
        "start_date": start, "end_date": end, "reliability_downtime_hours": hours,
        "reliability_work_hours": {cat: values["work"] for cat, values in hours.items()},
    }
    return fleet, {key: metrics(rows) for key, rows in by_day.items()}, len(shifts)


def _industry_summary(site, start_date, end_date, machine_scope, asset_ownership, summary_type, detail):
    fleet, daily, count = _industry_data(site, start_date, end_date, machine_scope, asset_ownership)
    categories, series, days = [], {}, {}
    for cat in AU_CATEGORIES:
        values = fleet["category_averages"][cat]["including"]
        series[cat] = [
            dict(machine=m["machine"], availability=m["avail"], utilisation=m["util"],
                 is_spare=m["is_spare"], spare_reason="Swing/Spare" if m["is_spare"] else "")
            for m in fleet["machines"] if m["category"] == cat
        ]
        categories.append(dict(category=cat, title=AU_CATEGORY_TITLES[cat], availability=values["avail"],
                               utilisation=values["util"], machine_count=len(series[cat])))
        if detail and summary_type == "Daily Summary":
            days[cat] = []
            day = getdate(start_date)
            while day <= getdate(end_date):
                pair = daily.get((cat, str(day)), {})
                days[cat].append(dict(date=str(day), day=day.strftime("%d"),
                                      availability=pair.get("avail"), utilisation=pair.get("util")))
                day += timedelta(days=1)
    overall = fleet["averages"]["including"]
    return dict(summary_type=summary_type, machine_scope=machine_scope, au_target_filter=INDUSTRY,
                target_multiplier=1.0, availability_target=AVAILABILITY_TARGET,
                utilisation_target=UTILISATION_TARGET, overall_availability=overall["avail"],
                overall_utilisation=overall["util"], machine_count=len(fleet["machines"]),
                source_row_count=count, categories=categories, machine_series=series, daily_series=days)


def get_availability_summary(
    *,
    start_date,
    end_date,
    site,
    summary_type,
    machine_scope,
    au_target_filter,
    asset_ownership,
    include_detail=True,
):
    if au_target_filter == INDUSTRY:
        return _industry_summary(site, start_date, end_date, machine_scope, asset_ownership,
                                 summary_type, include_detail)
    module = _load_daily_availability_module()
    _require_daily_availability_functions(module)

    start_text = str(start_date)
    end_text = str(end_date)

    filters = frappe._dict(
        {
            "start_date": start_text,
            "end_date": end_text,
            "from_date": start_text,
            "to_date": end_text,
            "location": site,
            "site": site,
            "summary_type": summary_type,
            "machine_scope": machine_scope,
            "au_target_filter": au_target_filter,
        }
    )

    try:
        dashboard_scope = _dashboard_machine_scope(machine_scope)
        filters["machine_scope"] = dashboard_scope
        filters["asset_ownership"] = asset_ownership

        source_rows = module.fetch_grouped_data(
            site,
            start_text,
            end_text,
            dashboard_scope,
            au_target_filter,
            asset_ownership,
        ) or []

        spare_map = module.get_spare_swing_asset_map(
            filters
        ) or {}

        source_rows = (
            module.apply_machine_scope_filter_to_dashboard_rows(
                source_rows,
                filters,
                spare_map,
            )
            or []
        )

        category_averages = (
            module.build_summary_averages_from_source_rows(
                source_rows
            )
            or {}
        )

        machine_series = (
            module.build_machine_series_from_source_rows(
                source_rows
            )
            or {}
        )

        category_averages, machine_series = (
            _apply_au_target_filter(
                module,
                category_averages,
                machine_series,
                filters,
            )
        )

    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "HOD Presentation Daily Availability Data",
        )

        frappe.throw(
            _(
                "Daily Availability Dashboard data could not be loaded for {0}. "
                "Check the selected filters and the Engineering dashboard configuration."
            ).format(
                frappe.bold(site)
            )
        )

    categories = []
    normalised_machine_series = {}

    for category in AU_CATEGORIES:
        values = category_averages.get(category) or {}
        machines = []

        for row in machine_series.get(category) or []:
            if not isinstance(row, dict):
                continue

            machine = str(
                row.get("machine") or ""
            ).strip()

            if not machine:
                continue

            spare_reason = _get_spare_reason(
                module,
                machine,
                spare_map,
            )

            is_spare = (
                dashboard_scope == "Swing/Spare Machines"
                or bool(spare_reason)
            )

            machines.append(
                {
                    "machine": machine,
                    "availability": _percentage_or_none(
                        row.get("avail")
                    ),
                    "utilisation": _percentage_or_none(
                        row.get("util")
                    ),
                    "is_spare": bool(is_spare),
                    "spare_reason": spare_reason,
                }
            )

        machines.sort(
            key=lambda item: item["machine"]
        )

        normalised_machine_series[category] = machines

        categories.append(
            {
                "category": category,
                "title": AU_CATEGORY_TITLES.get(
                    category,
                    category.upper(),
                ),
                "availability": _percentage_or_none(
                    values.get("avail")
                ),
                "utilisation": _percentage_or_none(
                    values.get("util")
                ),
                "machine_count": len(machines),
            }
        )

    availability_values = [
        row["availability"]
        for row in categories
        if row.get("availability") is not None
    ]

    utilisation_values = [
        row["utilisation"]
        for row in categories
        if row.get("utilisation") is not None
    ]

    daily_series = {}

    if include_detail and summary_type == "Daily Summary":
        daily_series = _build_daily_availability_series(
            module=module,
            start_date=start_date,
            end_date=end_date,
            site=site,
            machine_scope=dashboard_scope,
            au_target_filter=au_target_filter,
            source_rows=source_rows,
        )

    return {
        "summary_type": summary_type,
        "machine_scope": machine_scope,
        "au_target_filter": au_target_filter,
        "target_multiplier": (
            0.85
            if au_target_filter == "85% A & U"
            else 1.0
        ),
        "availability_target": AVAILABILITY_TARGET,
        "utilisation_target": UTILISATION_TARGET,
        "overall_availability": _average_or_none(
            availability_values
        ),
        "overall_utilisation": _average_or_none(
            utilisation_values
        ),
        "machine_count": sum(
            row["machine_count"]
            for row in categories
        ),
        "source_row_count": len(source_rows),
        "categories": categories,
        "machine_series": normalised_machine_series,
        "daily_series": daily_series,
    }


def _build_daily_availability_series(
    *,
    module,
    start_date,
    end_date,
    site,
    machine_scope,
    au_target_filter,
    source_rows,
):
    """Build every daily point from the one Engine query already loaded."""
    output = {category: [] for category in AU_CATEGORIES}
    shift_rows = [
        row
        for row in (source_rows or [])
        if isinstance(row, dict)
        and int(row.get("indent") or 0) == 3
        and not row.get("is_formula_row")
    ]

    rows_by_date = defaultdict(list)
    for row in shift_rows:
        row_date = (
            row.get("shift_date")
            or row.get("date")
            or row.get("production_date")
        )
        if row_date:
            rows_by_date[str(getdate(row_date))].append(row)

    current_date = getdate(start_date)
    final_date = getdate(end_date)

    while current_date <= final_date:
        date_text = str(current_date)
        date_shift_rows = rows_by_date.get(date_text, [])
        date_rows = (
            module.au_engine.build_tree_rows(date_shift_rows)
            if date_shift_rows
            else []
        )
        averages = (
            module.build_summary_averages_from_source_rows(date_rows)
            if date_rows
            else {}
        )

        for category in AU_CATEGORIES:
            values = averages.get(category) or {}
            output[category].append({
                "date": date_text,
                "day": current_date.strftime("%d"),
                "availability": _percentage_or_none(values.get("avail")),
                "utilisation": _percentage_or_none(values.get("util")),
            })

        current_date += timedelta(days=1)

    return output


def _dashboard_machine_scope(machine_scope):
    if machine_scope == "Include Swing/Spare":
        return "Production + Swing/Spare Machines"

    return machine_scope



def _load_daily_availability_module():
    try:
        return importlib.import_module(
            DAILY_AVAILABILITY_MODULE
        )

    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "HOD Presentation Daily Availability Import",
        )

        frappe.throw(
            _(
                "The Daily Availability Dashboard backend could not be imported. "
                "Confirm that the Engineering app and daily-availability-dashboard page are installed."
            )
        )


def _require_daily_availability_functions(module):
    required = (
        "fetch_grouped_data",
        "get_spare_swing_asset_map",
        "apply_machine_scope_filter_to_dashboard_rows",
        "build_summary_averages_from_source_rows",
        "build_machine_series_from_source_rows",
    )

    missing = [
        name
        for name in required
        if not callable(
            getattr(module, name, None)
        )
    ]

    if missing:
        frappe.throw(
            _(
                "The Daily Availability Dashboard backend is missing required functions: {0}."
            ).format(
                ", ".join(missing)
            )
        )


def _apply_au_target_filter(
    module,
    averages,
    machine_series,
    filters,
):
    averages = deepcopy(averages or {})
    machine_series = deepcopy(
        machine_series or {}
    )

    apply_method = getattr(
        module,
        "apply_au_target_to_values",
        None,
    )

    if callable(apply_method):
        result = apply_method(
            averages,
            machine_series,
            filters,
        )

        if (
            isinstance(result, (list, tuple))
            and len(result) >= 2
        ):
            return (
                result[0] or {},
                result[1] or {},
            )

        return averages, machine_series

    if (
        (filters or {}).get("au_target_filter")
        != "85% A & U"
    ):
        return averages, machine_series

    multiplier = 0.85

    for values in averages.values():
        if not isinstance(values, dict):
            continue

        for field in ("avail", "util"):
            if values.get(field) is not None:
                values[field] = round(
                    flt(values.get(field))
                    * multiplier,
                    1,
                )

    for rows in machine_series.values():
        for row in rows or []:
            if not isinstance(row, dict):
                continue

            for field in ("avail", "util"):
                if row.get(field) is not None:
                    row[field] = round(
                        flt(row.get(field))
                        * multiplier,
                        1,
                    )

    return averages, machine_series


def _get_spare_reason(
    module,
    machine,
    spare_map,
):
    get_reason = getattr(
        module,
        "get_spare_swing_reason",
        None,
    )

    if callable(get_reason):
        try:
            return str(
                get_reason(
                    machine,
                    spare_map,
                )
                or ""
            )

        except Exception:
            pass

    return str(
        (spare_map or {}).get(machine)
        or ""
    )


def _percentage_or_none(value):
    if value in (None, ""):
        return None

    try:
        value = float(
            str(value)
            .replace("%", "")
            .replace(",", "")
            .strip()
        )

    except (TypeError, ValueError):
        return None

    return round(
        max(
            0.0,
            min(100.0, value),
        ),
        1,
    )


def _average_or_none(values):
    values = [
        float(value)
        for value in values
        if value is not None
    ]

    if not values:
        return None

    return round(
        sum(values) / len(values),
        1,
    )


def get_availability_chart(availability):
    categories = availability.get(
        "categories"
    ) or []

    rows = [
        row
        for row in categories
        if (
            row.get("availability") is not None
            or row.get("utilisation") is not None
        )
    ]

    if not rows:
        return None

    return {
        "data": {
            "labels": [
                row.get("title")
                for row in rows
            ],
            "datasets": [
                {
                    "name": _("Availability %"),
                    "values": [
                        flt(row.get("availability"))
                        for row in rows
                    ],
                },
                {
                    "name": _("Utilisation %"),
                    "values": [
                        flt(row.get("utilisation"))
                        for row in rows
                    ],
                },
            ],
        },
        "type": "bar",
        "height": 300,
    }


def get_report_summary(payload):
    production = payload["production"]
    availability = payload["availability"]

    forecast_variance = flt(
        production.get(
            "forecast_variance_bcm"
        )
    )

    average_availability = flt(
        availability.get(
            "overall_availability"
        )
    )

    average_utilisation = flt(
        availability.get(
            "overall_utilisation"
        )
    )

    return [
        {
            "value": flt(
                production.get("actual_bcm")
            ),
            "label": _("Actual BCM"),
            "datatype": "Float",
            "indicator": "Blue",
        },
        {
            "value": flt(
                payload.get("average_bcm_h")
            ),
            "label": _("Average BCM/H"),
            "datatype": "Float",
            "indicator": (
                "Green"
                if flt(payload.get("average_bcm_h")) >= 220
                else (
                    "Orange"
                    if flt(payload.get("average_bcm_h")) >= 200
                    else "Red"
                )
            ),
        },
        {
            "value": average_availability,
            "label": _("Average Availability %"),
            "datatype": "Percent",
            "indicator": (
                "Green"
                if (
                    average_availability
                    >= AVAILABILITY_TARGET
                )
                else "Red"
            ),
        },
        {
            "value": average_utilisation,
            "label": _("Average Utilisation %"),
            "datatype": "Percent",
            "indicator": (
                "Green"
                if (
                    average_utilisation
                    >= UTILISATION_TARGET
                )
                else "Red"
            ),
        },
        {
            "value": forecast_variance,
            "label": _("Forecast Variance BCM"),
            "datatype": "Float",
            "indicator": (
                "Green"
                if forecast_variance >= 0
                else "Red"
            ),
        },
    ]

def get_hod_downtime_summary(
    start_date,
    end_date,
    site,
):
    start_date = getdate(start_date)
    end_date = getdate(end_date)

    range_start = get_datetime(
        f"{start_date} 00:00:00"
    )
    range_end = get_datetime(
        f"{end_date + timedelta(days=1)} 00:00:00"
    )

    rows = frappe.db.sql(
        """
        SELECT
            pbm.name,
            pbm.asset_name AS plant_no,
            pbm.asset_category,
            pbm.breakdown_reason,
            pbm.breakdown_start_datetime,
            pbm.resolved_datetime,
            pbm.open_closed
        FROM `tabPlant Breakdown or Maintenance` pbm
        WHERE pbm.location = %(site)s
          AND pbm.breakdown_start_datetime IS NOT NULL
          AND pbm.breakdown_start_datetime < %(range_end)s
          AND (
                pbm.resolved_datetime IS NULL
                OR pbm.resolved_datetime = ''
                OR pbm.resolved_datetime > %(range_start)s
          )
        ORDER BY pbm.breakdown_start_datetime ASC
        """,
        {
            "site": site,
            "range_start": range_start,
            "range_end": range_end,
        },
        as_dict=True,
    )

    current_time = now_datetime()
    processed_rows = []

    for row in rows:
        actual_start = get_datetime(
            row.get("breakdown_start_datetime")
        )

        actual_end = (
            get_datetime(row.get("resolved_datetime"))
            if row.get("resolved_datetime")
            else current_time
        )

        clipped_start = max(
            actual_start,
            range_start,
        )
        clipped_end = min(
            actual_end,
            range_end,
        )

        if clipped_end <= clipped_start:
            continue

        hours = round(
            float(
                time_diff_in_hours(
                    clipped_end,
                    clipped_start,
                )
            ),
            2,
        )

        if hours <= 0:
            continue

        status = (
            row.get("open_closed")
            or (
                "Closed"
                if row.get("resolved_datetime")
                else "Open"
            )
        )

        processed_rows.append(
            {
                "plant_no": (
                    row.get("plant_no")
                    or "Unknown"
                ),
                "asset_category": (
                    row.get("asset_category")
                    or "Unknown"
                ),
                "reason": (
                    row.get("breakdown_reason")
                    or "No reason captured"
                ),
                "start": clipped_start,
                "end": clipped_end,
                "hours": hours,
                "status": status,
            }
        )

    day_count = (
        end_date - start_date
    ).days + 1

    if day_count <= 7:
        grouping = "Daily"
    elif day_count <= 31:
        grouping = "Weekly"
    else:
        grouping = "Monthly"

    grouped = {}

    machine_hours = defaultdict(float)
    category_hours = defaultdict(float)
    reason_hours = defaultdict(float)

    for row in processed_rows:
        row_date = getdate(row["start"])

        if grouping == "Daily":
            key = str(row_date)
            label = formatdate(row_date)

        elif grouping == "Weekly":
            week_start = (
                row_date
                - timedelta(
                    days=row_date.weekday()
                )
            )

            week_end = min(
                week_start + timedelta(days=6),
                end_date,
            )

            key = str(week_start)
            label = "{0} to {1}".format(
                formatdate(week_start),
                formatdate(week_end),
            )

        else:
            key = row_date.strftime("%Y-%m")
            label = row_date.strftime("%B %Y")

        bucket = grouped.setdefault(
            key,
            {
                "label": label,
                "hours": 0.0,
                "records": 0,
                "open": 0,
                "closed": 0,
                "machine_hours": defaultdict(float),
                "reason_hours": defaultdict(float),
            },
        )

        bucket["hours"] += row["hours"]
        bucket["records"] += 1

        if (
            str(row["status"])
            .strip()
            .lower()
            == "open"
        ):
            bucket["open"] += 1
        else:
            bucket["closed"] += 1

        bucket["machine_hours"][
            row["plant_no"]
        ] += row["hours"]

        bucket["reason_hours"][
            row["reason"]
        ] += row["hours"]

        machine_hours[
            row["plant_no"]
        ] += row["hours"]

        category_hours[
            row["asset_category"]
        ] += row["hours"]

        reason_hours[
            row["reason"]
        ] += row["hours"]

    grouped_rows = []

    for key in sorted(grouped):
        bucket = grouped[key]

        top_machine = (
            max(
                bucket["machine_hours"],
                key=bucket["machine_hours"].get,
            )
            if bucket["machine_hours"]
            else "-"
        )

        top_reason = (
            max(
                bucket["reason_hours"],
                key=bucket["reason_hours"].get,
            )
            if bucket["reason_hours"]
            else "-"
        )

        grouped_rows.append(
            {
                "label": bucket["label"],
                "hours": round(
                    bucket["hours"],
                    2,
                ),
                "records": bucket["records"],
                "open": bucket["open"],
                "closed": bucket["closed"],
                "top_machine": top_machine,
                "top_reason": top_reason,
            }
        )

    total_hours = round(
        sum(
            row["hours"]
            for row in processed_rows
        ),
        2,
    )

    open_count = sum(
        1
        for row in processed_rows
        if (
            str(row["status"])
            .strip()
            .lower()
            == "open"
        )
    )

    return {
        "grouping": grouping,
        "total_hours": total_hours,
        "record_count": len(processed_rows),
        "open_count": open_count,
        "closed_count": (
            len(processed_rows)
            - open_count
        ),
        "top_machine": (
            max(
                machine_hours,
                key=machine_hours.get,
            )
            if machine_hours
            else "-"
        ),
        "top_category": (
            max(
                category_hours,
                key=category_hours.get,
            )
            if category_hours
            else "-"
        ),
        "top_reason": (
            max(
                reason_hours,
                key=reason_hours.get,
            )
            if reason_hours
            else "-"
        ),
        "rows": grouped_rows,
    }


def build_hod_downtime_html(
    summary,
    site,
    start_date,
    end_date,
):
    summary = summary or {}
    rows = summary.get("rows") or []

    table_rows = []

    for row in rows:
        table_rows.append(
            """
            <tr>
                <td>{label}</td>
                <td>{hours:.2f}</td>
                <td>{records}</td>
                <td>{open_count}</td>
                <td>{closed_count}</td>
                <td>{top_machine}</td>
                <td>{top_reason}</td>
            </tr>
            """.format(
                label=frappe.utils.escape_html(
                    str(
                        row.get("label")
                        or ""
                    )
                ),
                hours=flt(
                    row.get("hours")
                ),
                records=int(
                    row.get("records")
                    or 0
                ),
                open_count=int(
                    row.get("open")
                    or 0
                ),
                closed_count=int(
                    row.get("closed")
                    or 0
                ),
                top_machine=frappe.utils.escape_html(
                    str(
                        row.get("top_machine")
                        or "-"
                    )
                ),
                top_reason=frappe.utils.escape_html(
                    str(
                        row.get("top_reason")
                        or "-"
                    )
                ),
            )
        )

    if not table_rows:
        table_rows.append(
            """
            <tr>
                <td
                    colspan="7"
                    class="hod-downtime-empty"
                >
                    No downtime records found for this period.
                </td>
            </tr>
            """
        )

    return """
        <div class="hod-downtime-summary">
            <div class="hod-downtime-header">
                <div class="hod-downtime-title">
                    Downtime Summary - {site}
                </div>

                <div class="hod-downtime-period">
                    {start_date} to {end_date}
                    | Grouped {grouping}
                </div>
            </div>

            <div class="hod-downtime-kpis">
                <div class="hod-downtime-kpi">
                    <span>Total Downtime</span>
                    <strong>
                        {total_hours:.2f} HRS
                    </strong>
                </div>

                <div class="hod-downtime-kpi">
                    <span>Records</span>
                    <strong>{record_count}</strong>
                </div>

                <div class="
                    hod-downtime-kpi
                    hod-downtime-open
                ">
                    <span>Open</span>
                    <strong>{open_count}</strong>
                </div>

                <div class="
                    hod-downtime-kpi
                    hod-downtime-closed
                ">
                    <span>Closed</span>
                    <strong>{closed_count}</strong>
                </div>

                <div class="hod-downtime-kpi">
                    <span>Top Machine</span>
                    <strong>{top_machine}</strong>
                </div>

                <div class="hod-downtime-kpi">
                    <span>Top Category</span>
                    <strong>{top_category}</strong>
                </div>
            </div>

            <table class="hod-downtime-table">
                <thead>
                    <tr>
                        <th>Period</th>
                        <th>Hours</th>
                        <th>Records</th>
                        <th>Open</th>
                        <th>Closed</th>
                        <th>Top Machine</th>
                        <th>Top Reason</th>
                    </tr>
                </thead>

                <tbody>
                    {table_rows}
                </tbody>
            </table>
        </div>
    """.format(
        site=frappe.utils.escape_html(
            str(site or "")
        ),
        start_date=frappe.utils.escape_html(
            str(start_date)
        ),
        end_date=frappe.utils.escape_html(
            str(end_date)
        ),
        grouping=frappe.utils.escape_html(
            str(
                summary.get("grouping")
                or "Daily"
            )
        ),
        total_hours=flt(
            summary.get("total_hours")
        ),
        record_count=int(
            summary.get("record_count")
            or 0
        ),
        open_count=int(
            summary.get("open_count")
            or 0
        ),
        closed_count=int(
            summary.get("closed_count")
            or 0
        ),
        top_machine=frappe.utils.escape_html(
            str(
                summary.get("top_machine")
                or "-"
            )
        ),
        top_category=frappe.utils.escape_html(
            str(
                summary.get("top_category")
                or "-"
            )
        ),
        table_rows="".join(table_rows),
    )


@frappe.whitelist()
def get_availability_dashboard_html(
    start_date=None,
    end_date=None,
    site=None,
    summary_type=None,
    machine_scope=None,
    au_target_filter=None,
    asset_ownership=None,
):
    check_report_access()

    if not start_date:
        frappe.throw(
            _("Start Date is required.")
        )

    if not end_date:
        frappe.throw(
            _("End Date is required.")
        )

    site = str(site or "").strip()

    if not site:
        frappe.throw(
            _("Site is required.")
        )

    start_date = getdate(start_date)
    end_date = getdate(end_date)

    if start_date > end_date:
        frappe.throw(
            _("Start Date cannot be after End Date.")
        )

    check_hod_site_access(site)

    if not frappe.db.exists(
        "Location",
        site,
    ):
        frappe.throw(
            _("Location {0} does not exist.").format(
                frappe.bold(site)
            )
        )

    summary_type = (
        summary_type
        or DEFAULT_SUMMARY_TYPE
    )

    machine_scope = (
        machine_scope
        or DEFAULT_MACHINE_SCOPE
    )

    au_target_filter = (
        au_target_filter
        or DEFAULT_AU_TARGET_FILTER
    )

    asset_ownership = (
        asset_ownership
        or DEFAULT_ASSET_OWNERSHIP
    )

    if asset_ownership not in ASSET_OWNERSHIP_OPTIONS:
        frappe.throw(
            _("Asset Ownership must be one of: {0}.").format(
                ", ".join(ASSET_OWNERSHIP_OPTIONS)
            )
        )

    module = _load_daily_availability_module()


    # Match the Engineering dashboard's exclusion of future dates.
    end_date = min(end_date, getdate(now_datetime()))
    # The builder returns one FleetSummary mapping, not the former (machines,
    # dates) pair. Keep its averages and period metadata intact for rendering.
    fleet_summary = build_grid_data(
        module,
        site=site,
        start_date=start_date,
        end_date=end_date,
        machine_scope=_dashboard_machine_scope(machine_scope),
        au_target_filter=au_target_filter,
        asset_ownership=asset_ownership,
    )
    return {
        "site": site,
        "html": render_grids(fleet_summary),
    }


@frappe.whitelist()
def ensure_interactive_report():
    """Keep HOD Presentation out of Frappe's prepared-report queue."""
    check_report_access()

    report = frappe.get_doc("Report", REPORT_NAME)
    if not frappe.has_permission(
        "Report", "write", doc=report
    ):
        frappe.throw(
            _("You do not have permission to change Report settings."),
            frappe.PermissionError,
        )

    values = frappe.db.get_value(
        "Report",
        REPORT_NAME,
        [
            "prepared_report",
            "disable_prepared_report_automation",
        ],
        as_dict=True,
    ) or {}

    needs_update = (
        bool(values.get("prepared_report"))
        or not bool(
            values.get(
                "disable_prepared_report_automation"
            )
        )
    )

    if not needs_update:
        return False

    frappe.db.set_value(
        "Report",
        REPORT_NAME,
        {
            "prepared_report": 0,
            "disable_prepared_report_automation": 1,
        },
        update_modified=False,
    )
    frappe.clear_cache(doctype="Report")

    return True


@frappe.whitelist()
def download_presentation(
    start_date=None,
    end_date=None,
    site=None,
    summary_type=None,
    machine_scope=None,
    au_target_filter=None,
):
    check_report_access()

    filters = {
        "start_date": start_date,
        "end_date": end_date,
        "site": site,
        "summary_type": summary_type,
        "machine_scope": machine_scope,
        "au_target_filter": au_target_filter,
    }

    sites = parse_site_filter(site)

    if not sites:
        frappe.throw(
            _("At least one Site is required.")
        )

    payloads = [
        get_report_payload(
            filters,
            include_au_detail=True,
            site_override=selected_site,
        )
        for selected_site in sites
    ]

    if len(payloads) == 1:
        payload = payloads[0]

    else:
        first_payload = payloads[0]

        payload = {
            "site": " / ".join(sites),
            "start_date": first_payload["start_date"],
            "end_date": first_payload["end_date"],
            "period_label": first_payload["period_label"],
            "generated_by": first_payload["generated_by"],
            "generated_at": first_payload["generated_at"],
            "availability": first_payload["availability"],
            "site_payloads": payloads,
        }

    try:
        _load_hod_pptx()

    except ModuleNotFoundError as exc:
        if exc.name == "pptx":
            frappe.throw(
                _(
                    "PowerPoint export requires python-pptx. "
                    "Install python-pptx==1.0.2 in the bench environment "
                    "and restart Bench."
                )
            )

        raise

    output = BytesIO()

    build_hod_presentation(
        payload,
        output,
    )

    output.seek(0)

    safe_site = re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        payload["site"],
    ).strip("_")

    filename = (
        "HOD_Presentation_{0}_{1}_to_{2}.pptx"
    ).format(
        safe_site or "Sites",
        payload["start_date"],
        payload["end_date"],
    )

    frappe.local.response["type"] = "download"
    frappe.local.response["filename"] = filename
    frappe.local.response["filecontent"] = (
        output.getvalue()
    )
    frappe.local.response["content_type"] = (
        PPTX_CONTENT_TYPE
    )
    frappe.local.response[
        "display_content_as"
    ] = "attachment"



@frappe.whitelist()
def download_captured_presentation(
    captured_slides=None,
    site=None,
    start_date=None,
    end_date=None,
    period_label=None,
):
    check_report_access()

    export_site = str(site or "").strip()
    if not export_site:
        frappe.throw(_("A presentation site is required."))

    if frappe.db.exists("Location", export_site):
        export_sites = [export_site]
    else:
        export_sites = [
            value.strip()
            for value in export_site.split(" / ")
            if value.strip()
        ]

    if not export_sites or len(export_sites) > 30:
        frappe.throw(_("Invalid presentation sites."))

    for export_location in export_sites:
        if not frappe.db.exists("Location", export_location):
            frappe.throw(_("Invalid presentation site."))
        check_hod_site_access(export_location)

    raw_slides = captured_slides or "[]"

    if not isinstance(raw_slides, str):
        frappe.throw(_("Invalid presentation payload."))

    if len(raw_slides) > 50 * 1024 * 1024:
        frappe.throw(_("Presentation payload is too large."))

    slides = frappe.parse_json(raw_slides)

    if not isinstance(slides, list) or not slides:
        frappe.throw(_("No report sections were captured."))

    if len(slides) > 100:
        frappe.throw(_("Maximum 100 presentation slides allowed."))

    for item in slides:
        if not isinstance(item, dict):
            frappe.throw(_("Invalid presentation slide."))

        image_data = item.get("image_data")
        if not isinstance(image_data, str) or not image_data:
            frappe.throw(_("Invalid presentation image."))

        if len(image_data) > 8 * 1024 * 1024:
            frappe.throw(_("Presentation image is too large."))

    payload = {
        "site": site or "HOD Presentation",
        "start_date": start_date or "",
        "end_date": end_date or "",
        "period_label": period_label or "",
        "generated_by": (
            get_fullname(frappe.session.user)
            or frappe.session.user
        ),
        "generated_at": now_datetime().strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "captured_slides": slides,
    }

    _load_hod_pptx()

    output = BytesIO()

    build_hod_presentation(
        payload,
        output,
    )

    output.seek(0)

    safe_site = re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        str(site or "Sites"),
    ).strip("_")

    if start_date:
        filename = (
            f"HOD_Presentation_{safe_site}_"
            f"{start_date}_to_{end_date}.pptx"
        )
    else:
        filename = (
            f"HOD_Presentation_{safe_site}_"
            f"to_{end_date}.pptx"
        )

    return {
        "filename": filename,
        "content": base64.b64encode(
            output.getvalue()
        ).decode("ascii"),
    }





def check_hod_site_access(site):
    """Enforce HOD Location assignments on the server."""
    user = frappe.session.user

    if user == "Administrator":
        return

    roles = set(frappe.get_roles(user))

    if roles.intersection({
        "Production Manager",
        "Engineering Manager",
    }):
        return

    if not roles.intersection({
        "Production User",
        "Engineering User",
    }):
        frappe.throw(
            _("You are not authorised to access HOD site data."),
            frappe.PermissionError,
        )

    permissions = frappe.get_all(
        "User Permission",
        filters={
            "user": user,
            "allow": "Location",
            "for_value": site,
        },
        fields=[
            "apply_to_all_doctypes",
            "applicable_for",
        ],
        limit_page_length=0,
    )

    allowed = any(
        row.apply_to_all_doctypes
        or row.applicable_for == "Monthly Production Planning"
        for row in permissions
    )

    if not allowed:
        frappe.throw(
            _("You do not have HOD access to site {0}.").format(
                frappe.bold(site)
            ),
            frappe.PermissionError,
        )


def check_report_access():
    report = frappe.get_doc(
        "Report",
        REPORT_NAME,
    )

    if not report.is_permitted():
        frappe.throw(
            _(
                "You do not have access to the {0} report."
            ).format(
                REPORT_NAME
            ),
            frappe.PermissionError,
        )

    if not frappe.has_permission(
        report.ref_doctype,
        "report",
    ):
        frappe.throw(
            _(
                "You do not have report permission on {0}."
            ).format(
                report.ref_doctype
            ),
            frappe.PermissionError,
        )

    if not (
        frappe.has_permission(
            "Pre-Use Hours",
            "report",
        )
        or frappe.has_permission(
            "Pre-Use Hours",
            "read",
        )
    ):
        frappe.throw(
            _(
                "You do not have permission to report on Pre-Use Hours."
            ),
            frappe.PermissionError,
        )


# Fleet availability grid helpers

"""Single-slide fleet summaries using the existing A&U Engine's period maths."""

from collections import defaultdict
from html import escape
from math import ceil, isfinite
from typing import TypedDict


CATEGORY_LABELS = {'ADT': 'ADTs', 'Dozer': 'Dozers', 'Excavator': 'Excavators'}


class FleetSummary(TypedDict):
    """All eligible machines and averages, before display ranking."""

    machines: list[dict]
    averages: dict[str, dict[str, float | None]]
    category_averages: dict[str, dict[str, dict[str, float | None]]]
    start_date: str
    end_date: str


def percentage_value(value):
    if value is None or value == '':
        return None
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (TypeError, ValueError):
        return None


def percentage_band(metric, value):
    value = percentage_value(value)
    if value is None:
        return 'neutral'
    low, high = (75, 85) if metric == 'avail' else (70, 80)
    return 'red' if value < low else 'amber' if value < high else 'green'



# HOD_MPP_GAUGE_EXCLUSIONS_V1
def _hod_gauge_excluded_machine_keys(site, start_date, end_date):
    """Resolve exclusions for the HOD reporting period."""
    plan = get_latest_hod_monthly_plan(site, end_date)

    if not plan:
        return set()

    excluded_rows = plan.get("excluded_production_machines") or []

    asset_ids = sorted({
        str(row.asset or "").strip()
        for row in excluded_rows
        if row.asset
    })

    if not asset_ids:
        return set()

    # Do not apply one month's exclusions to another month.
    if (
        getdate(start_date) < getdate(plan.prod_month_start_date)
        or getdate(end_date) > getdate(plan.prod_month_end_date)
    ):
        frappe.throw(
            "HOD A&U exclusions require a reporting range within "
            "the selected Monthly Production Planning period."
        )

    keys = {value.casefold() for value in asset_ids}

    assets = frappe.get_all(
        "Asset",
        filters={"name": ["in", asset_ids]},
        fields=["name", "asset_name"],
        limit_page_length=0,
    )

    for asset in assets:
        for value in (asset.name, asset.asset_name):
            if value:
                keys.add(str(value).strip().casefold())

    return keys


def build_grid_data(module, *, site, start_date, end_date, machine_scope,
                    au_target_filter, asset_ownership) -> FleetSummary:
    """Fetch once, retain Engine machine results and aggregate the same shift rows.

    All averages are hour-weighted Engine summaries, not averages of displayed
    machine percentages or daily percentages. The selected scope/ownership also
    applies to both average cohorts; including = all filtered production + spare.
    Only the three eligible categories enter this population. Display ranking
    happens later in the renderer, so it cannot bias these averages.
    """
    if au_target_filter == INDUSTRY:
        return _industry_data(site, start_date, end_date, machine_scope, asset_ownership)[0]
    source_rows = module.fetch_grouped_data(
        site, str(start_date), str(end_date), machine_scope,
        au_target_filter, asset_ownership,
    ) or []
    spare_map = module.get_engine_spare_swing_asset_map(source_rows)
    period_series = module.build_machine_series_from_source_rows(source_rows)
    machines = [
        {**row, 'category': category, 'is_spare': row['machine'] in spare_map}
        for category, rows in period_series.items() if category in CATEGORY_LABELS
        for row in rows
    ]
    included = {(m['category'], m['machine']) for m in machines}
    shifts = [
        row for row in source_rows
        if int(row.get('indent') or 0) == 3 and not row.get('is_formula_row')
        and (module.get_category(row), module.get_machine(row)) in included
    ]

    excluded_keys = _hod_gauge_excluded_machine_keys(
        site, start_date, end_date
    )

    eligible_shifts = [
        row for row in shifts
        if str(module.get_machine(row) or "").strip().casefold()
        not in excluded_keys
    ]

    def averages(rows):
        output = {}
        for cohort in ('excluding', 'including', 'swing'):
            selected = [
                row for row in rows
                if (
                    cohort == 'including'
                    or (
                        cohort == 'excluding'
                        and module.get_machine(row) not in spare_map
                    )
                    or (
                        cohort == 'swing'
                        and int(row.get('is_spare_swing_unit') or 0) == 1
                    )
                )
            ]
            if not selected:
                output[cohort] = {'avail': None, 'util': None}
                continue
            summary = module.au_engine.build_summary_row(selected, indent=0)
            module.au_engine.apply_au_percentage_basis([summary], au_target_filter)
            output[cohort] = {
                'avail': summary.get('availability_percentage'),
                'util': summary.get('utilisation_percentage'),
            }
        return output

    production_avgs, swing_avgs = (
        module.build_scope_averages_from_source_rows(eligible_shifts)
    )

    category_averages = {
        category: averages([
            row for row in eligible_shifts
            if module.get_category(row) == category
        ])
        for category, rows in period_series.items()
        if rows and category in CATEGORY_LABELS
    }

    for category, values in category_averages.items():
        values['swing'] = swing_avgs.get(
            category, {'avail': None, 'util': None}
        )

    return {
        'machines': machines,
        'reliability_downtime_hours': {
            category: {
                'required': sum(
                    float(row.get('required_hours') or 0)
                    for row in shifts
                    if module.get_category(row) == category
                ),
                'breakdown': sum(
                    float(row.get('breakdown_hours') or 0)
                    for row in shifts
                    if module.get_category(row) == category
                ),
                'planned': sum(
                    float(row.get('planned_maintenance_hours') or 0)
                    for row in shifts
                    if module.get_category(row) == category
                ),
                'work': sum(
                    float(row.get('work_hours') or 0)
                    for row in shifts
                    if module.get_category(row) == category
                ),
            }
            for category in CATEGORY_LABELS
        },
        'reliability_work_hours': {
            category: sum(
                float(row.get('work_hours') or 0)
                for row in shifts
                if module.get_category(row) == category
            )
            for category in CATEGORY_LABELS
        },
        'averages': averages(eligible_shifts),
        'category_averages': category_averages,
        'start_date': str(start_date), 'end_date': str(end_date),
    }


def _percent(value):
    value = percentage_value(value)
    return '—' if value is None else f'{value:.1f}'.rstrip('0').rstrip('.') + '%'


def _cell(metric, value):
    value = percentage_value(value)
    return (f'<td class="hod-au-{percentage_band(metric, value)}" '
            f'data-value="{value if value is not None else ""}" '
            f'title="{value if value is not None else "Unavailable"}">{_percent(value)}</td>')


def _average_pair(averages, metric):
    output = []
    for cohort, colour in (('excluding', 'production'), ('including', 'spare')):
        value = percentage_value(averages.get(cohort, {}).get(metric))
        style = colour if value is not None else 'neutral-text'
        output.append(f'<span class="hod-au-{style}">{_percent(value)}</span>')
    return ' / '.join(output)


def _ranked_metric_rows(machines, metric):
    """Keep the full fleet; only the worst half of valid values receives ranks."""
    groups = {}
    for category in ('ADT', 'Excavator', 'Dozer'):
        rows = [row for row in machines if row['category'] == category]
        if not rows:
            continue
        valid = sorted(
            (row for row in rows if percentage_value(row.get(metric)) is not None),
            key=lambda row: (percentage_value(row[metric]), str(row['machine'])),
        )
        limit = (len(valid) + 1) // 2
        groups[category] = [
            {**row, 'rank': index if index <= limit else None}
            for index, row in enumerate(valid, 1)
        ] + [
            {**row, 'rank': None}
            for row in sorted(rows, key=lambda row: str(row['machine']))
            if percentage_value(row.get(metric)) is None
        ]
    return groups


def _ordered_machines(machines):
    categories = defaultdict(list)
    for machine in machines:
        if machine['category'] in CATEGORY_LABELS:
            categories[machine['category']].append(machine)
    ordered = []
    for category, rows in categories.items():
        valid = sorted(
            (row for row in rows if percentage_value(row.get('avail')) is not None),
            key=lambda m: (percentage_value(m['avail']), str(m['machine'])),
        )
        count = (len(valid) + 1) // 2
        label = f'{CATEGORY_LABELS[category]} · worst {count} of {len(valid)}'
        for position, row in enumerate(valid, 1):
            ordered.append({**row, 'rank': position if position <= count else None,
                            'group_label': label})
        unavailable = sorted(
            (row for row in rows if percentage_value(row.get('avail')) is None),
            key=lambda m: str(m['machine']),
        )
        for row in unavailable:
            ordered.append({**row, 'rank': None,
                            'group_label': f'{CATEGORY_LABELS[category]} · unavailable ({len(unavailable)})'})
    return ordered


def _group_key(row):
    return row['category'], percentage_value(row.get('avail')) is None


def _table_units(rows):
    """Count machine and category-header rows to balance the actual table heights."""
    return len(rows) + sum(i == 0 or _group_key(row) != _group_key(rows[i - 1])
                           for i, row in enumerate(rows))


def _split_tables(ordered):
    if len(ordered) < 2:
        return ordered, []
    split = min(range(1, len(ordered)), key=lambda index: (
        max(_table_units(ordered[:index]), _table_units(ordered[index:])),
        abs(index - len(ordered) / 2),
    ))
    return ordered[:split], ordered[split:]


def _table(rows, category_averages, continued_group=None):
    output = []
    previous = None
    for machine in rows:
        category = machine['category']
        group = _group_key(machine)
        if group != previous:
            continued = ' <span class="hod-au-continued">(continued)</span>' if group == continued_group else ''
            averages = category_averages.get(category, {})
            output.append(
                f'<tr class="hod-au-category" data-category-header="{escape(str(category), quote=True)}">'
                f'<th colspan="2" scope="rowgroup">{escape(machine["group_label"])}{continued}</th>'
                f'<td>{_average_pair(averages, "avail")}</td><td>{_average_pair(averages, "util")}</td></tr>'
            )
            previous = group
        fleet = escape(str(machine['machine']), quote=True)
        rank = machine['rank']
        rank_label = f'<span>{rank}</span>' if rank is not None else ''
        colour = 'spare' if machine.get('is_spare') else 'production'
        output.append(
            f'<tr data-machine="{fleet}" data-category="{escape(str(category), quote=True)}" '
            f'data-rank="{rank if rank is not None else ""}">'
            f'<td class="hod-au-rank">{rank_label}</td>'
            f'<th scope="row" class="hod-au-machine hod-au-{colour}">{fleet}</th>'
            f'{_cell("avail", machine.get("avail"))}{_cell("util", machine.get("util"))}</tr>'
        )
    return (
        '<table class="hod-au-fleet-table"><colgroup><col class="hod-au-rank-col">'
        '<col class="hod-au-fleet-col"><col><col></colgroup>'
        '<thead><tr><th scope="col">Rank</th><th scope="col">Fleet number</th>'
        '<th scope="col">Availability %</th><th scope="col">Utilisation %</th></tr></thead>'
        f'<tbody>{"".join(output)}</tbody></table>'
    )


def _is_number_section(machines):
    """Show every eligible fleet number, with metric-specific worst-half ranks."""
    columns = []
    max_lines = 0
    for metric, title in (('avail', 'Availability · all machines'), ('util', 'Utilisation · all machines')):
        groups = []
        lines = 0
        ranked = _ranked_metric_rows(machines, metric)
        for category in ('ADT', 'Excavator', 'Dozer'):
            rows = ranked.get(category, [])
            numbers = []
            for row in rows:
                fleet = escape(str(row['machine']).strip(), quote=True)
                colour = 'spare' if row.get('is_spare') else 'production'
                rank = row['rank']
                unavailable = percentage_value(row.get(metric)) is None
                marker = '<small class="hod-au-neutral-text">—</small>' if unavailable else ''
                numbers.append(
                    f'<span class="hod-au-{colour}" data-is-metric="{metric}" '
                    f'data-is-category="{category}" data-is-machine="{fleet}" '
                    f'data-rank="{rank if rank is not None else ""}" '
                    f'data-unavailable="{str(unavailable).lower()}">'
                    f'<b class="hod-au-list-rank">{rank if rank is not None else ""}</b>{fleet}{marker}</span>'
                )
            # Estimate conservatively, including the blank rank slot and gaps.
            lines += max(1, ceil(sum(len(str(row['machine'])) * 9 + 34 for row in rows) / 600))
            content = ''.join(numbers) or '<span class="hod-au-neutral-text">—</span>'
            groups.append(
                f'<div class="hod-au-is-group"><strong>{CATEGORY_LABELS[category]}</strong>'
                f'<div class="hod-au-is-numbers">{content}</div></div>'
            )
        max_lines = max(max_lines, lines)
        columns.append(f'<section><h4>{title} <small>Only worst 50% ranked</small></h4>{"".join(groups)}</section>')
    height = 54 + max_lines * 20
    return (f'<div class="hod-au-is-section" style="height:{height}px">'
            f'{"".join(columns)}</div>'), height


def render_grids(data: FleetSummary) -> str:
    ordered = _ordered_machines(data['machines'])
    left, right = _split_tables(ordered)
    continued = _group_key(left[-1]) if left and right and _group_key(left[-1]) == _group_key(right[0]) else None
    tables = _table(left, data['category_averages']) + _table(right, data['category_averages'], continued)
    is_section, is_section_height = _is_number_section(data['machines'])
    units = max(_table_units(left), _table_units(right), 1)
    row_height = min(22, (588 - is_section_height - 7) // units)
    # Around 50 machines fit with 16px text. Denser sites retain a single
    # summary slide, with the height distributed across every filtered row.
    font_size = min(16, max(12, row_height - 2))
    period = f'{escape(data["start_date"])} to {escape(data["end_date"])}'
    overall = data.get('averages', {})
    ranked_count = sum(row['rank'] is not None for row in ordered)
    unavailable_count = sum(percentage_value(row.get('avail')) is None for row in ordered)
    shown = f'{len(ordered)} machines shown · {ranked_count} ranked'
    if unavailable_count:
        shown += f' · {unavailable_count} unavailable shown separately'
    empty = '' if ordered else '<div class="hod-au-empty">No machines match the selected filters.</div>'
    body = (
        f'<div class="hod-au-page-period">{period} · {shown}</div>'
        '<div class="hod-au-overall"><strong>Overall averages (all eligible)</strong>'
        f'<span>Availability {_average_pair(overall, "avail")}</span>'
        f'<span>Utilisation {_average_pair(overall, "util")}</span></div>'
        f'<div class="hod-au-grid-pair">{tables}</div>{empty}{is_section}'
        '<div class="hod-au-legend">'
        '<div><span><i class="hod-au-dot hod-au-production-dot"></i>Production fleet</span>'
        '<span><i class="hod-au-dot hod-au-spare-dot"></i>Spare fleet</span>'
        '<span>Average key: <b class="hod-au-production">Excluding spares</b> / '
        '<b class="hod-au-spare">Including spares</b></span>'
        '<span>List ranks: worst half per category / metric; unavailable last</span></div>'
        '<div><span>Availability: <i class="hod-au-dot hod-au-red-dot"></i>&lt;75% '
        '<i class="hod-au-dot hod-au-amber-dot"></i>75–&lt;85% '
        '<i class="hod-au-dot hod-au-green-dot"></i>≥85%</span>'
        '<span>Utilisation: <i class="hod-au-dot hod-au-red-dot"></i>&lt;70% '
        '<i class="hod-au-dot hod-au-amber-dot"></i>70–&lt;80% '
        '<i class="hod-au-dot hod-au-green-dot"></i>≥80%</span>'
        '<span>— Unavailable / not applicable</span></div></div>'
    )
    return (f'<style>{GRID_CSS}</style><div class="hod-au-grids"><div class="hod-au-grid-page" '
            f'style="--row-height:{row_height}px;--row-font:{font_size}px">{body}</div></div>')


GRID_CSS = """
.hod-au-grids { max-width:100%; }
.hod-au-grid-page { box-sizing:border-box; width:1500px; height:760px; padding:10px 12px;
    display:flex; flex-direction:column; gap:7px; background:#fff; color:#172033;
    font-family:Arial,sans-serif; line-height:1.1; }
.hod-au-page-period { font-size:15px; color:#526071; line-height:18px; }
.hod-au-overall { display:flex; align-items:center; gap:36px; font-size:18px;
    line-height:25px; border-bottom:1px solid #d5d9df; padding-bottom:5px; }
.hod-au-overall span { white-space:nowrap; }
.hod-au-grid-pair { display:grid; grid-template-columns:1fr 1fr; gap:18px; align-items:start; flex:1; min-height:0; }
.hod-au-is-section { box-sizing:border-box; flex-shrink:0; display:grid; grid-template-columns:1fr 1fr;
    gap:18px; padding:8px 10px; border:1px solid #d5d9df; border-radius:4px; background:#f7f8fa; }
.hod-au-is-section > section { min-width:0; }
.hod-au-is-section h4 { font-family:Arial,sans-serif; font-size:16px; font-weight:700;
    line-height:20px; margin:0 0 4px; }
.hod-au-is-group { display:grid; grid-template-columns:96px minmax(0,1fr); gap:8px;
    margin-top:4px; font-size:15px; line-height:20px; }
.hod-au-is-numbers { display:flex; flex-wrap:wrap; gap:0 10px; align-content:start; }
.hod-au-is-numbers > span { display:inline-flex; align-items:baseline; white-space:nowrap; font-weight:700; }
.hod-au-is-section h4 small { font-size:12px; font-weight:normal; margin-left:8px; }
.hod-au-list-rank { display:inline-block; min-width:18px; margin-right:3px; color:#526071;
    font-size:11px; text-align:right; }
.hod-au-is-numbers small { margin-left:3px; font-size:12px; }
.hod-au-fleet-table { width:100%; table-layout:fixed; border-collapse:collapse;
    font-size:var(--row-font); line-height:1; margin:0; }
.hod-au-rank-col { width:8%; }
.hod-au-fleet-col { width:36%; }
.hod-au-fleet-table th, .hod-au-fleet-table td { box-sizing:border-box; border:1px solid #d5d9df;
    padding:0 5px; text-align:center; height:var(--row-height); white-space:nowrap; }
.hod-au-fleet-table thead th { background:#17365d; color:white; height:26px; font-size:16px; }
.hod-au-fleet-table .hod-au-machine { text-align:left; font-weight:700; }
.hod-au-category th, .hod-au-category td { background:#e9edf3; font-weight:700; }
.hod-au-category th { text-align:left; }
.hod-au-continued { font-size:0.85em; font-weight:normal; }
.hod-au-rank span { box-sizing:border-box; display:inline-flex; align-items:center; justify-content:center;
    width:calc(var(--row-height) - 2px); height:calc(var(--row-height) - 2px);
    border:1px solid #7c8594; border-radius:50%; font-size:0.8em; }
.hod-au-production { color:#17365d; }
.hod-au-spare { color:#7030a0; }
.hod-au-red { background:#f8d8d5; color:#9f211b; }
.hod-au-amber { background:#ffebba; color:#805400; }
.hod-au-green { background:#d6efdf; color:#176239; }
.hod-au-neutral { background:#edf0f4; color:#6b7280; }
.hod-au-neutral-text { color:#6b7280; }
.hod-au-legend { font-size:14px; line-height:19px; border-top:1px solid #d5d9df; padding-top:6px; }
.hod-au-legend > div { display:flex; align-items:center; gap:24px; margin:2px 0; }
.hod-au-legend span { display:inline-flex; align-items:center; gap:5px; white-space:nowrap; }
.hod-au-dot { display:inline-block; width:10px; height:10px; border-radius:50%; flex-shrink:0; }
.hod-au-production-dot { background:#17365d; }
.hod-au-spare-dot { background:#7030a0; }
.hod-au-red-dot { background:#d63830; }
.hod-au-amber-dot { background:#d99400; }
.hod-au-green-dot { background:#229451; }
.hod-au-empty { font-size:18px; }
"""


# PowerPoint rendering

def _load_hod_pptx():
    global Presentation, MSO_SHAPE, MSO_ANCHOR, PP_ALIGN
    global Inches, Pt, RGBColor

    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor

SLIDE_WIDTH = 13.333
SLIDE_HEIGHT = 7.5
FONT_NAME = "Aptos"

BLACK = "050505"
WHITE = "FFFFFF"
MUTED = "AAB4C3"
RED = "E03124"
HEADING_YELLOW = "FFF200"

LOGO_PATH = (
    Path(__file__).resolve().parents[3]
    / "public"
    / "images"
    / "isambane_logo.png"
)


def build_hod_presentation(
    payload: dict,
    output: BinaryIO | BytesIO,
) -> None:
    """Build a PowerPoint from browser-captured ERP report sections.

    Expected payload format::

        {
            "site": "Koppie / Uitgevallen",
            "period_label": "01 Jul 2026 to 17 Jul 2026",
            "generated_by": "Administrator",
            "generated_at": "2026-07-17 13:00:00",
            "captured_slides": [
                {
                    "title": "HOD Production Summary",
                    "image_data": "data:image/jpeg;base64,..."
                },
                {
                    "title": "Availability & Utilisation - Koppie",
                    "image_data": "data:image/jpeg;base64,..."
                }
            ]
        }

    Each captured image is fitted proportionally onto a widescreen slide.
    This preserves the rendered ERP design instead of redrawing it with
    PowerPoint shapes.
    """

    _load_hod_pptx()
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_WIDTH)
    prs.slide_height = Inches(SLIDE_HEIGHT)

    site = str(payload.get("site") or "HOD Presentation")
    generated_by = str(payload.get("generated_by") or "Isambane")

    prs.core_properties.title = f"HOD Presentation - {site}"
    prs.core_properties.subject = (
        "HOD Production Summary and Availability & Utilisation"
    )
    prs.core_properties.author = generated_by

    captured_slides = payload.get("captured_slides") or []
    captured_slides = [
        item
        for item in captured_slides
        if isinstance(item, dict) and item.get("image_data")
    ]


    # HOD_FIXED_LANDSCAPE_16_9_V1
    # Keep every PowerPoint slide at standard widescreen size.
    # Dashboard images are fitted without cropping.
    from PIL import Image as _HodExportImage

    if not captured_slides:
        _add_error_slide(
            prs,
            "No captured report sections were supplied. "
            "Refresh the report and click Download Presentation again.",
        )
    else:
        for captured in captured_slides:
            image_bytes = _decode_image_data(captured.get("image_data"))
            if not image_bytes:
                continue

            slide = _blank_slide(prs)
            slide_title = str(
                captured.get("title")
                or site
            )
            slide_subtitle = str(
                captured.get("subtitle")
                or ""
            )
            slide_period = str(
                captured.get("period_label")
                or ""
            )
            heading_style = str(
                captured.get("heading_style")
                or ""
            )

            # Dashboard captures already include the complete branded heading.
            if heading_style == "dashboard":
                # Preserve original proportions across sites.
                # Pad shorter images instead of distorting them.
                with _HodExportImage.open(
                    BytesIO(image_bytes)
                ) as source_image:
                    dashboard_image = (
                        source_image.convert("RGB")
                    )

                                # HOD_POWERPOINT_BLACK_CANVAS_V1
# HOD_LANDSCAPE_IMAGE_FIT_V1
                # Preserve the complete image within a 16:9 canvas.
                # HOD_SHARP_EXPORT_ALIGNED_V1
                # Preserve native resolution in a 16:9 canvas.
                target_width = max(1600, dashboard_image.width)
                target_height = round(target_width * 9 / 16)

                if dashboard_image.height > target_height:
                    target_height = dashboard_image.height
                    target_width = round(target_height * 16 / 9)

                if target_width * target_height > 16000000:
                    raise ValueError(
                        "PowerPoint capture exceeds image safety limits."
                    )

                scale = min(
                    target_width / dashboard_image.width,
                    target_height / dashboard_image.height,
                )

                fitted_width = max(
                    1, round(dashboard_image.width * scale)
                )
                fitted_height = max(
                    1, round(dashboard_image.height * scale)
                )

                fitted_image = dashboard_image.resize(
                    (fitted_width, fitted_height),
                    _HodExportImage.Resampling.LANCZOS,
                )

                padded = _HodExportImage.new(
                    "RGB",
                    (target_width, target_height),
                    "#050505",
                )

                # HOD_NO_RIGHT_BLACK_FRAME_V1
                # Keep dashboard flush with the right and top edges.
                # Any remaining canvas padding stays left/bottom.
                padded.paste(
                    fitted_image,
                    (
                        target_width - fitted_width,
                        0,
                    ),
                )

                padded_output = BytesIO()
                # HOD_LOSSLESS_PNG_EXPORT_V2
                padded.save(
                    padded_output,
                    format="PNG",
                    optimize=True,
                )

                image_bytes = padded_output.getvalue()

                _add_image_fitted(
                    slide,
                    image_bytes,
                    top_inches=0,
                    height_inches=(
                        prs.slide_height / Inches(1)
                    ),
                    top_align=True,
                    side_margin_inches=0,
                    stretch_to_fill=True,
                )

                from pptx.oxml.xmlchemy import OxmlElement
                dashboard_image = slide.shapes[-1]

                # HOD_FIXED_SLIDE_BACKGROUND
                # Use the captured dashboard image as the actual slide
                # background, not as an independently movable picture.
                from pptx.oxml.ns import qn

                image_relationship = (
                    dashboard_image._element.blipFill.blip.get(
                        qn("r:embed")
                    )
                )

                if not image_relationship:
                    raise ValueError(
                        "Dashboard image relationship is missing."
                    )

                background = OxmlElement("p:bg")
                properties = OxmlElement("p:bgPr")
                image_fill = OxmlElement("a:blipFill")

                image_ref = OxmlElement("a:blip")
                image_ref.set(qn("r:embed"), image_relationship)

                stretch = OxmlElement("a:stretch")
                stretch.append(OxmlElement("a:fillRect"))

                image_fill.append(image_ref)
                image_fill.append(stretch)
                properties.append(image_fill)
                properties.append(OxmlElement("a:effectLst"))
                background.append(properties)

                slide_content = slide._element.cSld

                for existing_background in slide_content.findall(
                    qn("p:bg")
                ):
                    slide_content.remove(existing_background)

                slide_content.insert(0, background)

                # Remove the original movable image.
                # Hyperlinks remain as invisible clickable shapes.
                slide.shapes._spTree.remove(
                    dashboard_image._element
                )

                continue

            detailed_heading = bool(
                slide_subtitle
                or slide_period
            )

            engineering_heading = (
                heading_style
                == "engineering"
            )

            no_machines = captured.get("no_machines") is True

            hours_heading = (
                "Hours Based Performance"
                in slide_title
            )

            _add_slide_heading(
                slide,
                slide_title,
                subtitle=slide_subtitle,
                period_label=slide_period,
                heading_style=heading_style,
            )

            image_top = (
                0.58
                if hours_heading
                else (
                    0.80
                    if engineering_heading
                    else (
                        1.48
                        if detailed_heading
                        else 0.72
                    )
                )
            )

            image_bottom_margin = (
                0.08
                if hours_heading
                else (
                    0.28
                    if detailed_heading
                    else 0.18
                )
            )

            # Maintain clearance below the enlarged header logo
            # without changing the captured chart or its values.
            safe_image_top = max(
                image_top,
                0.92 if engineering_heading else (
                    0.86 if hours_heading else image_top
                ),
            )

            _add_image_fitted(
                slide,
                (
                    _trim_engineering_image(image_bytes)
                    if engineering_heading
                    else image_bytes
                ),
                top_inches=safe_image_top,
                height_inches=(
                    SLIDE_HEIGHT
                    - safe_image_top
                    - (0.42 if hours_heading else image_bottom_margin)
                ),
                top_align=(
                    engineering_heading
                    or hours_heading
                ),
                side_margin_inches=(
                    0.22
                    if hours_heading
                    else (
                        0.10
                        if engineering_heading
                        else (
                            0.22
                            if detailed_heading
                            else 0.0
                        )
                    )
                ),
                stretch_to_fill=False,
            )

            # Hours Based only: standardise the presentation image area.
            # Keep the whole captured image visible with no cropping.
            # This intentionally expands short chart images vertically.
            if hours_heading:
                for picture in slide.shapes:
                    if (
                        picture.shape_type == 13
                        and picture.width > Inches(5)
                    ):
                        picture.left = Inches(0.22)
                        picture.top = Inches(0.92)
                        picture.width = Inches(12.89)
                        picture.height = Inches(5.95)

            # Engineering only: extend the picture downwards.
            # Preserve its width and horizontal position.
            # Leave clearance above the black footer.
            if engineering_heading and not hours_heading and not no_machines:
                for picture in slide.shapes:
                    if (
                        picture.shape_type == 13
                        and picture.width > Inches(5)
                    ):
                        picture.left = Inches(0.22)
                        picture.top = Inches(0.92)
                        picture.width = Inches(12.90)
                        picture.height = Inches(5.95)

            if engineering_heading and not hours_heading and no_machines:
                for picture in slide.shapes:
                    if (
                        picture.shape_type == 13
                        and picture.width > Inches(5)
                    ):
                        picture.left = Inches(0.22)
                        picture.top = Inches(0.92)
                        picture.width = Inches(12.90)


        if not prs.slides:
            _add_error_slide(
                prs,
                "The report images could not be decoded. "
                "Refresh the report and try the download again.",
            )


    # Final layout adjustments for exported slides.
    for slide_number, export_slide in enumerate(prs.slides, start=1):

        slide_text = " ".join(
            shape.text
            for shape in export_slide.shapes
            if shape.has_text_frame
        )

        # White slide number in the bottom-right black border.
        _add_text(
            export_slide,
            str(slide_number),
            12.48,
            7.30,
            0.45,
            0.16,
            10,
            WHITE,
            align=PP_ALIGN.RIGHT,
        )

    # Move decorative borders into the slide layout.
    # Layout shapes cannot be selected in normal PowerPoint editing.
    from copy import deepcopy

    border_positions = {
        (0, 0, Inches(SLIDE_WIDTH), Inches(0.80)),
        (0, Inches(7.30), Inches(SLIDE_WIDTH), Inches(0.20)),
        (0, Inches(0.80), Inches(0.20),
         Inches(SLIDE_HEIGHT - 0.80)),
    }

    def is_fixed_border(shape):
        return (
            shape.left,
            shape.top,
            shape.width,
            shape.height,
        ) in border_positions

    first_slide_borders = [
        shape for shape in prs.slides[0].shapes
        if is_fixed_border(shape)
    ]

    if first_slide_borders:
        if len(first_slide_borders) != 3:
            raise ValueError(
                "Expected exactly three black border shapes."
            )

        layout = prs.slide_layouts[6]

        for shape in first_slide_borders:
            copied = deepcopy(shape._element)

            # Assign a unique ID within the slide layout.
            copied.xpath(".//p:cNvPr")[0].set(
                "id", str(layout.shapes._next_shape_id)
            )

            layout.shapes._spTree.append(copied)

        # Remove original movable borders from individual slides.
        for export_slide in prs.slides:
            for shape in list(export_slide.shapes):
                if is_fixed_border(shape):
                    shape._element.getparent().remove(
                        shape._element
                    )

    prs.save(output)
def _decode_image_data(value) -> bytes | None:
    if not value:
        return None

    if isinstance(value, bytes):
        return value

    text = str(value).strip()

    if not text:
        return None

    if text.startswith("data:"):
        marker = ";base64,"
        if marker not in text:
            return None
        text = text.split(marker, 1)[1]

    try:
        decoded = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error):
        return None

    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(decoded)) as image:
            width, height = image.size

            if (
                width <= 0
                or height <= 0
                or width > 12000
                or height > 12000
                or width * height > 16000000
            ):
                raise ValueError(
                    "Presentation image dimensions exceed safety limits."
                )

            if image.format not in ("JPEG", "PNG"):
                raise ValueError(
                    "Unsupported presentation image format."
                )

            image.verify()

    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Invalid presentation image.") from None

    return decoded



def _trim_engineering_image(image_bytes: bytes) -> bytes:
    """Trim empty engineering-chart margins so the graph fills the slide better."""
    from PIL import Image

    try:
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        width, height = image.size

        if width < 100 or height < 100:
            return image_bytes

        pixels = image.load()

        # Use the top-right corner as the background reference because the
        # captured engineering report usually has a light plain background there.
        bg_r, bg_g, bg_b = pixels[max(0, width - 5), 5]

        def is_background(rgb):
            r, g, b = rgb
            return (
                abs(r - bg_r) <= 12
                and abs(g - bg_g) <= 12
                and abs(b - bg_b) <= 12
            )

        top = 0
        bottom = height - 1
        left = 0
        right = width - 1

        # Find top boundary.
        for y in range(height):
            non_bg = 0
            for x in range(width):
                if not is_background(pixels[x, y]):
                    non_bg += 1
            if non_bg > max(12, width * 0.01):
                top = y
                break

        # Find bottom boundary.
        for y in range(height - 1, -1, -1):
            non_bg = 0
            for x in range(width):
                if not is_background(pixels[x, y]):
                    non_bg += 1
            if non_bg > max(12, width * 0.01):
                bottom = y
                break

        # Find left boundary.
        for x in range(width):
            non_bg = 0
            for y in range(height):
                if not is_background(pixels[x, y]):
                    non_bg += 1
            if non_bg > max(8, height * 0.01):
                left = x
                break

        # Find right boundary.
        for x in range(width - 1, -1, -1):
            non_bg = 0
            for y in range(height):
                if not is_background(pixels[x, y]):
                    non_bg += 1
            if non_bg > max(8, height * 0.01):
                right = x
                break

        # Add safe padding so labels stay visible.
        pad_x = max(16, int(width * 0.025))
        pad_top = max(14, int(height * 0.02))
        pad_bottom = max(20, int(height * 0.03))

        left = max(0, left - pad_x)
        right = min(width, right + pad_x)
        top = max(0, top - pad_top)
        bottom = min(height, bottom + pad_bottom)

        cropped_width = right - left
        cropped_height = bottom - top

        # Reject obviously bad crops.
        if cropped_width < width * 0.55:
            return image_bytes

        if cropped_height < height * 0.22:
            return image_bytes

        cropped = image.crop((left, top, right, bottom))

        output = BytesIO()
        cropped.save(output, format="PNG")
        return output.getvalue()

    except (OSError, ValueError, IndexError):
        return image_bytes


def _add_image_fitted(
    slide,
    image_bytes: bytes,
    *,
    top_inches: float = 0.0,
    height_inches: float = SLIDE_HEIGHT,
    top_align: bool = False,
    side_margin_inches: float = 0.0,
    stretch_to_fill: bool = False,
) -> None:
    image_stream = BytesIO(image_bytes)

    picture = slide.shapes.add_picture(
        image_stream,
        0,
        0,
    )

    side_margin = Inches(side_margin_inches)
    slide_w = Inches(
        SLIDE_WIDTH
        - (side_margin_inches * 2)
    )
    slide_h = Inches(height_inches)
    top_offset = Inches(top_inches)

    image_w = picture.width
    image_h = picture.height

    if stretch_to_fill:
        picture.left = side_margin
        picture.top = top_offset
        picture.width = slide_w
        picture.height = slide_h
        return

    if not image_w or not image_h:
        picture.left = 0
        picture.top = top_offset
        picture.width = slide_w
        picture.height = slide_h
        return

    scale = min(
        slide_w / image_w,
        slide_h / image_h,
    )

    fitted_w = int(image_w * scale)
    fitted_h = int(image_h * scale)

    picture.width = fitted_w
    picture.height = fitted_h
    picture.left = (
        side_margin
        + int((slide_w - fitted_w) / 2)
    )

    if top_align:
        picture.top = top_offset
    else:
        picture.top = (
            top_offset
            + int((slide_h - fitted_h) / 2)
        )



def _add_isambane_logo(slide) -> None:
    if not LOGO_PATH.exists():
        return

    slide.shapes.add_picture(
        str(LOGO_PATH),
        Inches(0.13),
        Inches(0.06),
        width=Inches(2.40),
        height=Inches(0.75),
    )


def _add_slide_heading(
    slide,
    title: str,
    *,
    subtitle: str = "",
    period_label: str = "",
    heading_style: str = "",
) -> None:
    detailed_heading = bool(subtitle or period_label)

    # Black header matching the reference PowerPoint.
    banner = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        0,
        0,
        Inches(SLIDE_WIDTH),
        Inches(0.80),
    )
    banner.fill.solid()
    banner.fill.fore_color.rgb = _rgb(BLACK)
    banner.line.fill.background()

    # The slide itself is white; no moveable white panel.
    # Keep a black bottom strip for slide numbers.

    footer = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        0,
        Inches(7.30),
        Inches(SLIDE_WIDTH),
        Inches(0.20),
    )
    footer.fill.solid()
    footer.fill.fore_color.rgb = _rgb(BLACK)
    footer.line.fill.background()

    # Black left border only; right side remains white.
    left_border = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        0,
        Inches(0.80),
        Inches(0.20),
        Inches(SLIDE_HEIGHT - 0.80),
    )
    left_border.fill.solid()
    left_border.fill.fore_color.rgb = _rgb(BLACK)
    left_border.line.fill.background()

    # White title in black header.
    _add_text(
        slide,
        title,
        2.70,
        0.10,
        10.20,
        0.48,
        17 if detailed_heading or heading_style == "engineering" else 20,
        HEADING_YELLOW,
        bold=True,
        align=PP_ALIGN.CENTER,
    )

    if subtitle:
        _add_text(
            slide,
            subtitle,
            0.55,
            0.82,
            12.23,
            0.42,
            16,
            "59647A",
            align=PP_ALIGN.CENTER,
            font_name="Calibri",
        )

    if period_label:
        _add_text(
            slide,
            period_label,
            0.75,
            1.16,
            3.00,
            0.34,
            14,
            BLACK,
            align=PP_ALIGN.LEFT,
            font_name="Arial",
        )

    # Add last so the logo is never hidden behind the header.
    _add_isambane_logo(slide)


def _blank_slide(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = _rgb(WHITE)
    return slide


def _add_error_slide(prs: Presentation, message: str) -> None:
    slide = _blank_slide(prs)

    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(0.70),
        Inches(2.25),
        Inches(11.93),
        Inches(2.30),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = _rgb("151515")
    shape.line.color.rgb = _rgb(RED)
    shape.line.width = Pt(1.2)

    _add_text(
        slide,
        "PRESENTATION COULD NOT BE GENERATED",
        1.05,
        2.65,
        11.25,
        0.45,
        22,
        WHITE,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _add_text(
        slide,
        message,
        1.25,
        3.25,
        10.85,
        0.75,
        13,
        MUTED,
        align=PP_ALIGN.CENTER,
    )


def _add_text(
    slide,
    text: str,
    x: float,
    y: float,
    w: float,
    h: float,
    font_size: float,
    colour: str,
    *,
    bold: bool = False,
    align=None,
    font_name: str | None = None,
):
    if align is None:
        _load_hod_pptx()
        align = PP_ALIGN.LEFT

    box = slide.shapes.add_textbox(
        Inches(x),
        Inches(y),
        Inches(w),
        Inches(h),
    )
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.margin_left = Inches(0.02)
    frame.margin_right = Inches(0.02)
    frame.margin_top = Inches(0.01)
    frame.margin_bottom = Inches(0.01)

    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    paragraph.space_before = Pt(0)
    paragraph.space_after = Pt(0)

    run = paragraph.add_run()
    run.text = str(text or "")
    run.font.name = font_name or FONT_NAME
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.color.rgb = _rgb(colour)
    return box



def _rgb(hex_colour: str) -> RGBColor:
    text = str(hex_colour or "000000").strip().lstrip("#")
    return RGBColor(
        int(text[0:2], 16),
        int(text[2:4], 16),
        int(text[4:6], 16),
    )
