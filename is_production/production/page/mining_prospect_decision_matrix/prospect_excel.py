"""Permission-controlled Mining Prospect Excel exports."""


import frappe

from frappe import _

from is_production.production.doctype.mining_prospect.prospect_security import (
    MANAGEMENT_ROLES,
    PROTECTED_DOCTYPES,
)


PROSPECT = "Mining Prospect"
CHECKLIST = "Mining Prospect Checklist"
SETTINGS = "Mining Prospect Scoring Settings"

EXPORT_TYPES = {
    "evaluation": (PROSPECT, SETTINGS),
    "checklist": (PROSPECT, CHECKLIST),
    "scoring": (SETTINGS,),
    "report": (PROSPECT, CHECKLIST, SETTINGS),
}


def require_export_access(export_type):

    user = frappe.session.user

    if user == "Guest" or (
        user != "Administrator"
        and not MANAGEMENT_ROLES.intersection(
            frappe.get_roles(user)
        )
    ):
        frappe.throw(
            _("You are not authorized to export Mining Prospect data."),
            frappe.PermissionError,
        )

    if export_type not in EXPORT_TYPES:
        frappe.throw(_("Invalid export type."))

    # Fail closed if legacy explicit shares exist.
    for doctype in PROTECTED_DOCTYPES:

        if frappe.db.count(
            "DocShare",
            {"share_doctype": doctype},
        ):
            frappe.throw(
                _("Unexpected document shares detected. Contact Administrator."),
                frappe.PermissionError,
            )

    for doctype in EXPORT_TYPES[export_type]:

        if not frappe.has_permission(
            doctype,
            ptype="read",
            user=user,
            ignore_share_permissions=True,
            throw=False,
        ):
            frappe.throw(
                _("Required document permission is missing."),
                frappe.PermissionError,
            )


@frappe.whitelist()
def export_excel(export_type: str):

    # Preserve existing dashboard requests.
    require_export_access(export_type)

    # Every button now downloads the complete workbook.
    from .prospect_matrix_workbook import export_complete_excel

    return export_complete_excel()
