import frappe
from frappe.model.document import Document

from ...controllers.excavator_mail import selections, send_minutes, sync_schedule


class ExcavatorReportSettings(Document):
    def validate(self):
        if self.enabled and self.delivery_site and self.delivery_site != frappe.local.site:
            frappe.throw("Disable and save before enabling this schedule on another server.")
        self.delivery_site = frappe.local.site
        try:
            send_minutes(self.send_time)
            groups = selections(self.recipients)
            if self.enabled and not groups:
                raise ValueError("Add at least one recipient before enabling delivery.")
            for row, (_, sites) in zip(self.recipients, groups):
                row.email = row.email.strip().lower()
                row.site_list = ", ".join(sites)
        except ValueError as exc:
            frappe.throw(str(exc))

    def on_update(self):
        sync_schedule(self.send_time)
