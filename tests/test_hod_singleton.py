import ast
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    import frappe
except ModuleNotFoundError:
    with patch.dict(sys.modules, {'frappe': MagicMock()}):
        from is_production.patches import consolidate_hod_presentation_settings as migration
else:
    from is_production.patches import consolidate_hod_presentation_settings as migration

from is_production.production.controllers import hod_schedule_policy as policy


class HODSingletonTests(unittest.TestCase):
    def test_preview_sites_cannot_send(self):
        self.assertFalse(policy.delivery_allowed_on_site('juan.isambane.co.za'))
        self.assertFalse(policy.delivery_allowed_on_site('staging.isambane.co.za'))
        self.assertTrue(policy.delivery_allowed_on_site('www.isambane.co.za'))

    def test_migration_preserves_only_effective_activation(self):
        active = dict(name='Daily HOD', enabled=1, delivery_site='www.isambane.co.za',
                      frequency='Weekly', weekday='Monday', send_time='06:00:00')
        self.assertTrue(policy.migrate_weekly_enabled(active, 1, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(active, 0, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(dict(active, enabled=0), 1, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(dict(active, send_time='07:00:00'), 1, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(dict(active, delivery_site='juan.isambane.co.za'), 1, 'juan.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(dict(active, delivery_site='isambane.co.za'), 1, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled({}, 1, 'www.isambane.co.za'))
        self.assertFalse(policy.migrate_weekly_enabled(dict(active, send_time='invalid'), 1, 'www.isambane.co.za'))


class HODMigrationTests(unittest.TestCase):
    def setUp(self):
        self.frappe = self.enterContext(patch.object(migration, 'frappe'))
        self.frappe.local.site = 'www.isambane.co.za'
        self.frappe.db.exists.return_value = True
        self.settings = MagicMock()
        self.settings.get.return_value = None
        self.settings.enable_weekly_dispatch = 1
        self.settings.delivery_site = 'www.isambane.co.za'
        self.frappe.get_single.return_value = self.settings
        self.row = {'user': 'reviewer@example.invalid', 'enabled': 1, 'hod_sites': '["Gwab"]'}
        self.legacy = MagicMock()
        self.legacy.run_as = 'scheduler@example.invalid'
        self.legacy.delivery_site = 'www.isambane.co.za'
        self.legacy.get.side_effect = {
            'name': 'Daily HOD', 'enabled': 1, 'delivery_site': self.legacy.delivery_site,
            'frequency': 'Weekly', 'weekday': 'Monday', 'send_time': '06:00:00',
            'run_as': self.legacy.run_as, 'recipients': [self.row],
        }.get
        self.frappe.get_doc.return_value = self.legacy

    def test_entrypoint_owns_the_migration(self):
        source = ast.parse(Path(migration.__file__).read_text())
        imported = [n.module or '' for n in ast.walk(source) if isinstance(n, ast.ImportFrom)]
        self.assertFalse(any('.doctype.' in name for name in imported))
        execute = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == 'execute')
        self.assertTrue(any(isinstance(n, ast.If) for n in execute.body))

    def test_copies_settings_without_resaving_legacy_schedule(self):
        migration.execute()
        self.frappe.get_doc.assert_called_once_with('HOD Presentation Schedule', 'Daily HOD', for_update=True)
        self.settings.update.assert_called_once_with({
            'run_as': self.legacy.run_as, 'enable_weekly_dispatch': 1, **policy.DEFAULTS,
        })
        fieldnames = ('user', 'user_full_name', 'user_email', 'enabled', 'hod_sites', 'notes')
        self.settings.set.assert_called_once_with('recipients', [
            {field: self.row.get(field) for field in fieldnames},
        ])
        self.assertTrue(self.settings.flags.hod_migrating)
        self.settings.save.assert_called_once_with(ignore_permissions=True)
        self.legacy.save.assert_not_called()
        self.frappe.db.set_single_value.assert_not_called()

    def test_restored_lab_backup_stays_disabled_and_keeps_original_site(self):
        self.frappe.local.site = self.settings.delivery_site = 'juan.isambane.co.za'
        migration.execute()
        self.assertEqual(self.settings.update.call_args.args[0]['enable_weekly_dispatch'], 0)
        self.frappe.db.set_single_value.assert_called_once_with(
            'HOD Presentation Settings', 'delivery_site', 'www.isambane.co.za',
        )

    def test_missing_explicit_recipient_sites_do_not_enable_dispatch(self):
        self.row['hod_sites'] = ''
        migration.execute()
        self.assertEqual(self.settings.update.call_args.args[0]['enable_weekly_dispatch'], 0)

    def test_noop_if_settings_already_adopted(self):
        self.settings.get.side_effect = {'delivery_site': 'www.isambane.co.za'}.get
        migration.execute()
        self.frappe.get_doc.assert_not_called()
        self.settings.save.assert_not_called()

    def test_noop_without_legacy_schedule(self):
        self.frappe.db.exists.side_effect = [True, False]
        migration.execute()
        self.frappe.get_single.assert_not_called()
        self.settings.save.assert_not_called()
