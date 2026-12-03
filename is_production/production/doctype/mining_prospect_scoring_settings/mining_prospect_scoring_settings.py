import json
from pathlib import Path
from decimal import Decimal

import frappe
from frappe.model.document import Document



EXPECTED_CRITERION_CODES = frozenset({'coal_quality', 'strip_ratio', 'market', 'infrastructure_risk', 'access_to_reserve', 'coal_seam_present', 'environmental_risk', 'coal_seam_thickness', 'depth_to_coal'})

def validate_weights(values, label):
    weights = [
        Decimal(str(value or 0))
        for value in values
    ]

    for weight in weights:
        if not weight.is_finite():
            frappe.throw(
                f"{label}: Invalid weight."
            )

        if not Decimal("0") <= weight <= Decimal("100"):
            frappe.throw(
                f"{label}: Weights must be between 0 and 100."
            )

    total = sum(weights, Decimal("0"))

    if total != Decimal("100"):
        frappe.throw(
            f"{label} must total 100%. Current total: {total}%."
        )

    return float(total)


class MiningProspectScoringSettings(Document):

    def validate(self):
        self.validate_criteria()
        self.validate_calculation_settings()
        self.validate_fatal_flaws()

    def validate_criteria(self):
        criteria = self.get("criteria") or []

        if not criteria:
            frappe.throw(
                "At least one scoring criterion is required."
            )

        seen = set()

        for row in criteria:
            name = (row.criterion or "").strip()

            if not name:
                frappe.throw(
                    "Scoring criterion name is required."
                )

            key = name.casefold()

            if key in seen:
                frappe.throw(
                    "Duplicate scoring criterion detected."
                )

            seen.add(key)

            for score in range(1, 6):
                value = row.get(f"score_{score}")

                if not str(value or "").strip():
                    frappe.throw(
                        f"Row {row.idx}: "
                        f"Score {score} description is required."
                    )

            if not str(row.evaluation_method or "").strip():
                frappe.throw(
                    f"Row {row.idx}: "
                    "Evaluation method is required."
                )

        criterion_codes = [
            str(row.get("criterion_code") or "").strip()
            for row in criteria
        ]

        if len(criterion_codes) != len(set(criterion_codes)):
            frappe.throw("Duplicate criterion code detected.")

        if set(criterion_codes) != EXPECTED_CRITERION_CODES:
            frappe.throw(
                "Scoring criteria must contain all nine "
                "required calculation identifiers."
            )

        previous = self.get_doc_before_save()

        if previous:
            previous_codes = {
                row.name: row.criterion_code
                for row in previous.get("criteria") or []
            }

            for row in criteria:
                if (
                    row.name in previous_codes
                    and previous_codes[row.name] != row.criterion_code
                ):
                    frappe.throw(
                        "Existing criterion codes cannot be changed."
                    )

        self.total_weight = validate_weights(
            [row.weight for row in criteria],
            "Scoring criteria weights"
        )

    def validate_calculation_settings(self):
        density = Decimal(str(self.coal_density or 0))

        if not density.is_finite() or density <= 0:
            frappe.throw(
                "Coal density must be greater than zero."
            )

        validate_weights(
            [
                self.geological_weight,
                self.legal_weight
            ],
            "Geological and legal weights"
        )

    def validate_fatal_flaws(self):
        rules = self.get("fatal_flaws") or []

        if not rules:
            frappe.throw(
                "Fatal-flaw screening rules are required."
            )

        seen = set()

        for row in rules:
            name = (row.fatal_flaw_test or "").strip()

            if not name:
                frappe.throw(
                    "Fatal-flaw test name is required."
                )

            key = name.casefold()

            if key in seen:
                frappe.throw(
                    "Duplicate fatal-flaw test detected."
                )

            seen.add(key)

            if not str(row.typical_trigger or "").strip():
                frappe.throw(
                    f"Row {row.idx}: "
                    "Typical trigger is required."
                )

            if row.action != "Reject / Hold":
                frappe.throw(
                    "Fatal-flaw action must be Reject / Hold."
                )


DOCTYPE = "Mining Prospect Scoring Settings"


CONFIGURATION_FIELDS = {
    "coal_density",
    "geological_weight",
    "legal_weight",
    "total_weight",
}


def ensure_scoring_defaults():
    """Seed a new configuration without replacing existing settings."""

    if not frappe.db.exists("DocType", DOCTYPE):
        return "missing_doctype"

    settings = frappe.get_single(DOCTYPE)

    stored_fields = set(frappe.db.sql_list(
        "SELECT field FROM `tabSingles` WHERE doctype = %s",
        (DOCTYPE,),
    ))

    has_existing_configuration = bool(
        settings.get("criteria")
        or settings.get("fatal_flaws")
        or stored_fields.intersection(CONFIGURATION_FIELDS)
    )

    if has_existing_configuration:
        # Reuse the existing controller validation.
        # Do not save or overwrite existing configuration.
        settings.validate()
        return "preserved"

    configuration = json.loads(
        Path(__file__).with_name(
            "default_scoring_configuration.json"
        ).read_text(encoding="utf-8")
    )

    settings.update(configuration)

    # Standard document save executes the existing validation.
    # The installation/migration process owns the transaction.
    settings.save(ignore_permissions=True)

    return "initialized"
