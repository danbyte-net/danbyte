"""Reading a host at its public address: a VM on 10.0.0.4 that the server only
reaches at 203.0.113.9, by a static 1:1 NAT rule. Whoever writes that rule need
not be allowed to touch the VM, so most of this is about where no login goes."""
from __future__ import annotations

import asyncio
import os
import threading
from datetime import timedelta
from unittest import mock

from django.db import connection, connections
from django.test import override_settings
from django.utils import timezone

from api.models import IPAddress, NATRule, Prefix, Status
from audit.models import ChangeLogEntry
from danbyte_checks import inventory as inv
from danbyte_checks import netguard
from danbyte_checks import service_scan as ss
from monitoring import connect_addresses, host_key_trust
from monitoring.models import (
    DeviceCredential,
    EventImpact,
    HostKeyAcceptance,
    MaintenanceEvent,
    MonitoringDenySubnet,
    MonitoringEngine,
    SSHHostKey,
)

from . import runner, scope, services
from .models import (
    DiscoverySettings,
    HostPackage,
    InventoryHostResult,
    InventoryProfile,
    ObservedService,
)
from .tests_discovery import KEY, SECRET, ApiBase, Base, FakeCollector, result

IN, OUT = "10.0.0.4", "203.0.113.9"
URL = "/api/discovery/profiles/"


def here(test_connection):
    """``runner._apart`` on the connection of the test, which has its rows: an
    event loop gets one of its own from Django."""

    async def apart(fn, *args):
        connections["default"] = test_connection
        with mock.patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "1"}):
            return fn(*args)

    return apart


class PublicMixin:
    def setUp(self):
        super().setUp()
        self.wan = Prefix.objects.create(tenant=self.tenant, cidr="203.0.113.0/24")
        self.vm = self.host("vm-one", IN, vm=True, site=self.site)
        self.key = SSHHostKey.objects.get(virtual_machine=self.vm)
        self.outside = self.ip(OUT)
        self.rule = self.nat(self.outside)
        self.p = self.profile(use_public_address=True)
        self.p.sites.add(self.site)
        for patch in (mock.patch.object(runner, "_apart", here(connections["default"])),
                      mock.patch.object(DeviceCredential, "resolve_secret",
                                        lambda _self: {"password": SECRET})):
            patch.start()
            self.addCleanup(patch.stop)

    def ip(self, address, tenant=None, prefix=None):
        return IPAddress.objects.create(tenant=tenant or self.tenant, ip_address=address,
                                        prefix=prefix or self.wan)

    def nat(self, outside, **over):
        return NATRule.objects.create(**{
            "tenant": self.tenant, "name": "vm-one", "kind": "static", "protocol": "any",
            "external_ip": outside, "internal_ip": self.vm.primary_ip, **over})

    def accept(self, address=OUT, ports=(22,)):
        """By a person, as Connect does."""
        host_key_trust.accept(self.key, address=address, ports=list(ports))

    def target(self, user=None, **kw):
        [t] = scope.resolve(self.p, user=user, **kw)
        return t

    def go(self, results=None, *, user=None, trigger="manual", fake=None, **kw):
        fake = fake or FakeCollector(results or {})
        with mock.patch.object(runner, "enqueue"), self.captureOnCommitCallbacks(execute=True):
            run = runner.start(self.p, user=user or self.su, trigger=trigger, **kw)
        runner.execute(str(run.pk), collect=fake.collect, observe=fake.observe)
        run.refresh_from_db()
        return run, fake

    def row(self, run):
        return InventoryHostResult.objects.get(run=run)


