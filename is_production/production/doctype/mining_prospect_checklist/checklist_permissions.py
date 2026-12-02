"""Checklist access follows the linked Mining Prospect."""

import frappe


PROSPECT_DOCTYPE = "Mining Prospect"

READ_TYPES = {
    "read",
    "select",
    "print",
    "report",
    "export",
    "email",
}

WRITE_TYPES = {
    "create",
    "write",
    "delete",
}


def has_checklist_permission(doc, ptype=None, user=None):
    """
    Restrict checklist access through its linked prospect.

    Native Frappe DocType permissions remain applicable.
    This hook does not replace role permissions.
    """

    user = user or frappe.session.user
    ptype = ptype or "read"

    prospect = doc.get("mining_prospect")

    if not prospect:
        return False

    if not frappe.db.exists(PROSPECT_DOCTYPE, prospect):
        return False

    if ptype not in READ_TYPES | WRITE_TYPES:
        return False

    if not frappe.has_permission(
        PROSPECT_DOCTYPE,
        ptype="read",
        doc=prospect,
        user=user,
        ignore_share_permissions=True,
    ):
        return False

    if ptype in WRITE_TYPES:

        if not frappe.has_permission(
            PROSPECT_DOCTYPE,
            ptype="write",
            doc=prospect,
            user=user,
            ignore_share_permissions=True,
        ):
            return False

    # Allow Frappe to continue evaluating native role permissions.
    return True


def checklist_query_condition(user=None, doctype=None):
    """
    Restrict Checklist list queries to readable prospects.
    """

    user = user or frappe.session.user

    if user == "Administrator":
        return ""

    if not frappe.has_permission(
        PROSPECT_DOCTYPE,
        ptype="read",
        user=user,
    ):
        return "1=0"

    prospects = frappe.get_list(
        PROSPECT_DOCTYPE,
        pluck="name",
        limit_page_length=0,
        user=user,
    )

    allowed = [
        name
        for name in prospects
        if frappe.has_permission(
            PROSPECT_DOCTYPE,
            ptype="read",
            doc=name,
            user=user,
            ignore_share_permissions=True,
        )
    ]

    if not allowed:
        return "1=0"

    escaped = ", ".join(
        frappe.db.escape(name)
        for name in allowed
    )

    return (
        "`tabMining Prospect Checklist`."
        f"`mining_prospect` IN ({escaped})"
    )
