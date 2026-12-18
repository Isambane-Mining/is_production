from datetime import date
import unittest

from is_production.production.controllers.weather_archive_data import (
    history_window, normalize_history, archive_key,
)

class ArchiveDataTest(unittest.TestCase):
    def test_range_limit_and_excludes_incomplete_today(self):
        today=date(2026,12,17)
        self.assertEqual(history_window('2026-12-01','2026-12-16',today),
                         (date(2026,12,1),date(2026,12,16)))
        for start,end in [('2026-12-01','2026-12-17'),('2026-11-14','2026-12-16'),
                          ('2026-12-16','2026-12-01')]:
            with self.assertRaises(ValueError):
                history_window(start,end,today)

    def test_missing_is_not_dry_and_zero_is_saved(self):
        p={'tzoffset':2,'days':[{'datetime':'2026-12-15','precip':0},
                                {'datetime':'2026-12-16','precip':None}]}
        self.assertEqual(normalize_history(p,date(2026,12,15),date(2026,12,16)),
                         [{'date':'2026-12-15','rain':0}])

    def test_rejects_duplicate_and_wrong_timezone(self):
        row={'datetime':'2026-12-16','precip':2}
        for p in ({'tzoffset':0,'days':[row]},{'tzoffset':2,'days':[row,row]}):
            with self.assertRaises(ValueError):
                normalize_history(p,date(2026,12,16),date(2026,12,16))

    def test_archive_identity_is_stable_but_new_forecasts_get_new_ids(self):
        a=archive_key('Site',-25,29,'2026-12-17',[{'date':'2026-12-17','rain':7}])
        self.assertEqual(a,archive_key('Site',-25,29,'2026-12-17',[{'rain':7,'date':'2026-12-17'}]))
        self.assertNotEqual(a,archive_key('Site',-25,29,'2026-12-17',[{'date':'2026-12-17','rain':8}]))
        self.assertNotEqual(a,archive_key('Site',-25.1,29,'2026-12-17',[{'date':'2026-12-17','rain':7}]))
