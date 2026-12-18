"""Configurable HOD PowerPoint delivery; use run_now(name, send=0) for a private preview."""
from datetime import datetime
from html import escape
from io import BytesIO
from pathlib import Path
import uuid
import json

import frappe
from . import hod_schedule_policy as policy

SCHEDULE = 'HOD Presentation Schedule'
DELIVERY = 'HOD Presentation Delivery'
SETTINGS = 'HOD Presentation Settings'


def _now():
    from frappe.utils import now_datetime
    return now_datetime()


def _schedule(name, *, for_update=False):
    return frappe.get_doc(SCHEDULE, name, for_update=for_update)


def _groups(doc, *, sending=False, lock=False):
    def lookup(user):
        return frappe.db.get_value('User', user, ['email', 'enabled'],
                                   as_dict=True, for_update=lock)
    return policy.delivery_groups(doc, lookup, sending=sending)


def _recipients(doc, *, sending=False):
    return [email for group in _groups(doc, sending=sending).values() for email in group]


def check_environment(doc):
    if doc.get('delivery_site') != frappe.local.site:
        raise ValueError('Delivery Frappe Site must match this Frappe site before email can be queued.')


def validate_rows(rows, expected_sites, *, engineering=True):
    actual = [row.get('site') for row in rows]
    if len(actual) != len(set(actual)) or set(actual) != set(expected_sites):
        raise ValueError('Incomplete or duplicate site dashboards; refusing a partial export.')
    if engineering and any(not isinstance(row.get('engineering'), dict) for row in rows):
        raise ValueError('A site is missing its engineering snapshot.')


def validate_schedule(doc):
    from frappe.utils import get_system_timezone
    from is_production.production.report.hod_presentation import hod_presentation as report
    if get_system_timezone() != 'Africa/Johannesburg':
        raise ValueError('HOD schedules require site timezone Africa/Johannesburg.')
    policy.sites(doc)
    policy.presentation_type(doc)
    _recipients(doc)
    policy.send_time(doc.get('send_time'))
    frequency = doc.get('frequency') or 'Daily'
    if frequency not in ('Daily', 'Weekly'):
        raise ValueError('Select Daily or Weekly.')
    if frequency == 'Weekly' and doc.get('weekday') not in policy.WEEKDAYS:
        raise ValueError('Select a weekday.')
    for field, choices in [('summary_type',report.SUMMARY_TYPES),('machine_scope',report.MACHINE_SCOPES),
            ('asset_ownership',report.ASSET_OWNERSHIP_OPTIONS),('au_target_filter',report.AU_TARGET_FILTERS)]:
        if doc.get(field) not in choices:
            raise ValueError('Invalid '+field)
    user = doc.get('run_as')
    account = frappe.db.get_value('User', user, ['enabled','user_type'], as_dict=True) if user else None
    if not account or not account.enabled or account.user_type != 'System User' or user == 'Guest':
        raise ValueError('Run As must be an enabled System User with report permissions.')
    previous = frappe.session.user
    try:
        frappe.set_user(user)
        report.check_report_access()
    finally:
        frappe.set_user(previous)


def monday_schedule(doc):
    return policy.is_monday_schedule(doc)


def _settings():
    """Return this Frappe site's HOD settings; missing DocTypes fail closed."""
    if not frappe.db.exists("DocType", SETTINGS):
        return None
    return frappe.get_single(SETTINGS)


def weekly_dispatch_enabled():
    if not policy.delivery_allowed_on_site(frappe.local.site):
        return False
    settings = _settings()
    return bool(settings and settings.enable_weekly_dispatch)


def historical_preview_enabled():
    settings = _settings()
    return bool(settings and settings.allow_historical_preview)


def dispatch_weekly_hod():
    """Only explicitly enabled sites may automatically queue the HOD schedule."""
    if weekly_dispatch_enabled():
        dispatch_due(weekly_only=True)


def dispatch_due(weekly_only=False):
    """One optional hook queues each due slot once. No recovery/reconciliation job."""
    if not frappe.db.exists('DocType', SCHEDULE):
        return
    now = _now()
    filters = {'enabled': 1}
    if weekly_only:
        filters.update(name='Daily HOD', frequency='Weekly', weekday='Monday', send_time='06:00:00')
    for name in frappe.get_all(SCHEDULE, filters=filters, pluck='name'):
        try:
            doc = _schedule(name)
            if doc.get('delivery_site') != frappe.local.site:
                continue
            if weekly_only and not monday_schedule(doc):
                continue
            slot = policy.due_slot(doc, now)
            if not slot:
                continue
            key = _claim_delivery(doc, slot, 'Scheduled')
            if key:
                frappe.db.commit()
                try:
                    frappe.enqueue('is_production.production.controllers.hod_presentation_scheduler.deliver',
                        queue='long', timeout=1800, enqueue_after_commit=False, delivery_name=key)
                except Exception:
                    frappe.db.rollback()
                    frappe.db.set_value(DELIVERY, key, {'status': 'Failed',
                        'completed_at': _now(), 'error': 'Could not enqueue delivery. Review before manually retrying.'},
                        update_modified=False)
                    frappe.db.commit()
                    raise
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title='HOD schedule dispatch failed', message=frappe.get_traceback())


