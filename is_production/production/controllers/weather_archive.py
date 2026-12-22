"""Permanent Weather Planning records: forecasts on LAB, opted-in rainfall on Live."""
import json
import frappe
from frappe import _
from frappe.utils import getdate, nowdate, now_datetime
from is_production.production.controllers.weather_archive_data import archive_key, history_window, snapshot_display
from is_production.production.controllers.weather_open_meteo import coordinates
from is_production.production.controllers.weather_schedule_policy import WEATHER_LAB_SITE, can_collect_rainfall
from is_production.production.controllers.weather_visual_crossing import fetch_visual_crossing, fetch_history

SOURCE = 'Visual Crossing'
SNAPSHOT = 'Weather Forecast Snapshot'
HISTORY = 'Weather Daily Rainfall'


def _configured_site(site, *, rainfall=False):
    frappe.only_for('System Manager')
    host = frappe.local.site
    if host != WEATHER_LAB_SITE and not (rainfall and can_collect_rainfall(host)):
        frappe.throw(_('Weather collection is not allowed on this ERP site.'), frappe.PermissionError)
    if not site or not frappe.get_list('Location', filters={'name':site}, fields=['name'], limit_page_length=1):
        frappe.throw(_('You do not have access to this site.'), frappe.PermissionError)
    settings = frappe.get_single('Weather Planning Settings')
    enabled = settings.enable_forecasts if host == WEATHER_LAB_SITE else settings.enable_automatic_collection
    if not enabled or settings.provider != 'Visual Crossing (free)':
        frappe.throw(_('Enable Visual Crossing collection in Weather Planning Settings first.'))
    row = next((row for row in (settings.sites or []) if row.location==site and row.enabled),None)
    if not row:
        frappe.throw(_('Enable valid coordinates for this site in Weather Planning Settings.'))
    lat,lon = coordinates(row.latitude,row.longitude)
    key = settings.get_password('visual_crossing_key',raise_exception=False) if settings.visual_crossing_key else None
    if settings.visual_crossing_key and not key:
        frappe.throw(_('The saved API key is unavailable. Re-enter it or leave the field blank.'))
    return round(lat,4),round(lon,4),key


def _insert_once(doctype, identity, fields):
    if not frappe.db.exists(doctype, identity):
        frappe.get_doc(dict(doctype=doctype,archive_key=identity,**fields)).insert(ignore_if_duplicate=True)


@frappe.whitelist(methods=['POST'])
def save_forecast_snapshot(site):
    return _save_forecast_snapshot(site)


def _save_forecast_snapshot(site, start=None, capture_bucket=None):
    lat,lon,key = _configured_site(site)
    start = start or getdate(nowdate())
    rows = fetch_visual_crossing(lat,lon,start,14,key=key)
    if not rows:
        frappe.throw(_('Visual Crossing did not return a complete forecast. No snapshot was saved.'))
    identity = archive_key(SOURCE,site,lat,lon,start.isoformat(),rows,capture_bucket) if capture_bucket else archive_key(SOURCE,site,lat,lon,start.isoformat(),rows)
    captured_at = now_datetime()
    _insert_once(SNAPSHOT,identity,dict(
        site=site,source=SOURCE,latitude=lat,longitude=lon,
        saved_at=captured_at,first_forecast_date=rows[0]['date'],last_forecast_date=rows[-1]['date'],
        forecast_data=json.dumps(rows,separators=(',',':'),allow_nan=False),
        **snapshot_display(site,captured_at,rows[0]['date'],rows[-1]['date'],rows)))
    return dict(snapshot=identity,days=len(rows))


