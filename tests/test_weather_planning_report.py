import unittest
from datetime import date
from is_production.production.controllers.weather_planning import forecast, history, seasonality

class WeatherTest(unittest.TestCase):
    def test_forecast_totals_and_hourly(self):
        rows = forecast('Klipfontein', date(2026, 12, 17), 7, 850)
        self.assertEqual(sum(r['plan'] for r in rows), 126)
        self.assertEqual(sum(r['work'] for r in rows), 116)
        self.assertEqual(sum(r['bcm'] for r in rows), 98600)
        self.assertTrue(all(len(r['hourly']) == 24 and abs(sum(r['hourly']) - r['rain']) < 0.001 for r in rows))

    def test_horizons_and_site(self):
        d = date(2026, 12, 17)
        self.assertEqual(len(forecast('Koppie', d, 14, 0)), 14)
        self.assertNotEqual(forecast('Koppie', d, 7, 0), forecast('Klipfontein', d, 7, 0))
        with self.assertRaises(ValueError):
            forecast('Koppie', d, 99, 0)

    def test_history_range_and_lost_bcm(self):
        rows = history('Klipfontein', date(2026, 12, 13), date(2026, 12, 16), 850)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(r['bcm'] for r in rows), 8500)

    def test_seasonality_same_day_count_and_future(self):
        block = seasonality('Klipfontein', date(2026, 12, 16))
        self.assertEqual(block['years'], list(range(2021, 2026)))
        current = next(r for r in block['rows'] if r['kind'] == 'MTD')
        self.assertEqual(current['days'], 16)
        self.assertLess(current['baseline'], current['full_month_average'])
        self.assertTrue(all(r['actual'] is None for r in block['rows'] if r['kind'] == 'Estimate'))

    def test_invalid_dates_rates(self):
        with self.assertRaises(ValueError):
            history('Koppie', date(2026, 12, 16), date(2026, 12, 1), 850)
        with self.assertRaises(ValueError):
            forecast('Koppie', date(2026, 12, 17), 7, float('nan'))
