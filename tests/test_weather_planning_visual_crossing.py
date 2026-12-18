from datetime import date
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from is_production.production.controllers.weather_visual_crossing import fetch_visual_crossing, parse_timeline

class VisualCrossingTest(unittest.TestCase):
    def payload(self):
        return {'timezone':'Africa/Johannesburg','tzoffset':2,'days':[
            {'datetime':f'2026-12-{d:02d}', 'hours':[
                {'datetime':f'{h:02d}:00:00','precip': (4 if d==17 else 9) if h==0 else 7 if h==18 else 0,
                 'precipprob':98 if d==17 and h==0 else 72 if d==18 and h==0 else 0}
                for h in range(24)]}
            for d in (17,18)]}

    def test_picks_the_hour_before_timestamp_and_reconciles_day(self):
        [row] = parse_timeline(self.payload(),date(2026,12,17),1)
        self.assertEqual((row['rain'],row['chance'],row['hourly'][17],row['hourly'][23]), (16,72,7,9))
        self.assertIsNone(row['bcm'])

    def test_fails_closed_without_midnight_or_timezone(self):
        payload = self.payload()
        payload['days'].pop()
        with self.assertRaises(ValueError):
            parse_timeline(payload,date(2026,12,17),1)
        payload = self.payload()
        payload['tzoffset'] = 0
        with self.assertRaises(ValueError):
            parse_timeline(payload,date(2026,12,17),1)

    def test_transport_no_key_only_coordinates_and_dates(self):
        reply = Mock(status_code=200)
        reply.json.return_value=self.payload()
        request=Mock(return_value=reply)
        with patch.dict(sys.modules,{'requests':SimpleNamespace(get=request,RequestException=RuntimeError)}):
            self.assertIsNotNone(fetch_visual_crossing(-25,29,date(2026,12,17),1))
        args, kwargs = request.call_args
        self.assertTrue(args[0].endswith('/-25.0000,29.0000/2026-12-17/2026-12-18'))
        self.assertNotIn('key',kwargs['params'])
        self.assertFalse(kwargs['allow_redirects'])

    def test_optional_account_key_is_only_sent_to_the_provider(self):
        reply=Mock(status_code=200)
        reply.json.return_value=self.payload()
        request=Mock(return_value=reply)
        with patch.dict(sys.modules,{'requests':SimpleNamespace(get=request,RequestException=RuntimeError)}):
            [row]=fetch_visual_crossing(-25,29,date(2026,12,17),1,key='test-only-key')
        args, kwargs=request.call_args
        self.assertNotIn('test-only-key', args[0])
        self.assertEqual(kwargs['params']['key'], 'test-only-key')
        self.assertNotIn('test-only-key', repr(row))
