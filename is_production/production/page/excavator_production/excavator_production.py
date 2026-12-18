import re
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import getdate


@frappe.whitelist()
def get_data(site: str, prod_date: str, shift: str):
    frappe.has_permission("Hourly Production", "read", throw=True)
    if not site or not prod_date or shift not in ("Day", "Night"):
        frappe.throw(_("Select a site, production date and shift."))

    # Only fetch child rows belonging to documents visible to this user.
    parents = frappe.get_list(
        "Hourly Production",
        filters={"location": site, "prod_date": getdate(prod_date),
                 "shift": shift, "docstatus": ["<", 2]},
        fields=["name", "hour_slot", "hour_sort_key", "shift_num_hour"],
        order_by="hour_sort_key asc, creation asc",
        limit_page_length=0,
    )
    if not parents:
        return []

    def order(row):
        number = (row.shift_num_hour or "").split("-")[-1]
        return row.hour_sort_key or (int(number) if number.isdigit() else 0)

    parents.sort(key=order)
    return summarise(parents, _loads(parents))


def _loads(parents):
    return frappe.db.sql("""
        SELECT t.parent, t.asset_name_shoval, t.excavator_plant_no, t.asset_name_truck,
               t.truck_plant_no, t.exc_hauling_distance_meter, t.bcms, t.loads, a.asset_category
          FROM `tabTruck Loads` t
          LEFT JOIN `tabAsset` a ON a.name = t.asset_name_truck
         WHERE t.parenttype = 'Hourly Production' AND t.parentfield = 'truck_loads'
           AND t.parent IN %(parents)s
         ORDER BY t.parent, t.idx
    """, {"parents": tuple(row.name for row in parents)}, as_dict=True)


def summarise(parents, loads):
    hours = {row["name"]: {} for row in parents}
    for row in loads:
        machine = (row["excavator_plant_no"] or "").strip() or row["asset_name_shoval"]
        if not machine:
            continue
        entry = hours[row["parent"]].setdefault(machine, {
            "bcm": Decimal(0), "groups": defaultdict(set)
        })
        # All truck loads contribute to excavator output, including rigid trucks.
        entry["bcm"] += Decimal(str(row["bcms"] or 0))
        distance = (row["exc_hauling_distance_meter"] or "").strip()
        trucks = entry["groups"][distance]
        truck = (row["truck_plant_no"] or "").strip() or row["asset_name_truck"]
        if row["asset_category"] == "ADT" and truck:
            trucks.add(truck)

    result = []
    for parent in parents:
        machines = []
        for machine, entry in sorted(hours[parent["name"]].items()):
            groups = [{"distance": distance, "trucks": sorted(trucks)}
                      for distance, trucks in entry["groups"].items()]
            machines.append({"machine": machine, "bcm": float(entry["bcm"]), "groups": groups})
        result.append({"slot": parent["hour_slot"], "machines": machines})
    return result


def distance(value):
    """Return a label and midpoint in km. Never estimate open-ended ranges."""
    raw = (value or "").strip()
    match = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", raw)
    if match:
        start, end = map(int, match.groups())
        if 0 <= start <= end and end:
            return f"{start / 1000:g}–{end / 1000:g} km", (start + end) / 2000
    return (raw + " m" if raw else "Not recorded"), None


def fleet(row, field, fallback):
    return (row.get(field) or "").strip() or (row.get(fallback) or "").strip()


class Production:
    def __init__(self):
        self.trucks = set()
        self.planned = None
        self.loaded = set()
        self.by_hour = defaultdict(set)
        self.bcm = Decimal(0)
        self.loads = self.known = 0
        self.weighted_km = 0
        self.bands = set()

    def add(self, row, truck):
        self.bcm += Decimal(str(row.get("bcms") or 0))
        if truck:
            self.trucks.add(truck)
            self.by_hour[row.get("parent")].add(truck)
        loads = int(row.get("loads") or 0)
        if loads <= 0:
            return
        if truck:
            self.loaded.add((row.get("parent"), truck))
        self.loads += loads
        label, km = distance(row.get("exc_hauling_distance_meter"))
        if km is not None:
            self.bands.add(label.removesuffix(" km"))
            self.known += loads
            self.weighted_km += km * loads

    @property
    def average(self):
        return self.weighted_km / self.known if self.known else None

    def average_trucks(self, hours):
        # Recorded hours with no assignment contribute zero to the daily mean.
        return sum(map(len, self.by_hour.values())) / hours if hours else None


    def average_loaded(self, hours):
        return len(self.loaded) / hours if hours else None


