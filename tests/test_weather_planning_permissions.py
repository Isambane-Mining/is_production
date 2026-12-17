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
        self.frappe.whitelist = lambda: lambda f: f
        self.frappe.only_for = Mock()
        self.frappe.has_permission = Mock()
        self.frappe.get_list = Mock()
        self.frappe.PermissionError = PermissionError
        self.frappe.throw = Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg)))
        utils = ModuleType('frappe.utils')
        utils.getdate = date.fromisoformat
        utils.nowdate = lambda:'2026-12-16'
        self.modpath = 'is_production.production.page.weather_planning_report.weather_planning_report'
        with patch.dict(sys.modules, {'frappe':self.frappe, 'frappe.utils':utils}):
            sys.modules.pop(self.modpath,None)
            self.adapter=importlib.import_module(self.modpath)
        self.addCleanup(sys.modules.pop,self.modpath,None)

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
            absent = self.adapter.get_report('Another location')
            self.assertEqual(absent['forecast_source'],'not_configured')
            self.assertEqual(absent['forecast'],[])
            fetch.assert_not_called()
            data = self.adapter.get_report('Klipfontein')
            self.assertEqual(data['forecast_source'],'unavailable')
            self.assertEqual(data['forecast'],[])
            self.assertNotIn('fake-key', repr(data))
            fetch.assert_called_once_with(-25.1,29.1,'fake-key',date(2026,12,17),14)
            cache.set_value.assert_called_once()

    def test_visual_crossing_does_not_read_or_require_an_api_key(self):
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
            data = self.adapter.get_report('Klipfontein',7)
        settings.get_password.assert_not_called()
        fetch.assert_called_once_with(-25.1,29.1,date(2026,12,16),14)
        self.assertEqual(data['forecast_source'],'visual_crossing')
        self.assertEqual(len(data['forecast']),7)
