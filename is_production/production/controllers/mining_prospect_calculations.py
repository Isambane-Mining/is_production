"""Shared geological, legal and combined prospect calculations."""

from decimal import Decimal

import frappe

from ..doctype.mining_prospect.mining_prospect import (
    MANUAL_SCORE_FIELDS,
    optional_number,
)
from ..doctype.mining_prospect_scoring_settings.mining_prospect_scoring_settings import (
    EXPECTED_CRITERION_CODES,
    validate_weights,
)


def seam_presence_score(count):
    if count is None:
        return None

    return min(count + 1, 5)


def thickness_score(thickness):
    if thickness is None:
        return None

    if thickness > 4:
        return 5
    if thickness >= 3:
        return 4
    if thickness >= 2:
        return 3
    if thickness >= 1:
        return 2

    return 1


def depth_score(depth):
    if depth is None:
        return None

    if depth < 20:
        return 5
    if depth <= 40:
        return 4
    if depth <= 60:
        return 3
    if depth <= 100:
        return 2

    return 1


def strip_ratio_score(ratio):
    if ratio is None:
        return None

    if ratio < 2:
        return 5
    if ratio <= 3:
        return 4
    if ratio <= 5:
        return 3
    if ratio <= 8:
        return 2

    return 1


def priority_for_score(score, fatal_flaw):
    if fatal_flaw == "Yes":
        return "REJECT / HOLD"

    if score is None or fatal_flaw != "No":
        return "INCOMPLETE"

    if score >= 80:
        return "Priority 1"
    if score >= 65:
        return "Priority 2"
    if score >= 50:
        return "Priority 3"
    if score >= 35:
        return "Low Priority"

    return "REJECT / HOLD"


def get_scoring_parameters(settings):
    criteria = settings.get("criteria") or []

    codes = [
        row.criterion_code
        for row in criteria
    ]

    if (
        len(codes) != len(set(codes))
        or set(codes) != EXPECTED_CRITERION_CODES
    ):
        frappe.throw(
            "Invalid Mining Prospect scoring configuration."
        )

    validate_weights(
        [row.weight for row in criteria],
        "Scoring criteria weights",
    )

    weights = {
        row.criterion_code: Decimal(str(row.weight))
        for row in criteria
    }

    density = optional_number(
        settings.coal_density,
        "Coal Density",
    )

    if density is None or density <= 0:
        frappe.throw(
            "Coal density must be greater than zero."
        )

    return weights, density


def calculate_prospect(prospect, settings):
    """
    Calculate geological scores without changing the database.

    Percentage scores use a 0-100 scale.
    Missing measurements remain None.
    """

    weights, density = get_scoring_parameters(settings)

    seams = prospect.get("coal_seams") or []

    present_seams = [
        row for row in seams
        if row.present == "Yes"
    ]

    unknown_presence = (
        not seams
        or any(
            row.present not in ("Yes", "No")
            for row in seams
        )
    )

    count = (
        None
        if unknown_presence
        else len(present_seams)
    )

    thicknesses = [
        optional_number(
            row.thickness,
            f"Seam {row.seam_number} thickness",
        )
        for row in present_seams
    ]

    if unknown_presence or any(
        value is None
        for value in thicknesses
    ):
        thickness = None
    else:
        thickness = sum(
            thicknesses,
            Decimal("0"),
        )

    depth = optional_number(
        prospect.depth_to_coal,
        "Depth to Coal",
    )

    if prospect.strip_ratio_method == "Manual":

        ratio = optional_number(
            prospect.manual_strip_ratio,
            "Manual Strip Ratio",
        )

    elif (
        depth is not None
        and thickness is not None
        and thickness > 0
    ):

        ratio = depth / (density * thickness)

    else:
        ratio = None

    scores = {}

    for code in MANUAL_SCORE_FIELDS:
        value = prospect.get(code)

        scores[code] = (
            int(value)
            if value not in (None, "")
            else None
        )

    scores.update({
        "coal_seam_present":
            seam_presence_score(count),

        "coal_seam_thickness":
            thickness_score(thickness),

        "depth_to_coal":
            depth_score(depth),

        "strip_ratio":
            strip_ratio_score(ratio),
    })

    if any(
        score is None
        for score in scores.values()
    ):
        weighted_score = None
    else:
        weighted_score = sum(
            Decimal(scores[code]) * weight
            for code, weight in weights.items()
        ) / Decimal("5")

    priority = priority_for_score(
        weighted_score,
        prospect.fatal_flaw,
    )

    eligible_for_rank = (
        weighted_score is not None
        and prospect.fatal_flaw == "No"
        and priority != "REJECT / HOLD"
    )

    return {
        "mineable_seam_count": count,
        "total_mineable_thickness": thickness,
        "strip_ratio": ratio,
        "scores": scores,
        "weighted_score": weighted_score,
        "priority": priority,
        "eligible_for_rank": eligible_for_rank,
        "rank": None,
    }


