"""Reading configurations for the rules, and what they say (#464). The Oxidized is a small
fake in this process and every configuration is made up."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from api.models import Device, Site
from core.config_secrets import mask_text
from core.models import Tag, TaggedItem, Tenant
from core.tests_config_secrets import ANYWHERE, HIDDEN
from core.text_id import text_id
from integrations.models import DeviceConfigState, IntegrationSettings
from integrations.stored_configs import create_version
from oxidized.client import OxidizedClient, OxidizedUnreachable
from oxidized.models import OxidizedNodeLink
from oxidized.tests import FAKE, _Base, node
from oxidized.versions import good_backup, read_versions

from . import auto_tags, config_match, config_rules, whatif
from .config_rules import run_due
from .engine import evaluate, evaluate_for_object
from .models import (
    CompliancePack,
    ComplianceResult,
    ComplianceRule,
    ComplianceTriage,
    ConfigRead,
)

SECRET = "Zq8-example"
GOOD = f"""hostname sw1
ntp server 192.0.2.1
snmp-server community {SECRET} RO
line vty 0 4
 transport input ssh
"""
BAD = GOOD.replace("192.0.2.1", "192.0.2.9")


def only(name):
    return {"kind": "cmp", "field": "name", "cmp": "=", "value": name}


class Base(_Base):
    def setUp(self):
        super().setUp()
        p = mock.patch("compliance.config_rules._enqueue")
        self.enqueue = p.start()
        self.addCleanup(p.stop)
        self.sw2 = Device.objects.create(tenant=self.tenant, name="sw2", site=self.site_b)
        self.oxidized("sw1", GOOD)

    def oxidized(self, name, text, *, days=0, status="success", device=None):
        """A node with a backup of ``days`` ago, and its confirmed link."""
        when = timezone.now() - timedelta(days=days, minutes=1)
        FAKE["nodes"] = [n for n in FAKE["nodes"] if n["name"] != name] + [
            node(name) | {"time": f"{when:%Y-%m-%d %H:%M:%S} +0000", "status": status}]
        FAKE["configs"][name] = text
        device = device or Device.objects.get(name=name)
        if not OxidizedNodeLink.objects.filter(device=device).exists():
            self.link(device, name)

    def rule(self, **kw):
        kw = {"name": "NTP", "config_has": "ntp server 192.0.2.1", **kw}
        return ComplianceRule.objects.create(
            tenant=self.tenant, object_types=["device"], check_type="config", **kw)

    @contextmanager
    def all_logs(self):
        """Every line that is logged, also by ``danbyte``, which doesn't pass it on."""
        out = []
        handler = logging.Handler(logging.DEBUG)
        handler.emit = lambda record: out.append(logging.Formatter().format(record))
        loggers = [logging.getLogger(), logging.getLogger("danbyte"),
                   logging.getLogger("django")]
        old = [log.level for log in loggers]
        for log in loggers:
            log.addHandler(handler)
            log.setLevel(logging.DEBUG)
        try:
            yield out
        finally:
            for log, level in zip(loggers, old, strict=True):
                log.removeHandler(handler)
                log.setLevel(level)
        self.assertTrue(out)

    def run_due(self):
        run_due(str(self.tenant.pk))

    def fetches(self):
        return sum(p.startswith("/node/fetch/") for _m, p in FAKE["requests"])

    def seen(self, rule, device=None):
        device = device or self.device
        one = config_rules.seen(self.tenant, [(rule, "device", device.pk)])[rule.pk, device.pk]
        return one.state, one.detail

    def read(self, device=None):
        return ConfigRead.objects.get(object_id=(device or self.device).pk)

    def counts(self, rule):
        """Failed and unknown, as the overview has them."""
        row = next(r for r in evaluate(self.tenant)["rules"] if r["id"] == str(rule.pk))
        return row["violations"], row["unknown"]


class JudgeTests(Base):
    def test_a_saved_rule_is_judged(self):
        rule = self.rule()
        self.assertEqual(self.counts(rule), (0, 2))
        self.assertEqual(self.seen(rule), ("unknown", "Waiting to be checked"))
        self.run_due()
        self.assertEqual(self.seen(rule), ("passed", ""))
        self.assertEqual(self.seen(rule, self.sw2), ("unknown", "No configuration yet"))
        self.assertEqual(self.counts(rule), (0, 1))
        self.assertFalse(ConfigRead.objects.filter(due_at__isnull=False).exists())
        self.assertEqual((self.read().source, self.read().problem), ("oxidized", ""))

    def test_failed(self):
        self.oxidized("sw1", BAD)
        rule = self.rule(config_has_not="snmp-server community * RO")
        self.run_due()
        self.assertEqual(self.seen(rule), ("failed", "1 line missing, 1 line not allowed"))
        self.assertEqual(self.counts(rule), (1, 1))
        self.assertEqual([r.pk for r in evaluate_for_object(self.tenant, "device", self.device)],
                         [rule.pk])
        facts = ComplianceResult.objects.get(object_id=self.device.pk).facts
        self.assertEqual(facts, {
            "missing": [{"in": [], "line": "ntp server 192.0.2.1"}], "missing_count": 1,
            "extra": [{"in": [], "line": "snmp-server community ••• RO", "n": 3}],
            "extra_count": 1})

    def test_the_line_above_isnt_there(self):
        rule = self.rule(config_has="", config_has_not="line vty 0 44\n transport input telnet")
        self.run_due()
        self.assertEqual(self.seen(rule), ("passed", 'No line "line vty 0 44"'))

    def test_one_read_for_all_rules(self):
        for n in range(3):
            self.rule(name=f"r{n}")
        self.run_due()
        self.assertEqual(self.fetches(), 1)
        self.assertEqual(ComplianceResult.objects.filter(state="passed").count(), 3)

    def test_nothing_is_read_without_a_rule(self):
        self.rule(enabled=False)
        read_versions(self.conn)
        fetched = self.fetches()   # for the version
        create_version(self.sw2, BAD, source="manual")
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.device, actual_config=BAD, reported_at=timezone.now())
        self.assertFalse(ConfigRead.objects.exists())
        self.run_due()
        call_command("compliance_config")
        self.assertEqual(self.fetches(), fetched)
        self.enqueue.assert_not_called()

    def test_only_what_is_in_a_scope(self):
        self.oxidized("sw2", BAD)
        self.rule(scope=only("sw2"))
        self.run_due()
        self.assertEqual([p for _m, p in FAKE["requests"] if "fetch" in p],
                         ["/node/fetch/sw2"])

    def test_a_rule_of_another_tenant(self):
        other = Device.objects.create(tenant=self.other_tenant, name="x")
        self.rule()
        self.assertFalse(ConfigRead.objects.filter(object_id=other.pk).exists())
        ConfigRead.objects.create(tenant=self.tenant, object_type="device", object_id=other.pk,
                                  due_at=timezone.now())
        self.run_due()
        self.assertFalse(ConfigRead.objects.filter(object_id=other.pk).exists())
        self.assertFalse(ComplianceResult.objects.filter(object_id=other.pk).exists())


