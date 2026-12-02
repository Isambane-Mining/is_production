import frappe


SETTINGS_DOCTYPE = "Mining Prospect Scoring Settings"

ALLOWED_ROLES = {
    "System Manager",
    "Mining Prospect Manager",
    "Project Manager",
    "Production Manager",
}


@frappe.whitelist()
def get_scoring_matrix():
    roles = set(frappe.get_roles())

    if not roles.intersection(ALLOWED_ROLES):
        frappe.throw(
            "You do not have access to the Scoring Matrix.",
            frappe.PermissionError,
        )

    settings = frappe.get_single(SETTINGS_DOCTYPE)
    settings.check_permission("read")

    if not settings.get("criteria"):
        return {
            "configured": False,
            "message": "Scoring configuration has not been initialized.",
        }

    criterion_fields = (
        "criterion_code",
        "criterion",
        "weight",
        "score_5",
        "score_4",
        "score_3",
        "score_2",
        "score_1",
        "evaluation_method",
    )

    fatal_flaw_fields = (
        "fatal_flaw_test",
        "typical_trigger",
        "action",
    )

    return {
        "configured": True,
        "can_edit": frappe.has_permission(
            SETTINGS_DOCTYPE,
            ptype="write",
            doc=settings,
        ),
        "criteria": [
            {
                field: row.get(field)
                for field in criterion_fields
            }
            for row in settings.criteria
        ],
        "fatal_flaws": [
            {
                field: row.get(field)
                for field in fatal_flaw_fields
            }
            for row in settings.fatal_flaws
        ],
        "total_weight": settings.total_weight,
        "coal_density": settings.coal_density,
        "geological_weight": settings.geological_weight,
        "legal_weight": settings.legal_weight,
    }


@frappe.whitelist()
def get_prospect_evaluation():
    from is_production.production.doctype.mining_prospect.prospect_scoring import (
        calculate_prospect,
        assign_ranks,
    )

    roles = set(frappe.get_roles())

    if not roles.intersection(ALLOWED_ROLES):
        frappe.throw(
            "You do not have access to Prospect Evaluation.",
            frappe.PermissionError,
        )

    prospect_doctype = "Mining Prospect"

    if not frappe.has_permission(
        prospect_doctype,
        ptype="read",
    ):
        frappe.throw(
            "Mining Prospect read permission is required.",
            frappe.PermissionError,
        )

    settings = frappe.get_single(SETTINGS_DOCTYPE)
    settings.check_permission("read")

    if not settings.get("criteria"):
        return {
            "configured": False,
            "message": "Scoring configuration is unavailable.",
            "rows": [],
        }

    # get_list respects Frappe record permissions.
    records = frappe.get_list(
        prospect_doctype,
        fields=["name"],
        order_by="prospect_name asc, name asc",
        limit_page_length=0,
    )

    fields = (
        "name",
        "prospect_name",
        "infrastructure_risk",
        "environmental_risk",
        "depth_to_coal",
        "raw_cv",
        "ash",
        "estimated_yield",
        "coal_quality",
        "strip_ratio_method",
        "manual_strip_ratio",
        "strip_ratio_override_reason",
        "access_to_reserve",
        "market",
        "fatal_flaw",
        "fatal_flaw_description",
        "comments",
    )

    results = []

    for record in records:
        prospect = frappe.get_doc(
            prospect_doctype,
            record.name,
        )

        prospect.check_permission("read")

        calculated = calculate_prospect(
            prospect,
            settings,
        )

        row = {
            field: prospect.get(field)
            for field in fields
        }

        row["coal_seams"] = [
            {
                "seam_number": seam.seam_number,
                "seam_name": seam.seam_name,
                "present": seam.present,
                "thickness": seam.thickness,
            }
            for seam in prospect.get("coal_seams") or []
        ]

        row["can_edit"] = frappe.has_permission(
            prospect_doctype,
            ptype="write",
            doc=prospect,
        )

        row.update(calculated)

        results.append(row)

    assign_ranks(results)

    return {
        "configured": True,
        "can_create": frappe.has_permission(
            prospect_doctype,
            ptype="create",
        ),
        "total_records": len(results),
        "rows": results,
    }


