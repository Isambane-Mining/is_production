from datetime import date, datetime, timedelta
import unittest
from is_production.production.controllers import weather_archive_data as data


class SavedWeatherTest(unittest.TestCase):
    def test_sparse_history_distinguishes_missing_zero_and_total(self):
        rows = [{'date':'2026-12-01','rain':0}, {'date':'2026-12-03','rain':2.5},
                {'date':'2026-12-04','rain':None}]
        view = data.history_view(rows, date(2026,12,1), date(2026,12,4))
        self.assertEqual([r['rain'] for r in view['rows']], [0,None,2.5,None])
        self.assertEqual(view['coverage'], dict(present=2, expected=4, missing=2, total=2.5, rain_days=1))
        self.assertTrue(all(r['lost'] is None and r['bcm'] is None for r in view['rows']))

    def test_empty_history_total_is_unknown(self):
        view = data.history_view([], date(2026,12,1),date(2026,12,1))
        self.assertIsNone(view['coverage']['total'])

    def test_same_completed_period_requires_every_day_of_all_five_years(self):
        rows = []
        for year in range(2021,2027):
            for day in range(1,17):
                rows.append(dict(date=f'{year}-12-{day:02}', rain=1 if year<2026 else 2))
        result = data.saved_seasonality(rows,date(2026,12,17))
        current = next(r for r in result['rows'] if r['kind']=='MTD')
        self.assertEqual((current['days'],current['baseline'],current['actual']), (16,16,32))
        self.assertIsNone(current['full_month_average'])
        result = data.saved_seasonality(rows[1:],date(2026,12,17))
        self.assertIsNone(next(r for r in result['rows'] if r['kind']=='MTD')['baseline'])

    def test_sparse_seasonality_has_coverage_but_no_demo_estimates(self):
        result = data.saved_seasonality([dict(date='2026-12-01',rain=0)],date(2026,12,17))
        current = next(r for r in result['rows'] if r['kind']=='MTD')
        self.assertEqual(current['actual_present'],1)
        self.assertIsNone(current['actual'])
        self.assertTrue(all(r['estimate'] is None for r in result['rows']))
        self.assertEqual(result['years'],list(range(2021,2026)))

    def test_first_day_mtd_does_not_include_incomplete_today(self):
        result = data.saved_seasonality([],date(2026,12,1))
        current = next(r for r in result['rows'] if r['kind']=='MTD')
        self.assertEqual(current['days'],0)
        self.assertIsNone(current['baseline'])
        self.assertIsNone(current['actual'])

    def test_snapshot_filters_to_requested_dates_and_reports_stale_and_incomplete(self):
        today=date(2026,12,17)
        rows=[dict(date=(today+timedelta(days=i)).isoformat(),rain=0,hourly=[0]*24) for i in (0,2,7)]
        view=data.snapshot_view(rows,today,7,datetime(2026,12,16,12),datetime(2026,12,17,13))
        self.assertEqual([r['date'] for r in view['rows']],['2026-12-17','2026-12-19'])
        self.assertEqual(view['missing'],5)
        self.assertTrue(view['stale'])

    def test_invalid_snapshot_does_not_render_injected_or_nonfinite_data(self):
        view=data.snapshot_view([dict(date='<script>',rain=1)], date(2026,12,17),7,None,datetime(2026,12,17))
        self.assertEqual(view['rows'],[])
        self.assertEqual(view['missing'],7)

    def test_snapshot_total_requires_complete_declared_range_and_preserves_zero(self):
        fields=data.snapshot_display('Site','2026-12-17 12:00:00','2026-12-17','2026-12-18',
            [{'date':'2026-12-17','rain':0},{'date':'2026-12-18','rain':0}])
        self.assertEqual(fields['total_forecast_rainfall'],'0')
        partial=data.snapshot_display('Site','2026-12-17 12:00:00','2026-12-17','2026-12-18',
            [{'date':'2026-12-17','rain':0}])
        self.assertIsNone(partial['total_forecast_rainfall'])
