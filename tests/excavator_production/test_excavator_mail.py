import json
import unittest
from datetime import date, datetime
from types import SimpleNamespace as Obj
from unittest.mock import patch, Mock

from is_production.production.controllers import excavator_mail as mail


def row(email, *sites):
    return Obj(email=email, locations_json=json.dumps(sites))


class MailTests(unittest.TestCase):
    def setUp(self):
        mock = patch.object(mail, "frappe")
        self.api = mock.start()
        self.addCleanup(mock.stop)
        self.api.local.site = "lab"
        self.api.conf = {}
        self.doc = Obj(enabled=1, send_time="06:20:00", delivery_site="lab",
                       modified="2026-12-14 10:00:00", recipients=[
                           row("A@example.com", "West", "East"), row("b@example.com", "East")])
        self.api.db.get_single_value.return_value = 1
        self.api.db.exists.side_effect = lambda dt, key: dt != mail.DELIVERY and key != "Bad"
        self.api.db.sql.return_value = [("modified", self.doc.modified), ("enabled", "1")]
        self.api.db.get_value.return_value = None
        self.api.get_doc.side_effect = lambda dt, **kw: self.doc if dt == mail.SETTINGS else Mock()
        self.clock = patch.object(mail, "datetime")
        self.clock.start().now.return_value = datetime(2026, 12, 15, 6, 20, tzinfo=mail.SAST)
        self.addCleanup(self.clock.stop)

    def test_timing(self):
        for minute in [19, 20, 22, 35]:
            self.assertEqual(mail.due(self.doc, datetime(2026, 12, 15, 6, minute)),
                             minute in (20, 22))
        self.assertEqual(mail.send_minutes("6:20:00"), 380)
        for bad in ["05:59", "06:60", "06:20:59", "24:00", None]:
            with self.assertRaises(ValueError):
                mail.send_minutes(bad)

    def test_dispatch(self):
        mail.dispatch()
        self.assertEqual(self.api.enqueue.call_args.kwargs["production_date"], "2026-12-14")
        self.assertTrue(self.api.enqueue.call_args.kwargs["deduplicate"])

    def test_inactive_and_cloned(self):
        for enabled, server in [(0, "lab"), (1, "other")]:
            self.doc.enabled, self.doc.delivery_site = enabled, server
            mail.dispatch()
            mail.deliver("2026-12-14")
        self.api.enqueue.assert_not_called()
        self.api.sendmail.assert_not_called()

    def test_recipient_validation(self):
        for rows in [[row("abc", "West")], [row("x@y.com", "Bad")], [row("x@y.com")],
                     [row("x@y.com", "West"), row("X@y.com", "East")]]:
            with self.assertRaises(ValueError):
                mail.selections(rows)
        self.assertEqual(mail.selections([row("X@y.com", "East", "East")]), [("x@y.com", ["East"])])

    @patch.object(mail, "report", side_effect=lambda site, day: (site.encode(), ""))
    def test_private_emails_and_reuse(self, render):
        mail.deliver("2026-12-14")
        self.assertEqual(render.call_count, 2)
        self.assertEqual(self.api.sendmail.call_count, 2)
        a, b = [x.kwargs for x in self.api.sendmail.call_args_list]
        self.assertEqual(a["recipients"], ["a@example.com"])
        self.assertEqual(b["recipients"], ["b@example.com"])
        self.assertEqual([f["fcontent"] for f in a["attachments"]], [b"West", b"East"])
        self.assertEqual([f["fcontent"] for f in b["attachments"]], [b"East"])
        self.assertNotIn("West", b["message"])
        self.assertIn("14 Dec 2026, 06:00 – 15 Dec 2026, 06:00", a["message"])
        self.assertTrue(a["delayed"])

    def test_no_data(self):
        _, body, files = mail.compose(date(2026, 12, 31), ["<West>", "East"], {
            "<West>": (None, "No hourly records"), "East": (b"png", "Partial report")})
        self.assertEqual(len(files), 1)
        self.assertIn("&lt;West&gt;", body)
        self.assertIn("01 Jan 2027", body)
        self.assertIn("Partial report", body)

    @patch.object(mail, "report", return_value=(b"png", ""))
    def test_edited_or_already_queued(self, render):
        self.api.db.get_value.return_value = "existing"
        mail.deliver("2026-12-14")
        self.api.db.get_value.return_value = None
        self.api.db.sql.return_value = [("modified", "changed")]
        mail.deliver("2026-12-14")
        mail.deliver("2026-12-13")
        self.api.sendmail.assert_not_called()

    def test_mail_disabled(self):
        self.api.conf = {"mute_emails": 1}
        with self.assertRaises(ValueError):
            mail.deliver("2026-12-14")
        self.api.sendmail.assert_not_called()

    def test_png_and_missing_reports(self):
        import base64
        from is_production.production.page.excavator_production import excavator_production as ep
        from is_production.production.page.excavator_production.render_daily import render
        from io import BytesIO
        output = BytesIO()
        render("West", "Period", 17, *ep.aggregate([]))[0].save(output, "PNG")
        with patch.object(ep, "daily_report") as daily:
            daily.return_value = {"hours": 17, "pages": [base64.b64encode(output.getvalue())]}
            image, note = mail.report("West", date(2026, 12, 14))
            daily.assert_called_once_with("West", "2026-12-14")
            self.assertEqual(image, output.getvalue())
            self.assertIn("17/24", note)
            daily.return_value = None
            self.assertIsNone(mail.report("West", date(2026, 12, 14))[0])

    def test_daily_schedule(self):
        self.api.db.get_value.return_value = Obj(name="job", frequency="Cron", cron_format="* * * * *")
        mail.sync_schedule()
        self.api.db.set_value.assert_called_once_with(
            "Scheduled Job Type", "job", {"frequency": "Cron", "cron_format": "20 6 * * *"})
        self.doc.send_time = "07:35:00"
        mail.sync_schedule()
        self.assertEqual(self.api.db.set_value.call_args.args[2]["cron_format"], "35 7 * * *")

    def test_unchanged_schedule(self):
        self.api.db.get_value.return_value = Obj(name="job", frequency="Cron", cron_format="20 6 * * *")
        mail.sync_schedule()
        self.api.db.set_value.assert_not_called()