def _claim_delivery(doc, slot, trigger):
    key = policy.delivery_key(doc.name, slot)
    frappe.db.savepoint('hod_delivery_claim')
    try:
        frappe.get_doc({'doctype':DELIVERY,'delivery_key':key,'schedule':doc.name,
            'scheduled_slot':slot,'trigger_type':trigger,'status':'Queued'}).insert(ignore_permissions=True)
    except frappe.DuplicateEntryError:
        frappe.db.rollback(save_point='hod_delivery_claim')
        return None
    return key


def _presentation_rows(page, filters):
    sites = filters['site']
    mode = policy.presentation_type(filters)
    safety = None
    if mode in ('All', 'Safety'):
        safety = page.get_hod_safety_data(
            sites=list(sites), end_date=filters['end_date'], selected_sites_only=1
        )
        covered = (safety or {}).get('safe_days_sites') or []
        if len(covered) != len(sites) or set(covered) != set(sites):
            raise ValueError("Safety coverage differs from the scheduled sites. No email queued.")
    if mode == 'Safety':
        return [], safety
    result = page.get_data(dict(filters))
    rows = result.get('result') or []
    validate_rows(rows, sites, engineering=mode != 'Production')
    by_site = {row['site']: row for row in rows}
    return [by_site[site] for site in sites], safety


