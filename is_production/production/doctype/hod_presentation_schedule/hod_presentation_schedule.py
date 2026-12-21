import frappe
from frappe.model.document import Document
from is_production.production.controllers import hod_schedule_policy as policy
from is_production.production.controllers.hod_presentation_scheduler import validate_schedule, check_environment


class HODPresentationSchedule(Document):
    def before_validate(self):
        if not self.delivery_site:
            self.delivery_site = frappe.local.site
        # The Sites table is a derived index. Never constrain new selections
        # to the locations saved on the previous version of this schedule.
        try:
            locations = policy.recipient_locations(self.get('recipients') or [])
        except ValueError as exc:
            frappe.throw(str(exc))
        if not locations:
            frappe.throw('Select at least one recipient and location.')
        permitted = frappe.get_list('Location', filters={'name': ['in', locations]},
                                    pluck='name', limit_page_length=0)
        if set(locations) != set(permitted):
            frappe.throw('One or more selected locations are missing or unavailable to you.',
                         frappe.PermissionError)
        existing = {row.location: row for row in self.get('sites') or []}
        self.set('sites', [])
        for idx, location in enumerate(locations, 1):
            row = self.append('sites', existing.get(location) or {'location': location})
            row.user = self.run_as
            row.idx = idx

    def validate(self):
        if self.name == 'Daily HOD' and not self.flags.from_hod_settings:
            frappe.throw('Edit Daily HOD in HOD Presentation Settings.')
        validate_schedule(self)
        if self.enabled:
            check_environment(self)

    def on_trash(self):
        if self.name == 'Daily HOD':
            frappe.throw('Daily HOD is retained for delivery history. Disable sending in HOD Presentation Settings.')
