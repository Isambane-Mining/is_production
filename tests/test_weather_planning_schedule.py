from datetime import date
import unittest
from is_production.production.controllers.weather_schedule_policy import cron_for, lookback

class SchedulePolicyTest(unittest.TestCase):
    def test_sast_schedule_stays_at_0640_even_if_site_clock_is_utc(self):
        self.assertEqual(cron_for('Africa/Johannesburg'),('10 0,6,12,18 * * *','40 6 * * *'))
        self.assertEqual(cron_for('UTC'),('10 4,10,16,22 * * *','40 4 * * *'))
        with self.assertRaises(ValueError):
            cron_for('America/New_York')

    def test_completed_days_only_with_initial_seed_and_bounded_recovery(self):
        now=date(2026,12,17)
        self.assertEqual(lookback(now,has_history=False),(date(2026,11,17),date(2026,12,16)))
        self.assertEqual(lookback(now,has_history=True),(date(2026,12,10),date(2026,12,16)))
        self.assertEqual(lookback(now,has_history=True,latest=date(2026,11,10)),(date(2026,11,17),date(2026,12,16)))