class SourceTests(Base):
    def report(self, text, days=0, source="runner"):
        DeviceConfigState.objects.update_or_create(device=self.device, defaults={
            "tenant": self.tenant, "actual_config": text, "source": source,
            "reported_at": timezone.now() - timedelta(days=days)})

    def test_oxidized_then_the_runner_then_uploads(self):
        rule = self.rule()
        create_version(self.device, GOOD, source="manual")
        self.report(BAD)
        self.run_due()
        self.assertEqual((self.read().source, self.seen(rule)[0]), ("oxidized", "passed"))
        self.oxidized("sw1", GOOD, days=31)
        config_rules.night(self.tenant.pk)
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        self.assertEqual((self.read().source, self.seen(rule)[0]), ("report", "failed"))
        self.report(BAD, days=31)
        self.run_due()
        self.assertEqual((self.read().source, self.seen(rule)[0]), ("stored", "passed"))

    def test_a_stored_one_is_not_a_report(self):
        OxidizedNodeLink.objects.all().delete()
        self.rule()
        create_version(self.device, GOOD, source="manual")
        self.report(BAD, source="manual")
        self.run_due()
        self.assertEqual(self.read().source, "stored")

    def test_too_old(self):
        self.oxidized("sw1", GOOD, days=47)
        rule = self.rule()
        self.run_due()
        self.assertEqual(self.seen(rule), ("unknown", "The configuration is 47 days old"))
        self.assertEqual(self.fetches(), 0)

    def test_a_result_gets_too_old(self):
        rule = self.rule()
        self.run_due()
        ConfigRead.objects.filter(object_id=self.device.pk).update(
            config_at=timezone.now() - timedelta(days=31))
        self.assertEqual(self.seen(rule), ("unknown", "The configuration is 31 days old"))
        self.assertEqual(self.counts(rule), (0, 2))

    def test_a_proposed_link_is_none(self):
        OxidizedNodeLink.objects.update(proposed=True)
        rule = self.rule()
        self.run_due()
        self.assertEqual(self.seen(rule), ("unknown", "No configuration yet"))
        self.assertEqual(FAKE["requests"], [])

    def test_oxidized_switched_off(self):
        IntegrationSettings.objects.update(oxidized_enabled=False)
        self.rule()
        self.run_due()
        self.assertEqual((self.read().problem, FAKE["requests"]), ("none", []))

    def test_the_last_backup_failed(self):
        self.oxidized("sw1", GOOD, status="no_connection")
        rule = self.rule()
        self.run_due()
        self.assertEqual(self.seen(rule), ("unknown", "The last backup didn't work"))
        # The day of the last change, never that of the failed try.
        when = timezone.now() - timedelta(days=9)
        FAKE["versions"]["sw1"] = [{"oid": "a", "date": f"{when:%Y-%m-%d %H:%M:%S} +0000"}]
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        self.assertEqual((self.seen(rule)[0], self.read().config_at.date()),
                         ("passed", when.date()))

    def test_too_large_and_empty(self):
        rule = self.rule()
        for text, why in (("x\n" * 1_100_000, "The configuration is too large"),
                          ("", "The configuration is empty")):
            FAKE["configs"]["sw1"] = text
            ConfigRead.objects.update(due_at=timezone.now())
            self.run_due()
            self.assertEqual(self.seen(rule), ("unknown", why))


class StatusTests(SimpleTestCase):
    """Each word Oxidized has for a backup."""

    def good(self, status):
        return good_backup({"name": "sw1", "time": "2026-12-29 08:12:00 UTC", "status": status})

    def test_success(self):
        self.assertIsNotNone(self.good("success"))

    def test_never(self):
        self.assertIsNone(self.good("never"))

    def test_no_connection(self):
        self.assertIsNone(self.good("no_connection"))

    def test_timelimit(self):
        self.assertIsNone(self.good("timelimit"))

    def test_fail(self):
        self.assertIsNone(self.good("fail"))

    def test_none_and_another_word(self):
        self.assertIsNone(self.good(""))
        self.assertIsNone(self.good("unchanged"))