@override_settings(DISCOVERY_ENABLED=True)
class WhereTests(PublicMixin, Base):
    def test_the_host_is_read_at_its_public_address(self):
        self.accept()
        run, fake = self.go({OUT: result})
        [(address, port, cred)] = fake.calls
        self.assertEqual((address, port), (OUT, 22))
        self.assertEqual(cred["known_hosts"], f"{OUT} ssh-ed25519 {KEY}\n".encode())
        self.assertNotIn("first_use", cred)
        row = self.row(run)
        self.assertEqual((run.status, row.status, row.virtual_machine), ("ok", "ok", self.vm))
        self.assertEqual((row.address, row.inside_address), (OUT, IN))
        self.assertTrue(HostPackage.objects.filter(virtual_machine=self.vm).exists())

    def test_off_or_without_a_rule_it_is_the_primary_one(self):
        self.accept()
        self.p.use_public_address = False
        self.assertEqual((self.target().address, self.target().inside), (IN, ""))
        self.p.use_public_address = True
        self.assertEqual((self.target().address, self.target().inside), (OUT, IN))
        self.rule.delete()
        self.assertEqual((self.target().address, self.target().inside, self.target().skip),
                         (IN, "", ""))

    def test_a_rule_that_is_not_in_force_counts_for_nothing(self):
        def status(slug, **over):
            return Status.objects.create(tenant=self.tenant, name=slug, slug=slug, **over)

        for change in ({"status": status("disabled")}, {"status": status("planned")},
                       {"status": status("soon", is_planned=True)}, {"kind": "dnat"},
                       {"protocol": "udp"}, {"protocol": "tcp", "external_ports": "22"},
                       {"external_ip": self.ip("127.0.0.1")},
                       {"external_ip": self.ip("169.254.169.254")}):
            with self.subTest(change):
                NATRule.objects.all().delete()
                self.nat(self.outside, **change) if "external_ip" not in change \
                    else self.nat(change["external_ip"])
                self.assertEqual(self.target().address, IN)

    def test_an_address_of_the_host_itself_is_not_outside(self):
        self.outside.assigned_vm = self.vm
        self.outside.save()
        self.assertEqual(self.target().address, IN)

    def test_several_public_addresses_leave_it_alone(self):
        self.accept()
        self.nat(self.outside, name="the same one again")
        self.assertEqual(self.target().skip, "")
        self.nat(self.ip("203.0.113.10"), name="second")
        run, fake = self.go({OUT: result, IN: result})
        row = self.row(run)
        self.assertEqual((fake.calls, row.status, row.message),
                         ([], "no_address", scope.PUBLIC_SEVERAL))

    def test_only_the_primary_address_counts(self):
        dev = self.host("sw", "10.0.0.8", site=self.site)
        dev.oob_ip, dev.primary_ip = dev.primary_ip, None
        dev.save()
        self.nat(self.ip("203.0.113.11"), internal_ip=dev.oob_ip)
        t = next(t for t in scope.resolve(self.p) if t.host == dev)
        self.assertEqual((t.address, t.inside), ("10.0.0.8", ""))

    def test_another_tenant_has_no_say(self):
        theirs = Prefix.objects.create(tenant=self.other, cidr="203.0.113.0/24")
        self.rule.delete()
        out = self.ip(OUT, tenant=self.other, prefix=theirs)
        for over in ({"tenant": self.other}, {}):  # their rule; ours to their address
            with self.subTest(over):
                NATRule.objects.all().delete()
                self.nat(out, **over)
                self.assertEqual(self.target().address, IN)

    def test_outposts_go_to_the_private_address(self):
        self.assertEqual(self.target(outpost=True).address, IN)
        self.p.runs_on = "host"
        self.assertEqual(self.target().address, IN)
        [t] = services.resolve(self.scan(), outpost=True)
        self.assertEqual(t.address, IN)

    def scan(self, **kw):
        p = self.profile(name="scan", kind="service_scan", use_public_address=True, **kw)
        p.virtual_machines.add(self.vm)
        return p

    def test_the_number_of_queries_does_not_grow_with_the_hosts(self):
        from django.test.utils import CaptureQueriesContext

        def count():
            with CaptureQueriesContext(connection) as q:
                scope.resolve(self.p)
            return len([x for x in q if "natrule" in x["sql"]]), len(q)

        count()  # content types are kept after the first time
        few = count()
        for n in range(20, 26):
            h = self.host(f"vm-{n}", f"10.0.0.{n}", vm=True, site=self.site)
            self.nat(self.ip(f"203.0.113.{n}"), internal_ip=h.primary_ip)
        self.assertEqual(few[0], 1)
        self.assertEqual(count(), few)


