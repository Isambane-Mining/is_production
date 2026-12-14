"""Read-only hauling setup history. A recorded setup may be carried forward.

Production dates are operational dates: Night-12 follows Night-1 on the
same prod_date, even when the clock passes midnight. Simultaneous ranges
on different truck rows form one excavator setup, not successive edits.
"""
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate, nowdate


@frappe.whitelist()
def get_data(from_date=None, to_date=None):
    frappe.has_permission('Hourly Production', 'read', throw=True)
    today = getdate(nowdate())
    try:
        start = getdate(from_date) if from_date else today.replace(day=1)
        end = getdate(to_date) if to_date else today
    except (ValueError, TypeError):
        frappe.throw(_('Select valid dates.'))
    if end < start or (end - start).days >= 366:
        frappe.throw(_('Select a date range of 1 to 366 days.'))

    # get_list applies role, owner, sharing and User Permission conditions.
    # Site membership comes from production history/planning, never arbitrary
    # equipment, office or workshop Locations with no production connection.
    site_names = set(frappe.get_list(
        'Hourly Production', filters={'docstatus': ['<', 2]},
        pluck='location', group_by='location', limit_page_length=0))
    if frappe.has_permission('Monthly Production Planning', 'read'):
        site_names.update(frappe.get_list(
            'Monthly Production Planning', filters={'docstatus': ['<', 2]},
            pluck='location', group_by='location', limit_page_length=0))
    locations = frappe.get_list('Location', pluck='name', limit_page_length=0)
    sites = sorted(site_names.intersection(locations) - {None, ''})
    if not sites:
        return build_heatmap([], start, end, [])

    # Use Frappe's permission-filtered parent SELECT as a SQL subquery so
    # child rows never bypass document access, including baseline history.
    parents = frappe.get_list(
        'Hourly Production',
        fields=['name', 'location', 'prod_date', 'shift', 'shift_num_hour', 'hour_sort_key', 'creation'],
        filters={'docstatus': ['<', 2], 'prod_date': ['<=', end], 'location': ['in', sites]},
        order_by='name', limit_page_length=0, run=False)
    readings = frappe.db.sql(f"""
        WITH setups AS (
            SELECT DISTINCT hp.name AS document, hp.location, hp.prod_date,
                hp.shift, hp.creation,
                CASE hp.shift WHEN 'Night' THEN 3 WHEN 'Afternoon' THEN 2 ELSE 1 END AS shift_order,
                COALESCE(NULLIF(hp.hour_sort_key, 0),
                    CAST(SUBSTRING_INDEX(hp.shift_num_hour, '-', -1) AS UNSIGNED), 0) AS hour,
                NULLIF(TRIM(t.asset_name_shoval), '') AS machine,
                COALESCE(NULLIF(t.excavator_plant_no, ''), t.asset_name_shoval, '') AS machine_label,
                d.name AS distance
            FROM ({parents}) hp
            JOIN `tabTruck Loads` t ON t.parent = hp.name
                AND t.parenttype = 'Hourly Production' AND t.parentfield = 'truck_loads'
            JOIN `tabHauling Distance Meter` d ON d.name = TRIM(t.exc_hauling_distance_meter)
                AND d.from_distance >= 0 AND d.to_distance > d.from_distance
        ), prior AS (
            SELECT setups.*, DENSE_RANK() OVER (
                PARTITION BY location, machine
                ORDER BY prod_date DESC, shift_order DESC, hour DESC, creation DESC, document DESC
            ) AS recency
            FROM setups WHERE prod_date < %(start)s
        )
        SELECT document, location, prod_date, shift, hour, machine, machine_label, distance,
            shift_order, creation FROM setups WHERE prod_date >= %(start)s
        UNION ALL
        SELECT document, location, prod_date, shift, hour, machine, machine_label, distance,
            shift_order, creation FROM prior WHERE recency = 1
        ORDER BY location, prod_date, shift_order, hour, creation, document, machine, distance
    """, {'start': start}, as_dict=True)
    return build_heatmap(sites, start, end, readings)


def build_heatmap(sites, start, end, readings):
    """Collapse truck duplicates and compare consecutive recorded excavator setups.

    Input is ordered by operational date, shift, hour, creation and document.
    Blanks do not reset a known setup; a missing day is still red. All ranges
    within the same parent/excavator are compared as a set to avoid false
    changes from the SQL row order. No authorship claim is made for copies.
    """
    dates = [(start + timedelta(days=i)).isoformat() for i in range((end-start).days + 1)]
    cells = {site: {day: {'date': day, 'captured': False, 'changed': False,
                         'excavators': [], 'changes': []} for day in dates} for site in sites}
    snapshots = {}
    labels = {}
    for row in readings:
        key = (row['location'], str(row['prod_date']), row['document'], row['machine'])
        snapshots.setdefault(key, set()).add(row['distance'])
        labels[(row['location'], row['machine'])] = row.get('machine_label') or row['machine'] or 'Unassigned excavator'
    previous = {}
    daily = defaultdict(lambda: defaultdict(set))
    for (site, day, document, machine), distances in snapshots.items():
        key = (site, machine)
        prior = previous.get(key)
        if machine:
            previous[key] = (day, distances)
        if site not in cells or day not in cells[site]:
            continue
        cell = cells[site][day]
        cell['captured'] = True
        daily[(site, day)][machine].update(distances)
        if machine and prior and prior[1] != distances:
            cell['changed'] = True
            cell['changes'].append({'excavator': labels[key], 'previous_date': prior[0],
                                    'from': sorted(prior[1]), 'to': sorted(distances)})
    for (site, day), machines in daily.items():
        cells[site][day]['excavators'] = [
            {'asset': machine, 'label': labels[(site, machine)], 'distances': sorted(distances)}
            for machine, distances in sorted(machines.items(), key=lambda item: item[0] or '')]
    return {'dates': dates, 'sites': [{'site': site, 'days': list(cells[site].values())} for site in sites]}
