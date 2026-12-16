"""Daily SAST excavator emails. The Email Queue handles SMTP delivery."""
import base64
import hashlib
import json
import re
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import frappe

SETTINGS = "Excavator Report Settings"
DELIVERY = "Excavator Report Delivery"
METHOD = "is_production.production.controllers.excavator_mail.dispatch"
SAST = ZoneInfo("Africa/Johannesburg")


def send_minutes(value):
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::00)?", str(value))
    if match:
        hour, minute = map(int, match.groups())
        if 6 <= hour < 24 and minute < 60:
            return hour * 60 + minute
    raise ValueError("Set a whole minute between 06:00 and 23:59 SAST.")


def sync_schedule(send_time=None):
    """Keep one daily cron entry in sync with the singleton after saves and migrations."""
    if send_time is None:
        send_time = frappe.get_doc(SETTINGS).send_time
    minutes = send_minutes(send_time or "06:20:00")
    hour, minute = divmod(minutes, 60)
    cron = f"{minute} {hour} * * *"
    job = frappe.db.get_value("Scheduled Job Type", {"method": METHOD},
                              ["name", "frequency", "cron_format"], as_dict=True)
    if job and (job.frequency != "Cron" or job.cron_format != cron):
        frappe.db.set_value("Scheduled Job Type", job.name,
                            {"frequency": "Cron", "cron_format": cron})


def selections(rows):
    groups, seen = [], set()
    for i, row in enumerate(rows or [], 1):
        address = (row.email or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}", address):
            raise ValueError(f"Row {i} needs one valid email address.")
        if address in seen:
            raise ValueError(f"Row {i} repeats an email. Select all sites on one row.")
        seen.add(address)
        try:
            sites = json.loads(row.locations_json or "[]")
        except (ValueError, TypeError):
            sites = None
        if not isinstance(sites, list) or not sites or not all(
            isinstance(s, str) and s.strip() and frappe.db.exists("Location", s) for s in sites
        ):
            raise ValueError(f"Select valid sites for row {i}.")
        groups.append((address, list(dict.fromkeys(sites))))
    return groups


def due(doc, now):
    if not int(doc.enabled or 0) or doc.delivery_site != frappe.local.site:
        return False
    return 0 <= now.hour * 60 + now.minute - send_minutes(doc.send_time) < 15


def delivery_key(day, address):
    return f"{day}-" + hashlib.sha256(address.encode()).hexdigest()


def dispatch():
    if not int(frappe.db.get_single_value(SETTINGS, "enabled") or 0):
        return
    doc = frappe.get_doc(SETTINGS)
    now = datetime.now(SAST)
    if not due(doc, now):
        return
    day = now.date() - timedelta(days=1)
    if any(not frappe.db.exists(DELIVERY, delivery_key(day, address))
           for address, _ in selections(doc.recipients)):
        frappe.enqueue(deliver, queue="long", timeout=900, job_id=f"excavator-mail-{day}",
                       deduplicate=True, production_date=str(day))


def report(site, day):
    from ..page.excavator_production.excavator_production import daily_report
    result = daily_report(site, str(day))
    if not result:
        return None, "No hourly records"
    image = base64.b64decode(result["pages"][0], validate=True)
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid excavator report image")
    hours = result["hours"]
    return image, (f"Partial report · {hours}/24 hours recorded" if hours < 24 else "")


def compose(day, sites, reports):
    attachments, lines = [], []
    for i, site in enumerate(sites, 1):
        image, note = reports[site]
        if image:
            safe = re.sub(r"[^\w.-]+", "-", site).strip(".-") or "site"
            attachments.append({"fname": f"{i:02d}-{safe}-{day}.png", "fcontent": image})
        lines.append("<li>" + escape(site) + (" — " + escape(note) if note else "") + "</li>")
    end = day + timedelta(days=1)
    subject = f"Daily excavator production | {day:%d %b %Y}"
    intro = ("Please find attached the excavator production reports for the sites listed below."
             if attachments else "No excavator reports were available for this period.")
    body = (f"<p>Good morning,</p><p>{intro}</p>"
            f"<p><strong>{day:%d %b %Y}, 06:00 – {end:%d %b %Y}, 06:00 SAST</strong></p>"
            f"<ul>{''.join(lines)}</ul><p>Regards,<br>Isambane Mining</p>")
    return subject, body, attachments


def deliver(production_date):
    now = datetime.now(SAST)
    day = now.date() - timedelta(days=1)
    doc = frappe.get_doc(SETTINGS)
    if str(day) != production_date or not due(doc, now):
        return
    groups = selections(doc.recipients)
    pending = [(email, sites) for email, sites in groups
               if not frappe.db.exists(DELIVERY, delivery_key(day, email))]
    if not pending:
        return
    if any(int(frappe.conf.get(flag) or 0) for flag in ("mute_emails", "disable_email_queue")):
        raise ValueError("Outgoing mail is disabled on this site.")
    if not frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}):
        raise ValueError("Configure a default outgoing email account.")
    reports = {}
    for site in dict.fromkeys(site for _, sites in pending for site in sites):
        try:
            reports[site] = report(site, day)
        except Exception:
            frappe.log_error(title="Excavator report failed", message=frappe.get_traceback())
            reports[site] = (None, "Report generation failed")
    # Lock settings for the short queue transaction. A concurrent edit cancels stale mail.
    locked = dict(frappe.db.sql(
        "SELECT `field`, `value` FROM `tabSingles` WHERE doctype=%s FOR UPDATE", (SETTINGS,)
    ))
    if str(locked.get("modified")) != str(doc.modified) or locked.get("enabled") != "1":
        return
    fresh = frappe.get_doc(SETTINGS, for_update=True)
    if (not due(fresh, datetime.now(SAST)) or fresh.modified != doc.modified
            or selections(fresh.recipients) != groups):
        return
    for email, sites in pending:
        key = delivery_key(day, email)
        if frappe.db.get_value(DELIVERY, key, "name", for_update=True):
            continue
        subject, body, files = compose(day, sites, reports)
        # The unique key and delayed mail are committed together by the worker.
        frappe.get_doc(dict(doctype=DELIVERY, delivery_key=key, production_date=day,
                            recipient=email, sites=", ".join(sites),
                            status="Email queued")).insert(ignore_permissions=True)
        frappe.sendmail(recipients=[email], subject=subject, message=body,
                        attachments=files, delayed=True, reference_doctype=DELIVERY,
                        reference_name=key)
