"""Configure the existing HOD schedule once. Other benches remain untouched."""
import frappe
from is_production.production.controllers import hod_presentation_scheduler as hod
from is_production.production.controllers import hod_schedule_policy as policy

LAB = "juan.isambane.co.za"
NAME = "Daily HOD"  # Keep the document ID, attachments and delivery history.
SITES = ["Gwab", "Klipfontein", "Kriel Rehabilitation", "Uitgevallen", "Koppie"]
USERS = [name + "@isambane.co.za" for name in (
    "hein.reyneke", "jozi.m", "japie", "gert", "cornet.reiners", "rakesh", "eben"
)]


def configure(live):
    if (live and not hod.weekly_live_site()) or (not live and frappe.local.site != LAB):
        raise ValueError("Wrong HOD delivery environment")
    if frappe.db.exists(hod.SCHEDULE, NAME):
        doc = frappe.get_doc(hod.SCHEDULE, NAME)
        if set(policy.sites(doc)).difference(SITES):
            raise ValueError("Existing HOD sites differ. Check the schedule before proceeding.")
        existing = {r.user for r in doc.recipients}
        if existing.difference(USERS + ["juan@isambane.co.za"]):
            raise ValueError("Unexpected existing HOD recipients. Review before replacing them.")
    else:
        doc = frappe.new_doc(hod.SCHEDULE)
        doc.update(dict(schedule_name=NAME, run_as="Administrator", **policy.DEFAULTS))
    doc.set("sites", [])
    for site in SITES:
        doc.append("sites", dict(location=site, user=doc.run_as))
    doc.update(dict(enabled=int(live), delivery_site=frappe.local.site,
                    asset_ownership="All Assets", machine_scope="Include Swing/Spare",
                    frequency="Weekly", weekday="Monday", send_time="06:00:00"))
    rows = []
    for email in USERS:
        user = frappe.db.get_value("User", email, ["email", "enabled", "full_name"], as_dict=True)
        if not user or user.email.lower() != email or (live and not user.enabled):
            raise ValueError("Missing, mismatched or disabled HOD user: " + email)
        rows.append(dict(user=email, user_email=user.email, user_full_name=user.full_name,
                         enabled=int(user.enabled), receive_all_sites=0))
    doc.set("recipients", rows)
    if live:
        hod._email_ready()
    doc.save()
    doc.reload()
    if not hod.monday_schedule(doc) or bool(doc.enabled) != live:
        raise ValueError("Weekly schedule verification failed")
    if hod._recipients(doc, sending=live) != USERS:
        raise ValueError("Could not verify all seven HOD recipients")
    return doc


def execute():
    if hod.weekly_live_site():
        configure(True)


def lab_preview():
    from io import BytesIO
    from zipfile import ZipFile
    import re
    doc = configure(False)
    from datetime import timedelta
    from frappe.utils import getdate
    sites = policy.sites(doc)
    if sites != SITES or doc.asset_ownership != "All Assets":
        raise ValueError("Check the saved sites and asset ownership")
    periods = frappe.get_all("Monthly Production Planning",
        filters={"location": ["in", sites]},
        fields=["location", "prod_month_start_date", "prod_month_end_date"])
    end = policy.previous_sunday(hod._now().date())
    for _ in range(105):
        covered = {r.location for r in periods if r.prod_month_start_date and r.prod_month_end_date
                   and getdate(r.prod_month_start_date) <= end <= getdate(r.prod_month_end_date)}
        if set(sites) <= covered:
            break
        end -= timedelta(days=7)
    else:
        raise ValueError("No common planning Sunday for all configured sites in the last two years")
    content, filename, filters = hod._generate(doc, preview_sunday=end)
    with ZipFile(BytesIO(content)) as deck:
        slides = [n for n in deck.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        if deck.testzip() or len(slides) != 1 + len(sites):
            raise ValueError("Expected Safety plus one slide per scheduled site")
    file = hod._save_presentation(doc, content, filename)
    frappe.db.commit()
    return dict(status="Private preview only", slides=len(slides), filters=filters,
                url=file.file_url, recipients=hod._recipients(doc), enabled=doc.enabled)
