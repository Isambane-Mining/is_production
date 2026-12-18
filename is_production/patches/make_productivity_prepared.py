"""Run the Productivity report as a prepared report.

A three-week run for one site takes 27 to 60 s. Migrate keeps a site's own prepared_report value,
so the report .json alone does not change existing sites.
"""

import frappe


def execute():
	if frappe.db.exists("Report", "Productivity"):
		frappe.db.set_value("Report", "Productivity", "prepared_report", 1)
