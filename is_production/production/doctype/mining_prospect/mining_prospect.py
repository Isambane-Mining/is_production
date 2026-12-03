from decimal import Decimal, InvalidOperation

import frappe
from frappe.model.document import Document


MANUAL_SCORE_FIELDS = (
    "infrastructure_risk",
    "environmental_risk",
    "coal_quality",
    "access_to_reserve",
    "market",
)


def optional_number(value, label, minimum=0, maximum=None):
    """Validate numeric input while preserving missing values."""

    if value is None or str(value).strip() == "":
        return None

    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        frappe.throw(f"{label} must be numeric.")

    if not number.is_finite():
        frappe.throw(f"{label} must be a finite number.")

    if number < Decimal(str(minimum)):
        frappe.throw(
            f"{label} cannot be below {minimum}."
        )

    if maximum is not None:
        if number > Decimal(str(maximum)):
            frappe.throw(
                f"{label} cannot exceed {maximum}."
            )

    return number


class MiningProspect(Document):

    def validate(self):
        self.validate_prospect_name()
        self.validate_manual_scores()
        self.validate_coal_seams()
        self.validate_measurements()
        self.validate_strip_ratio()
        self.validate_fatal_flaw()

    def validate_prospect_name(self):
        self.prospect_name = (
            self.prospect_name or ""
        ).strip()

        if not self.prospect_name:
            frappe.throw("Prospect / Area is required.")

    def validate_manual_scores(self):
        for fieldname in MANUAL_SCORE_FIELDS:

            value = self.get(fieldname)

            if value is None or value == "":
                continue

            if str(value) not in ("1", "2", "3", "4", "5"):
                frappe.throw(
                    f"{fieldname.replace('_', ' ').title()} "
                    "must be a whole number between 1 and 5."
                )

    def validate_coal_seams(self):
        seams = self.get("coal_seams") or []

        if len(seams) > 6:
            frappe.throw(
                "A prospect cannot contain more than six coal seams."
            )

        seen = set()

        for row in seams:

            seam_number = str(row.seam_number or "")

            if seam_number not in (
                "1", "2", "3", "4", "5", "6"
            ):
                frappe.throw(
                    f"Row {row.idx}: Invalid seam number."
                )

            if seam_number in seen:
                frappe.throw(
                    f"Duplicate coal seam number: {seam_number}."
                )

            seen.add(seam_number)

            if row.present not in (None, "", "Yes", "No"):
                frappe.throw(
                    f"Seam {seam_number}: Invalid presence status."
                )

            thickness = optional_number(
                row.thickness,
                f"Seam {seam_number} thickness"
            )

            if row.present == "Yes" and thickness == 0:
                frappe.throw(
                    f"Seam {seam_number}: A present seam "
                    "must have positive thickness or be left "
                    "blank until measured."
                )

    def validate_measurements(self):
        optional_number(
            self.depth_to_coal,
            "Depth to Coal"
        )

        optional_number(
            self.raw_cv,
            "Raw CV"
        )

        optional_number(
            self.ash,
            "Ash",
            maximum=100
        )

        optional_number(
            self.estimated_yield,
            "Estimated Yield",
            maximum=100
        )

    def validate_strip_ratio(self):

        if self.strip_ratio_method not in (
            "Automatic", "Manual"
        ):
            frappe.throw("Invalid strip ratio method.")

        ratio = optional_number(
            self.manual_strip_ratio,
            "Manual Strip Ratio"
        )

        if self.strip_ratio_method == "Manual":

            if ratio is None:
                frappe.throw(
                    "Enter the manual strip ratio."
                )

            if not str(
                self.strip_ratio_override_reason or ""
            ).strip():
                frappe.throw(
                    "Provide a reason for the manual strip ratio."
                )

    def validate_fatal_flaw(self):

        if self.fatal_flaw not in (
            "Not Assessed", "No", "Yes"
        ):
            frappe.throw("Invalid fatal-flaw status.")

        if self.fatal_flaw == "Yes":
            if not str(
                self.fatal_flaw_description or ""
            ).strip():
                frappe.throw(
                    "Describe the confirmed fatal flaw."
                )
