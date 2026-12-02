"""Combined geological and legal prospect assessment."""

from decimal import Decimal

from .prospect_scoring import (
    priority_for_score,
    assign_ranks,
)

from ..mining_prospect_scoring_settings.mining_prospect_scoring_settings import (
    validate_weights,
)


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
