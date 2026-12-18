import unittest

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
