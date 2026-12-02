"""Controlled import of privately transferred mining prospect assessments."""

import hashlib
from copy import deepcopy
import json
from decimal import Decimal
from pathlib import Path

import frappe

from .mining_prospect_calculations import calculate_prospect
from .mining_prospect_calculations import calculate_report_rows

from .mining_prospect_calculations import (
    REQUIREMENTS,
    calculate_legal_confidence,
)

from ..page.mining_prospect_decision_matrix.mining_prospect_decision_matrix import (
    get_scoring_matrix,
    get_prospect_report,
)


PROSPECT = "Mining Prospect"
CHECKLIST = "Mining Prospect Checklist"
SETTINGS = "Mining Prospect Scoring Settings"

PROSPECT_FIELDS = (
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

SEAM_FIELDS = (
    "seam_number",
    "seam_name",
    "present",
    "thickness",
)

CHECKLIST_FIELDS = tuple(
    field
    for code, label in REQUIREMENTS
    for field in (code, f"{code}_comments")
)

CONFIG_FIELDS = (
    "coal_density",
    "geological_weight",
    "legal_weight",
    "criteria",
    "fatal_flaws",
)

REPORT_FIELDS = (
    "prospect_name",
    "geological_confidence",
    "legal_confidence",
    "weighted_score",
    "priority",
    "rank",
    "fatal_flaw",
    "fatal_flaw_description",
    "strip_ratio",
    "comments",
    "eligible_for_rank",
)

NUMERIC_REPORT_FIELDS = {
    "geological_confidence",
    "legal_confidence",
    "weighted_score",
    "rank",
    "strip_ratio",
}


def require(condition, message):
    if not condition:
        frappe.throw(message)


def exact_fields(data, fields, label):
    require(
        isinstance(data, dict)
        and set(data) == set(fields),
        f"Unexpected or missing fields: {label}.",
    )


def reject_duplicate_keys(pairs):
    result = {}

    for key, value in pairs:
        require(key not in result, "Duplicate JSON key.")
        result[key] = value

    return result


def reject_constant(value):
    frappe.throw("Non-finite JSON number is not permitted.")


def load_package(path, sha256):
    source = Path(path).expanduser()

    require(
        source.is_absolute() and source.is_file(),
        "An absolute deployment file path is required.",
    )

    require(
        not source.is_symlink(),
        "Symbolic links are not accepted.",
    )

    require(
        source.stat().st_size <= 5 * 1024 * 1024,
        "Deployment package exceeds the permitted size.",
    )

    content = source.read_bytes()

    require(
        hashlib.sha256(content).hexdigest() == sha256.lower(),
        "Deployment package checksum mismatch.",
    )

    payload = json.loads(
        content.decode("utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_constant,
    )

    validate_package(payload)

    return payload


def validate_package(payload):
    exact_fields(
        payload,
        (
            "schema_version",
            "source_site",
            "exported_at",
            "counts",
            "scoring_configuration",
            "records",
            "expected_report",
        ),
        "deployment package",
    )

    require(
        type(payload["schema_version"]) is int
        and payload["schema_version"] == 1,
        "Unsupported deployment schema.",
    )

    records = payload["records"]

    require(
        isinstance(records, list) and 0 < len(records) <= 1000,
        "Invalid prospect record count.",
    )

    seen_names = set()
    seen_ids = set()
    seam_count = 0

    for record in records:
        exact_fields(
            record,
            ("source_id", "prospect", "checklist"),
            "prospect record",
        )

        source_id = record["source_id"]

        require(
            isinstance(source_id, str) and bool(source_id),
            "Invalid source identifier.",
        )

        require(
            source_id not in seen_ids,
            "Duplicate source identifier.",
        )

        seen_ids.add(source_id)

        prospect = record["prospect"]

        exact_fields(
            prospect,
            (*PROSPECT_FIELDS, "coal_seams"),
            "prospect business fields",
        )

        for field in PROSPECT_FIELDS:
            require(
                prospect[field] is None
                or isinstance(prospect[field], str),
                f"Invalid prospect field type: {field}.",
            )

        name = prospect["prospect_name"]

        require(
            isinstance(name, str)
            and bool(name.strip())
            and name == name.strip(),
            "Invalid prospect name.",
        )

        require(
            name.casefold() not in seen_names,
            "Duplicate prospect name in deployment package.",
        )

        seen_names.add(name.casefold())

        seams = prospect["coal_seams"]

        require(
            isinstance(seams, list) and len(seams) <= 6,
            "Invalid coal seam collection.",
        )

        for seam in seams:
            exact_fields(seam, SEAM_FIELDS, "coal seam")

            for value in seam.values():
                require(
                    value is None or isinstance(value, str),
                    "Invalid coal seam field type.",
                )

        seam_count += len(seams)

        checklist = record["checklist"]

        exact_fields(
            checklist,
            CHECKLIST_FIELDS,
            "legal checklist",
        )

        for code, label in REQUIREMENTS:
            require(
                type(checklist[code]) is int
                and checklist[code] in (0, 1),
                "Invalid legal checklist selection.",
            )

            require(
                checklist[f"{code}_comments"] is None
                or isinstance(
                    checklist[f"{code}_comments"], str
                ),
                "Invalid checklist comments.",
            )

    require(
        payload["counts"] == {
            "prospects": len(records),
            "coal_seams": seam_count,
            "checklists": len(records),
        },
        "Deployment record counts do not reconcile.",
    )

    exact_fields(
        payload["scoring_configuration"],
        CONFIG_FIELDS,
        "scoring configuration",
    )

    report = payload["expected_report"]

    require(
        isinstance(report, dict)
        and report.get("configured") is True
        and isinstance(report.get("rows"), list),
        "Invalid expected report.",
    )

    require(
        len(report["rows"]) == len(records),
        "Expected Report count mismatch.",
    )

    require(
        {row["prospect_id"] for row in report["rows"]}
        == seen_ids,
        "Expected Report identifiers do not reconcile.",
    )

    name_by_id = {
        record["source_id"]:
            record["prospect"]["prospect_name"]
        for record in records
    }

    for row in report["rows"]:
        require(
            row["prospect_name"]
            == name_by_id[row["prospect_id"]],
            "Expected Report prospect relationship mismatch.",
        )


def selected_fields(doc, fields):
    return {
        field: doc.get(field)
        for field in fields
    }


def prospect_values(doc):
    values = selected_fields(doc, PROSPECT_FIELDS)

    values["coal_seams"] = [
        selected_fields(seam, SEAM_FIELDS)
        for seam in doc.get("coal_seams") or []
    ]

    return values


def normalize(value):
    if isinstance(value, dict):
        return {
            key: normalize(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [normalize(item) for item in value]

    if value == "":
        return None

    return value


def equivalent(left, right):
    return normalize(left) == normalize(right)


def verify_report(actual, expected):
    actual_rows = {
        row["prospect_name"]: row
        for row in actual
    }

    expected_rows = {
        row["prospect_name"]: row
        for row in expected
    }

    require(
        len(actual) == len(actual_rows)
        and len(expected) == len(expected_rows)
        and set(actual_rows) == set(expected_rows),
        "Calculated Report prospects do not reconcile.",
    )

    for name, row in actual_rows.items():
        baseline = expected_rows[name]

        for field in REPORT_FIELDS:
            left = row[field]
            right = baseline[field]

            if (
                field in NUMERIC_REPORT_FIELDS
                and left is not None
                and right is not None
            ):
                matches = (
                    abs(
                        Decimal(str(left))
                        - Decimal(str(right))
                    )
                    <= Decimal("0.00000001")
                )
            else:
                matches = equivalent(left, right)

            require(
                matches,
                f"Report reconciliation failed: {name}, {field}.",
            )


def verify_report_counts(rows, expected):
    counts = {
        "total_records": len(rows),
        "eligible_count": sum(
            row["eligible_for_rank"] for row in rows
        ),
        "rejected_count": sum(
            row["priority"] == "REJECT / HOLD"
            for row in rows
        ),
        "incomplete_count": sum(
            row["priority"] == "INCOMPLETE"
            for row in rows
        ),
    }

    for field, value in counts.items():
        require(
            expected.get(field) == value,
            f"Report summary mismatch: {field}.",
        )


def verify_configuration(payload):
    settings = frappe.get_single(SETTINGS)

    settings.validate()

    current = get_scoring_matrix()

    require(
        current.get("configured") is True,
        "Destination scoring configuration is unavailable.",
    )

    require(
        equivalent(
            selected_fields(current, CONFIG_FIELDS),
            payload["scoring_configuration"],
        ),
        "Destination scoring configuration differs from export.",
    )

    for field in ("geological_weight", "legal_weight"):
        require(
            current[field]
            == payload["expected_report"].get(field),
            f"Expected Report configuration mismatch: {field}.",
        )

    return settings


def prepare_records(payload, settings):
    prepared = []

    geological_rows = []
    legal_rows = []

    for record in payload["records"]:
        prospect = frappe.get_doc({
            "doctype": PROSPECT,
            **deepcopy(record["prospect"]),
        })

        prospect.validate()

        geological_rows.append({
            "name": record["source_id"],
            "prospect_name": prospect.prospect_name,
            "fatal_flaw": prospect.fatal_flaw,
            "fatal_flaw_description":
                prospect.fatal_flaw_description,
            "comments": prospect.comments,
            **calculate_prospect(prospect, settings),
        })

        legal_rows.append({
            "prospect_id": record["source_id"],
            **calculate_legal_confidence(record["checklist"]),
        })

        prepared.append((record, prospect))

    rows = calculate_report_rows(
        geological_rows,
        legal_rows,
        settings.geological_weight,
        settings.legal_weight,
    )

    verify_report(
        rows,
        payload["expected_report"]["rows"],
    )

    verify_report_counts(rows, payload["expected_report"])

    return prepared


def plan_import(prepared):
    incoming_names = {
        prospect.prospect_name
        for record, prospect in prepared
    }

    existing_names = frappe.get_all(
        PROSPECT,
        pluck="prospect_name",
        limit_page_length=0,
    )

    require(
        set(existing_names).issubset(incoming_names),
        "Destination contains additional mining prospects. "
        "Manual reconciliation is required.",
    )

    plan = []

    for record, prospect in prepared:
        matches = frappe.get_all(
            PROSPECT,
            filters={
                "prospect_name": prospect.prospect_name,
            },
            pluck="name",
            limit_page_length=2,
        )

        require(
            len(matches) <= 1,
            "Duplicate destination prospect detected.",
        )

        if not matches:
            plan.append(("insert", record, prospect))
            continue

        existing = frappe.get_doc(PROSPECT, matches[0])

        existing.check_permission("read")

        require(
            equivalent(
                prospect_values(existing),
                record["prospect"],
            ),
            f"Existing prospect conflict: "
            f"{prospect.prospect_name}.",
        )

        links = frappe.get_all(
            CHECKLIST,
            filters={"mining_prospect": existing.name},
            pluck="name",
            limit_page_length=2,
        )

        require(
            len(links) == 1,
            f"Missing or duplicate destination checklist: "
            f"{prospect.prospect_name}.",
        )

        checklist = frappe.get_doc(CHECKLIST, links[0])

        checklist.check_permission("read")

        require(
            equivalent(
                selected_fields(checklist, CHECKLIST_FIELDS),
                record["checklist"],
            ),
            f"Existing checklist conflict: "
            f"{prospect.prospect_name}.",
        )

        checklist.validate()

        plan.append(("skip", record, existing))

    return plan


def run(
    path,
    sha256,
    destination_site,
    apply=False,
    confirm=None,
):
    """Administrator CLI utility; dry run by default.

    Actual imports must be run in a dedicated transaction
    with destination users and automation reviewed first.
    """

    require(
        frappe.session.user == "Administrator",
        "Administrator authorization is required.",
    )

    require(
        frappe.local.site == destination_site,
        "Destination site confirmation mismatch.",
    )

    require(
        type(apply) is bool,
        "Apply must be a Boolean.",
    )

    if apply:
        require(
            confirm == "IMPORT_MINING_PROSPECTS",
            "Explicit import confirmation is required.",
        )

    payload = load_package(path, sha256)

    settings = verify_configuration(payload)

    prepared = prepare_records(payload, settings)

    plan = plan_import(prepared)

    summary = {
        "site": frappe.local.site,
        "mode": "apply" if apply else "dry-run",
        "prospects": len(plan),
        "to_insert": sum(
            action == "insert"
            for action, record, doc in plan
        ),
        "to_skip": sum(
            action == "skip"
            for action, record, doc in plan
        ),
        "created": 0,
    }

    if not apply:
        return summary

    try:
        for action, record, prospect in plan:
            if action == "skip":
                continue

            prospect.insert()

            checklist = frappe.get_doc({
                "doctype": CHECKLIST,
                "mining_prospect": prospect.name,
                **record["checklist"],
            })

            checklist.insert()

            summary["created"] += 1

        report = get_prospect_report()

        verify_report(
            report["rows"],
            payload["expected_report"]["rows"],
        )

        verify_report_counts(
            report["rows"],
            payload["expected_report"],
        )

        require(
            frappe.db.count(PROSPECT)
            == payload["counts"]["prospects"],
            "Final prospect count mismatch.",
        )

        require(
            frappe.db.count("Mining Prospect Coal Seam")
            == payload["counts"]["coal_seams"],
            "Final coal seam count mismatch.",
        )

        require(
            frappe.db.count(CHECKLIST)
            == payload["counts"]["checklists"],
            "Final checklist count mismatch.",
        )

    except Exception:
        frappe.db.rollback()
        raise

    # The dedicated CLI caller owns the final commit.
    # Do not commit from inside this utility.
    return summary
