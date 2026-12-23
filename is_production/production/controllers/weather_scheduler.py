"""Frappe schedules for LAB weather and opted-in Live rainfall."""
from datetime import datetime
from zoneinfo import ZoneInfo
import frappe
from frappe.utils import get_system_timezone, getdate
from is_production.production.controllers.weather_archive import (
    HISTORY, SOURCE, _configured_site, _save_forecast_snapshot, import_rainfall_history,
)
from is_production.production.controllers.weather_schedule_policy import (
    WEATHER_LAB_SITE as LAB, can_collect_rainfall, cron_for, lookback,
)
PREFIX = 'is_production.production.controllers.weather_scheduler.'
FORECAST_METHOD = PREFIX+'collect_forecast'
HISTORY_METHOD = PREFIX+'collect_history'
SAST = ZoneInfo('Africa/Johannesburg')


def register_weather_jobs():
    site = frappe.local.site
    if not can_collect_rainfall(site):
        return
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_single_event
    forecast_cron, history_cron = cron_for(get_system_timezone())
    jobs = [(HISTORY_METHOD, history_cron)]
    if site == LAB:
        jobs.insert(0, (FORECAST_METHOD, forecast_cron))
    for method, cron in jobs:
        insert_single_event('Cron',method,cron)
        job = frappe.db.get_value('Scheduled Job Type',{'method':method},['name','cron_format'],as_dict=True)
        if not job or job.cron_format != cron:
            raise RuntimeError('Could not register a weather collection job.')
        frappe.db.set_value('Scheduled Job Type',job.name,'create_log',1)
    return {'registered': [method for method, _ in jobs], 'site': site}


def configured_schedule_sites(*, rainfall=False):
    site = getattr(getattr(frappe, 'local', None), 'site', None)
    if site != LAB and not (rainfall and can_collect_rainfall(site)):
        return []
    if not frappe.db.exists('DocType', 'Weather Planning Settings'):
        return []
    settings = frappe.get_single('Weather Planning Settings')
    if not settings.enable_automatic_collection or settings.provider != 'Visual Crossing (free)':
        return []
    if site == LAB and not settings.enable_forecasts:
        return []
    sites = list(dict.fromkeys(row.location for row in (settings.sites or []) if row.enabled and row.location))
    if len(sites) > 20:
        raise RuntimeError('Automatic weather collection is limited to 20 enabled sites.')
    return sites


def collect_sites(sites, worker):
    """Commit each successful site even when another site fails."""
    if not sites:
        return None
    failures = []
    for site in sites:
        try:
            worker(site)
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            failures.append(site)
    if failures:
        # Keep the scheduler status actionable without including provider exceptions or keys.
        raise RuntimeError('Weather collection failed for: ' + ', '.join(failures))
    return {'sites':len(sites)}


def collect_forecast():
    now = datetime.now(SAST)
    slot = f'{now.date().isoformat()}T{now.hour//6*6:02d}'
    return collect_sites(configured_schedule_sites(),
        lambda site: _save_forecast_snapshot(site,start=now.date(),capture_bucket=slot))


def _collect_history(site,today):
    lat,lon,_ = _configured_site(site, rainfall=True)
    stored = frappe.get_all(HISTORY,filters={'site':site,'source':SOURCE,'latitude':lat,'longitude':lon},
                           fields=['weather_date'],order_by='weather_date desc',limit_page_length=1)
    start,end = lookback(today,bool(stored),getdate(stored[0].weather_date) if stored else None)
    result = import_rainfall_history(site,start.isoformat(),end.isoformat())
    if not result['available']:
        raise RuntimeError('Visual Crossing returned no usable daily rainfall for the history job.')
    return result


def collect_history():
    today=datetime.now(SAST).date()
    return collect_sites(configured_schedule_sites(rainfall=True),lambda site: _collect_history(site,today))


def queue_initial_collection():
    if not configured_schedule_sites(rainfall=True):
        return {'queued':False,'reason':'Automatic Weather collection is not enabled.'}
    if frappe.local.site == LAB:
        frappe.enqueue(FORECAST_METHOD,queue='default',enqueue_after_commit=True,
            job_id='weather_initial_forecast',deduplicate=True)
    frappe.enqueue(HISTORY_METHOD,queue='default',enqueue_after_commit=True,
        job_id='weather_initial_history',deduplicate=True)
    return {'queued':True}
