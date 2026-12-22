import importlib
import sys
import unittest
from datetime import date
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

class PermissionBoundary(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType('frappe')
        self.frappe._ = str
        self.frappe.whitelist = lambda **kwargs: lambda f: f
        self.frappe.only_for = Mock()
        self.frappe.has_permission = Mock()
        self.frappe.get_list = Mock()
        self.frappe.PermissionError = PermissionError
        self.frappe.throw = Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg)))
        utils = ModuleType('frappe.utils')
        utils.getdate = date.fromisoformat
        utils.nowdate = lambda:'2026-12-16'
        from datetime import datetime
        utils.get_datetime = lambda x: datetime.fromisoformat(x)
        utils.get_system_timezone = lambda:'Africa/Johannesburg'
        utils.now_datetime = lambda:datetime(2026,12,16,12)
        self.modpath = 'is_production.production.page.weather_planning_report.weather_planning_report'
        with patch.dict(sys.modules, {'frappe':self.frappe, 'frappe.utils':utils}):
            self.archive_path='is_production.production.controllers.weather_archive'
            sys.modules.pop(self.archive_path,None)
            sys.modules.pop(self.modpath,None)
            self.adapter=importlib.import_module(self.modpath)
            self.archive=sys.modules[self.archive_path]
            self.schedule_path='is_production.production.controllers.weather_scheduler'
            sys.modules.pop(self.schedule_path,None)
            self.schedule=importlib.import_module(self.schedule_path)
        self.addCleanup(sys.modules.pop,self.modpath,None)
        self.addCleanup(sys.modules.pop,self.archive_path,None)
        self.addCleanup(sys.modules.pop,self.schedule_path,None)
        saved=patch.object(self.adapter,'scheduled_forecast_for_report',return_value=None)
        saved.start()
        self.addCleanup(saved.stop)

    def test_site_must_be_visible(self):
        self.frappe.get_list.return_value=[]
        with self.assertRaises(PermissionError):
            self.adapter.get_report('Hidden')
        self.frappe.get_list.assert_called_once_with('Location',filters={'name':'Hidden'},fields=['name'],limit_page_length=1)

    def test_no_production_permission_means_no_query(self):
        self.frappe.has_permission.side_effect=PermissionError
        with self.assertRaises(PermissionError):
            self.adapter.get_report('Klipfontein')
        self.frappe.get_list.assert_not_called()

    def test_allowed_returns_demo_only(self):
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        data=self.adapter.get_report('Klipfontein',14)
        self.assertTrue(data['demo'])
        self.assertEqual(len(data['forecast']),14)
        self.assertEqual(data['forecast'][0]['date'],'2026-12-17')

    def test_provider_not_queried_for_unauthorized_location(self):
        self.frappe.get_list.return_value=[]
        with patch.object(self.adapter,'provider_forecast') as provider:
            with self.assertRaises(PermissionError):
                self.adapter.get_report('Hidden')
            provider.assert_not_called()

    def test_no_provider_access_on_live_even_if_settings_exist(self):
        self.frappe.local = SimpleNamespace(site='live.example')
        self.frappe.get_single = Mock()
        self.assertEqual(self.adapter.provider_forecast('Klipfontein',date(2026,12,17),7),('demo',None))
        self.frappe.get_single.assert_not_called()

    def test_limited_to_enabled_site_and_no_demo_fallback_on_failure(self):
        restore=patch.object(self.adapter,'stored_history_for_report',return_value=None)
        restore.start()
        self.addCleanup(restore.stop)
        self.frappe.local = SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.db = Mock()
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        self.frappe.get_single=Mock(return_value=SimpleNamespace(enable_forecasts=1, provider='Open-Meteo (commercial)', modified='x',
            sites=[SimpleNamespace(location='Klipfontein',enabled=1,latitude='-25.1',longitude='29.1')],
            get_password=Mock(return_value='fake-key')))
        cache=Mock()
        cache.get_value.return_value=None
        self.frappe.cache=Mock(return_value=cache)
        with patch.object(self.adapter,'fetch_forecast',return_value=None) as fetch:
            mode, rows = self.adapter.provider_forecast('Another location',date(2026,12,17),7)
            self.assertEqual(mode,'not_configured')
            self.assertIsNone(rows)
            fetch.assert_not_called()
            mode, rows = self.adapter.provider_forecast('Klipfontein',date(2026,12,17),7)
            self.assertEqual(mode,'unavailable')
            self.assertIsNone(rows)
            self.assertNotIn('fake-key', repr((mode,rows)))
            fetch.assert_called_once_with(-25.1,29.1,'fake-key',date(2026,12,17),14)
            cache.set_value.assert_called_once()

    def test_visual_crossing_does_not_read_or_require_an_api_key(self):
        restore=patch.object(self.adapter,'stored_history_for_report',return_value=None)
        restore.start()
        self.addCleanup(restore.stop)
        self.frappe.local = SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.db = Mock()
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        settings = SimpleNamespace(enable_forecasts=1, provider='Visual Crossing (free)', modified='x',
            sites=[SimpleNamespace(location='Klipfontein',enabled=1,latitude='-25.1',longitude='29.1')],
            get_password=Mock())
        self.frappe.get_single=Mock(return_value=settings)
        cache=Mock()
        cache.get_value.return_value=None
        self.frappe.cache=Mock(return_value=cache)
        fixtures=[{'rain':4}]*14
        with patch.object(self.adapter,'fetch_visual_crossing',return_value=fixtures) as fetch:
            mode, rows = self.adapter.provider_forecast('Klipfontein',date(2026,12,17),7)
        settings.get_password.assert_not_called()
        fetch.assert_called_once_with(-25.1,29.1,date(2026,12,16),14)
        self.assertEqual(mode,'visual_crossing')
        self.assertEqual(len(rows),7)

    def test_history_uses_saved_provider_rows_and_not_simulated_losses(self):
        self.frappe.local = SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        archive=[{'date':'2026-12-11','rain':0,'lost':None,'bcm':None}]
        with patch.object(self.adapter,'stored_history_for_report',return_value=archive), \
             patch.object(self.adapter,'provider_forecast',return_value=('demo',None)):
            result=self.adapter.get_report('Klipfontein',7)
        self.assertEqual(result['history_source'],'visual_crossing')
        self.assertEqual(result['history'][10],archive[0])
        self.assertEqual(result['history_coverage']['missing'],15)
        self.assertIsNone(result['history'][0]['rain'])

    def test_collection_replay_preserves_one_row_per_day_and_forecast(self):
        archive = self.archive
        done = {}
        def save(fields):
            class Record:
                def insert(self, ignore_if_duplicate=False):
                    done[(fields['doctype'],fields['archive_key'])]=fields
            return Record()
        self.frappe.db=SimpleNamespace(exists=lambda kind,key:(kind,key) in done)
        self.frappe.get_doc=Mock(side_effect=save)
        with patch.object(archive,'_configured_site',return_value=(-25.1,29.1,'fake-key')), \
             patch.object(archive,'fetch_visual_crossing',return_value=[{'date':'2026-12-16','rain':4}]), \
             patch.object(archive,'fetch_history',return_value=[{'date':'2026-12-15','rain':0}]):
            for _ in range(2):
                archive.save_forecast_snapshot('Klipfontein')
                status=archive.import_rainfall_history('Klipfontein','2026-12-14','2026-12-15')
        self.assertEqual(status,{'available':1,'missing':1})
        self.assertEqual(sorted(x[0] for x in done), ['Weather Daily Rainfall','Weather Forecast Snapshot'])
        self.assertNotIn('fake-key',repr(done))
        self.assertEqual(self.frappe.get_doc.call_count,2)

    def test_archive_refuses_changes_on_live_before_reading_settings(self):
        archive=self.archive
        self.frappe.local=SimpleNamespace(site='live.example')
        self.frappe.get_single=Mock()
        with self.assertRaises(PermissionError):
            archive.save_forecast_snapshot('Klipfontein')
        self.frappe.get_single.assert_not_called()

    def test_automatic_forecast_reads_saved_rows_not_the_provider(self):
        self.frappe.local=SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        saved=('visual_crossing',[{'date':'2026-12-16','rain':1,'chance':None,'hourly':[1]+[0]*23,
            'plan':None,'lost':None,'work':None,'bcm':None}],'2026-12-16 12:10:00')
        with patch.object(self.adapter,'stored_history_for_report',return_value=[]), \
             patch.object(self.adapter,'scheduled_forecast_for_report',return_value=saved), \
             patch.object(self.adapter,'provider_forecast') as provider:
            result=self.adapter.get_report('Klipfontein',7)
        provider.assert_not_called()
        self.assertEqual(result['forecast_saved_at'],saved[2])
        self.assertEqual(result['forecast'],saved[1])

    def test_scheduled_collection_does_nothing_on_live_or_when_disabled(self):
        self.frappe.local=SimpleNamespace(site='live.example')
        self.frappe.get_single=Mock()
        self.assertIsNone(self.schedule.collect_forecast())
        self.assertIsNone(self.schedule.collect_history())
        self.frappe.get_single.assert_not_called()
        self.frappe.local.site='juan.isambane.co.za'
        self.frappe.db=Mock()
        self.frappe.get_single.return_value=SimpleNamespace(enable_automatic_collection=0)
        self.assertIsNone(self.schedule.collect_forecast())
        self.assertIsNone(self.schedule.collect_history())

    def test_weather_job_registration_keeps_live_rainfall_only(self):
        job_module = ModuleType('frappe.core.doctype.scheduled_job_type.scheduled_job_type')
        job_module.insert_single_event = Mock()
        job = job_module.insert_single_event
        self.frappe.db = Mock()
        for site, expected in [
            ('isambane.co.za', [(self.schedule.HISTORY_METHOD, '40 6 * * *')]),
            ('www.isambane.co.za', [(self.schedule.HISTORY_METHOD, '40 6 * * *')]),
            ('unrelated.example', []),
            ('juan.isambane.co.za', [(self.schedule.FORECAST_METHOD, '10 0,6,12,18 * * *'),
                                    (self.schedule.HISTORY_METHOD, '40 6 * * *')]),
        ]:
            with self.subTest(site=site), patch.dict(sys.modules, {job_module.__name__: job_module}):
                job.reset_mock()
                self.frappe.local = SimpleNamespace(site=site)
                self.frappe.db.get_value.side_effect = lambda *a, **k: SimpleNamespace(
                    name=a[1]['method'], cron_format=dict(expected)[a[1]['method']])
                self.schedule.register_weather_jobs()
                self.assertEqual([c.args for c in job.call_args_list],
                                 [('Cron', method, cron) for method, cron in expected])

    def test_official_live_only_collects_opted_in_rainfall(self):
        self.frappe.local = SimpleNamespace(site='isambane.co.za')
        self.frappe.db = Mock()
        settings = SimpleNamespace(enable_automatic_collection=1, enable_forecasts=0,
            provider='Visual Crossing (free)', sites=[
                SimpleNamespace(location='Klipfontein', enabled=1),
                SimpleNamespace(location='Disabled', enabled=0)])
        self.frappe.get_single = Mock(return_value=settings)
        with patch.object(self.schedule, '_collect_history') as rain, \
             patch.object(self.schedule, '_save_forecast_snapshot') as forecast:
            self.assertIsNone(self.schedule.collect_forecast())
            self.assertEqual(self.schedule.collect_history(), {'sites': 1})
            rain.assert_called_once()
            self.assertEqual(rain.call_args.args[0], 'Klipfontein')
            forecast.assert_not_called()
            settings.enable_automatic_collection = 0
            self.assertIsNone(self.schedule.collect_history())

    def test_live_rainfall_archive_keeps_opt_in_and_location_permissions(self):
        self.frappe.local = SimpleNamespace(site='www.isambane.co.za')
        self.frappe.get_list.return_value = [{'name': 'Klipfontein'}]
        settings = SimpleNamespace(enable_automatic_collection=1, enable_forecasts=0,
            visual_crossing_key=None, provider='Visual Crossing (free)', sites=[
                SimpleNamespace(location='Klipfontein', enabled=1, latitude=-25.1, longitude=29.1)])
        self.frappe.get_single = Mock(return_value=settings)
        with patch.object(self.archive, 'fetch_history', return_value=[{'date': '2026-12-15', 'rain': 0}]) as pull, \
             patch.object(self.archive, '_insert_once') as insert:
            self.archive.import_rainfall_history('Klipfontein', '2026-12-15', '2026-12-15')
            self.assertEqual(insert.call_args.args[0], 'Weather Daily Rainfall')
            self.assertEqual(insert.call_args.args[2]['rainfall_mm'], 0)
            self.frappe.only_for.assert_called_with('System Manager')
            with self.assertRaises(PermissionError):
                self.archive.save_forecast_snapshot('Klipfontein')
            settings.enable_automatic_collection = 0
            with self.assertRaises(ValueError):
                self.archive.import_rainfall_history('Klipfontein', '2026-12-15', '2026-12-15')
            self.frappe.get_list.return_value = []
            with self.assertRaises(PermissionError):
                self.archive.import_rainfall_history('Klipfontein', '2026-12-15', '2026-12-15')
            pull.assert_called_once()

    def test_live_initial_collection_enqueues_history_not_forecast(self):
        self.frappe.local = SimpleNamespace(site='isambane.co.za')
        self.frappe.db = Mock()
        self.frappe.enqueue = Mock()
        self.frappe.get_single = Mock(return_value=SimpleNamespace(
            enable_automatic_collection=1, enable_forecasts=0, provider='Visual Crossing (free)',
            sites=[SimpleNamespace(location='Klipfontein', enabled=1)]))
        self.assertEqual(self.schedule.queue_initial_collection(), {'queued': True})
        self.frappe.enqueue.assert_called_once()
        self.assertEqual(self.frappe.enqueue.call_args.args, (self.schedule.HISTORY_METHOD,))
        self.assertTrue(self.frappe.enqueue.call_args.kwargs['enqueue_after_commit'])

    def test_scheduled_forecast_has_a_six_hour_capture_slot(self):
        self.frappe.db=Mock()
        with patch.object(self.schedule,'configured_schedule_sites',return_value=['Klipfontein']), \
             patch.object(self.schedule,'_save_forecast_snapshot') as save:
            self.schedule.collect_forecast()
        args, kw=save.call_args
        self.assertEqual(args,('Klipfontein',))
        self.assertIn(kw['capture_bucket'][-2:],{'00','06','12','18'})

    def test_multi_site_collection_uses_all_enabled_locations(self):
        self.frappe.local=SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.db=Mock()
        self.frappe.get_single=Mock(return_value=SimpleNamespace(
            enable_automatic_collection=1,enable_forecasts=1,provider='Visual Crossing (free)',
            sites=[SimpleNamespace(location='Klipfontein',enabled=1),
                   SimpleNamespace(location='Kriel',enabled=0),
                   SimpleNamespace(location='Uitgevallen',enabled=1)]))
        self.assertEqual(self.schedule.configured_schedule_sites(),['Klipfontein','Uitgevallen'])
        with patch.object(self.schedule,'_save_forecast_snapshot') as save:
            self.schedule.collect_forecast()
        self.assertEqual([call.args[0] for call in save.call_args_list],['Klipfontein','Uitgevallen'])

    def test_weather_collection_continues_if_one_site_fails(self):
        self.frappe.db=Mock()
        worker=Mock(side_effect=[RuntimeError('sensitive-detail'),{'days':14}])
        with self.assertRaisesRegex(RuntimeError,'Klipfontein') as error:
            self.schedule.collect_sites(['Klipfontein','Uitgevallen'],worker)
        self.assertNotIn('sensitive-detail',str(error.exception))
        self.assertEqual([call.args[0] for call in worker.call_args_list],['Klipfontein','Uitgevallen'])
        self.frappe.db.commit.assert_called_once()
        self.frappe.db.rollback.assert_called_once()

    def test_lab_empty_archive_never_calls_provider_or_generates_demo(self):
        self.frappe.local=SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.get_list.return_value=[{'name':'Klipfontein'}]
        with patch.object(self.adapter,'stored_history_for_report',return_value=[]), \
             patch.object(self.adapter,'provider_forecast') as provider, \
             patch.object(self.adapter,'forecast') as demo:
            result=self.adapter.get_report('Klipfontein',7)
        provider.assert_not_called()
        demo.assert_not_called()
        self.assertFalse(result['demo'])
        self.assertEqual(result['history_coverage']['present'],0)
        self.assertTrue(all(r['rain'] is None for r in result['history']))
        self.assertTrue(all(r['baseline'] is None for r in result['seasonality']['rows']))

    def test_denied_site_never_reads_either_archive(self):
        self.frappe.local=SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.get_list.return_value=[]
        with patch.object(self.adapter,'stored_history_for_report') as history, \
             patch.object(self.adapter,'scheduled_forecast_for_report') as forecast:
            with self.assertRaises(PermissionError):
                self.adapter.get_report('Hidden')
        history.assert_not_called()
        forecast.assert_not_called()

    def test_snapshot_query_uses_enabled_site_coordinates_and_applicable_range(self):
        self.frappe.local=SimpleNamespace(site='juan.isambane.co.za')
        self.frappe.db=Mock()
        self.frappe.get_single=Mock(return_value=SimpleNamespace(enable_forecasts=1,
            sites=[SimpleNamespace(location='Visible',enabled=1,latitude=-25,longitude=29)]))
        self.frappe.get_all=Mock(return_value=[SimpleNamespace(forecast_data='[]',saved_at='2026-12-16 12:00:00')])
        self.archive.scheduled_forecast_for_report('Hidden',date(2026,12,16),7)
        self.frappe.get_all.assert_not_called()
        self.archive.scheduled_forecast_for_report('Visible',date(2026,12,16),7)
        filters=self.frappe.get_all.call_args.kwargs['filters']
        self.assertEqual(filters['site'],'Visible')
        self.assertEqual((filters['latitude'],filters['longitude']),(-25,29))
        self.assertEqual(filters['first_forecast_date'],['<=',date(2026,12,16)])
        self.assertEqual(filters['last_forecast_date'],['>=',date(2026,12,16)])
