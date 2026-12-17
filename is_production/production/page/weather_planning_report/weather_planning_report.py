"""Permission-scoped Production Desk adapter for Weather Planning."""
from datetime import date, timedelta
from hashlib import sha256
import frappe
from frappe import _
from frappe.utils import getdate, nowdate
from is_production.production.controllers.weather_planning import forecast, history, seasonality

from is_production.production.controllers.weather_open_meteo import coordinates, fetch_forecast

from is_production.production.controllers.weather_visual_crossing import fetch_visual_crossing

ROLES = ('System Manager', 'Production Manager', 'Production User')

def provider_forecast(site, start, days):
    if getattr(getattr(frappe, 'local', None), 'site', None) != 'juan.isambane.co.za':
        return 'demo', None
    if not frappe.db.exists('DocType', 'Weather Planning Settings'):
        return 'demo', None
    settings = frappe.get_single('Weather Planning Settings')
    if not settings.enable_forecasts:
        return 'demo', None
    row = next((r for r in (settings.sites or []) if r.location == site and r.enabled), None)
    if not row:
        return 'not_configured', None
    lat, lon = coordinates(row.latitude, row.longitude)
    source = {'Visual Crossing (free)':'visual_crossing',
              'Open-Meteo (commercial)':'open_meteo'}.get(settings.provider)
    if not source:
        return 'unavailable', None
    if source == 'visual_crossing':
        # Include today so the final midnight is within the 15-day provider window.
        start -= timedelta(days=1)
    identity = sha256(f'{site}|{lat}|{lon}|{start}|{settings.modified}'.encode()).hexdigest()
    cache_key = f'weather_planning:v3:{source}:{identity}'
    cache = frappe.cache()
    cached = cache.get_value(cache_key)
    if cached is not None:
        return (source, cached[:days]) if cached else ('unavailable', None)
    if source == 'visual_crossing':
        actual = fetch_visual_crossing(lat, lon, start, 14)
    else:
        key = settings.get_password('open_meteo_key', raise_exception=False)
        if not key:
            return 'unavailable', None
        actual = fetch_forecast(lat, lon, key, start, 14)
    if not actual:
        cache.set_value(cache_key, [], expires_in_sec=600)
        return 'unavailable', None
    cache.set_value(cache_key, actual, expires_in_sec=3600)
    return source, actual[:days]



@frappe.whitelist()
def get_report(site=None, days=7, start=None, end=None, rate=850):
    frappe.only_for(ROLES)
    frappe.has_permission('Hourly Production', 'read', throw=True)
    if not site:
        return {'today': nowdate()}
    if not frappe.get_list('Location', filters={'name': site}, fields=['name'], limit_page_length=1):
        frappe.throw(_('You do not have access to this site.'), frappe.PermissionError)
    today = getdate(nowdate())
    try:
        start_date = date.fromisoformat(start) if start else today.replace(day=1)
        end_date = date.fromisoformat(end) if end else today
        if end_date > today:
            raise ValueError('History cannot end after today.')
        rate = float(rate)
        days = int(days)
        forecast_start = today + timedelta(days=1)
        simulated = forecast(site, forecast_start, days, rate)
        historical = history(site, start_date, end_date, rate)
        seasonal = seasonality(site, today)
        mode, observed_forecast = provider_forecast(site, forecast_start, days)
        return dict(site=site, demo=True, forecast_source=mode, timezone='Africa/Johannesburg',
                    today=today.isoformat(), start=start_date.isoformat(), end=end_date.isoformat(),
                    forecast=simulated if mode == 'demo' else (observed_forecast or []),
                    history=historical, seasonality=seasonal, rate=rate)
    except (ValueError, TypeError, OverflowError) as exc:
        frappe.throw(_(str(exc)))
