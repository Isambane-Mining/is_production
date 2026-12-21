"""The single configuration form for automatic HOD delivery."""
import frappe
from frappe.model.document import Document

from is_production.production.controllers import hod_schedule_policy as policy


SCHEDULE = 'HOD Presentation Schedule'
DAILY = 'Daily HOD'
STATUS_FIELDS = ('last_run', 'last_status', 'last_presentation', 'last_error')


class HODPresentationSettings(Document):
    def onload(self):
        if frappe.db.exists(SCHEDULE, DAILY):
            self.update(frappe.db.get_value(SCHEDULE, DAILY, STATUS_FIELDS, as_dict=True) or {})

    def before_validate(self):
        if not policy.delivery_allowed_on_site(frappe.local.site):
            self.enable_weekly_dispatch = 0
        self.delivery_timing = 'Monday at 06:00 SAST'
        saved = self.get_doc_before_save()
        self.delivery_site = (saved and saved.get('delivery_site')) or frappe.local.site
        if self.enable_weekly_dispatch and self.delivery_site != frappe.local.site:
            frappe.throw('This configuration belongs to another ERP site. Automatic delivery remains off.')

    def on_update(self):
        if self.flags.hod_migrating:
            return
        exists = frappe.db.exists(SCHEDULE, DAILY)
        if not policy.assignments_complete(self):
            if self.enable_weekly_dispatch:
                frappe.throw('Set Run As and explicitly select sites for every recipient before enabling delivery.')
            if exists:
                frappe.db.set_value(SCHEDULE, DAILY, 'enabled', 0)
            return
        doc = frappe.get_doc(SCHEDULE, DAILY, for_update=True) if exists else frappe.new_doc(SCHEDULE)
        doc.flags.from_hod_settings = True
        doc.update({
            'schedule_name': DAILY, 'delivery_site': self.delivery_site, 'run_as': self.run_as,
            'enabled': self.enable_weekly_dispatch, 'frequency': 'Weekly',
            'weekday': 'Monday', 'send_time': '06:00:00',
            **{key: self.get(key) or default for key, default in policy.DEFAULTS.items()},
        })
        rows = policy.recipient_values(self)
        if policy.recipient_values(doc) != rows:
            doc.set('recipients', rows)
        doc.save()
