"""The single configuration form for automatic HOD delivery."""
import frappe
from frappe.model.document import Document

from is_production.production.controllers import hod_schedule_policy as policy


SCHEDULE = 'HOD Presentation Schedule'
SETTINGS = 'HOD Presentation Settings'
DAILY = 'Daily HOD'
RECIPIENT_FIELDS = ('user', 'user_full_name', 'user_email', 'enabled', 'hod_sites', 'notes')
STATUS_FIELDS = ('last_run', 'last_status', 'last_presentation', 'last_error')


def _recipient_values(doc):
    return [{key: row.get(key) for key in RECIPIENT_FIELDS} for row in doc.get('recipients') or []]


def _assignments_complete(doc):
    rows = doc.get('recipients') or []
    if not doc.get('run_as') or not rows or any(not row.get('user') for row in rows):
        return False
    try:
        return bool(policy.recipient_locations(rows))
    except ValueError:
        return False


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
        if not _assignments_complete(self):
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
        rows = _recipient_values(self)
        if _recipient_values(doc) != rows:
            doc.set('recipients', rows)
        doc.save()


def migrate_daily_hod():
    """Adopt the existing configuration once; its schedule and audit IDs stay intact."""
    if not frappe.db.exists('DocType', SETTINGS) or not frappe.db.exists(SCHEDULE, DAILY):
        return
    settings = frappe.get_single(SETTINGS)
    if settings.get('delivery_site') or settings.get('recipients'):
        return
    legacy = frappe.get_doc(SCHEDULE, DAILY, for_update=True)
    settings.flags.hod_migrating = True
    settings.update({
        'run_as': legacy.run_as,
        'enable_weekly_dispatch': int(policy.migrate_weekly_enabled(
            legacy, settings.enable_weekly_dispatch, frappe.local.site) and _assignments_complete(legacy)),
        **{key: legacy.get(key) or default for key, default in policy.DEFAULTS.items()},
    })
    settings.set('recipients', _recipient_values(legacy))
    settings.save(ignore_permissions=True)
    # Remember the original site binding across restored backups.
    if legacy.delivery_site and settings.delivery_site != legacy.delivery_site:
        frappe.db.set_single_value(SETTINGS, 'delivery_site', legacy.delivery_site)