class LinkTests(Base):
    """Another link is another configuration: old and new device are due at once."""

    def setUp(self):
        super().setUp()
        self.oxidized("sw2", BAD)
        self.ntp = self.rule()
        self.run_due()
        self.one = OxidizedNodeLink.objects.get(device=self.device)
        self.two = OxidizedNodeLink.objects.get(device=self.sw2)
        self.enqueue.reset_mock()

    def due(self):
        return set(ConfigRead.objects.filter(due_at__isnull=False).values_list(
            "object_id", flat=True))

    def test_added(self):
        three = Device.objects.create(tenant=self.tenant, name="sw3", site=self.site_b)
        self.assertEqual(self.due(), set())
        with self.captureOnCommitCallbacks(execute=True):
            self.oxidized("sw3", GOOD)
        self.assertEqual(self.due(), {three.pk})
        self.enqueue.assert_called()
        self.run_due()
        self.assertEqual(self.seen(self.ntp, three), ("passed", ""))

    def test_taken_away(self):
        self.one.delete()
        self.assertEqual(self.due(), {self.device.pk})
        self.assertEqual(self.seen(self.ntp)[0], "unknown")
        self.run_due()
        self.assertEqual(self.seen(self.ntp), ("unknown", "No configuration yet"))

    def test_many_at_once(self):
        OxidizedNodeLink.objects.all().delete()
        self.assertEqual(self.due(), {self.device.pk, self.sw2.pk})

    def test_moved(self):
        three = Device.objects.create(tenant=self.tenant, name="sw3", site=self.site_b)
        self.one.device = three
        self.one.save()
        self.assertEqual(self.due(), {self.device.pk, three.pk})
        # What it had was of the other one, and is gone before it is read again.
        self.assertEqual(self.seen(self.ntp)[0], "unknown")
        self.run_due()
        self.assertEqual(self.seen(self.ntp, three), ("passed", ""))
        self.assertEqual(self.seen(self.ntp)[0], "unknown")

    def test_no_longer_proposed(self):
        self.one.proposed = True
        self.one.save()
        self.assertEqual((self.due(), self.seen(self.ntp)[0]), ({self.device.pk}, "unknown"))
        self.run_due()
        self.one.proposed = False
        self.one.save(update_fields=["proposed", "updated_at"])
        self.assertEqual(self.due(), {self.device.pk})
        self.run_due()
        self.assertEqual(self.seen(self.ntp), ("passed", ""))

    def test_another_node(self):
        self.one.full_name = "sw2"
        OxidizedNodeLink.objects.filter(pk=self.two.pk).update(full_name="other")
        self.one.save()
        self.assertEqual(self.due(), {self.device.pk})

    def test_the_same_link_saved_again(self):
        """A sync saves every link."""
        self.one.node_ip = "192.0.2.7"
        self.one.save()
        self.assertEqual((self.due(), self.seen(self.ntp)), (set(), ("passed", "")))

    def test_without_a_rule(self):
        ComplianceRule.objects.all().delete()
        ConfigRead.objects.all().delete()
        self.one.delete()
        self.two.proposed = True
        self.two.save()
        self.assertFalse(ConfigRead.objects.exists())

    def test_moved_while_it_is_read(self):
        """The text that comes back is of the other device."""
        again = self.rule(name="again")
        three = Device.objects.create(tenant=self.tenant, name="sw3", site=self.site_b)
        fetch = OxidizedClient.fetch

        def moved(client, *a, **kw):
            text = fetch(client, *a, **kw)
            OxidizedNodeLink.objects.filter(pk=self.one.pk, device=self.device).update(
                device=three)
            return text

        with mock.patch.object(OxidizedClient, "fetch", moved):
            self.run_due()
        self.assertEqual(OxidizedNodeLink.objects.get(pk=self.one.pk).device, three)
        self.assertEqual(self.seen(again), ("unknown", "Waiting to be checked"))
        self.run_due()
        for rule in (again, self.ntp):
            self.assertEqual(self.seen(rule), ("unknown", "No configuration yet"))

    def test_a_deleted_device(self):
        pk = self.device.pk
        self.device.delete()
        self.run_due()
        self.assertFalse(ConfigRead.objects.filter(object_id=pk).exists())

    def test_a_mark_that_fails_breaks_no_save(self):
        with mock.patch("compliance.config_rules.mark_due", side_effect=ValueError(SECRET)), \
                self.assertLogs("danbyte.compliance", "ERROR") as logs:
            self.one.delete()
        self.assertNotIn(SECRET, str(logs.output))
        self.assertFalse(OxidizedNodeLink.objects.filter(pk=self.one.pk).exists())


class DownTests(Base):
    def due_again(self):
        ConfigRead.objects.update(due_at=timezone.now(), taken_at=None)

    def test_old_results_stay_and_it_stays_due(self):
        rule = self.rule()
        self.run_due()
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.device, actual_config=BAD, reported_at=timezone.now())
        self.due_again()
        with mock.patch.object(OxidizedClient, "nodes", side_effect=OxidizedUnreachable("x")):
            self.run_due()
        # Not the runner's: nobody knows whether it is still the first source.
        self.assertEqual(self.seen(rule)[0], "passed")
        self.assertEqual((self.read().problem, self.read().due_at is None), ("down", False))
        self.enqueue.assert_not_called()   # or it would go round and round
        new = self.rule(name="new")
        with mock.patch.object(OxidizedClient, "nodes", side_effect=OxidizedUnreachable("x")):
            self.run_due()
        self.assertEqual(self.seen(new), ("unknown", "Oxidized doesn't answer"))
        # The next sync that gets through.
        with self.captureOnCommitCallbacks(execute=True):
            read_versions(self.conn)
        self.run_due()
        self.assertEqual(self.seen(new)[0], "passed")

    def test_one_silent_device_holds_up_nobody(self):
        self.oxidized("sw2", BAD)
        rule = self.rule()
        real = OxidizedClient.fetch

        def fetch(client, name, group=""):
            if name == "sw1":
                raise OxidizedUnreachable("timed out")
            return real(client, name, group)

        with mock.patch.object(OxidizedClient, "fetch", fetch):
            self.run_due()
        self.assertEqual(self.seen(rule), ("unknown", "Oxidized doesn't answer"))
        self.assertEqual(self.seen(rule, self.sw2)[0], "failed")

    def test_after_three_nobody_waits_any_more(self):
        for n in range(3, 9):
            Device.objects.create(tenant=self.tenant, name=f"sw{n}")
            self.oxidized(f"sw{n}", GOOD)
        self.rule()
        with mock.patch.object(
                OxidizedClient, "fetch", side_effect=OxidizedUnreachable("x")) as fetch:
            self.run_due()
        self.assertEqual(fetch.call_count, config_rules.SILENT)
        self.assertFalse(ComplianceResult.objects.exists())

    def test_the_rest_goes_to_the_next_job(self):
        self.rule()
        with mock.patch.object(config_rules, "AT_ONCE", 1):
            self.run_due()
        self.enqueue.assert_called_once_with(str(self.tenant.pk))
        with mock.patch.object(config_rules, "BUDGET", -1):
            self.run_due()
        self.assertEqual(ConfigRead.objects.filter(
            due_at__isnull=False, taken_at__isnull=True).count(), 1)


