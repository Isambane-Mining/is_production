"""Exercise distance history without creating or modifying production records."""
import unittest
from datetime import date

from is_production.production.page.hauling_distance.hauling_distance import build_heatmap


def reading(day, machine='EX1', distance='0-500', site='Site A', document=None, hour=1):
    return dict(location=site, prod_date=date.fromisoformat(day), machine=machine,
                distance=distance, document=document or day + str(hour),
                shift='Day', hour=hour, machine_label=machine)


class HeatmapTest(unittest.TestCase):
    def test_missing_days_and_sites_are_red(self):
        data = build_heatmap(['Site A', 'Site B'], date(2026, 12, 1), date(2026, 12, 3), [])
        self.assertEqual(data['dates'], ['2026-12-01', '2026-12-02', '2026-12-03'])
        self.assertEqual(len(data['sites']), 2)
        self.assertTrue(all(not c['captured'] for s in data['sites'] for c in s['days']))

    def test_zero_based_range_and_duplicates_are_captured_without_false_change(self):
        rows = [reading('2026-12-01'), reading('2026-12-01'),
                reading('2026-12-01', 'EX2', '500-1000'),
                reading('2026-12-01', hour=2)]
        cell = build_heatmap(['Site A'], date(2026, 12, 1), date(2026, 12, 1), rows)['sites'][0]['days'][0]
        self.assertTrue(cell['captured'])
        self.assertFalse(cell['changed'])
        self.assertEqual(len(cell['excavators']), 2)
        self.assertEqual(cell['excavators'][0]['distances'], ['0-500'])

    def test_prior_reading_across_gap_and_within_day_change(self):
        rows = [reading('2026-10-01'), reading('2026-12-01', distance='500-1000'),
                reading('2026-12-01', distance='1000-1500', hour=2),
                reading('2026-12-02', distance='1000-1500')]
        days = build_heatmap(['Site A'], date(2026, 12, 1), date(2026, 12, 3), rows)['sites'][0]['days']
        self.assertEqual([c['changed'] for c in days], [True, False, False])
        self.assertEqual(len(days[0]['changes']), 2)
        self.assertEqual(days[0]['changes'][0]['previous_date'], '2026-10-01')
        self.assertEqual(days[0]['excavators'][0]['distances'], ['1000-1500', '500-1000'])

    def test_simultaneous_ranges_are_sets_not_sequential_changes(self):
        rows = [reading('2026-11-30'), reading('2026-11-30', distance='500-1000'),
                reading('2026-12-01', distance='500-1000'), reading('2026-12-01')]
        day = build_heatmap(['Site A'], date(2026, 12, 1), date(2026, 12, 1), rows)['sites'][0]['days'][0]
        self.assertFalse(day['changed'])

    def test_changes_do_not_leak_between_sites_or_excavators(self):
        rows = [reading('2026-11-30'), reading('2026-12-01','EX2','500-1000'),
                reading('2026-12-01',site='Site B',distance='500-1000')]
        data = build_heatmap(['Site A','Site B'],date(2026,12,1),date(2026,12,1),rows)
        self.assertTrue(all(s['days'][0]['captured'] and not s['days'][0]['changed'] for s in data['sites']))

    def test_unknown_excavator_captured_without_guessing_changes(self):
        rows = [reading('2026-12-01',machine=None), reading('2026-12-01', machine=None,distance='500-1000',hour=2)]
        cell=build_heatmap(['Site A'],date(2026,12,1),date(2026,12,1),rows)['sites'][0]['days'][0]
        self.assertTrue(cell['captured'])
        self.assertFalse(cell['changed'])

if __name__ == '__main__':
    unittest.main()
