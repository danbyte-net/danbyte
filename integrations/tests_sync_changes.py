"""The changes of a sync in its log."""
from __future__ import annotations

from unittest import mock

from django.db import transaction

from api.models import Cluster, ClusterType, IPAddress, Prefix, VirtualMachine
from audit.models import ChangeLogEntry

from . import sync_changes
from .models import DnsZone, VirtualizationSource
from .tests_azure import KEYS, SyncCase
from .tests_azure_fake import DIRECTORY, PROD, TEST
from .tests_virt_sync import SwitchKindTests


class WordsTests(SyncCase):
    def heard(self, work) -> tuple[list[str], int]:
        with sync_changes.listening() as heard:
            work()
        return sync_changes.lines(heard)

    def vm(self, **more) -> VirtualMachine:
        kind, _ = ClusterType.objects.get_or_create(tenant=self.tenant, name="C", slug="c")
        cluster, _ = Cluster.objects.get_or_create(tenant=self.tenant, name="C", type=kind)
        return VirtualMachine.objects.create(
            tenant=self.tenant, cluster=cluster, name="vm-one", **more)

    def test_a_change_is_named_with_what_it_was(self):
        vm = self.vm(memory_mb=8192, vcpus=2)

        def work():
            vm.memory_mb, vm.vcpus, vm.site = 4096, 1, self.west
            vm.save()
            sync_changes.say_power(vm.name, "running", "stopped")

        got, total = self.heard(work)
        self.assertEqual((sorted(got), total), (sorted([
            "vm-one: 4 GB of memory, was 8 GB", "vm-one: 1 vCPU, was 2",
            "vm-one: site is now Amsterdam", "vm-one: power is now Running, was Stopped"]), 4))

    def test_added_changed_again_and_removed(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        old = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="10.0.0.9")

        def work():
            row = IPAddress.objects.create(
                tenant=self.tenant, prefix=prefix, ip_address="10.0.0.1")
            row.dns_name = "a.example.com"
            row.save()
            old.delete()

        self.assertEqual(self.heard(work), (
            ["10.0.0.1: IP address added", "10.0.0.9: IP address removed"], 2))

    def test_there_and_back_is_no_change(self):
        vm = self.vm(vcpus=2)

        def work():
            for n in (3, 2):
                vm.vcpus = n
                vm.save()

        self.assertEqual(self.heard(work), ([], 0))

    def test_what_was_rolled_back_didnt_happen(self):
        self.vm().delete()  # its cluster stays

        def work():
            try:
                with transaction.atomic(), sync_changes.if_kept():
                    self.vm()
                    sync_changes.say("x", "changed")
                    raise RuntimeError
            except RuntimeError:
                sync_changes.say("y", "stays")

        self.assertEqual(self.heard(work), (["y: stays"], 1))

    def test_no_secret_no_id_and_one_line_each(self):
        odd = self.vm()
        VirtualMachine.objects.filter(pk=odd.pk).update(name="odd")

        def work():
            self.source.credentials = {**KEYS, "secret": "another-secret"}
            self.source.save()
            odd.name = "one\nERROR two" + "x" * 200
            odd.save()
            sync_changes.say("n\r\nm", "changed")

        vm = self.vm(vcpus=1)
        got, _total = self.heard(work)
        vm.local_context_data = {"password": "hidden"}
        got += self.heard(vm.save)[0]
        text = "\n".join(got)
        self.assertIn("vm-one: local context data changed", got)
        for bad in ("another-secret", "hidden", DIRECTORY, str(vm.pk), str(self.source.pk)):
            self.assertNotIn(bad, text)
        self.assertFalse([line for line in got if "\n" in line or "\r" in line])
        self.assertLess(max(map(len, got)), 200)

    def test_nothing_is_kept_without_a_listener(self):
        sync_changes.say("x", "changed")
        self.assertEqual(self.heard(lambda: None), ([], 0))


