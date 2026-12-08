"""Bell Data Health: how healthy the Bell Fleetm IoT data is, and how it compares with the paper records."""

import frappe

from is_production.production.bell_iot.data import get_report_data

ROLES = ("System Manager", "Production Manager", "Production User", "Engineering Manager", "Engineering User", "Auditor")


@frappe.whitelist()
def get_report(location, from_date, to_date):
	frappe.only_for(ROLES)
	return get_report_data(location, from_date, to_date)