@override_settings(DISCOVERY_ENABLED=True)
class HostKeyTests(PublicMixin, Base):
    """No login leaves before a person accepted the key for that address and port."""

    def test_a_key_accepted_for_the_private_address_does_not_count(self):
        fake = FakeCollector({OUT: result, IN: result})
        fake.observe = mock.AsyncMock(return_value={
            "key_type": "ssh-ed25519", "public_key": KEY, "fingerprint": "SHA256:vm-one"})
        run, _ = self.go(fake=fake)
        self.assertEqual(fake.calls, [])
        self.assertEqual(fake.observe.call_args.args, (OUT,))
        row = self.row(run)
        self.assertEqual((run.status, row.status, row.address), (
            "nothing_read", "host_key_refused", OUT))
        self.assertIn("not accepted for the public address. Accept it under Host keys",
                      row.message)

    def test_an_unknown_key_waits_for_a_person(self):
        SSHHostKey.objects.all().delete()
        run, fake = self.go({OUT: result})
        self.assertEqual(fake.calls, [])
        seen = SSHHostKey.objects.get(virtual_machine=self.vm)
        self.assertEqual((seen.fingerprint_sha256, seen.uploaded), ("SHA256:seen", False))
        self.assertFalse(seen.acceptances.exists())
        self.assertIn("Accept it under Host keys", self.row(run).message)

    def test_another_key_than_the_accepted_one_is_a_warning(self):
        run, fake = self.go({OUT: result})  # shows SHA256:seen, accepted is SHA256:vm-one
        self.assertEqual(fake.calls, [])
        self.assertIn("another SSH host key", self.row(run).message)

    def test_no_answer_says_so_and_not_accept_the_key(self):
        fake = FakeCollector({})
        fake.observe = mock.AsyncMock(return_value=None)
        run, _ = self.go(fake=fake)
        row = self.row(run)
        self.assertEqual(row.status, "unreachable")
        self.assertIn("No SSH answer at the public address on port 22", row.message)

    def test_first_use_is_refused_there(self):
        SSHHostKey.objects.all().delete()
        run, fake = self.go({OUT: result}, accept_new_host_keys=True)
        self.assertEqual((fake.calls, run.counts.get("keys_accepted")), ([], None))
        self.assertFalse(HostKeyAcceptance.objects.exists())
        self.assertFalse(self.row(run).key_first_use)
        self.assertIn("not accepted by themselves at a public address", run.errors[0])
        # Without the switch the same run accepts it, for the private address.
        InventoryProfile.objects.update(use_public_address=False)
        self.p.refresh_from_db()
        run, fake = self.go({IN: lambda: self.taken()}, accept_new_host_keys=True)
        self.assertTrue(self.row(run).key_first_use)
        self.assertEqual(set(HostKeyAcceptance.objects.values_list("address", flat=True)), {IN})

    def taken(self):
        r = result()
        r.host_key = {"key_type": "ssh-ed25519", "public_key": KEY, "fingerprint": "SHA256:new"}
        return r

    def test_first_use_is_refused_by_the_reading_too(self):
        """Even a target marked for it by mistake."""
        self.accept()
        t = self.target()
        t.extra["first_use"] = True
        with mock.patch.object(runner, "enqueue"):
            run = runner.start(self.p, user=self.su)
        t.extra["creds"] = [(t.logins[0], {"username": "u", "password": "p"})]
        fake = FakeCollector({OUT: result})
        with mock.patch.object(runner, "_still_there", return_value=("", "", b"pinned")):
            asyncio.run(runner._read_all([(t, "read")], 1, 5, fake.collect, fake.observe))
        self.assertEqual(fake.calls[0][2]["known_hosts"], b"pinned")
        self.assertNotIn("first_use", fake.calls[0][2])
        with mock.patch.object(runner, "_accept_first_use") as accepts:
            with mock.patch("discovery.packages.store", side_effect=RuntimeError):
                runner.inventory_row(run, t, self.taken(), None, user=self.su, counts={},
                                     changed_hosts={})
        accepts.assert_not_called()

    def test_a_login_on_a_port_without_an_accepted_key_stays_home(self):
        self.accept()
        DeviceCredential.objects.create(
            tenant=self.tenant, name="a-key", kind="ssh_key", username="inv", port=2222,
            secret_managed=False, secret_provider="local", secret_path="x/k",
            virtual_machine=self.vm)
        run, fake = self.go({OUT: result})
        self.assertEqual([(a, p) for a, p, _c in fake.calls], [(OUT, 22)])
        self.assertIn({"transport": "ssh_key", "outcome": "skipped",
                       "reason": scope.PUBLIC_NO_KEY}, self.row(run).attempts)

    def test_winrm_is_left_out(self):
        DiscoverySettings.objects.update_or_create(
            tenant=self.tenant, defaults={"winrm_enabled": True})
        DeviceCredential.objects.create(
            tenant=self.tenant, name="win", kind="winrm_cert", secret_managed=False,
            secret_provider="local", secret_path="x/w", virtual_machine=self.vm)
        self.accept()
        with mock.patch("discovery.winrm.available", return_value=(True, "")):
            t = self.target()
            self.assertEqual([x.kind for x in t.logins], ["ssh_password"])
            self.assertIn({"transport": "winrm", "outcome": "skipped",
                           "reason": scope.PUBLIC_NO_WINRM}, t.extra["skipped"])
            DeviceCredential.objects.filter(kind="ssh_password").delete()
            t = self.target()
            self.assertEqual((t.skip, t.message), (
                "no_credential",
                "WinRM is not used at a public address, and this host has no SSH login."))
            self.p.use_public_address = False
            self.assertEqual([x.kind for x in self.target().logins], ["winrm_cert"])