def _generate(doc, *, selected_sites, preview_sunday=None):
    from is_production.production.page.hod_presentation import hod_presentation as page
    from is_production.production.report.hod_presentation import hod_presentation as report
    from .hod_schedule_renderer import capture

    validate_schedule(doc)
    filters = policy.report_filters(doc, _now().date())
    if not selected_sites or not set(selected_sites).issubset(filters['site']):
        raise ValueError('Invalid HOD recipient sites.')
    filters['site'] = list(selected_sites)
    if preview_sunday is not None:
        if not historical_preview_enabled() or doc.enabled or preview_sunday.weekday() != 6:
            raise ValueError("Historical previews require the Singleton setting and a disabled schedule.")
        filters["end_date"] = preview_sunday.isoformat()
    previous = frappe.session.user
    try:
        frappe.set_user(doc.run_as)
        rows, safety = _presentation_rows(page, filters)
        app = Path(frappe.get_app_path('is_production')).resolve()
        bench = Path(frappe.get_site_path()).resolve().parents[1]
        no_sandbox = bool(frappe.conf.get('hod_browser_no_sandbox', False))
        public = Path(frappe.get_site_path('public', 'files')).resolve()
        logo = public / 'ISAMBANE-WHITE.png'
        if logo.is_symlink() or not logo.is_file():
            raise ValueError('Missing public HOD logo: ISAMBANE-WHITE.png')
        slides = capture(json.loads(frappe.as_json(rows)), bench, app, no_sandbox=no_sandbox, logo=logo.read_bytes(),
                         safety=json.loads(frappe.as_json(safety)) if safety else None,
                         end_date=filters["end_date"], presentation_type=filters["presentation_type"])
        covered = [site for slide in slides for site in slide.pop("covered_sites", [])]
        if (not slides or sorted(covered) != sorted(row["site"] for row in rows)
                or (filters["presentation_type"] != "Production"
                    and len(slides) != len(rows) + int(safety is not None))):
            raise ValueError('A dashboard capture is missing; refusing a partial presentation.')
        output = BytesIO()
        report.build_hod_presentation({'site':' / '.join(filters['site']),
            'generated_by':doc.run_as,'captured_slides':slides},output)
        content = output.getvalue()
        from zipfile import ZipFile
        import re
        with ZipFile(BytesIO(content)) as deck:
            parts = [n for n in deck.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
            if deck.testzip() or len(parts) != len(slides):
                raise ValueError("Incomplete PowerPoint. No email queued.")
        if not content.startswith(b'PK'):
            raise ValueError('PowerPoint builder did not produce a PPTX file.')
    finally:
        frappe.set_user(previous)
    filename = 'HOD_Presentation_to_'+filters['end_date']+'.pptx'
    return content, filename, filters


def _save_presentation(doc, content, filename):
    from frappe.utils.file_manager import save_file
    return save_file(filename, content, SCHEDULE, doc.name, is_private=1)


def _email_ready():
    from frappe.utils import cint
    if not policy.delivery_allowed_on_site(frappe.local.site):
        raise ValueError("HOD email is available only on Isambane Live. Use Preview on this site.")
    if cint(frappe.conf.get('mute_emails')) or cint(frappe.conf.get('disable_email_queue')):
        raise ValueError('Email is muted/disabled on this site; preview is still available.')
    if not frappe.db.exists('Email Account', {'enable_outgoing':1,'default_outgoing':1}):
        raise ValueError('Configure a default outgoing Email Account before sending.')


def deliver(delivery_name):
    """Claim once, generate, then atomically queue email and mark Email Queued."""
    row = frappe.db.sql('SELECT status FROM `tabHOD Presentation Delivery` WHERE name=%s FOR UPDATE',
                        (delivery_name,))
    if not row or row[0][0] != 'Queued':
        frappe.db.commit()
        return
    entry = frappe.get_doc(DELIVERY, delivery_name)
    if entry.trigger_type == 'Scheduled':
        scheduled = datetime.fromisoformat(entry.scheduled_slot)
        if not 0 <= (_now() - scheduled).total_seconds() < 900:
            frappe.db.set_value(DELIVERY, delivery_name, {'status': 'Failed',
                'completed_at': _now(), 'error': 'Scheduled worker started outside the 15-minute window.'},
                update_modified=False)
            frappe.db.commit()
            return {'status': 'Failed'}
    frappe.db.set_value(DELIVERY, delivery_name, {'status':'Generating','started_at':_now()}, update_modified=False)
    frappe.db.commit()
    try:
        doc = _schedule(entry.schedule)
        if entry.trigger_type == 'Scheduled' and (
            not doc.enabled or not weekly_dispatch_enabled() or not monday_schedule(doc)
            or policy.due_slot(doc, _now()) != entry.scheduled_slot
        ):
            frappe.db.set_value(DELIVERY,delivery_name,{'status':'Cancelled','completed_at':_now()},update_modified=False)
            frappe.db.commit()
            return {'status':'Cancelled'}
        check_environment(doc)
        _email_ready()
        groups = _groups(doc, sending=True)
        decks = []
        for selection, addresses in groups.items():
            content, filename, filters = _generate(doc, selected_sites=selection)
            if filters['site'] != list(selection):
                raise ValueError('Unexpected site coverage. No email queued.')
            decks.append((addresses, content, filename, filters))

        # Do not queue any mail until every deck and the latest assignments agree.
        fresh = _schedule(entry.schedule, for_update=True)
        if (fresh.modified != doc.modified or (entry.trigger_type == 'Scheduled' and not fresh.enabled)
                or _groups(fresh, sending=True, lock=True) != groups):
            raise ValueError('Schedule or recipients changed during generation. No email queued.')
        history, sent_to = [], []
        for addresses, content, filename, filters in decks:
            file = _save_presentation(doc, content, filename)
            sites = ' / '.join(filters['site'])
            subject = 'HOD Presentation · ' + filters['end_date'] + ' · ' + sites
            message = ('Please find attached the HOD Presentation for ' + escape(sites)
                       + ', through ' + escape(filters['end_date']) + '.')
            for address in addresses:
                frappe.sendmail(recipients=[address], subject=subject, message=message,
                    attachments=[{'fname':filename,'fcontent':content}], delayed=True,
                    reference_doctype=SCHEDULE, reference_name=doc.name)
            sent_to.extend(addresses)
            history.append(dict(filters=filters, recipients=addresses, presentation=file.name))
        frappe.db.set_value(DELIVERY,delivery_name,{'status':'Email Queued','completed_at':_now(),
            'recipients_json':frappe.as_json(sent_to),'filters_json':frappe.as_json({'groups': history}),
            'presentation':file.name},update_modified=False)
        frappe.db.set_value(SCHEDULE,doc.name,{'last_run':_now(),'last_status':'Email Queued',
            'last_presentation':file.name,'last_error':''},update_modified=False)
        frappe.db.commit()
        return {'status':'Email Queued','groups':history,'recipients':sent_to}
    except Exception:
        details = frappe.get_traceback()
        frappe.db.rollback()
        frappe.db.set_value(DELIVERY,delivery_name,{'status':'Failed','completed_at':_now(),'error':details},update_modified=False)
        frappe.db.set_value(SCHEDULE,entry.schedule,{'last_run':_now(),'last_status':'Failed','last_error':details},update_modified=False)
        frappe.log_error(title='HOD PowerPoint delivery failed',message=details)
        frappe.db.commit()
        raise


def run_now(schedule_name, send=0):
    """Bench execute entry point. send=0 saves a private preview; send=1 explicitly queues email."""
    doc = _schedule(schedule_name)
    doc.check_permission('write')
    if str(send) not in ('0','1','False','True'):
        raise ValueError('send must be 0 (preview) or 1 (queue email).')
    if str(send) in ('1','True'):
        check_environment(doc)
        _email_ready()
        key = _claim_delivery(doc, 'manual-'+uuid.uuid4().hex, 'Manual')
        frappe.db.commit()
        return deliver(key)
    previews = []
    for selection, addresses in _groups(doc).items():
        content, filename, filters = _generate(doc, selected_sites=selection)
        file = _save_presentation(doc, content, filename)
        previews.append(dict(recipients=addresses, filters=filters, file_url=file.file_url))
    frappe.db.commit()
    return {'status': 'Preview only; no email queued', 'previews': previews}