@frappe.whitelist(methods=['POST'])
def import_rainfall_history(site, start, end):
    lat,lon,key = _configured_site(site, rainfall=True)
    today = getdate(nowdate())
    try:
        a,b = history_window(start,end,today)
    except (ValueError,TypeError):
        frappe.throw(_('Choose up to 31 completed days, ending no later than yesterday.'))
    rows = fetch_history(lat,lon,a,b,key=key)
    if rows is None:
        frappe.throw(_('Visual Crossing history was unavailable. No rows were saved.'))
    for row in rows:
        identity = archive_key(SOURCE,site,lat,lon,row['date'])
        _insert_once(HISTORY,identity,dict(site=site,source=SOURCE,latitude=lat,longitude=lon,
            weather_date=row['date'],rainfall_mm=row['rain'],saved_at=now_datetime()))
    return dict(available=len(rows),missing=(b-a).days+1-len(rows))


def stored_history_for_report(site, start, end):
    # Called only by the report adapter after Production and Location permission checks.
    if frappe.local.site != 'juan.isambane.co.za':
        return None
    if not frappe.db.exists('DocType',HISTORY):
        return None
    settings = frappe.get_single('Weather Planning Settings')
    configured = next((row for row in (settings.sites or []) if row.location==site and row.enabled),None)
    if not configured:
        return None
    lat, lon = coordinates(configured.latitude, configured.longitude)
    rows = frappe.get_all(HISTORY,filters={
        'site':site,'source':SOURCE,'latitude':round(lat,4),'longitude':round(lon,4),
        'weather_date':['between',[start,end]],
    },fields=['weather_date','rainfall_mm'],order_by='weather_date asc',limit_page_length=3000)
    return [dict(date=str(r.weather_date),rain=r.rainfall_mm,lost=None,bcm=None) for r in rows]



def scheduled_forecast_for_report(site, today, days):
    # Production and Location checks are enforced by the report before calling here.
    if getattr(frappe.local,'site',None) != 'juan.isambane.co.za':
        return None
    waiting = ('waiting_for_schedule', [], None)
    if not frappe.db.exists('DocType',SNAPSHOT):
        return waiting
    settings = frappe.get_single('Weather Planning Settings')
    if not settings.enable_forecasts:
        return waiting
    row=next((row for row in (settings.sites or []) if row.location==site and row.enabled),None)
    if not row:
        return 'not_configured', [], None
    lat,lon=coordinates(row.latitude,row.longitude)
    filters={'site':site,'source':SOURCE,'latitude':round(lat,4),'longitude':round(lon,4)}
    applicable=dict(filters,first_forecast_date=['<=',today],last_forecast_date=['>=',today])
    saved=frappe.get_all(SNAPSHOT,filters=applicable,fields=['forecast_data','saved_at'],
        order_by='saved_at desc, name desc',limit_page_length=1)
    if not saved:
        # Retain the last saved timestamp even when its horizon has expired.
        saved=frappe.get_all(SNAPSHOT,filters=filters,fields=['forecast_data','saved_at'],
            order_by='saved_at desc, name desc',limit_page_length=1)
    if not saved:
        return waiting
    try:
        rows=json.loads(saved[0].forecast_data)
    except (ValueError,TypeError):
        rows=[]
    return 'visual_crossing',rows,str(saved[0].saved_at)


def backfill_display_fields():
    """LAB only, idempotent: display columns only, never archive content or identities."""
    frappe.only_for('System Manager')
    if frappe.local.site != 'juan.isambane.co.za':
        frappe.throw(_('Display backfill is restricted to LAB.'),frappe.PermissionError)
    updated=0
    for record in frappe.get_all(SNAPSHOT,fields=['name','site','saved_at','first_forecast_date',
            'last_forecast_date','forecast_data'],limit_page_length=0):
        try:
            rows=json.loads(record.forecast_data)
        except (ValueError,TypeError):
            rows=[]
        fields=snapshot_display(record.site,record.saved_at,record.first_forecast_date,record.last_forecast_date,rows)
        existing=frappe.db.get_value(SNAPSHOT,record.name,list(fields),as_dict=True)
        if any(existing.get(k)!=v for k,v in fields.items()):
            frappe.db.set_value(SNAPSHOT,record.name,fields,update_modified=False)
            updated+=1
    return {'updated':updated}
