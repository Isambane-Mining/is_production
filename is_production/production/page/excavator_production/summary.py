"""Read-only hourly excavator output and ADT allocations."""
from collections import defaultdict
from decimal import Decimal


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