class ErrorTests(Base):
    def test_an_error_says_nothing_of_the_text(self):
        self.oxidized("sw2", GOOD)
        rule = self.rule()
        real = config_match.read

        def read(text):
            if text == GOOD.replace("sw1", "bad"):
                raise ValueError(text)
            return real(text)

        FAKE["configs"]["sw1"] = GOOD.replace("sw1", "bad")
        with mock.patch.object(config_match, "read", read), \
                self.assertLogs("danbyte.compliance", logging.ERROR) as logs:
            self.run_due()
        self.assertNotIn(SECRET, "\n".join(logs.output))
        self.assertIn("ValueError", logs.output[0])
        self.assertEqual(self.seen(rule), ("unknown", "The configuration couldn't be read"))
        self.assertEqual(self.seen(rule, self.sw2)[0], "passed")

    def test_the_job_never_raises(self):
        with mock.patch.object(config_rules, "_run", side_effect=ValueError(SECRET)), \
                self.assertLogs("danbyte.compliance", logging.ERROR) as logs:
            self.run_due()
        self.assertNotIn(SECRET, "\n".join(logs.output))


class RaceTests(Base):
    """Somebody saves a rule while a job judges it."""

    def during(self, do):
        real = OxidizedClient.fetch

        def fetch(client, name, group=""):
            text = real(client, name, group)
            do()
            return text

        with mock.patch.object(OxidizedClient, "fetch", fetch):
            self.run_due()

    def test_a_changed_rule_gets_no_old_answer(self):
        rule = self.rule()

        def change():
            now = ComplianceRule.objects.get(pk=rule.pk)
            now.config_has = "ntp server 192.0.2.77"
            now.save()

        self.during(change)
        self.assertFalse(ComplianceResult.objects.exists())
        self.assertIsNotNone(self.read().due_at)
        self.assertIsNone(self.read().taken_at)
        self.run_due()
        self.assertEqual(self.seen(ComplianceRule.objects.get(pk=rule.pk))[0], "failed")

    def test_a_new_rule_is_judged_too(self):
        self.rule()
        self.during(lambda: self.rule(name="new"))
        self.assertIsNotNone(self.read().due_at)
        self.run_due()
        self.assertEqual(ComplianceResult.objects.filter(state="passed").count(), 2)

    def test_a_deleted_device_and_a_deleted_rule(self):
        self.rule()
        self.during(lambda: Device.objects.filter(pk=self.device.pk).delete())
        self.assertFalse(ConfigRead.objects.filter(object_id=self.device.pk).exists())
        self.assertFalse(ComplianceResult.objects.exists())
        self.oxidized("sw2", GOOD)
        self.during(lambda: ComplianceRule.objects.all().delete())
        self.assertFalse(ComplianceResult.objects.exists())

    def test_two_jobs_take_different_devices(self):
        self.rule()
        self.assertEqual(len(config_rules._take(self.tenant.pk)), 2)
        self.assertEqual(config_rules._take(self.tenant.pk), [])
        ConfigRead.objects.update(taken_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(len(config_rules._take(self.tenant.pk)), 2)   # the first one died

    def test_a_rule_saved_from_an_old_copy(self):
        rule = self.rule()
        old = ComplianceRule.objects.get(pk=rule.pk)
        rule.config_has = "ntp server 192.0.2.77"
        rule.save()
        self.run_due()
        old.save()   # with its lines of before
        self.assertFalse(ComplianceResult.objects.exists())
        self.assertIsNotNone(self.read().due_at)


class StartTests(Base):
    def test_a_rule_that_asks_something_else(self):
        rule = self.rule()
        self.run_due()
        rule.name, rule.severity = "Other", "critical"
        rule.save()
        self.assertEqual(self.seen(rule)[0], "passed")
        for change in ({"config_has": "ntp server *"}, {"config_regex": True},
                       {"scope": only("sw1")}):
            for name, value in change.items():
                setattr(rule, name, value)
            rule.save()
            self.assertEqual(self.seen(rule), ("unknown", "Waiting to be checked"))
            self.run_due()
            self.assertNotEqual(self.seen(rule)[1], "Waiting to be checked")
        rule.enabled = False
        rule.save()
        self.assertFalse(ComplianceResult.objects.exists())
        rule.enabled = True
        rule.save()
        self.assertIsNotNone(self.read().due_at)
        rule.check_type = "required"
        rule.save()
        self.assertEqual(ComplianceRule.objects.get(pk=rule.pk).checked_spec, "")

    def test_a_new_backup_is_judged_with_the_version_read(self):
        rule = self.rule()
        self.run_due()
        read_versions(self.conn)
        done = self.fetches()
        self.assertEqual(read_versions(self.conn), 0)
        self.assertEqual(self.fetches(), done)
        FAKE["nodes"][0]["time"] = f"{timezone.now():%Y-%m-%d %H:%M:%S} +0000"
        FAKE["configs"]["sw1"] = BAD
        read_versions(self.conn)
        self.assertEqual(self.fetches(), done + 1)   # once for both
        self.assertEqual(self.seen(rule)[0], "failed")
        self.assertIsNone(self.read().due_at)

    def test_a_version_somebody_typed(self):
        Device.objects.filter(pk=self.device.pk).update(
            software_version="15.0", software_version_source="manual")
        rule = self.rule()
        ConfigRead.objects.all().delete()
        read_versions(self.conn)
        self.assertEqual(self.fetches(), 0)
        self.run_due()
        self.assertEqual(self.seen(rule)[0], "passed")
        read_versions(self.conn)
        self.assertIsNone(self.read().due_at)

    def test_a_failed_backup_makes_nothing_due(self):
        self.rule()
        self.run_due()
        was = self.read().config_at
        self.oxidized("sw1", GOOD, status="no_connection")
        read_versions(self.conn)
        self.assertEqual((self.read().due_at, self.read().config_at), (None, was))
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        self.assertEqual(self.read().config_at, was)

    def test_a_report_and_an_upload(self):
        self.rule()
        self.run_due()
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.device, actual_config=BAD, reported_at=timezone.now())
        self.assertIsNone(self.read().due_at)   # it has a backup
        with self.captureOnCommitCallbacks(execute=True):
            create_version(self.sw2, BAD, source="manual")
        self.assertIsNotNone(self.read(self.sw2).due_at)
        self.enqueue.assert_called_with(str(self.tenant.pk))
        self.run_due()
        self.assertEqual(self.read(self.sw2).source, "stored")
        self.assertEqual(self.fetches(), 1)

    def test_a_mark_that_fails_breaks_no_save(self):
        self.rule()
        with mock.patch.object(config_rules, "mark_due", side_effect=ValueError(SECRET)), \
                self.assertLogs("danbyte.compliance", logging.ERROR) as logs:
            create_version(self.sw2, BAD, source="manual")
        self.assertTrue(self.sw2.config_versions.exists())
        self.assertNotIn(SECRET, "".join(logs.output))

    def test_the_night(self):
        rule = self.rule(scope=only("sw1"))
        self.run_due()
        self.assertEqual(config_rules.night(self.tenant.pk), 0)
        ComplianceRule.objects.filter(pk=rule.pk).update(scope=None)   # past the signal
        call_command("compliance_config")
        self.assertEqual(ConfigRead.objects.filter(due_at__isnull=False).count(), 2)
        self.run_due()
        gone = self.sw2.pk
        Device.objects.filter(pk=gone).delete()
        OxidizedNodeLink.objects.all().delete()
        config_rules.night(self.tenant.pk)
        self.assertFalse(ConfigRead.objects.filter(object_id=gone).exists())
        self.assertIsNotNone(self.read().due_at)   # its link was taken away
        ComplianceRule.objects.all().delete()
        config_rules.night(self.tenant.pk)
        self.assertFalse(ConfigRead.objects.exists())

    def test_asking_takes_only_what_waits(self):
        self.rule()
        self.run_due()
        self.login()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post("/api/compliance/run/")
        self.enqueue.assert_not_called()
        ConfigRead.objects.update(due_at=timezone.now(), problem="down", taken_at=timezone.now())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post("/api/compliance/run/")
        self.enqueue.assert_called_once_with(str(self.tenant.pk))


