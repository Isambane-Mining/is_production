"""Offline checks. No database or email access."""
from datetime import datetime
import unittest
from unittest.mock import MagicMock, patch

import sys

from is_production.production.controllers import hod_schedule_policy as policy
try:
    import frappe
except ModuleNotFoundError:
    with patch.dict(sys.modules, {"frappe": MagicMock()}):
        from is_production.production.controllers import hod_presentation_scheduler as hod
else:
    from is_production.production.controllers import hod_presentation_scheduler as hod


NAME = "Daily HOD"
LAB = "juan.isambane.co.za"
SITES = ["Gwab", "Klipfontein", "Kriel Rehabilitation", "Uitgevallen", "Koppie"]
USERS = [f"user{n}@example.invalid" for n in range(7)]


class Row(dict):
    __getattr__ = dict.__getitem__


class WeeklyHod(unittest.TestCase):
    def setUp(self):
        self.f = MagicMock()
        self.f.local.site = "www.isambane.co.za"
        self.doc = Row(name=NAME, delivery_site="www.isambane.co.za", enabled=1,
                       frequency="Weekly", weekday="Monday", send_time="06:00:00")
        self.f.get_all.return_value = [NAME]
        self.f.get_doc.return_value = self.doc
        self.enterContext(patch.object(hod, "frappe", self.f))
        self.now = self.enterContext(patch.object(hod, "_now", return_value=datetime(2026,12,21,6)))
        self.claim = self.enterContext(patch.object(hod, "_claim_delivery", return_value="delivery"))
        self.f.log_error.side_effect = AssertionError("Unexpected dispatcher error")

    def test_monday_and_repeat(self):
        self.claim.side_effect = ["delivery", None]
        hod.dispatch_weekly_hod()
        hod.dispatch_weekly_hod()
        self.claim.assert_called_with(self.doc, "2026-12-21T06:00", "Scheduled")
        self.f.enqueue.assert_called_once()
        self.f.sendmail.assert_not_called()

    def test_other_days_and_window(self):
        for day in range(21,28):
            for hour, minute in [(5,59),(6,0),(6,14),(6,15),(7,0)]:
                now = datetime(2026,12,day,hour,minute)
                expected = day == 21 and hour == 6 and minute < 15
                self.assertEqual(bool(policy.due_slot(self.doc, now)), expected)

    def test_wrong_site(self):
        self.doc["delivery_site"] = LAB
        hod.dispatch_weekly_hod()
        self.claim.assert_not_called()

    def test_lab_and_unconfigured_sites(self):
        for site in (LAB, "other.example"):
            self.f.local.site = site
            hod.dispatch_weekly_hod()
        self.f.get_all.assert_not_called()
        self.f.get_doc.assert_not_called()

    def test_daily_or_disabled(self):
        for enabled, frequency in [(1,"Daily"), (0,"Weekly")]:
            self.doc.update(enabled=enabled, frequency=frequency)
            hod.dispatch_weekly_hod()
        self.claim.assert_not_called()

    def test_scheduled_attachment_and_addresses(self):
        self.f.db.sql.return_value = [("Queued",)]
        self.f.get_doc.return_value = Row(trigger_type="Scheduled", schedule=NAME,
                                          scheduled_slot="2026-12-21T06:00")
        self.doc.update(modified="v1", recipients=[Row(user=u, enabled=1) for u in USERS])
        self.f.db.get_value.side_effect = lambda dt,user,*a,**kw: Row(email=user, enabled=1)
        data = (b"PKfixture", "weekly.pptx", {"site":SITES, "end_date":"2026-12-20"})
        with patch.object(hod, "_schedule", return_value=self.doc), \
             patch.object(hod, "_email_ready"), patch.object(hod, "_generate", return_value=data), \
             patch.object(hod, "_save_presentation", return_value=Row(name="file", file_url="/private/files/test")):
            hod.deliver("test-delivery")
        self.f.sendmail.assert_called_once()
        args = self.f.sendmail.call_args.kwargs
        self.assertEqual(args["recipients"], USERS)
        self.assertEqual(args["attachments"], [{"fname":data[1], "fcontent":data[0]}])
        self.assertIn(" / ".join(SITES), args["subject"])

    def test_selected_sites_order_and_safety(self):
        for sites in [SITES, ["Koppie", "Gwab"]]:
            page = MagicMock()
            page.get_data.return_value = {"result": [dict(site=x, engineering={}) for x in reversed(sites)]}
            page.get_hod_safety_data.return_value = {"safe_days_sites": sites}
            filters = dict(site=sites, end_date="2026-12-13", asset_ownership="All Assets")
            rows, data = hod._presentation_rows(page, filters)
            self.assertEqual([r["site"] for r in rows], sites)
            self.assertEqual(data["safe_days_sites"], sites)
            page.get_hod_safety_data.assert_called_once_with(
                sites=sites, end_date="2026-12-13", selected_sites_only=1)
            page.get_data.assert_called_once_with(filters)

    def test_no_incomplete_or_extra_sites(self):
        page = MagicMock()
        page.get_data.return_value = {"result": [dict(site="Koppie", engineering={})]}
        for sites in ([], ["Koppie", "Gwab"]):
            page.get_hod_safety_data.return_value = {"safe_days_sites": sites}
            with self.assertRaises(ValueError):
                hod._presentation_rows(page, dict(site=["Koppie"], end_date="2026-12-13"))
        with self.assertRaises(ValueError):
            hod._presentation_rows(page, dict(site=SITES, end_date="2026-12-13"))

    def test_schedule_and_recipients(self):
        self.doc.update(sites=[Row(location=x) for x in SITES],
                        recipients=[Row(user=x, enabled=1) for x in USERS])
        self.f.db.get_value.side_effect = lambda dt,user,*a,**kw: Row(email=user, enabled=1)
        self.assertEqual(hod._recipients(self.doc, sending=True), USERS)
        self.assertEqual(policy.sites(self.doc), SITES)
        self.doc.recipients.pop()
        self.assertEqual(hod._recipients(self.doc, sending=True), USERS[:-1])
        filters = policy.report_filters(self.doc, self.now().date())
        self.assertEqual(filters["asset_ownership"], "All Assets")
        self.assertEqual(filters["machine_scope"], "Include Swing/Spare")
        self.assertEqual(filters["end_date"], "2026-12-20")
        self.f.sendmail.assert_not_called()


if __name__ == "__main__":
    unittest.main()
