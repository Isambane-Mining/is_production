"""Offline checks. No database or email access."""
from datetime import datetime
import unittest
import json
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
        self.settings = Row(enable_weekly_dispatch=1, allow_historical_preview=0)
        self.f.db.exists.return_value = True
        self.f.get_single.return_value = self.settings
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

    def test_lab_cannot_queue_even_if_both_switches_are_on(self):
        self.f.local.site = LAB
        self.doc["delivery_site"] = LAB
        hod.dispatch_weekly_hod()
        self.f.get_all.assert_not_called()
        self.f.enqueue.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'only on Isambane Live'):
            hod._email_ready()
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

    def test_dispatch_respects_singleton_switch(self):
        self.settings.enable_weekly_dispatch = 0
        hod.dispatch_weekly_hod()
        self.f.get_all.assert_not_called()
        self.f.get_doc.assert_not_called()

    def test_historical_preview_uses_singleton(self):
        self.assertFalse(hod.historical_preview_enabled())
        self.settings.allow_historical_preview = 1
        self.assertTrue(hod.historical_preview_enabled())
        self.settings.allow_historical_preview = 0
        self.assertFalse(hod.historical_preview_enabled())

    def test_missing_settings_doctype_fails_closed(self):
        self.f.db.exists.side_effect = lambda doctype, name=None: (
            name != "HOD Presentation Settings"
        )
        self.assertFalse(hod.weekly_dispatch_enabled())
        self.assertFalse(hod.historical_preview_enabled())
        hod.dispatch_weekly_hod()
        self.f.get_single.assert_not_called()
        self.f.get_all.assert_not_called()

    def test_daily_or_disabled(self):
        for enabled, frequency in [(1,"Daily"), (0,"Weekly")]:
            self.doc.update(enabled=enabled, frequency=frequency)
            hod.dispatch_weekly_hod()
        self.claim.assert_not_called()

    def test_scheduled_attachment_and_addresses(self):
        self.f.db.sql.return_value = [("Queued",)]
        self.f.get_doc.return_value = Row(trigger_type="Scheduled", schedule=NAME,
                                          scheduled_slot="2026-12-21T06:00")
        self.doc.update(modified="v1", sites=[Row(location=s) for s in SITES], recipients=[Row(user=u, enabled=1, hod_sites=json.dumps(SITES)) for u in USERS])
        self.f.db.get_value.side_effect = lambda dt,user,*a,**kw: Row(email=user, enabled=1)
        data = (b"PKfixture", "weekly.pptx", {"site":SITES, "end_date":"2026-12-20"})
        with patch.object(hod, "_schedule", return_value=self.doc), \
             patch.object(hod, "_email_ready"), patch.object(hod, "_generate", return_value=data), \
             patch.object(hod, "_save_presentation", return_value=Row(name="file", file_url="/private/files/test")):
            hod.deliver("test-delivery")
        self.assertEqual([c.kwargs["recipients"] for c in self.f.sendmail.call_args_list], [[u] for u in USERS])
        args = self.f.sendmail.call_args.kwargs
        self.assertEqual(args["recipients"], [USERS[-1]])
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
                        recipients=[Row(user=x, enabled=1, hod_sites=json.dumps(SITES)) for x in USERS])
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


    def test_modes_only_load_required_data(self):
        for mode in policy.TYPES:
            page = MagicMock()
            source = [{"site": site} for site in reversed(SITES)]
            if mode != "Production":
                for row in source:
                    row["engineering"] = {}
            page.get_data.return_value = {"result": source}
            page.get_hod_safety_data.return_value = {"safe_days_sites": SITES}
            filters = dict(site=SITES, end_date="2026-08-23", presentation_type=mode)
            rows, safety = hod._presentation_rows(page, filters)
            self.assertEqual(bool(safety), mode in ("All", "Safety"))
            self.assertEqual(page.get_hod_safety_data.call_count, int(mode in ("All", "Safety")))
            self.assertEqual(page.get_data.call_count, int(mode != "Safety"))
            self.assertEqual([r["site"] for r in rows], [] if mode == "Safety" else SITES)

    def test_filter_defaults_and_saved_values(self):
        self.doc.update(sites=[Row(location=s) for s in SITES])
        filters = policy.report_filters(self.doc, self.now().date())
        self.assertEqual(filters["presentation_type"], "All")
        self.assertEqual(filters["au_target_filter"], "Industry Formula")
        for basis in ["85% A & U", "100% A & U", "Industry Formula"]:
            self.doc.update(presentation_type="Engineering", au_target_filter=basis,
                            machine_scope="Production Machines", asset_ownership="Suppliers Assets",
                            summary_type="Daily Summary")
            filters = policy.report_filters(self.doc, self.now().date())
            for field in policy.DEFAULTS:
                self.assertEqual(filters[field], self.doc[field])
        self.doc["presentation_type"] = "Mining Prospect"
        with self.assertRaises(ValueError):
            policy.report_filters(self.doc, self.now().date())

    def test_active_and_unique_recipients(self):
        rows = [Row(user=u, enabled=1, hod_sites=json.dumps(SITES)) for u in USERS]
        rows += [Row(user=USERS[0], enabled=1, hod_sites=json.dumps(SITES)), Row(user='off', enabled=0)]
        def lookup(user):
            return Row(email=user, enabled=user != USERS[2])
        self.assertEqual(policy.recipients(dict(recipients=rows, sites=[Row(location=s) for s in SITES]), lookup, sending=True),
                         [u for u in USERS if u != USERS[2]])

    def test_deny_partial_safety(self):
        for mode in ("All", "Safety"):
            page = MagicMock()
            page.get_hod_safety_data.return_value = {"safe_days_sites": SITES[:-1]}
            with self.assertRaises(ValueError):
                hod._presentation_rows(page, dict(site=SITES, end_date="2026-08-23", presentation_type=mode))
            page.get_data.assert_not_called()


    def test_explicit_sites_required(self):
        self.doc.update(sites=[Row(location=s) for s in SITES])
        lookup = lambda u: Row(email=u, enabled=1)
        for value in (None, '[]', 'bad', '["Unlisted"]', '["Gwab", "Other"]'):
            self.doc.update(recipients=[Row(user=USERS[0], enabled=1, receive_all_sites=1, hod_sites=value)])
            with self.assertRaises(ValueError):
                policy.delivery_groups(self.doc, lookup, sending=True)
        self.doc.update(recipients=[Row(user=USERS[0], hod_sites=json.dumps([s])) for s in SITES[:2]])
        with self.assertRaises(ValueError):
            policy.delivery_groups(self.doc, lookup)

    def test_isolated_deliveries(self):
        self.f.db.sql.return_value = [("Queued",)]
        self.f.get_doc.return_value = Row(trigger_type="Scheduled", schedule=NAME,
                                          scheduled_slot="2026-12-21T06:00")
        self.f.db.get_value.side_effect = lambda dt,u,*args,**kwargs: Row(email=u, enabled=1)
        first, second = SITES[:2], SITES[2:4]
        self.doc.update(modified="v1", sites=[Row(location=s) for s in SITES],
                        recipients=[Row(user=u, enabled=1, hod_sites=json.dumps(scope))
                                    for u,scope in zip(USERS,[first,second,first[::-1]])])

        def generate(doc, *, selected_sites):
            key = ','.join(selected_sites)
            return key.encode(), 'test.pptx', dict(site=list(selected_sites),end_date='2026-12-20')

        with patch.object(hod, "_schedule", return_value=self.doc), patch.object(hod, "_email_ready"), \
             patch.object(hod, "_generate", side_effect=generate) as capture, \
             patch.object(hod, "_save_presentation", return_value=Row(name="file")):
            hod.deliver('test')
        self.assertEqual(capture.call_count,2)
        self.assertEqual(self.f.sendmail.call_count,3)
        expected = {USERS[0]:first, USERS[1]:second, USERS[2]:first}
        for call in self.f.sendmail.call_args_list:
            args = call.kwargs
            address, = args['recipients']
            chosen = expected.pop(address)
            self.assertEqual(args['attachments'][0]['fcontent'], ','.join(chosen).encode())
            self.assertIn(' / '.join(chosen),args['subject'])
        self.assertFalse(expected)

    def test_changed_assignments_cancel_before_queue(self):
        self.f.db.sql.return_value = [("Queued",)]
        self.f.get_doc.return_value = Row(trigger_type="Scheduled", schedule=NAME,
                                          scheduled_slot="2026-12-21T06:00")
        self.doc.update(modified="v1")
        self.f.log_error.side_effect=None
        with patch.object(hod, "_schedule", return_value=self.doc), patch.object(hod, "_email_ready"), \
             patch.object(hod, "_groups", side_effect=[{("Gwab",):USERS},{("Koppie",):USERS}]), \
             patch.object(hod, "_generate", return_value=(b'x','x',{'site':['Gwab']})):
            with self.assertRaises(ValueError):
                hod.deliver('test')
        self.f.sendmail.assert_not_called()


    def test_new_location_outside_old_schedule(self):
        extra = 'New location'
        self.doc.update(sites=[Row(location=s) for s in SITES], recipients=[
            Row(user=USERS[0], enabled=1, hod_sites=json.dumps([SITES[0], extra])),
            Row(user=USERS[1], enabled=1, hod_sites=json.dumps([SITES[1]])),
        ])
        locations = policy.recipient_locations(self.doc.recipients)
        self.assertEqual(locations, [SITES[0], extra, SITES[1]])
        self.doc['sites'] = [Row(location=s) for s in locations]
        groups = policy.delivery_groups(self.doc, lambda u: Row(email=u, enabled=1), sending=True)
        self.assertEqual(groups, {(SITES[0],extra):[USERS[0]], (SITES[1],):[USERS[1]]})
        self.assertEqual(policy.sites(self.doc), locations)

    def test_deck_limit_is_per_recipient(self):
        rows = [Row(hod_sites=json.dumps([str(n) for n in range(30)])), Row(hod_sites='["Another"]')]
        self.assertEqual(len(policy.recipient_locations(rows)),31)
        with self.assertRaises(ValueError):
            policy.selected_sites(Row(hod_sites=json.dumps([str(n) for n in range(31)])))


if __name__ == "__main__":
    unittest.main()
