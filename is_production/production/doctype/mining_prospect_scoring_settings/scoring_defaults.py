"""Initialize Mining Prospect scoring settings safely."""

import json

from pathlib import Path

import frappe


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