def assign_ranks(results):
    """
    Competition ranking.

    Equal scores receive equal ranks.
    Fatal flaws and incomplete records are excluded.
    """

    eligible = [
        row["weighted_score"]
        for row in results
        if row["eligible_for_rank"]
    ]

    for row in results:

        row["rank"] = None

        if row["eligible_for_rank"]:
            row["rank"] = 1 + sum(
                score > row["weighted_score"]
                for score in eligible
            )

    return results


REQUIREMENTS = (('wul', 'Water Use Licence (WUL)'), ('ea', 'Environmental Authorisation (EA)'), ('eia', 'Environmental Impact Assessment (EIA)'), ('empr', 'Environmental Management Programme (EMPr)'), ('surface_right', 'Surface Right'), ('mining_right', 'Mining Right'), ('mine_works_programme', 'Mine Works Programme'), ('risk_assessment', 'Risk Assessment'), ('blast_design_approval', 'Blast Design & Approval'))


CHECKED_SCORE = 5


UNCHECKED_SCORE = 1


MAXIMUM_SCORE = len(REQUIREMENTS) * CHECKED_SCORE


def requirement_score(value):
    """Convert a valid checkbox value into its Excel score."""

    if value in (1, "1"):
        return CHECKED_SCORE

    if value in (0, "0"):
        return UNCHECKED_SCORE

    raise ValueError(
        "Checklist values must be checked or unchecked."
    )


def calculate_legal_confidence(checklist):
    """Calculate legal confidence on a 0-100 scale."""

    scores = {
        code: requirement_score(checklist.get(code))
        for code, label in REQUIREMENTS
    }

    total = sum(scores.values())

    confirmed = sum(
        score == CHECKED_SCORE
        for score in scores.values()
    )

    confidence = (
        Decimal(total)
        / Decimal(MAXIMUM_SCORE)
        * Decimal("100")
    )

    return {
        "scores": scores,
        "confirmed_count": confirmed,
        "outstanding_count": len(REQUIREMENTS) - confirmed,
        "total_score": total,
        "maximum_score": MAXIMUM_SCORE,
        "legal_confidence": confidence,
    }


def calculate_report_rows(
    prospects,
    checklists,
    geological_weight,
    legal_weight,
):
    """Combine authorised assessment results using permanent IDs."""

    validate_weights(
        [geological_weight, legal_weight],
        "Geological and legal weights",
    )

    geological_weight = Decimal(
        str(geological_weight or 0)
    )

    legal_weight = Decimal(
        str(legal_weight or 0)
    )

    checklist_by_prospect = {
        row["prospect_id"]: row
        for row in checklists
    }

    results = []

    for prospect in prospects:

        checklist = checklist_by_prospect.get(
            prospect["name"],
            {},
        )

        geological = prospect.get(
            "weighted_score"
        )

        legal = checklist.get(
            "legal_confidence"
        )

        weighted_score = None

        if geological is not None and legal is not None:

            geological = Decimal(str(geological))
            legal = Decimal(str(legal))

            weighted_score = (
                geological * geological_weight
                + legal * legal_weight
            ) / Decimal("100")

        fatal_flaw = prospect.get("fatal_flaw")

        priority = priority_for_score(
            weighted_score,
            fatal_flaw,
        )

        eligible = (
            weighted_score is not None
            and fatal_flaw == "No"
            and priority != "REJECT / HOLD"
        )

        results.append({
            "prospect_id": prospect["name"],
            "prospect_name": prospect["prospect_name"],
            "geological_confidence": geological,
            "legal_confidence": legal,
            "weighted_score": weighted_score,
            "priority": priority,
            "strip_ratio": prospect.get("strip_ratio"),
            "fatal_flaw": fatal_flaw,
            "fatal_flaw_description": prospect.get(
                "fatal_flaw_description"
            ),
            "comments": prospect.get("comments"),
            "eligible_for_rank": eligible,
            "rank": None,
        })

    assign_ranks(results)

    # Eligible projects first, ordered by rank.
    # Incomplete assessments follow, then rejected projects.

    results.sort(
        key=lambda row: (
            0 if row["eligible_for_rank"]
            else 1 if row["priority"] == "INCOMPLETE"
            else 2,

            row["rank"] or 0,

            row["prospect_name"].casefold(),

            row["prospect_id"],
        )
    )

    return results
