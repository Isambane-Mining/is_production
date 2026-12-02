from decimal import Decimal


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
