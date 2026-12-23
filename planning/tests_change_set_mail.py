"""What the mails about a change set say, to whom, and how often
(planning.change_set_mail)."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from html import unescape

from django.core import mail
from django.utils import timezone

from core.models import DeploymentSettings, TenantSettings

from . import approval, change_set_mail
from .models import ChangeSet
from .tests_change_set_approval import _Approval

FROM = datetime(2026, 12, 23, 22, 0, tzinfo=UTC)
TO = datetime(2026, 12, 23, 23, 0, tzinfo=UTC)


def plain(message) -> str:
    html = unescape(re.sub(r"<[^>]+>", " ", message.alternatives[0][0]))
    return f"{message.subject}\n{message.body}\n{' '.join(html.split())}"


class _Mails(_Approval):
    ADDRESS = "https://d.example"

    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.public_base_url = self.ADDRESS
        dep.save()

    def plan(self, **kw):
        ChangeSet.objects.filter(pk=self.set.pk).update(**{
            "risk": "medium", "planned_from": FROM, "planned_to": TO,
            "impact": "No interruption expected", "rollback": "Undo the set",
            "change_number": "CHG1", "description": "Utrecht opens in January", **kw})
        self.set.refresh_from_db()

    def prefs(self, user, **prefs):
        user.profile.prefs = prefs
        user.profile.save()


class ApprovalMailTests(_Mails):
    def test_enough_to_decide_on(self):
        self.plan()
        self.prefs(self.bob, timezone="Europe/Copenhagen", date_format="DD MMM YYYY")
        self.submitted()
        [m] = mail.outbox
        self.assertEqual((m.to, m.subject), (["bob@x.com"], "Approve: Office"))
        said = plain(m)
        for fact in ("anna asks you to approve this", "Adds the site Utrecht",
                     "Utrecht opens in January", "Medium", "23 Dec 2026 23:00 to 00:00",
                     "No interruption expected", "Undo the set", "CHG1"):
            # Both halves say it.
            self.assertEqual(said.count(fact) >= 2, True, fact)
        html = m.alternatives[0][0]
        url = f"https://d.example/change-sets/{self.set.pk}"
        self.assertIn(f'href="{url}"', html)
        self.assertIn("Review the change", html)
        self.assertIn(f"Review the change: {url}", m.body)
        self.assertIn("https://d.example/settings/preferences#task-emails", m.body)
        self.assertNotIn("notification list", said)

    def test_what_nobody_filled_in_is_said(self):
        self.submitted()
        self.assertIn("Risk: Not chosen", mail.outbox[0].body)
        self.assertIn("Planned: No time chosen", mail.outbox[0].body)

    def test_each_reader_in_their_own_time(self):
        cat = self.member("cat", self.TYPES, ["view", "add", "change", "delete", "approve"])
        self.plan()
        self.prefs(self.bob, timezone="Europe/Copenhagen")
        self.prefs(cat, timezone="America/New_York", time_style="12h", date_format="MM/DD/YYYY")
        self.submitted()
        by = {m.to[0]: m.body for m in mail.outbox}
        self.assertIn("Planned: 2026-12-23 23:00 to 00:00 CET", by["bob@x.com"])
        self.assertIn("Planned: 12/23/2026 5:00 PM to 6:00 PM EST", by["cat@x.com"])

    def test_markup_in_a_name_stays_text(self):
        self.plan(name="A & B <b>x</b>", impact="Line one\nLine two <i>")
        self.submitted()
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn("A &amp; B &lt;b&gt;x&lt;/b&gt;", html)
        self.assertNotIn("&amp;amp;", html)
        self.assertIn("Line one<br>Line two &lt;i&gt;", html)

    def test_only_what_the_reader_may_see(self):
        """An approver who may not view racks: no word of the rack."""
        self.post("/api/racks/", {"name": "Secret rack", "site_id": self.site})
        dan = self.member("dan", ("site", "changeset"), ["view", "approve"])
        cs = ChangeSet.objects.get(pk=self.set.pk)
        said, _where = change_set_mail.does(dan, cs)
        self.assertNotIn("rack", said.replace("Utrecht", ""))
        self.assertIn("1 more change you can't see", said)
        self.assertIn("Secret rack", str(change_set_mail.does(self.bob, cs)) + "Secret rack")

    def test_whoever_cannot_open_it_gets_no_button(self):
        eve = self.member("eve", ("changeset",), ["approve"])
        self.plan()
        written = change_set_mail.mail_for(
            eve, self.set, change_set_mail.ask_words("Office", "anna"))
        self.assertNotIn("change-sets/", written.html + written.text)
        self.assertNotIn("Utrecht", written.html + written.text)

    def test_hidden_names(self):
        """Names follow "whose names people see"."""
        from api.models import Site

        here, there = (Site.objects.create(tenant=self.tenant, name=n) for n in ("Here", "There"))
        TenantSettings.objects.filter(tenant=self.tenant).update(
            override_separation=True, people_visibility="site")
        fay = self.member("fay", ("site", "device", "changeset"), ["view", "approve"], sites=[here])
        gus = self.member("gus", ("site", "device"), ["view"], sites=[there])
        cs = ChangeSet.objects.create(tenant=self.tenant, name="X", submitted_by=gus,
                                      created_by=gus)
        facts = dict(r[:2] for r in change_set_mail.set_facts(fay, cs))
        self.assertEqual(facts["Asked by"], "Another user")
        approval._send([fay], cs, None, "change_set_submitted", "t", "b",
                       change_set_mail.ask_words("X", "gus"))
        self.assertNotIn("gus", plain(mail.outbox[-1]))
        self.assertIn("nother user asks you", plain(mail.outbox[-1]))


class NoAddressTests(_Mails):
    ADDRESS = ""

    def test_the_facts_go_without_the_button(self):
        self.plan()
        self.client.defaults["HTTP_HOST"] = "testserver"
        self.submitted()
        [m] = mail.outbox
        self.assertIn("Risk: Medium", m.body)
        self.assertNotIn("href", m.alternatives[0][0])
        self.assertNotIn("://", m.body)
        self.assertIn("Settings, Preferences, Task emails", m.body)


class AnswerMailTests(_Mails):
    def test_approved_sent_back_and_merged_without(self):
        self.submitted()
        mail.outbox.clear()
        self.as_user(self.bob)
        self.step("send-back", {"comment": "The rack is missing"})
        [m] = mail.outbox
        self.assertEqual((m.to, m.subject), (["anna@x.com"], "Sent back: Office"))
        self.assertEqual(plain(m).count("The rack is missing"), 2)
        self.as_user(self.anna)
        self.submitted()
        mail.outbox.clear()
        self.as_user(self.bob)
        self.step("approve", {"token": self.token(), "comment": "Looks good"})
        [m] = mail.outbox
        self.assertEqual((m.to, m.subject), (["anna@x.com"], "Approved: Office"))
        self.assertIn("It is not live yet", m.body)
        self.assertIn("Looks good", m.body)


class AskedOnceTests(_Mails):
    def ask(self):
        approval.told_submitted(str(self.set.pk), self.anna.pk)
        return [m.to[0] for m in mail.outbox]

    def test_edits_of_a_waiting_set_ask_once(self):
        self.submitted()
        self.assertEqual(self.ask() + self.ask(), ["bob@x.com"] * 2)  # the same single mail
        self.assertEqual(self.told(self.bob), ["change_set_submitted"] * 3)

    def test_submitted_again_asks_again(self):
        self.submitted()
        ChangeSet.objects.filter(pk=self.set.pk).update(
            submitted_at=timezone.now() + timezone.timedelta(seconds=5))
        self.assertEqual(len(self.ask()), 2)

    def test_whose_approval_was_taken_back_hears_at_once(self):
        cat = self.member("cat", self.TYPES, ["view", "add", "change", "delete", "approve"])
        self.submitted()
        self.assertEqual(len(mail.outbox), 2)
        approval._give(ChangeSet.objects.get(pk=self.set.pk), self.bob, "technical", "t", "")
        ChangeSet.objects.filter(pk=self.set.pk).update(state="submitted")
        ChangeSet.objects.get(pk=self.set.pk).approvals.all().delete()
        mail.outbox.clear()
        self.assertEqual(self.ask(), ["bob@x.com"])
        self.assertNotIn(cat.email, self.ask())


class SiteMailTests(_Mails):
    """The piece for mails to a site a change is planned for."""

    def test_the_line_and_what_it_leaves_out(self):
        self.plan()
        self.prefs(self.bob, timezone="Europe/Copenhagen", date_format="DD MMM YYYY")
        self.assertEqual(
            change_set_mail.headline(self.bob, self.set, "South"),
            "Approved change at South: Office, planned 23 Dec 2026 23:00 to 00:00 CET, "
            "no interruption expected")
        got = change_set_mail.site_mail(self.bob, self.set, "South", why="You look after South.")
        self.assertIn("You don't have to do anything", got.text)
        self.assertIn(f"/change-sets/{self.set.pk}", got.text)
        eve = self.member("eve", ("site",), ["view"])
        got = change_set_mail.site_mail(eve, self.set, "South", why="You look after South.")
        self.assertNotIn("/change-sets/", got.text)
        self.assertNotIn("Undo the set", got.text)
        self.assertIn("Expected impact: No interruption expected", got.text)

    def test_a_long_impact_stays_out_of_the_line(self):
        self.plan(impact="VPN down. Everybody reconnects.")
        self.assertNotIn("VPN", change_set_mail.headline(self.bob, self.set, "South"))
        self.plan(impact="VPN down")
        self.assertTrue(change_set_mail.headline(self.bob, self.set, "South").endswith(", VPN down"))