@override_settings(DISCOVERY_ENABLED=True)
class LimitTests(PublicMixin, Base):
    """Both addresses have to pass, whichever is dialled."""

    def says(self):
        t = self.target()
        [s] = services.resolve(self.scan)
        self.assertEqual((t.skip, t.message), (s.skip, s.message))
        return t.skip

    def setUp(self):
        super().setUp()
        self.accept()
        self.scan = self.profile(name="scan", kind="service_scan", use_public_address=True)
        self.scan.virtual_machines.add(self.vm)

    def test_deny_subnets(self):
        self.assertEqual(self.says(), "")
        row = DiscoverySettings.for_tenant(self.tenant)
        for cidr in (f"{IN}/32", f"{OUT}/32"):
            with self.subTest(cidr):
                DiscoverySettings.objects.filter(pk=row.pk).update(deny_subnets=[cidr])
                self.assertEqual(self.says(), "denied")
                DiscoverySettings.objects.filter(pk=row.pk).update(deny_subnets=[])
                deny = MonitoringDenySubnet.objects.create(tenant=self.tenant, cidr=cidr)
                self.assertEqual(self.says(), "denied")
                deny.delete()
        self.assertEqual(self.says(), "")

    def test_do_not_scan(self):
        for obj in (self.vm, self.vm.primary_ip, self.outside, self.prefix, self.wan):
            with self.subTest(obj):
                type(obj).objects.filter(pk=obj.pk).update(scan_exempt=True)
                self.assertEqual(self.says(), "exempt")
                type(obj).objects.filter(pk=obj.pk).update(scan_exempt=False)

    def test_the_target_policy(self):
        self.addCleanup(netguard.configure, block_internal=False)
        with mock.patch.object(netguard, "target_blocked", side_effect=lambda a: a == OUT):
            self.assertEqual(self.says(), "blocked")
        with mock.patch.object(netguard, "target_blocked", side_effect=lambda a: a == IN):
            self.assertEqual(self.says(), "blocked")

    def test_maintenance_of_the_host(self):
        status = Status.objects.create(tenant=self.tenant, name="Open", slug="open-m",
                                       available_to=["maintenanceevent"])
        now = timezone.now()
        event = MaintenanceEvent.objects.create(
            tenant=self.tenant, status=status, name="w", starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=1))
        EventImpact.objects.create(tenant=self.tenant, event=event,
                                   object_type="api.virtualmachine", object_id=self.vm.pk)
        self.assertEqual(self.says(), "maintenance")


