from datetime import date, timedelta
import unittest

from is_production.production.controllers.weather_open_meteo import coordinates, parse_forecast

class OpenMeteoTest(unittest.TestCase):
    def fixture(self):
        times = [f'2026-12-17T{hour:02d}:00' for hour in range(24)] + ['2026-12-18T00:00']
        values, chances = [0]*25, [0]*25
        values[0], values[18], values[19], values[24] = 4,7,3,9
        chances[0], chances[24] = 98,72
        return {'utc_offset_seconds':7200, 'hourly_units':{'precipitation':'mm'},
                'hourly':{'time':times, 'precipitation':values, 'precipitation_probability':chances},
                'daily':{'time':['2026-12-17'], 'precipitation_probability_max':[98]}}

    def test_uses_sast_weather_without_inventing_production(self):
        [a] = parse_forecast(self.fixture(), date(2026,12,17), 1)
        self.assertEqual((a['rain'],a['chance'],a['hourly'][-1]), (19,72,9))
        self.assertEqual(a['hourly'][0],0)
        self.assertEqual(a['hourly'][17:19],[7,3])
        self.assertEqual(sum(a['hourly'][6:18]),7)
        self.assertTrue(all(a[k] is None for k in ('plan','lost','work','bcm')))

    def test_missing_final_midnight_is_not_silently_truncated(self):
        p = self.fixture()
        p['hourly']['time'].pop()
        with self.assertRaises(ValueError):
            parse_forecast(p,date(2026,12,17),1)

    def test_rejects_missing_hour_instead_of_converting_to_zero(self):
        p = self.fixture()
        p['hourly']['precipitation'][5] = None
        with self.assertRaises(ValueError):
            parse_forecast(p,date(2026,12,17),1)

    def test_rejects_wrong_times_and_nonfinite_coordinates(self):
        p = self.fixture()
        p['hourly']['time'][1] = p['hourly']['time'][2]
        with self.assertRaises(ValueError):
            parse_forecast(p,date(2026,12,17),1)
        for lat, lon in [('NaN','20'),('-91','20'),('','0'),('0','181')]:
            with self.assertRaises(ValueError):
                coordinates(lat,lon)
        self.assertEqual(coordinates('-25.1','29.1'),(-25.1,29.1))

    def test_fourteen_days_across_month_boundary(self):
        start = date(2026,12,24)
        days = [start+timedelta(days=i) for i in range(15)]
        times = [f'{day.isoformat()}T{h:02d}:00' for day in days[:14] for h in range(24)] + [f'{days[-1].isoformat()}T00:00']
        amounts = [0]*len(times)
        for i in range(15):
            amounts[24*i] = i
        payload = {'utc_offset_seconds':7200,'hourly_units':{'precipitation':'mm'},
                   'hourly':{'time':times,'precipitation':amounts}}
        rows = parse_forecast(payload,start,14)
        self.assertEqual([row['rain'] for row in rows], list(range(1,15)))
        self.assertEqual(rows[-1]['hourly'][-1],14)
        self.assertIsNone(rows[-1]['chance'])
