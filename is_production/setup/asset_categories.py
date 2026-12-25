"""Create the Asset Categories this app's reports and filters rely on.

These used to be a fixture, then were created against the site's ERPNext
company and chart of accounts. This app no longer depends on ERPNext: an
Asset Category is a plain master record owned by this app (Master Data
module) with no accounting rows, so categories can be created on any site.

Runs after install and after every migrate. Existing categories are never
touched, so sites that already have them keep their own data.
"""

import frappe

ASSET_CATEGORIES = ("Dozer", "ADT", "Excavator")


def ensure_asset_categories():
	if not frappe.db.table_exists("Asset Category"):
		# DocType not synced yet (e.g. very first install step); the next
		# migrate picks it up.
		return

	missing = [name for name in ASSET_CATEGORIES if not frappe.db.exists("Asset Category", name)]
	if not missing:
		return

	for name in missing:
		frappe.get_doc(
			{
				"doctype": "Asset Category",
				"asset_category_name": name,
			}
		).insert(ignore_permissions=True)

	frappe.logger("is_production").info("Asset Categories created: %s", ", ".join(missing))