@override_settings(DISCOVERY_ENABLED=True)
class JustBeforeTests(PublicMixin, ApiBase):
    """What was true when the run started may not be when its turn comes."""

    def change_then_go(self, change, **kw):
        self.accept()
        real, left = runner._still_there, [change]

        def there(*args):
            if left:
                left.pop()()
            return real(*args)

        with mock.patch.object(runner, "_still_there", there):
            run, fake = self.go({OUT: result, IN: result, "203.0.113.10": result}, **kw)
        self.assertEqual((left, fake.calls), ([], []))
        return self.row(run)

    def test_the_rule_is_gone(self):
        row = self.change_then_go(self.rule.delete)
        self.assertEqual((row.status, row.message), ("failed", runner.ADDRESS_CHANGED))

    def test_the_rule_leads_from_elsewhere(self):
        other = self.ip("203.0.113.10")
        self.accept("203.0.113.10")
        row = self.change_then_go(lambda: NATRule.objects.update(external_ip=other))
        self.assertEqual(row.message, runner.ADDRESS_CHANGED)

    def test_the_key_is_no_longer_accepted(self):
        row = self.change_then_go(HostKeyAcceptance.objects.all().delete)
        self.assertEqual(row.status, "host_key_refused")

    def test_the_switch_was_turned_off(self):
        row = self.change_then_go(
            lambda: InventoryProfile.objects.update(use_public_address=False))
        self.assertEqual((row.status, row.message), ("failed", runner.ADDRESS_CHANGED))

    def test_the_authorisation_is_gone(self):
        row = self.change_then_go(lambda: InventoryProfile.objects.update(authorised_at=None))
        self.assertIn("authorised", row.message)

    def test_the_person_may_no_longer_view_the_rule(self):
        user = self.member("op", {"inventoryprofile": ["view", "scan"],
                                  "virtualmachine": ["view"], "devicecredential": ["view"],
                                  "natrule": ["view"], "ipaddress": ["view"]})
        row = self.change_then_go(
            lambda: user.object_permissions.filter(name="op-natrule").delete(), user=user)
        self.assertEqual(row.message, runner.ADDRESS_CHANGED)

    def test_each_login_is_checked_anew(self):
        self.accept()
        DeviceCredential.objects.create(
            tenant=self.tenant, name="a-key", kind="ssh_key", username="inv",
            secret_managed=False, secret_provider="local", secret_path="x/k",
            virtual_machine=self.vm)

        def refuse():
            self.rule.delete()  # while the first login is on its way
            return inv.InventoryResult(inv.AUTH_FAILED, "The host refused the login.")

        fake = FakeCollector({OUT: refuse})
        with mock.patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "1"}):
            run, _ = self.go(fake=fake)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.row(run).message, runner.ADDRESS_CHANGED)


@override_settings(DISCOVERY_ENABLED=True)
class ScanTests(PublicMixin, Base):
    def setUp(self):
        super().setUp()
        self.p = self.profile(name="scan", kind="service_scan", use_public_address=True)
        self.p.virtual_machines.add(self.vm)

    def scan(self, found):
        asked = []

        def scanner(addresses, plan):
            asked.extend(addresses)
            return [ss.HostResult(a, open=[ss.PortResult(port=n) for n in found.get(a, ())])
                    for a in addresses]

        with mock.patch.object(runner, "enqueue"):
            run = runner.start(self.p, user=self.su)
        runner.execute(str(run.pk), scanner=scanner)
        return run, asked

    def open_ports(self, ip):
        return sorted(ObservedService.objects.filter(
            ip_address=ip, gone_at__isnull=True).values_list("port", flat=True))

    def test_what_is_found_belongs_to_the_public_address(self):
        run, asked = self.scan({OUT: [22, 443]})
        self.assertEqual(asked, [OUT])
        self.assertEqual(self.open_ports(self.outside), [22, 443])
        self.assertEqual(self.open_ports(self.vm.primary_ip), [])
        # Not the VM's: nothing proved that it was the VM that answered.
        self.assertFalse(ObservedService.objects.filter(virtual_machine=self.vm).exists())
        row = self.row(run)
        self.assertEqual((row.ip_address, row.address, row.inside_address, row.services),
                         (self.outside, OUT, IN, 2))

    def test_the_switch_closes_no_port_of_the_other_address(self):
        InventoryProfile.objects.update(use_public_address=False)
        self.p.refresh_from_db()
        self.scan({IN: [22, 5432]})
        InventoryProfile.objects.update(use_public_address=True)
        self.p.refresh_from_db()
        run, _ = self.scan({OUT: [22]})
        run.refresh_from_db()
        self.assertEqual((run.counts["new"], run.counts["gone"]), (1, 0))
        self.assertEqual(self.open_ports(self.vm.primary_ip), [22, 5432])
        InventoryProfile.objects.update(use_public_address=False)
        self.p.refresh_from_db()
        run, _ = self.scan({IN: [22, 5432]})
        run.refresh_from_db()
        self.assertEqual((run.counts["new"], run.counts["gone"]), (0, 0))
        self.assertEqual(self.open_ports(self.outside), [22])

    def test_a_public_address_in_scope_itself_is_scanned_once(self):
        self.p.prefixes.add(self.wan)
        _run, asked = self.scan({})
        self.assertEqual(asked, [OUT])

    def test_two_hosts_behind_one_address(self):
        two = self.host("vm-two", "10.0.0.5", vm=True)
        self.nat(self.outside, internal_ip=two.primary_ip, name="two")
        self.p.virtual_machines.add(two)
        run, asked = self.scan({})
        self.assertEqual(asked, [OUT])
        self.assertEqual(InventoryHostResult.objects.get(run=run, address="10.0.0.5").message,
                         "Another host has the same public address.")


