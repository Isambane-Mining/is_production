"""Remove the short-lived Bell Fleetm sync doctypes.

Bell data now comes from the Engineering app (API Bell Settings); the Bell Data
Health report reads it directly, so is_production no longer stores its own copy.
"""

import frappe


def execute():
	for doctype in ("Bell Fleetm Reading", "Bell Fleetm Settings", "Bell Fleetm Machine"):
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