class ShowTests(Base):
    def setUp(self):
        super().setUp()
        self.oxidized("sw1", BAD)
        self.ntp = self.rule(config_has_not="snmp-server community * RO")
        self.run_due()

    def lines(self, device=None, rule=None, **q):
        q = {"object_type": "device", "object_id": (device or self.device).pk, **q}
        return self.client.get(
            f"/api/compliance-rules/{(rule or self.ntp).pk}/config-lines/", q)

    def test_the_lines(self):
        self.login()
        r = self.lines().json()
        self.assertEqual((r["state"], r["source"], r["extra_count"], r["blocks"]),
                         ("failed", "oxidized", 1, None))
        self.assertEqual(r["extra"][0]["line"], "snmp-server community ••• RO")
        self.assertEqual(r["missing"][0]["line"], "ntp server 192.0.2.1")
        r = self.lines(self.sw2).json()
        self.assertEqual((r["state"], r["detail"], r["missing"]),
                         ("unknown", "No configuration yet", []))

    def test_who_may_see_them(self):
        def status(*grants, name, device=None, tenant=None):
            self.login(self.member((["compliancerule"], ["view"], None), *grants,
                                   username=name), tenant)
            return self.lines(device).status_code

        view, config = (["device"], ["view"], None), (["device"], ["view_config"], self.site_a)
        self.assertEqual(status(name="a"), 404)
        self.assertEqual(status(view, name="b"), 403)
        self.assertEqual(status(view, config, name="c"), 200)
        self.assertEqual(status(view, config, name="d", device=self.sw2), 403)
        self.login(tenant=self.other_tenant)
        self.assertEqual(self.lines().status_code, 404)

    def test_what_isnt_there(self):
        self.login()
        for q in ({"object_id": "x"}, {"object_id": self.site_a.pk}):
            self.assertEqual(self.lines(**q).status_code, 404)
        self.assertEqual(self.lines(object_type="site").status_code, 400)
        other = self.rule(name="two", scope=only("sw2"))
        self.assertEqual(self.lines(rule=other).status_code, 404)
        plain = ComplianceRule.objects.create(
            tenant=self.tenant, name="p", object_type="device", check_type="required",
            field="name")
        self.assertEqual(self.lines(rule=plain).status_code, 400)

    def test_the_results(self):
        self.login(self.member((["compliancerule", "device"], ["view"], None)))
        url = f"/api/compliance-rules/{self.ntp.pk}/results/"
        r = self.client.get(url).json()
        self.assertEqual(r["counts"], {"failed": 1, "unknown": 1, "passed": 0})
        row = r["results"][0]
        self.assertEqual((row["detail"], row["source"], row["link"]), (
            "1 line missing, 1 line not allowed", "oxidized",
            f"/devices/{self.device.pk}/compliance"))
        self.assertEqual(self.client.get(url, {"state": "unknown"}).json()["results"][0]["detail"],
                         "No configuration yet")
        self.ntp.config_has = "x"
        self.ntp.save()
        r = self.client.get(url, {"state": "unknown"}).json()
        self.assertEqual((r["counts"]["unknown"], r["waiting"]), (2, 2))
        self.assertEqual(r["results"][0]["detail"], "Waiting to be checked")

    def test_the_overview_and_the_device(self):
        self.login()
        r = self.client.get("/api/compliance/summary/").json()
        self.assertEqual((r["totals"]["failing"], r["totals"]["passing"]), (1, 0))
        [v] = self.client.get("/api/compliance/evaluate/").json()["violations"]
        self.assertEqual(v["detail"], "1 line missing, 1 line not allowed")
        r = self.client.get(f"/api/compliance/devices/{self.device.pk}/").json()
        self.assertEqual((r["total"], r["unknown"]), (1, []))
        self.assertNotIn("community", str(r["violations"][0]["detail"]))
        r = self.client.get(f"/api/compliance/devices/{self.sw2.pk}/").json()
        self.assertEqual([u["detail"] for u in r["unknown"]], ["No configuration yet"])
        # Unknown is no pass in the totals either.
        self.oxidized("sw1", GOOD.replace("snmp-server", "x"))
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        r = self.client.get("/api/compliance/summary/").json()
        self.assertEqual((r["totals"]["unknown"], r["totals"]["passing"]), (1, 0))

    def test_an_acknowledgement_outlives_not_known(self):
        ComplianceTriage.objects.create(
            tenant=self.tenant, rule=self.ntp, object_type="device", object_id=self.device.pk,
            acknowledged_at=timezone.now())
        for state, stays in (("unknown", True), ("passed", False)):
            if state == "unknown":
                ConfigRead.objects.update(config_at=timezone.now() - timedelta(days=40))
            else:
                ConfigRead.objects.update(config_at=timezone.now())
                ComplianceResult.objects.update(state="passed", facts={})
            evaluate(self.tenant)
            self.assertEqual(ComplianceTriage.objects.filter(
                acknowledged_at__isnull=False).exists(), stays)

    def test_testing_a_change_leaves_it_out(self):
        self.ntp.blocks = True
        self.ntp.save()
        self.assertEqual(whatif.rules_for(self.tenant), [])
        self.assertEqual(whatif.rules_for(self.tenant, blocking=True), [])

    def test_never_a_secret(self):
        """One in every line there is, through the whole way and into every table."""
        texts = [ln.replace("SECRET", SECRET) for ln in ANYWHERE.splitlines()] + [
            line for line, _shown in HIDDEN if SECRET in line and "\n" not in line]
        ComplianceRule.objects.all().delete()
        self.rule(config_has="", config_has_not="*")
        self.login()
        asked, found = set(), 0
        with self.all_logs() as logs:
            for n in range(0, len(texts), config_match.SHOWN):
                self.oxidized("sw1", "\n".join(texts[n:n + config_match.SHOWN]))
                ConfigRead.objects.update(due_at=timezone.now())
                self.run_due()
                facts = ComplianceResult.objects.get(object_id=self.device.pk).facts
                found += facts["extra_count"]
                rule = ComplianceRule.objects.get()
                for url in (f"/api/compliance-rules/{rule.pk}/config-lines/?object_type=device"
                            f"&object_id={self.device.pk}",
                            f"/api/compliance-rules/{rule.pk}/results/",
                            f"/api/compliance/devices/{self.device.pk}/",
                            f"/api/compliance/objects/device/{self.device.pk}/config-marks/",
                            "/api/compliance/evaluate/", "/api/compliance/summary/"):
                    r = self.client.get(url)
                    self.assertEqual(r.status_code, 200)
                    self.assertNotIn(SECRET, r.content.decode())
                    asked.add(url)
                for model in apps.get_models():
                    if not model._meta.managed or model._meta.proxy:
                        continue
                    for row in model._base_manager.values_list():
                        self.assertNotIn(SECRET, str(row), model)
        self.assertEqual(len(asked), 6)
        self.assertGreater(found, 130)
        self.assertNotIn(SECRET, "\n".join(logs))
        self.assertNotIn(SECRET, str(getattr(cache, "_cache", "")))
        self.assertFalse(CompliancePack.objects.exists())


