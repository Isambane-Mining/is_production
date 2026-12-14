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
    loads = frappe.db.sql("""
        SELECT t.parent, t.asset_name_shoval, t.excavator_plant_no, t.asset_name_truck,
               t.truck_plant_no, t.exc_hauling_distance_meter, t.bcms, a.asset_category
          FROM `tabTruck Loads` t
          LEFT JOIN `tabAsset` a ON a.name = t.asset_name_truck
         WHERE t.parenttype = 'Hourly Production' AND t.parentfield = 'truck_loads'
           AND t.parent IN %(parents)s
         ORDER BY t.parent, t.idx
    """, {"parents": tuple(row.name for row in parents)}, as_dict=True)
    return summarise(parents, loads)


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
