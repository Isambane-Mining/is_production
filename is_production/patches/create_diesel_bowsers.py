import frappe


def execute():
    """Create the 'Diesel Bowsers' Asset Category when it is missing.

    Earlier versions of this patch built the category against ERPNext: they
    read the default company from Global Defaults and attached a Fixed Asset
    ledger from the company's chart of accounts. This app is fully decoupled
    from ERPNext now, so the category is a plain master record (Master Data
    module) with no account rows.
    """
    if not frappe.db.table_exists("Asset Category"):
        return

    if frappe.db.exists("Asset Category", "Diesel Bowsers"):
        return

    frappe.get_doc(
        {
            "doctype": "Asset Category",
            "asset_category_name": "Diesel Bowsers",
        }
    ).insert(ignore_permissions=True)