class MarkTests(Base):
    """The marks on the Configuration tab: only on the very text that was checked."""

    def setUp(self):
        super().setUp()
        self.oxidized("sw1", BAD)
        self.ntp = self.rule(config_has_not="snmp-server community * RO", severity="critical")
        self.snmp = self.rule(name="SNMP", config_has="", config_has_not="snmp-server *")
        self.run_due()

    def marks(self, device=None):
        r = self.client.get(
            f"/api/compliance/objects/device/{(device or self.device).pk}/config-marks/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def shown(self, path="config/"):
        """The id of the text the tab shows."""
        cache.clear()
        return self.client.get(f"/api/oxidized/devices/{self.device.pk}/{path}").json()["text_id"]

    def test_several_rules_on_a_line(self):
        self.login()
        m = self.marks()
        self.assertEqual((m["source"], m["why"], m["unknown"]), ("oxidized", "", 0))
        self.assertEqual(m["text_id"], self.shown())
        self.assertEqual([(r["name"], r["severity"], r["extra"], r["top"]) for r in m["rules"]],
                         [("NTP", "critical", [3], [0]), ("SNMP", "warning", [3], [])])
        self.assertEqual(m["rules"][0]["texts"], [{"in": [], "line": "ntp server 192.0.2.1"}])

    def test_a_line_with_another_value(self):
        self.login()
        self.oxidized("sw1", "hostname sw1\nline vty 0 4\n transport input telnet ssh\n")
        rule = self.rule(name="VTY", config_has="line vty 0 4\n transport input ssh",
                         config_has_not="")
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        marks = next(r for r in self.marks()["rules"] if r["name"] == "VTY")
        self.assertEqual((marks["under"], marks["other"]), ([[2, [0]]], [[3, [0]]]))
        r = self.client.get(f"/api/compliance-rules/{rule.pk}/config-lines/",
                            {"object_type": "device", "object_id": str(self.device.pk)})
        self.assertEqual(r.json()["missing"], [{
            "in": ["line vty 0 4"], "line": "transport input ssh",
            "now": "transport input telnet ssh", "n": 3}])

    def test_a_newer_backup(self):
        self.login()
        was = self.marks()
        self.oxidized("sw1", BAD + "ip http server\n")
        self.assertNotEqual(self.shown(), was["text_id"])
        self.assertEqual(self.marks(), was)
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        self.assertEqual(self.marks()["text_id"], self.shown())

    def test_an_older_version(self):
        self.login()
        oid = "a" * 40
        with mock.patch("oxidized.configs.version", return_value=(GOOD, False)):
            old = self.shown(f"versions/{oid}/")
        self.assertNotEqual(old, self.marks()["text_id"])

    def test_a_rule_that_changed_has_no_marks(self):
        self.login()
        self.ntp.config_has_not = "line *"
        self.ntp.save()
        m = self.marks()
        self.assertEqual(([r["name"] for r in m["rules"]], m["unknown"]), (["SNMP"], 1))
        self.run_due()
        self.assertEqual([r["extra"] for r in self.marks()["rules"]], [[4], [3]])

    def test_a_job_that_judged_the_rule_as_it_was(self):
        known = config_rules.Rules(self.tenant.pk)
        self.ntp.config_has_not = "line *"
        self.ntp.save()
        row = self.read()
        found = config_rules.Found("oxidized", timezone.now(), row.mark, BAD)
        config_rules.judge(row, found, known, known.rules)
        self.assertEqual(set(self.read().marks), {str(self.snmp.pk)})

    def test_passed_and_no_rule(self):
        self.login()
        self.oxidized("sw1", GOOD.replace("snmp-server", "x"))
        ConfigRead.objects.update(due_at=timezone.now())
        self.run_due()
        m = self.marks()
        self.assertEqual((m["rules"], m["unknown"], self.read().marks), ([], 0, {}))
        ComplianceRule.objects.all().delete()
        m = self.marks()
        self.assertEqual((m["rules"], m["unknown"], m["source"]), ([], 0, ""))

    def test_nothing_known(self):
        self.login()
        m = self.marks(self.sw2)
        self.assertEqual((m["text_id"], m["rules"], m["unknown"], m["why"]),
                         ("", [], 2, "No configuration yet"))

    def test_a_link_that_moved(self):
        self.login()
        OxidizedNodeLink.objects.get(device=self.device).delete()
        self.assertEqual((self.read().text_id, self.read().marks), ("", {}))
        self.assertEqual(self.marks()["rules"], [])

    def test_a_stored_one_and_a_report(self):
        self.login()
        version = create_version(self.sw2, BAD, source="manual")
        self.run_due()
        m = self.marks(self.sw2)
        url = f"/api/devices/{self.sw2.pk}"
        self.assertEqual((m["source"], m["text_id"]), ("stored", self.client.get(
            f"{url}/stored-configs/{version.pk}/").json()["text_id"]))
        self.assertEqual(m["rules"][1]["extra"], [3])
        DeviceConfigState.objects.update_or_create(device=self.sw2, defaults={
            "tenant": self.tenant, "actual_config": "!\n" + BAD, "source": "runner",
            "reported_at": timezone.now()})
        self.assertEqual(self.marks(self.sw2)["source"], "report")   # due
        self.run_due()
        m = self.marks(self.sw2)
        self.assertEqual((m["source"], m["text_id"]), (
            "report", self.client.get(f"{url}/config-state/").json()["text_id"]))
        self.assertEqual(m["rules"][1]["extra"], [4])

    def test_who_may(self):
        def get(*grants, name, device=None, tenant=None):
            self.login(self.member(*grants, username=name), tenant)
            return self.client.get(f"/api/compliance/objects/device/"
                                   f"{(device or self.device).pk}/config-marks/").status_code

        rules = (["compliancerule"], ["view"], None)
        view, config = (["device"], ["view"], None), (["device"], ["view_config"], self.site_a)
        self.assertEqual(get(view, config, name="a"), 403)
        self.assertEqual(get(rules, config, name="b", device=self.sw2), 404)
        self.assertEqual(get(rules, view, name="c"), 403)
        self.assertEqual(get(rules, view, config, name="d"), 200)
        self.assertEqual(get(rules, view, config, name="e", device=self.sw2), 403)
        self.login(tenant=self.other_tenant)
        self.assertEqual(self.client.get(
            f"/api/compliance/objects/device/{self.device.pk}/config-marks/").status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/compliance/objects/site/{self.site_a.pk}/config-marks/").status_code, 404)

    def test_the_drift_state_hides_the_id_with_the_text(self):
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.device, actual_config=BAD, reported_at=timezone.now())
        self.login(self.member((["device"], ["view"], None)))
        r = self.client.get(f"/api/devices/{self.device.pk}/config-state/").json()
        self.assertTrue(r["config_hidden"])
        self.assertNotIn("text_id", r)

    def test_the_id(self):
        one = text_id(self.tenant.pk, BAD)
        self.assertEqual(one, self.read().text_id)
        self.assertNotEqual(one, text_id(self.other_tenant.pk, BAD))
        with override_settings(SECRET_KEY="another-example-key"):
            self.assertNotEqual(one, text_id(self.tenant.pk, BAD))
            self.assertEqual(ConfigRead.objects.filter(due_at__isnull=False).count(), 0)
            config_rules.night(self.tenant.pk)
            self.assertIn(self.device.pk, ConfigRead.objects.filter(
                due_at__isnull=False).values_list("object_id", flat=True))

    def test_a_masked_text_has_the_same_lines(self):
        text = BAD.replace("line vty", "crypto key x\n-----BEGIN CERTIFICATE-----\nZq8\n"
                                       "-----END CERTIFICATE-----\nline vty")
        a, b = text.split("\n"), mask_text(text).split("\n")
        self.assertEqual(len(a), len(b))
        self.assertEqual(a.index("line vty 0 4"), b.index("line vty 0 4"))


class TryTests(Base):
    URL = "/api/compliance-rules/try-config/"

    def setUp(self):
        super().setUp()
        self.login()

    def ask(self, device=None, object_type="device", **rule):
        return self.client.post(self.URL, {
            "rule": {"object_types": ["device"], "check_type": "config",
                     "config_has": "ntp server 192.0.2.1", **rule},
            "object_type": object_type, "object_id": str((device or self.device).pk)},
            format="json")

    def test_what_is_there_and_what_isnt(self):
        got = self.ask(config_has="ntp server 192.0.2.1\nsnmp-server community * RO\n"
                                  "line vty 0 4\n exec-timeout 5",
                       config_has_not="hostname *")
        self.assertEqual(got.status_code, 200, got.json())
        got = got.json()
        self.assertEqual((got["state"], got["source"], got["in_scope"]),
                         ("failed", "oxidized", True))
        self.assertIsNotNone(got["config_at"])
        self.assertEqual(got["present"], [
            {"in": [], "line": "ntp server 192.0.2.1", "n": 2},
            {"in": [], "line": "snmp-server community ••• RO", "n": 3}])
        self.assertEqual(got["missing"], [{"in": ["line vty 0 4"], "line": "exec-timeout 5"}])
        self.assertEqual(got["extra"], [{"in": [], "line": "hostname sw1", "n": 1}])
        self.assertNotIn(SECRET, str(got))

    def test_passed(self):
        got = self.ask().json()
        self.assertEqual((got["state"], got["present_count"], got["missing"]), ("passed", 1, []))

    def test_nothing_is_kept(self):
        before = {m: list(m._base_manager.values_list()) for m in apps.get_models()
                  if m._meta.managed and m._meta.app_label in ("compliance", "integrations",
                                                               "oxidized")}
        self.ask()
        self.ask(self.sw2)
        self.assertEqual(before, {m: list(m._base_manager.values_list()) for m in before})
        self.assertNotIn("ntp server", str(getattr(cache, "_cache", "")))
        self.enqueue.assert_not_called()

    def test_not_known(self):
        self.assertEqual({k: v for k, v in self.ask(self.sw2).json().items()
                          if k in ("state", "detail", "config_at")},
                         {"state": "unknown", "detail": "No configuration yet",
                          "config_at": None})
        self.oxidized("sw1", GOOD, days=40)
        got = self.ask().json()
        self.assertEqual(got["state"], "unknown")
        self.oxidized("sw1", GOOD, status="no_connection")
        self.assertEqual(self.ask().json()["detail"][:27], "The last backup didn't work")
        with mock.patch("oxidized.client.OxidizedClient.nodes",
                        side_effect=OxidizedUnreachable(SECRET)):
            r = self.ask()
        self.assertEqual((r.json()["state"], r.json()["detail"]),
                         ("unknown", "Oxidized doesn't answer"))
        self.assertNotIn(SECRET, r.content.decode())

    def test_an_error_says_nothing_of_the_text(self):
        with mock.patch("compliance.config_match.judge", side_effect=ValueError(SECRET)), \
                self.assertLogs("danbyte.compliance", "ERROR") as logs:
            r = self.ask()
        self.assertEqual((r.status_code, r.json()["state"]), (200, "unknown"))
        self.assertNotIn(SECRET, r.content.decode() + str(logs.output))

    def test_outside_the_scope(self):
        self.assertIs(self.ask(scope=only("sw2")).json()["in_scope"], False)

    def test_what_is_refused(self):
        r = self.ask(config_has=f"snmp-server community {SECRET} RO")
        self.assertEqual((r.status_code, list(r.json())), (400, ["config_has"]))
        self.assertNotIn(SECRET, r.content.decode())
        self.assertIn("•••", str(self.ask(config_has="username x secret •••").json()))
        self.assertEqual(self.ask(check_type="required", field="serial_number").status_code, 400)
        self.assertEqual(self.ask(object_type="prefix").status_code, 400)
        for bad in ({}, {"rule": "x"}, {"rule": {}, "object_type": ["device"]}):
            self.assertEqual(self.client.post(self.URL, bad, format="json").status_code, 400)
        r = self.client.post(self.URL, {"rule": {
            "object_types": ["device"], "check_type": "config", "config_has": "x"},
            "object_type": "device", "object_id": "x"}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_another_tenants_device(self):
        other = Tenant.objects.create(name="Other", slug="other-t", org=self.tenant.org)
        site = Site.objects.create(tenant=other, name="O")
        theirs = Device.objects.create(tenant=other, name="theirs", site=site)
        self.assertEqual(self.ask(theirs).status_code, 404)

    def test_who_may(self):
        def as_(name, *grants):
            self.login(self.member(*[([t], a, None) for t, a in grants], username=name))

        as_("viewer", ("compliancerule", ["view"]), ("device", ["view", "view_config"]))
        self.assertEqual(self.ask().status_code, 403)
        as_("no-config", ("compliancerule", ["view", "add"]), ("device", ["view"]))
        r = self.ask()
        self.assertEqual((r.status_code, list(r.json())), (400, ["check_type"]))
        self.login(self.member((["compliancerule"], ["view", "add"], None),
                               (["device"], ["view"], None),
                               (["device"], ["view_config"], self.device.site), username="site"))
        r = self.ask()
        self.assertEqual((r.status_code, list(r.json())), (400, ["check_type"]))
        self.assertFalse(self.fetches())
        self.login(self.member((["compliancerule"], ["view", "add"], None),
                               (["device"], ["view_config"], None),
                               (["device"], ["view"], self.device.site), username="near"))
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.ask(self.sw2).status_code, 404)

    def test_how_many_have_one(self):
        r = self.client.post("/api/compliance-rules/preview/", {
            "name": "x", "object_types": ["device"], "check_type": "config",
            "config_has": "ntp server 192.0.2.1"}, format="json")
        got = r.json()["by_type"]["device"]
        self.assertEqual((got["in_scope"], got["with_config"], got["first"]),
                         (2, 1, {"id": str(self.device.pk), "repr": str(self.device)}))
        self.assertFalse(FAKE["requests"])

    def test_never_a_secret(self):
        texts = [ln.replace("SECRET", SECRET) for ln in ANYWHERE.splitlines()] + [
            line for line, _shown in HIDDEN if SECRET in line and "\n" not in line]
        present = 0
        with self.all_logs() as logs:
            for n in range(0, len(texts), config_match.SHOWN):
                self.oxidized("sw1", "\n".join(texts[n:n + config_match.SHOWN]))
                for rule in ({"config_has": "", "config_has_not": "*"},
                             {"config_has": "*\nno such line", "config_has_not": ""}):
                    r = self.ask(**rule)
                    self.assertEqual(r.status_code, 200, r.content)
                    self.assertNotIn(SECRET, r.content.decode())
                    present += r.json()["present_count"]
        self.assertGreater(present, 5)
        self.assertNotIn(SECRET, "\n".join(logs))
        self.assertNotIn(SECRET, str(getattr(cache, "_cache", "")))


class TagTests(Base):
    def test_a_tag_while_it_fails_and_while_it_passes(self):
        red, green = (Tag.objects.create(tenant=self.tenant, name=n, slug=n)
                      for n in ("red", "green"))
        self.oxidized("sw1", BAD)
        self.oxidized("sw2", GOOD)
        rule = self.rule(fail_tags_by=self.admin)
        rule.fail_tags.add(red)
        rule.pass_tags.add(green)

        def tags(device):
            return sorted(TaggedItem.objects.filter(
                content_type=ContentType.objects.get_for_model(Device),
                object_id=device.pk).values_list("tag__name", flat=True))

        auto_tags.run(self.tenant.pk)
        self.assertEqual((tags(self.device), tags(self.sw2)), ([], []))   # nobody knows yet
        with mock.patch("compliance.auto_tags.touch") as touch:
            self.run_due()
            self.assertEqual({c.args[2] for c in touch.call_args_list},
                             {self.device.pk, self.sw2.pk})
            touch.reset_mock()
            ConfigRead.objects.update(due_at=timezone.now())
            self.run_due()
            touch.assert_not_called()   # the same again
        auto_tags.run(self.tenant.pk)
        self.assertEqual((tags(self.device), tags(self.sw2)), (["red"], ["green"]))
        # Too old: it no longer says that it passes.
        ConfigRead.objects.update(config_at=timezone.now() - timedelta(days=40))
        auto_tags.run(self.tenant.pk)
        self.assertEqual(tags(self.sw2), [])
        self.assertEqual(tags(self.device), ["red"])
