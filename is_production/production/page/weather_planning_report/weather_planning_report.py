"""Permission-scoped Production Desk adapter for Weather Planning."""
from datetime import date, timedelta
from hashlib import sha256
import frappe
from frappe import _
from frappe.utils import getdate, nowdate, now_datetime, get_datetime
from is_production.production.controllers.weather_planning import forecast, history, seasonality

from is_production.production.controllers.weather_open_meteo import coordinates, fetch_forecast

from is_production.production.controllers.weather_visual_crossing import fetch_visual_crossing
from is_production.production.controllers.weather_archive import scheduled_forecast_for_report, stored_history_for_report

from is_production.production.controllers.weather_archive_data import history_view, saved_seasonality, snapshot_view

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
        if getattr(settings, 'visual_crossing_key', None):
            key = settings.get_password('visual_crossing_key', raise_exception=False)
            if not key:
                return 'unavailable', None
            actual = fetch_visual_crossing(lat, lon, start, 14, key=key)
        else:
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
        if days not in (7,14):
            raise ValueError('Select a 7-day or 14-day forecast.')
        from is_production.production.controllers.weather_planning import rate_check
        rate_check(rate)
        is_lab = getattr(getattr(frappe,'local',None),'site',None) == 'juan.isambane.co.za'
        if is_lab:
            recorded = stored_history_for_report(site,start_date,end_date) or []
            historical = history_view(recorded,start_date,end_date)
            seasonal_records = stored_history_for_report(site,date(today.year-5,1,1),today-timedelta(days=1)) or []
            seasonal = saved_seasonality(seasonal_records,today)
            mode, rows, saved_at = scheduled_forecast_for_report(site,today,days) or ('waiting_for_schedule',[],None)
            view = snapshot_view(rows,today,days,get_datetime(saved_at) if saved_at else None,now_datetime())
            return dict(site=site,demo=False,forecast_source=mode,forecast_saved_at=saved_at,
                forecast_coverage=dict(missing=view['missing'],stale=view['stale'],expected=days),
                history_source='visual_crossing',timezone='Africa/Johannesburg',today=today.isoformat(),
                start=start_date.isoformat(),end=end_date.isoformat(),forecast=view['rows'],
                history=historical['rows'],history_coverage=historical['coverage'],seasonality=seasonal,rate=rate)
        # Preserve the existing non-LAB demonstration; LAB never enters this path.
        simulated = forecast(site,forecast_start,days,rate)
        historical = history(site,start_date,end_date,rate)
        mode, observed_forecast = provider_forecast(site,forecast_start,days)
        return dict(site=site,demo=True,forecast_source=mode,forecast_saved_at=None,history_source='demo',
            timezone='Africa/Johannesburg',today=today.isoformat(),start=start_date.isoformat(),end=end_date.isoformat(),
            forecast=simulated if mode=='demo' else (observed_forecast or []),history=historical,
            seasonality=seasonality(site,today),rate=rate)
    except (ValueError, TypeError, OverflowError) as exc:
        frappe.throw(_(str(exc)))
