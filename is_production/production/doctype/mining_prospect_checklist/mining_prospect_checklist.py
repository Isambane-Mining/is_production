import frappe

from frappe.model.document import Document

from is_production.production.controllers.mining_prospect_calculations import (
    calculate_legal_confidence,
)


class MiningProspectChecklist(Document):

    def validate(self):

        if not self.mining_prospect:
            frappe.throw(
                "Mining Prospect is required."
            )

        prospect = frappe.get_doc(
            "Mining Prospect",
            self.mining_prospect,
        )

        prospect.check_permission("read")
        prospect.check_permission("write")

        previous = self.get_doc_before_save()

        if previous:
            if (
                previous.mining_prospect
                != self.mining_prospect
            ):
                frappe.throw(
                    "The linked Mining Prospect "
                    "cannot be changed."
                )

        existing = frappe.db.exists(
            "Mining Prospect Checklist",
            {
                "mining_prospect": self.mining_prospect,
                "name": ["!=", self.name or ""],
            }
        )

        if existing:
            frappe.throw(
                "A checklist already exists "
                "for this Mining Prospect."
            )

        try:
            calculate_legal_confidence(self)

        except ValueError as error:
            frappe.throw(str(error))
