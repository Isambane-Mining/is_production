"""Consolidate the legacy Daily HOD schedule into the HOD settings singleton."""

import frappe

from is_production.production.controllers import hod_schedule_policy as policy


SCHEDULE = "HOD Presentation Schedule"
SETTINGS = "HOD Presentation Settings"
DAILY = "Daily HOD"


def execute():
    """Adopt the existing configuration once; its schedule and audit IDs stay intact."""
    if not frappe.db.exists('DocType', SETTINGS) or not frappe.db.exists(SCHEDULE, DAILY):
        return
    settings = frappe.get_single(SETTINGS)
    if settings.get('delivery_site') or settings.get('recipients'):
        return
    legacy = frappe.get_doc(SCHEDULE, DAILY, for_update=True)
    settings.flags.hod_migrating = True
    enable_dispatch = (
        policy.migrate_weekly_enabled(legacy, settings.enable_weekly_dispatch, frappe.local.site)
        and policy.assignments_complete(legacy)
    )
    settings.update({
        'run_as': legacy.run_as,
        'enable_weekly_dispatch': int(enable_dispatch),
        **{key: legacy.get(key) or default for key, default in policy.DEFAULTS.items()},
    })
    settings.set('recipients', policy.recipient_values(legacy))
    settings.save(ignore_permissions=True)
    # Remember the original site binding across restored backups.
    if legacy.delivery_site and settings.delivery_site != legacy.delivery_site:
        frappe.db.set_single_value(SETTINGS, 'delivery_site', legacy.delivery_site)