@override_settings(DISCOVERY_ENABLED=True)
class ApiTests(PublicMixin, ApiBase):
    #: Everything it takes to run it but the way to the public address.
    RIGHTS = {"inventoryprofile": ["view", "scan"], "virtualmachine": ["view"],
              "devicecredential": ["view"], "sshhostkey": ["view", "change"]}

    def test_the_switch_needs_an_authorisation_of_its_own(self):
        self.login(self.su)
        InventoryProfile.objects.update(use_public_address=False)

        def patch(**body):
            r = self.client.patch(f"{URL}{self.p.pk}/", body, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()["authorised"]

        self.assertTrue(patch(use_public_address=False))
        self.assertFalse(patch(use_public_address=True))
        self.assertTrue(patch(authorisation="Read them over the internet, change 43"))
        self.assertTrue(patch(use_public_address=True))
        self.assertTrue(patch(use_public_address=False))
        entry = ChangeLogEntry.objects.filter(
            object_id=str(self.p.pk), changes__has_key="use_public_address").first()
        self.assertEqual(entry.changes["use_public_address"]["old"], True)

    def test_outposts_are_refused(self):
        self.login(self.su)
        engine = MonitoringEngine.objects.create(
            tenant=self.tenant, name="op", kind=MonitoringEngine.REMOTE)
        for body in ({"runs_on": "host"},
                     {"runs_on": "outpost", "outpost_id": str(engine.pk)}):
            with self.subTest(body):
                r = self.client.patch(f"{URL}{self.p.pk}/", body, format="json")
                self.assertEqual((r.status_code, list(r.json())), (400, ["use_public_address"]))
                r = self.client.patch(f"{URL}{self.p.pk}/",
                                      {**body, "use_public_address": False}, format="json")
                self.assertEqual(r.status_code, 200, r.content)
                r = self.client.patch(f"{URL}{self.p.pk}/", {"use_public_address": True},
                                      format="json")
                self.assertEqual(r.status_code, 400)
                InventoryProfile.objects.update(runs_on="server", outpost=None,
                                                use_public_address=True)
        r = self.client.post(URL, {"name": "x", "runs_on": "host",
                                   "use_public_address": True}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_the_hosts_tab_shows_where_it_goes(self):
        self.login(self.su)
        [h] = self.client.get(f"{URL}{self.p.pk}/hosts/").json()["results"]
        self.assertEqual((h["address"], h["inside_address"], h["status"]),
                         (OUT, IN, "host_key_refused"))

    def test_a_person_only_uses_what_they_may_view(self):
        self.accept()
        for missing in ("natrule", "ipaddress"):
            rights = {"natrule": ["view"], "ipaddress": ["view"], **self.RIGHTS}
            rights.pop(missing)
            user = self.member(f"no-{missing}", rights)
            with self.subTest(missing):
                body = self.client.get(f"{URL}{self.p.pk}/hosts/").json()
                self.assertEqual((body["results"][0]["address"],
                                  body["results"][0]["inside_address"]), (IN, ""))
                run, fake = self.go({IN: result, OUT: result}, user=user)
                self.assertEqual([c[0] for c in fake.calls], [IN])
                # A run by schedule used it; they aren't told where it went.
                InventoryProfile.objects.update(last_run_at=None)
                run, fake = self.go({OUT: inv.InventoryResult(
                    inv.UNREACHABLE, f"Connect call failed ('{OUT}', 22)")}, trigger="schedule")
                self.assertEqual([c[0] for c in fake.calls], [OUT])
                text = self.client.get(f"/api/discovery/runs/{run.pk}/hosts/").content.decode()
                self.assertNotIn(OUT, text)
                self.assertIn("vm-one", text)
        self.member("all", {"natrule": ["view"], "ipaddress": ["view"], **self.RIGHTS})
        [h] = self.client.get(f"/api/discovery/runs/{run.pk}/hosts/").json()["results"]
        self.assertEqual((h["address"], h["inside_address"]), (OUT, IN))
        self.rule.delete()  # what an old run did stays told
        [h] = self.client.get(f"/api/discovery/runs/{run.pk}/hosts/").json()["results"]
        self.assertEqual((h["address"], h["inside_address"]), (OUT, IN))

    def test_accepting_the_key_for_exactly_that_address(self):
        self.login(self.su)
        run, _ = self.go({OUT: result})
        for where in (f"{URL}{self.p.pk}", f"/api/discovery/runs/{run.pk}"):
            rows = {k["id"]: k for k in self.client.get(f"{where}/host-keys/").json()["results"]}
            k = rows[str(self.key.pk)]
            self.assertEqual((k["address"], k["inside_address"], k["accepted_for"],
                              k["can_accept"]), (OUT, IN, [IN], True))
            # The other one it showed there differs, and is never accepted here.
            self.assertTrue(next(r for r in rows.values() if r is not k)["mismatch"])

        def send(address):
            r = self.client.post("/api/discovery/host-keys/accept/", {
                "ids": [str(self.key.pk)], "addresses": {str(self.key.pk): address}},
                format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()

        def places():
            return set(HostKeyAcceptance.objects.filter(key=self.key).values_list(
                "address", "port"))

        self.assertIn("has changed", send("203.0.113.200")["refused"][0]["reason"])
        self.assertEqual(places(), {(IN, 22)})
        self.assertEqual(send(OUT)["accepted"], [str(self.key.pk)])
        self.assertEqual(places(), {(IN, 22), (OUT, 22)})
        _run, fake = self.go({OUT: result})
        self.assertEqual([c[0] for c in fake.calls], [OUT])

    def test_accepting_needs_the_rule_in_view(self):
        self.member("keys", self.RIGHTS)
        r = self.client.post("/api/discovery/host-keys/accept/", {
            "ids": [str(self.key.pk)], "addresses": {str(self.key.pk): OUT}}, format="json")
        self.assertEqual((r.status_code, r.json()["accepted"]), (200, []))
        self.assertFalse(HostKeyAcceptance.objects.filter(address=OUT).exists())

    def test_who_can_accept_is_not_said_when_nobody_should(self):
        self.login(self.su)
        run, _ = self.go({OUT: result})
        [h] = self.client.get(f"/api/discovery/runs/{run.pk}/hosts/").json()["results"]
        self.assertEqual((h["message"], h["can_accept_key"]), (runner.PUBLIC_OTHER_KEY, ""))
        fake = FakeCollector({})
        fake.observe = mock.AsyncMock(return_value=None)
        run, _ = self.go(fake=fake)
        [h] = self.client.get(f"/api/discovery/runs/{run.pk}/hosts/").json()["results"]
        self.assertEqual((h["status"], h["can_accept_key"]), ("unreachable", ""))


class ApartTests(Base):
    def test_the_database_is_asked_beside_the_event_loop(self):
        def ask():
            with connection.cursor() as c:
                c.execute("SELECT 1")
                return threading.get_ident(), c.fetchone()[0]

        thread, one = asyncio.run(runner._apart(ask))
        self.assertEqual(one, 1)
        self.assertNotEqual(thread, threading.get_ident())

    def test_one_place_says_which_rules_count(self):
        """Connect and Discovery can't come to differ."""
        with mock.patch.object(connect_addresses, "rules_in_force",
                               side_effect=RuntimeError) as shared:
            ip = IPAddress.objects.create(tenant=self.tenant, ip_address=IN, prefix=self.prefix)
            host = mock.Mock(pk=ip.pk, primary_ip_id=ip.pk)
            with self.assertRaises(RuntimeError):
                connect_addresses.outside_of(self.tenant, [("device", host)], None)
            with mock.patch("api.ip_usage.addresses_of"), self.assertRaises(RuntimeError):
                connect_addresses.nat_rules(self.su, self.tenant, "device", host)
        self.assertEqual(shared.call_count, 2)