@frappe.whitelist()
def get_prospect_checklist():
    from is_production.production.doctype.mining_prospect_checklist.checklist_scoring import (
        REQUIREMENTS,
        MAXIMUM_SCORE,
        calculate_legal_confidence,
    )

    roles = set(frappe.get_roles())

    if not roles.intersection(ALLOWED_ROLES):
        frappe.throw(
            "You do not have access to the Prospect Checklist.",
            frappe.PermissionError,
        )

    prospect_doctype = "Mining Prospect"
    checklist_doctype = "Mining Prospect Checklist"

    for doctype in (prospect_doctype, checklist_doctype):

        if not frappe.has_permission(
            doctype,
            ptype="read",
        ):
            frappe.throw(
                f"{doctype} read permission is required.",
                frappe.PermissionError,
            )

    prospects = frappe.get_list(
        prospect_doctype,
        fields=["name", "prospect_name"],
        order_by="prospect_name asc, name asc",
        limit_page_length=0,
    )

    can_create = frappe.has_permission(
        checklist_doctype,
        ptype="create",
    )

    results = []

    for record in prospects:

        prospect = frappe.get_doc(
            prospect_doctype,
            record.name,
        )

        prospect.check_permission("read")

        prospect_can_edit = frappe.has_permission(
            prospect_doctype,
            ptype="write",
            doc=prospect,
        )

        row = {
            "prospect_id": prospect.name,
            "prospect_name": prospect.prospect_name,
            "checklist_id": None,
            "checklist_exists": False,
            "can_create": False,
            "can_edit": False,
            "requirements": [],
            "confirmed_count": None,
            "outstanding_count": None,
            "total_score": None,
            "maximum_score": MAXIMUM_SCORE,
            "legal_confidence": None,
        }

        checklists = frappe.get_list(
            checklist_doctype,
            filters={
                "mining_prospect": prospect.name
            },
            fields=["name"],
            limit_page_length=2,
        )

        if len(checklists) > 1:
            frappe.throw(
                "Duplicate prospect checklist detected."
            )

        if not checklists:

            # An inaccessible checklist must not be
            # treated as an uncreated checklist.

            exists = frappe.db.exists(
                checklist_doctype,
                {
                    "mining_prospect": prospect.name
                },
            )

            if exists:
                continue

            row["can_create"] = bool(
                can_create and prospect_can_edit
            )

            row["requirements"] = [
                {
                    "code": code,
                    "label": label,
                    "checked": None,
                    "comments": None,
                    "score": None,
                }
                for code, label in REQUIREMENTS
            ]

            results.append(row)

            continue

        checklist = frappe.get_doc(
            checklist_doctype,
            checklists[0].name,
        )

        checklist.check_permission("read")

        calculated = calculate_legal_confidence(
            checklist
        )

        row.update({
            "checklist_id": checklist.name,
            "checklist_exists": True,
            "can_edit": bool(
                prospect_can_edit
                and frappe.has_permission(
                    checklist_doctype,
                    ptype="write",
                    doc=checklist,
                )
            ),
            "confirmed_count":
                calculated["confirmed_count"],
            "outstanding_count":
                calculated["outstanding_count"],
            "total_score":
                calculated["total_score"],
            "maximum_score":
                calculated["maximum_score"],
            "legal_confidence":
                calculated["legal_confidence"],
        })

        row["requirements"] = [
            {
                "code": code,
                "label": label,
                "checked": bool(int(checklist.get(code))),
                "comments": checklist.get(
                    f"{code}_comments"
                ),
                "score": calculated["scores"][code],
            }
            for code, label in REQUIREMENTS
        ]

        results.append(row)

    return {
        "requirements": [
            {
                "code": code,
                "label": label,
            }
            for code, label in REQUIREMENTS
        ],
        "total_records": len(results),
        "rows": results,
    }


@frappe.whitelist()
def get_prospect_report():
    from is_production.production.doctype.mining_prospect.report_scoring import (
        calculate_report_rows,
    )

    roles = set(frappe.get_roles())

    if not roles.intersection(ALLOWED_ROLES):
        frappe.throw(
            "You do not have access to the Prospect Report.",
            frappe.PermissionError,
        )

    configuration = get_scoring_matrix()

    if not configuration.get("configured"):
        return {
            "configured": False,
            "message": "Scoring configuration is unavailable.",
            "rows": [],
        }

    evaluation = get_prospect_evaluation()

    if not evaluation.get("configured"):
        return {
            "configured": False,
            "message": "Prospect evaluation is unavailable.",
            "rows": [],
        }

    checklist = get_prospect_checklist()

    geological_weight = configuration["geological_weight"]
    legal_weight = configuration["legal_weight"]

    rows = calculate_report_rows(
        evaluation["rows"],
        checklist["rows"],
        geological_weight,
        legal_weight,
    )

    return {
        "configured": True,
        "geological_weight": geological_weight,
        "legal_weight": legal_weight,
        "total_records": len(rows),
        "eligible_count": sum(
            row["eligible_for_rank"]
            for row in rows
        ),
        "rejected_count": sum(
            row["priority"] == "REJECT / HOLD"
            for row in rows
        ),
        "incomplete_count": sum(
            row["priority"] == "INCOMPLETE"
            for row in rows
        ),
        "rows": rows,
    }
