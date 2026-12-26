"""What sources read about a host, beside what is recorded (#451): when it is
kept, what it proposes, and what an accept and a take-back do."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace as NS

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from api.models import Device, IPAddress, Platform, VirtualMachine
from audit.models import ChangeLogEntry
from core.host_reads import report

from . import readings
from .models import HostOsFact, HostReading
from .tests_discovery import ApiBase
from .tests_package_links import eol_catalog


class CleanTests(SimpleTestCase):
    def test_a_serial_number_that_is_none(self):
        for text in ("To be filled by O.E.M.", "Default string", "System Serial Number", "0000000",
                     "None", "N/A", "123456789", "  ", "Not Specified"):
            self.assertEqual(readings.clean("serial_number", text), "", text)
        self.assertEqual(readings.clean("serial_number", " CZ1234 "), "CZ1234")


@override_settings(DISCOVERY_ENABLED=True)
class ReadingsTests(ApiBase):
    def setUp(self):
        eol_catalog()
        self.dev = self.host("sw", "10.0.0.7", site=self.site, cred=None, key=False)
        self.far = self.host("far", "10.0.0.8", site=self.branch, cred=None, key=False)
        self.now = timezone.now()

    def rows(self, **params):
        r = self.client.get("/api/discovery/findings/", params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.data["results"]

    def accept(self, fid):
        r = self.client.post("/api/discovery/findings/accept/", {"ids": [fid]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.data

    def test_a_serial_number_from_two_sources_is_one_finding(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        report(self.dev, "virtualization", self.now, serial_number="abc1")
        self.login(self.su)
        row, = self.rows()
        self.assertEqual((row["kind"], row["place"], row["title"].lower()),
                         ("serial", "serial_number", "set serial number to abc1"))
        self.assertEqual({s["source"] for s in row["proposal"]["sources"]},
                         {"zabbix", "virtualization"})
        self.accept(row["id"])
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.serial_number.lower(), "abc1")
        self.assertEqual(self.rows(), [])
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.dev.pk), changes__has_key="serial_number").exists())

    def test_sources_that_disagree_are_both_shown(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        report(self.dev, "virtualization", self.now, serial_number="XYZ9")
        self.login(self.su)
        self.assertEqual({r["proposal"]["value"] for r in self.rows()}, {"ABC1", "XYZ9"})

    def test_a_recorded_value_is_never_changed_by_a_read(self):
        Device.objects.filter(pk=self.dev.pk).update(serial_number="MINE")
        self.dev.refresh_from_db()
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.serial_number, "MINE")
        self.login(self.su)
        row, = self.rows()
        self.assertEqual(row["proposal"]["current"], "MINE")
        # Ignored until the record or the value changes.
        self.client.post("/api/discovery/findings/ignore/", {"ids": [row["id"]]}, format="json")
        self.assertEqual(self.rows(), [])
        report(self.dev, "zabbix", self.now, serial_number="ABC2")
        self.assertEqual(self.rows()[0]["proposal"]["value"], "ABC2")

    def test_a_record_changed_after_the_read(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        self.login(self.su)
        Device.objects.filter(pk=self.dev.pk).update(serial_number="abc1")
        self.assertEqual(self.rows(), [])
        self.dev.refresh_from_db()
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        self.assertFalse(HostReading.objects.get().differs)
        Device.objects.filter(pk=self.dev.pk).update(serial_number="OTHER")
        self.assertEqual(len(self.rows()), 1)

    def test_a_poll_that_reads_the_same_writes_nothing(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        dev = Device.objects.select_related("tenant").get(pk=self.dev.pk)
        with self.assertNumQueries(2):  # is Discovery on, what is kept
            report(dev, "zabbix", self.now + timedelta(minutes=5), serial_number="ABC1")
        report(self.dev, "zabbix", self.now + timedelta(hours=2), serial_number="ABC1")
        self.assertEqual(HostReading.objects.get().seen_at, self.now + timedelta(hours=2))

    @override_settings(DISCOVERY_ENABLED=False)
    def test_nothing_is_kept_while_discovery_is_off(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        self.assertFalse(HostReading.objects.exists())

    def test_a_typed_version_and_what_was_read(self):
        from api.software_versions import apply_snmp_facts

        Device.objects.filter(pk=self.dev.pk).update(
            software_version="17.6.1", software_version_source="manual")
        descr = "Cisco IOS Software [Cupertino], Catalyst L3 Switch, Version 17.9.4a, RELEASE"
        apply_snmp_facts(self.dev, {"sys_descr": descr}, self.now)
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.software_version, "17.6.1")
        self.login(self.su)
        row, = self.rows()
        self.assertEqual((row["kind"], row["proposal"]["current"]), ("version", "17.6.1"))
        done = self.accept(row["id"])
        self.dev.refresh_from_db()
        # It follows its source from now on.
        self.assertEqual((self.dev.software_version, self.dev.software_version_source),
                         ("17.9.4a", "snmp"))
        apply_snmp_facts(self.dev, {"sys_descr": descr.replace("17.9.4a", "17.9.5")}, self.now)
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.software_version, "17.9.5")
        # Changed since: a take-back leaves it.
        made = [c["accepted"] for c in done["created"]]
        self.client.post("/api/discovery/findings/take-back/", {"ids": made}, format="json")
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.software_version, "17.9.5")

    def test_take_back_restores_the_typed_version(self):
        Device.objects.filter(pk=self.dev.pk).update(
            software_version="1.0", software_version_source="manual")
        self.dev.refresh_from_db()
        report(self.dev, "snmp", self.now, software_version="2.0")
        self.login(self.su)
        done = self.accept(self.rows()[0]["id"])
        self.client.post("/api/discovery/findings/take-back/",
                         {"ids": [c["accepted"] for c in done["created"]]}, format="json")
        self.dev.refresh_from_db()
        self.assertEqual((self.dev.software_version, self.dev.software_version_source,
                          self.dev.software_version_seen_at), ("1.0", "manual", None))
        self.assertEqual(self.rows(), [])  # and stays ignored

    def test_the_name_of_a_certificate_only_fills_an_empty_one(self):
        ip = self.dev.primary_ip
        found = [NS(port=443, tls={"subject_cn": "*.example.com",
                                   "san_dns": ["SW.example.com", "www.example.com"]})]
        readings.from_certificates(self.tenant, self.dev, ip, found, self.now)
        self.login(self.su)
        row, = self.rows(device=str(self.dev.pk))
        self.assertEqual((row["kind"], row["proposal"]["value"], row["confidence"]),
                         ("dns_name", "sw.example.com", "medium"))
        self.assertEqual(len(self.rows(ip_address=str(ip.pk))), 1)
        self.accept(row["id"])
        self.assertEqual(IPAddress.objects.get(pk=ip.pk).dns_name, "sw.example.com")
        IPAddress.objects.filter(pk=ip.pk).update(dns_name="other.example.com")
        self.assertEqual(self.rows(), [])

    def test_only_what_the_user_may_see_and_change(self):
        for d in (self.dev, self.far):
            report(d, "zabbix", self.now, serial_number="ABC1")
        self.member("here", {"device": ["view", "change"], "installedsoftware": ["view"]},
                    sites=[self.site])
        row, = self.rows()
        self.assertEqual((row["host"]["name"], row["can_accept"]), ("sw", True))
        far = row["id"].replace(str(self.dev.pk), str(self.far.pk))
        self.assertEqual(self.accept(far)["created"], [])
        self.far.refresh_from_db()
        self.assertEqual(self.far.serial_number, "")
        self.member("looker", {"device": ["view"], "installedsoftware": ["view"]})
        self.assertEqual({r["can_accept"] for r in self.rows()}, {False})
        self.assertEqual(self.rows(acceptable="true"), [])
        self.assertIn("permission to change sw", self.accept(row["id"])["refused"][0]["reason"])

    def test_another_tenant_sees_nothing(self):
        report(self.dev, "zabbix", self.now, serial_number="ABC1")
        HostReading.objects.update(tenant=self.other)
        self.login(self.su)
        self.assertEqual(self.rows(), [])


@override_settings(DISCOVERY_ENABLED=True)
class PlatformReadingTests(ApiBase):
    def setUp(self):
        eol_catalog()
        self.vms = [self.host(f"vm{n}", f"10.0.0.{n}", site=self.site, vm=True, cred=None,
                              key=False) for n in range(1, 6)]
        for vm in self.vms:
            HostOsFact.objects.create(
                tenant=self.tenant, virtual_machine=vm, os_id="debian", version_id="13",
                pretty_name="Debian GNU/Linux 13 (trixie)", collected_at=timezone.now())

    def read(self):
        readings.from_inventory(self.tenant, HostOsFact.objects.filter(tenant=self.tenant))

    def rows(self):
        return self.client.get("/api/discovery/findings/?kind=platform").data["results"]

    def test_a_read_from_before_readings_is_still_proposed(self):
        self.login(self.su)
        self.assertEqual(len(self.rows()), 5)

    def test_only_hosts_that_differ_are_judged_again(self):
        good = Platform.objects.create(tenant=self.tenant, name="Debian 13", slug="debian-13")
        VirtualMachine.objects.filter(pk__in=[v.pk for v in self.vms[1:]]).update(platform=good)
        self.read()
        self.read()  # the second one updates
        self.assertEqual(HostReading.objects.filter(field="platform").count(), 5)
        self.assertEqual(HostReading.objects.filter(field="platform", differs=True).count(), 1)
        self.login(self.su)
        self.assertEqual([r["host"]["name"] for r in self.rows()], ["vm1"])
        # A platform changed by hand since the read.
        old = Platform.objects.create(tenant=self.tenant, name="Debian 12", slug="debian-12")
        VirtualMachine.objects.filter(pk=self.vms[2].pk).update(platform=old)
        self.assertEqual([r["host"]["name"] for r in self.rows()], ["vm1", "vm3"])

    def test_the_list_costs_the_same_for_any_number_of_hosts(self):
        self.read()
        self.login(self.su)
        self.rows()
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as five:
            self.rows()
        HostReading.objects.filter(virtual_machine__in=self.vms[1:]).delete()
        HostOsFact.objects.filter(virtual_machine__in=self.vms[1:]).delete()
        with CaptureQueriesContext(connection) as one:
            self.rows()
        self.assertEqual(len(five), len(one))

    def test_a_long_list_reads_only_its_own_hosts(self):
        """A background run takes ten at a time: the other hosts stay out."""
        from unittest.mock import patch

        from django.db.models import Q

        from . import accepting, os_platform

        self.read()
        ids = [f"platform:virtual_machine:{v.pk}" for v in self.vms[:2]]
        with patch.object(os_platform, "target", wraps=os_platform.target) as judged:
            got = accepting.inventory_rows(None, self.tenant, ids, Q())
        self.assertEqual(set(got), set(ids))
        self.assertEqual(judged.call_count, 2)
        # Never one the caller may not see.
        self.assertEqual(accepting.inventory_rows(
            None, self.tenant, ids, Q(virtual_machine=self.vms[4])), {})

    def test_many_platforms_in_a_background_run(self):
        from unittest import mock

        from jobs import runs
        from jobs.models import BackgroundRun

        from . import findings_runs

        self.read()
        self.login(self.su)
        ids = [f"platform:virtual_machine:{v.pk}" for v in self.vms]
        with mock.patch.object(findings_runs, "DIRECT_IDS", 2), \
                mock.patch("jobs.runs.queue_up", return_value=True), \
                mock.patch("jobs.runs.nudge", return_value=True):
            r = self.client.post("/api/discovery/findings/accept/",
                                 {"ids": ids, "background": True}, format="json")
        self.assertEqual(r.status_code, 202, r.data)
        run = BackgroundRun.objects.get(pk=r.data["run"]["id"])
        with self.captureOnCommitCallbacks(execute=False):
            self.assertEqual(runs.work(str(run.pk)), "done")
        run.refresh_from_db()
        self.assertEqual(run.counts, {"accepted": 5, "failed": 0})
        # One new platform for all of them.
        made = Platform.objects.get(tenant=self.tenant)
        self.assertEqual(VirtualMachine.objects.filter(platform=made).count(), 5)

    def test_the_findings_of_one_platform(self):
        good = Platform.objects.create(tenant=self.tenant, name="Debian 13", slug="debian-13")
        VirtualMachine.objects.filter(pk=self.vms[0].pk).update(platform=good)
        self.read()
        url = "/api/discovery/findings/"
        self.login(self.su)
        self.assertEqual(self.client.get(url, {"platform": str(good.pk)}).data["count"], 4)
        other = Platform.objects.create(tenant=self.tenant, name="Debian 12", slug="debian-12")
        self.assertEqual(self.client.get(url, {"platform": str(other.pk)}).data["count"], 0)
        self.member("looker", {"virtualmachine": ["view"], "installedsoftware": ["view"]})
        self.assertEqual(self.client.get(url, {"platform": str(good.pk)}).data["count"], 4)
        self.assertEqual(self.client.get(
            url, {"platform": str(good.pk), "acceptable": "true"}).data["count"], 0)
        self.member("no-software", {"virtualmachine": ["view"], "ipaddress": ["view"]})
        self.assertEqual(self.client.get(url, {"platform": str(good.pk)}).data["count"], 0)
