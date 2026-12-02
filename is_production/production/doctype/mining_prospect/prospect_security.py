"""Security restrictions for Mining Prospect records."""

import frappe

from frappe import _


MANAGEMENT_ROLES = frozenset({
    "System Manager",
    "Mining Prospect Manager",
    "Project Manager",
})

PROTECTED_DOCTYPES = frozenset({
    "Mining Prospect",
    "Mining Prospect Checklist",
    "Mining Prospect Scoring Settings",
})


def validate_prospect_share(
    doc, method=None, docshare=None
):
    """Prevent native shares from granting additional access."""

    if doc.doctype in PROTECTED_DOCTYPES:

        frappe.throw(
            _(
                "Explicit document sharing is not allowed for "
                "Mining Prospect records. Access is controlled by permissions."
            ),
            frappe.PermissionError,
        )


def ensure_prospect_roles():
    """Create missing prospect roles without changing existing roles."""

    for role_name in (
        "Mining Prospect Manager",
        "Project Manager",
    ):

        if frappe.db.exists("Role", role_name):
            continue

        frappe.get_doc({
            "doctype": "Role",
            "role_name": role_name,
            "desk_access": 1,
        }).insert(ignore_permissions=True)