def planned_assignments(site, day, parents):
    """Use the linked, readable site plan or the single matching date range."""
    doctype = "Monthly Production Planning"
    if not frappe.has_permission(doctype, "read"):
        return None
    refs = {p["month_prod_planning"] for p in parents if p.get("month_prod_planning")}
    if len(refs) > 1:
        return None
    filters = {"location": site, "docstatus": ["<", 2],
               "prod_month_start_date": ["<=", day], "prod_month_end_date": [">=", day]}
    if refs:
        filters["name"] = next(iter(refs))
    plans = frappe.get_list(doctype, filters=filters, fields=["name"], limit_page_length=2)
    if len(plans) != 1:
        return None
    return frappe.db.sql("""
        SELECT e.asset_name AS excavator_plant_no, link.excavator AS asset_name_shoval,
               a.asset_name AS truck_plant_no, link.truck AS asset_name_truck
          FROM `tabExcavator Truck Link` link
          LEFT JOIN `tabAsset` e ON e.name = link.excavator
          JOIN `tabAsset` a ON a.name = link.truck AND a.asset_category = 'ADT'
         WHERE link.parent = %s AND link.parenttype = 'Monthly Production Planning'
           AND link.parentfield = 'excavator_truck_assignments'
           AND COALESCE(link.excavator, '') != ''
    """, (plans[0]["name"],), as_dict=True)


def aggregate(loads, plan=None):
    machines = defaultdict(Production)
    total = Production()
    for row in loads:
        machine = fleet(row, "excavator_plant_no", "asset_name_shoval")
        truck = fleet(row, "truck_plant_no", "asset_name_truck")
        if not (machine and truck) and not (row.get("loads") or row.get("bcms")):
            continue
        if not machine or row.get("asset_category", "ADT") != "ADT":
            truck = ""
        machines[machine or "Unassigned"].add(row, truck)
        total.add(row, truck)
    if plan is not None:
        planned = defaultdict(set)
        site_trucks = set()
        for row in plan:
            machine = fleet(row, "excavator_plant_no", "asset_name_shoval")
            truck = fleet(row, "truck_plant_no", "asset_name_truck")
            if machine and truck:
                planned[machine].add(truck)
                site_trucks.add(truck)
        total.planned = len(site_trucks)
        for machine in set(machines) | set(planned):
            machines[machine].planned = len(planned[machine])
    return total, sorted(machines.items())


def recorded_hours(parents):
    hours = set()
    for row in parents:
        match = re.fullmatch(r"\s*(\d{1,2}):00\s*[-–]\s*(\d{1,2}):00\s*", row["hour_slot"] or "")
        if match:
            start, end = map(int, match.groups())
            if start < 24 and (start + 1) % 24 == end:
                hours.add(start)
    return len(hours)


@frappe.whitelist()
def daily_report(site: str, prod_date: str, pdf: int = 0):
    import base64
    from datetime import timedelta
    from io import BytesIO

    from .render_daily import render

    frappe.has_permission("Hourly Production", "read", throw=True)
    if not isinstance(site, str) or not site.strip() or not isinstance(prod_date, str) or not prod_date:
        frappe.throw(_("Select a site and production date."))
    day = getdate(prod_date)
    parents = frappe.get_list(
        "Hourly Production",
        filters={"location": site, "prod_date": day, "docstatus": ["<", 2]},
        fields=["name", "hour_slot", "month_prod_planning"], order_by="modified desc, name desc", limit_page_length=0,
    )
    if not parents:
        return None
    # Keep the newest visible document per operational hour.
    unique = {}
    for row in parents:
        if recorded_hours([row]):
            unique.setdefault(int(row["hour_slot"].split(":")[0]), row)
    if not unique:
        return None
    selected = list(unique.values())
    total, machines = aggregate(_loads(selected), planned_assignments(site, day, selected))
    hours = len(unique)
    period = f"{day:%d %b %Y}, 06:00 – {day + timedelta(days=1):%d %b %Y}, 06:00 SAST"
    pages = render(site, period, hours, total, machines)
    if pdf:
        output = BytesIO()
        pages[0].save(output, "PDF", resolution=180, quality=95,
                      save_all=True, append_images=pages[1:])
        return {"pdf": base64.b64encode(output.getvalue()).decode("ascii")}

    def encode(page):
        output = BytesIO()
        page.save(output, "PNG")
        return base64.b64encode(output.getvalue()).decode("ascii")

    return {"pages": [encode(page) for page in pages], "hours": hours}