class AzureLogTests(SyncCase):
    MODE = "auto"

    def fresh(self) -> list[str]:
        """The lines of one sync, without the time."""
        VirtualizationSource.objects.filter(pk=self.source.pk).update(last_sync_log="")
        self.result = self.sync()
        return [line.split(" INFO ", 1)[-1] for line in self.source.last_sync_log.split("\n")]

    def test_a_dns_name_power_and_a_second_sync(self):
        self.sync()
        self.assertEqual(self.fresh()[-1], "Nothing changed")
        self.assertEqual(self.source.last_sync_counts["changes"], 0)
        self.fake.find("nat-ip")["properties"]["dnsSettings"] = {"fqdn": "a.example.com"}
        self.fake.find("db-01")["properties"]["extended"]["instanceView"]["powerState"] = {
            "code": "PowerState/running"}
        got = self.fresh()
        self.assertIn("20.50.1.99: DNS name is now a.example.com", got)
        self.assertIn("db-01: power is now Running, was Deallocated", got)
        self.assertEqual(self.source.last_sync_counts["changes"], 2)
        self.assertEqual(self.fresh()[-1], "Nothing changed")

    def test_what_goes_away(self):
        self.sync()
        kept = self.fake.find("spoke-vnet")
        self.fake.remove("spoke-vnet", "nat-ip", "app-01", "app-01-nic", "app-01-os")
        got = self.fresh()
        self.assertIn("spoke-vnet: virtual network is no longer in Azure", got)
        self.assertIn(f"app-01: VM is no longer in {self.source.name}", got)
        self.assertEqual(sum("20.50.1.99" in line and line.endswith(": no longer in Azure")
                             for line in got), 1)
        self.assertEqual(self.fresh()[-1], "Nothing changed")
        self.fake.resources.append(kept)
        self.assertIn("spoke-vnet: virtual network is in Azure again", self.fresh())

    def test_the_tags_and_the_size_of_a_vm(self):
        self.sync()
        web = self.fake.find("web-01")
        size = web["properties"]["hardwareProfile"]["vmSize"]
        web["tags"] = {"env": "test", "team": "net\nwork"}
        got = self.fresh()
        self.assertIn("web-01: tag is now env: test, was prod", got)
        self.assertIn("web-01: tag team: net work added", got)
        self.assertEqual(self.fresh()[-1], "Nothing changed")
        web["tags"] = None
        web["properties"]["hardwareProfile"]["vmSize"] = "Standard_X1"
        got = self.fresh()
        self.assertIn("web-01: tag env: test removed", got)
        self.assertIn(f"web-01: size is now Standard_X1, was {size}", got)

    def test_the_bound(self):
        with mock.patch.object(sync_changes, "SHOWN", 5):
            got = self.fresh()
        total = self.source.last_sync_counts["changes"]
        self.assertGreater(total, 5)
        self.assertEqual(got[-1], f"and {total - 5} more changes")
        self.assertEqual(sum(" added" in line for line in got), 5)

    def test_dns(self):
        zone = self.fake.private_zone(
            "danbyte.internal", [(self.fake.hub, False)], [("db", "A", "10.0.2.4")])
        self.sync()
        VirtualizationSource.objects.update(sync_dns=True)
        self.assertEqual([x for x in self.fresh() if "zone added" in x],
                         ["danbyte.internal: DNS zone added"])
        DnsZone.objects.update(sync=True)
        got = self.fresh()
        self.assertIn("db.danbyte.internal: A record 10.0.2.4 added", got)
        self.assertIn("10.0.2.4: DNS name is now db.danbyte.internal", got)
        self.assertEqual(self.fresh()[-1], "Nothing changed")
        self.fake.records(zone, [("db", "A")])
        self.assertIn("db.danbyte.internal: A record 10.0.2.4 removed", self.fresh())
        self.fake.resources = [r for r in self.fake.resources if "privateDns" not in r["id"]]
        self.assertIn("danbyte.internal: no longer in Azure", self.fresh())

    def test_a_failed_sync_says_neither(self):
        self.sync()
        self.fake.unreadable = {PROD, TEST}
        VirtualizationSource.objects.update(last_sync_log="")
        self.sync(fail=True)
        self.assertNotIn("hanged", self.source.last_sync_log.replace("Nothing was changed", ""))
        self.assertEqual(self.source.last_sync_counts, {})

    def test_a_fault_in_the_list_doesnt_fail_the_sync(self):
        with mock.patch.object(sync_changes, "lines", side_effect=RuntimeError):
            got = self.sync()
        self.assertNotIn("changes", got)
        self.assertEqual(self.source.last_sync_status, "ok")
        self.assertTrue(ChangeLogEntry.objects.filter(cause="Azure sync").exists())


class OtherSourcesTests(SwitchKindTests):
    """The same lines for a hypervisor."""

    def test_a_vcenter(self):
        from .models import IntegrationSettings
        from .sync_tasks import run_virt_sync
        from .tests_virt_sync import FakeVCenter

        IntegrationSettings.objects.create(tenant=self.tenant, virt_vcenter_enabled=True)
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            first, second = (run_virt_sync(str(self.source.id)) for _ in range(2))
        self.source.refresh_from_db()
        self.assertGreater(first["changes"], 0)
        self.assertEqual(second["changes"], 0)
        self.assertIn(": VM added", self.source.last_sync_log)
        self.assertTrue(self.source.last_sync_log.endswith("Nothing changed"))
