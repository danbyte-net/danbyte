"""Connecting to another address of a machine (monitoring.connect_addresses): the
set is worked out here for this person, and an address behind NAT is trusted with
a login no sooner than a changed primary address is. Against an SSH server inside
the test, which answers at 127.0.0.1 and, as the outside address, at 127.0.0.2."""
from __future__ import annotations

import asyncio
from unittest import mock
from urllib.parse import quote

import asyncssh
from django.test import SimpleTestCase

from api.models import Device, IPAddress, NATRule, Status
from audit.models import ChangeAction, ChangeLogEntry

from . import connect_addresses, host_key_trust, terminal_login
from .models import HostKeyAcceptance, TrustedHost
from .tests_ssh_sessions import Page
from .tests_terminal_login import MARK, _Logins

GONE = "This device can't be reached at that address any more. Choose another address."
OTHER = "You can choose another address."


class Stranger:
    """Another machine, on ``address`` and the same port, that takes any login."""

    def __init__(self, address, port):
        self.address, self.port, self.secrets = address, port, []

    async def __aenter__(self):
        got = self.secrets

        class Server(asyncssh.SSHServer):
            def begin_auth(self, _username):
                return True

            def password_auth_supported(self):
                return True

            def validate_password(self, _username, password):
                got.append(password)
                return True

        key = asyncssh.generate_private_key("ssh-ed25519")
        self.fingerprint = key.get_fingerprint()
        self.server = await asyncssh.create_server(
            Server, self.address, self.port, server_host_keys=[key])
        return self

    async def __aexit__(self, *_exc):
        self.server.close()
        await asyncio.wait_for(self.server.wait_closed(), 5)


class _Nat(_Logins):
    def setUp(self):
        super().setUp()
        self.inside = self.device.primary_ip
        self.outside = self.ip("127.0.0.2")
        self.rule = self.nat(self.outside)
        self.see = self.grant(self.ann, ["natrule", "ipaddress"], ["view"])
        # The test's machine is on this one, which is no outside address.
        outside = mock.patch.object(connect_addresses, "could_be_outside", return_value=True)
        outside.start()
        self.addCleanup(outside.stop)
        self.device_login = f"device:{self.cred.pk}"

    def ip(self, address, tenant=None):
        return IPAddress.objects.create(
            tenant=tenant or self.tenant, prefix=self.inside.prefix, ip_address=address)

    def nat(self, outside, **over):
        return NATRule.objects.create(**{
            "tenant": self.tenant, "name": "web", "kind": "static", "protocol": "any",
            "external_ip": outside, "internal_ip": self.inside, **over})

    def ask(self, login, accept="", cookie=None, device=None, at=None):
        query = f"login={quote(str(login))}&address={quote(str(at or self.outside.pk))}" + (
            f"&accept={quote(accept)}" if accept else "")
        return Page(f"/ws/ssh/{(device or self.device).pk}/?{query}", cookie or self.key)

    def usual(self, login, **kw):
        """The address nobody chose."""
        return super().ask(login, **kw)

    async def answer_usual(self, login, **kw):
        with mock.patch.object(self, "ask", self.usual):
            return await self.answer(login, **kw)

    def apart(self, fn, *args, **kwargs):
        from django.db import connection

        def run():
            try:
                return fn(*args, **kwargs)
            finally:
                connection.close()

        return asyncio.to_thread(run)

    def of(self, user=None, device=None):
        return [(a.kind, a.address) for a in connect_addresses.addresses(
            user or self.ann, self.tenant, "device", device or self.device)]


class WhichAddressesTests(_Nat):
    def test_the_primary_one_is_first_and_each_is_there_once(self):
        self.nat(self.outside, name="again")
        self.device.oob_ip = self.ip("127.0.0.4")
        self.device.save()
        self.assertEqual(self.of(), [
            ("primary", "127.0.0.1"), ("oob", "127.0.0.4"), ("nat", "127.0.0.2")])

    def test_any_address_of_the_machine_counts_as_the_inside(self):
        second = self.ip("127.0.0.5")
        self.nat(self.ip("127.0.0.6"), internal_ip=second)
        self.assertNotIn(("nat", "127.0.0.6"), self.of())
        second.assigned_device = self.device
        second.save()
        self.assertIn(("nat", "127.0.0.6"), self.of())

    def test_a_rule_that_is_no_way_to_the_whole_machine_gives_none(self):
        def status(slug, **over):
            return Status.objects.create(tenant=self.tenant, name=slug, slug=slug, **over)

        for change in (
            {"kind": "dnat"}, {"kind": "snat"}, {"protocol": "udp"}, {"protocol": "icmp"},
            {"protocol": "tcp", "external_ports": "443"}, {"internal_ports": "22"},
            {"external_ip": None}, {"internal_ip": self.ip("127.0.0.7")},
            {"status": status("disabled")}, {"status": status("planned")},
            {"status": status("soon", is_planned=True)},
        ):
            with self.subTest(change):
                NATRule.objects.all().delete()
                self.nat(self.outside, **change)
                self.assertEqual(self.of(), [("primary", "127.0.0.1")])
        NATRule.objects.all().delete()
        self.nat(self.outside, status=status("active"), protocol="tcp")
        self.assertEqual(len(self.of()), 2)

    def test_only_what_the_person_may_see(self):
        self.see.object_types = ["natrule"]
        self.see.save()
        self.assertEqual(len(self.of()), 1)
        self.see.object_types = ["ipaddress"]
        self.see.save()
        self.assertEqual(len(self.of()), 1)

    def test_the_rule_of_a_firewall_at_another_site_is_not_seen(self):
        from api.models import Site

        away = Site.objects.create(tenant=self.tenant, name="Away")
        self.rule.device = Device.objects.create(tenant=self.tenant, name="fw", site=away)
        self.rule.save()
        self.see.sites.set([self.site])
        self.assertEqual(len(self.of()), 1)
        self.see.sites.set([away, self.site])
        self.assertEqual(len(self.of()), 2)

    def test_discovery_and_the_host_key_list_stay_with_the_primary_one(self):
        self.assertEqual(host_key_trust.address_of(self.device), "127.0.0.1")


class WhatCouldBeOutsideTests(SimpleTestCase):
    def test_not_this_server_nor_a_metadata_address(self):
        for bad in ("127.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "fe80::1",
                    "::ffff:169.254.169.254", "64:ff9b::7f00:1", "0.0.0.0", "::", "224.0.0.1",
                    "", "web1"):
            with self.subTest(bad):
                self.assertFalse(connect_addresses.could_be_outside(bad))
                self.assertFalse(connect_addresses.is_public(bad))

    def test_public_or_not(self):
        for address, public in (("203.0.113.10", True), ("203.0.113.10/32", True),
                                ("2a01:4f8::1", True), ("10.77.1.4", False),
                                ("100.64.3.2", False), ("fd00::1", False)):
            with self.subTest(address):
                self.assertTrue(connect_addresses.could_be_outside(address))
                self.assertEqual(connect_addresses.is_public(address), public)


class DiallingTests(_Nat):
    def test_only_an_address_of_the_set_is_dialled(self):
        """Not one the browser wrote, not one of another machine or tenant, and
        not one behind a rule that is off or not theirs to see."""
        elsewhere = self.ip("127.0.0.3")
        theirs = self.ip("127.0.0.8", tenant=self.other)
        off = Status.objects.create(tenant=self.tenant, name="Off", slug="disabled")

        async def scene(m):
            out = [await self.answer(self.device_login, at=at, accept=m.fingerprint) for at in (
                "127.0.0.2", "127.0.0.1", elsewhere.pk, theirs.pk, self.rule.pk, "x")]
            await self.apart(NATRule.objects.update, status=off)
            out.append(await self.answer(self.device_login))
            await self.apart(NATRule.objects.update, status=None)
            await self.apart(self.see.delete)
            out.append(await self.answer(self.device_login))
            return out, m.tries

        with mock.patch.object(
                terminal_login, "open_ssh", side_effect=AssertionError("dialled")):
            said, tries = self.run_(scene)
        self.assertEqual({(m["code"], m["m"]) for m in said}, {("address", GONE)})
        self.assertEqual(tries, [])

    def test_a_guarded_address_is_never_dialled(self):
        async def scene(m):
            with mock.patch.object(connect_addresses, "could_be_outside", return_value=False):
                return await self.answer(self.device_login), m.tries

        said, tries = self.run_(scene)
        self.assertEqual((said["code"], tries), ("address", []))

    def test_connecting_still_takes_the_right_on_the_machine(self):
        from auth_api.models import ObjectPermission

        async def scene(m):
            await self.apart(ObjectPermission.objects.filter(name="connect-ann").delete)
            return await self.answer(self.device_login), m.tries

        said, tries = self.run_(scene)
        self.assertIn("connect permission", said["m"])
        self.assertEqual(tries, [])

    def test_without_a_choice_it_is_the_primary_one(self):
        async def scene(m):
            return await self.answer_usual(self.device_login)

        self.assertEqual(self.run_(scene)["t"], "ready")
        entry = ChangeLogEntry.objects.filter(action=ChangeAction.CONNECT).get()
        self.assertEqual(entry.changes["host"], "127.0.0.1")

    def test_an_out_of_band_address_can_be_chosen(self):
        NATRule.objects.all().delete()
        self.device.oob_ip = self.outside
        self.device.save()

        async def scene(m):
            await self.apart(self.accept_at, m, "127.0.0.2")
            return await self.answer(self.device_login)

        self.assertEqual(self.run_(scene)["t"], "ready")
        self.assertEqual(self.logged(), {"127.0.0.2"})

    def accept_at(self, m, address):
        from .models import SSHHostKey

        host_key_trust.accept(SSHHostKey.objects.get(fingerprint_sha256=m.fingerprint),
                              address=address)

    def logged(self):
        return {e.changes["host"] for e in ChangeLogEntry.objects.filter(
            action__in=(ChangeAction.CONNECT, ChangeAction.DISCONNECT))}


class HostKeyThereTests(_Nat):
    accept_at, logged = DiallingTests.accept_at, DiallingTests.logged

    def test_a_key_accepted_for_the_primary_address_does_not_count_there(self):
        me, shared = self.personal(), self.shared()
        self.grant(self.ann, ["sharedcredential"], ["use"])

        async def scene(m):
            return [await self.answer(c) for c in (
                self.device_login, f"shared:{shared.pk}", f"personal:{me.pk}")], m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual([m["code"] for m in said],
                         ["hostkey_nobody", "hostkey_nobody", "hostkey_confirm"])
        self.assertEqual({m["address"] for m in said}, {"127.0.0.2"})
        self.assertEqual(secrets, [])

    def test_accepting_it_takes_the_right_and_a_proof_and_counts_only_there(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "change"])

        async def scene(m):
            asked = await self.answer(self.device_login)
            await self.apart(self.proof)
            unproved = await self.answer(self.device_login, accept=m.fingerprint)
            nothing = list(m.secrets)
            await self.apart(self.proof, ago=0)
            return (asked, unproved, nothing,
                    await self.answer(self.device_login, accept=m.fingerprint),
                    await self.answer_usual(self.device_login))

        asked, unproved, nothing, after, usual = self.run_(scene, accept=False)
        self.assertEqual((asked["code"], unproved["code"], nothing),
                         ("hostkey_confirm", "proof_required", []))
        self.assertEqual(after["t"], "ready")
        self.assertEqual({a.address for a in HostKeyAcceptance.objects.all()}, {"127.0.0.2"})
        self.assertEqual((usual["code"], usual["changed"]), ("hostkey_confirm", "address"))
        self.assertEqual(self.logged(), {"127.0.0.2"})

    def test_a_rule_pointed_at_another_host_catches_no_login(self):
        """By whoever may write NAT rules: with the key of the machine accepted
        for the first outside address, and with nothing accepted for the next."""
        me = self.personal()
        choices = (self.device_login, f"personal:{me.pk}")

        async def scene(m):
            await self.apart(self.accept_at, m, "127.0.0.2")
            async with Stranger("127.0.0.3", m.port) as thief:
                await self.apart(IPAddress.objects.filter(pk=self.outside.pk).update,
                                 ip_address="127.0.0.3")
                moved = [await self.answer(c) for c in choices]
                await self.apart(HostKeyAcceptance.objects.filter(address="127.0.0.2").update,
                                 address="127.0.0.3")
                accepted = [await self.answer(c, accept=thief.fingerprint) for c in choices]
                return moved, accepted, thief.secrets, m.secrets

        moved, accepted, stolen, secrets = self.run_(scene)
        self.assertEqual([m["code"] for m in moved], ["hostkey_nobody", "hostkey_confirm"])
        self.assertEqual(moved[1]["changed"], "key")
        self.assertEqual({m["code"] for m in accepted}, {"hostkey_changed"})
        self.assertEqual((stolen, secrets), ([], []))

    def test_ones_own_login_asks_once_for_each_address(self):
        me = self.personal()
        choice = f"personal:{me.pk}"

        async def scene(m):
            first = [await self.answer_usual(choice), await self.answer(choice)]
            yes = [await self.answer_usual(choice, accept=m.fingerprint),
                   await self.answer(choice, accept=m.fingerprint)]
            again = [await self.answer_usual(choice), await self.answer(choice)]
            await self.apart(self.proof)
            return first, yes, again, await self.answer(choice)

        first, yes, again, unproved = self.run_(scene)
        self.assertEqual({m["code"] for m in first}, {"hostkey_confirm"})
        self.assertEqual({m["t"] for m in yes + again}, {"ready"})
        self.assertEqual(unproved["code"], "proof_required")
        self.assertEqual({t.address for t in TrustedHost.objects.all()},
                         {"127.0.0.1", "127.0.0.2"})

    def test_agreeing_there_takes_a_fresh_proof(self):
        me = self.personal()

        async def scene(m):
            await self.apart(self.proof)
            return await self.answer(f"personal:{me.pk}", accept=m.fingerprint), m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual((said["code"], secrets), ("proof_required", []))
        self.assertIn("127.0.0.2", said["to"])

    def test_the_rule_is_looked_at_again_before_the_login_goes(self):
        """It went while the login was typed, or the host was answering."""
        async def scene(m):
            await self.apart(self.accept_at, m, "127.0.0.2")
            with mock.patch.object(terminal_login, "TYPED_PORT", m.port):
                page = self.ask("typed", accept=m.fingerprint)
                await page.open()
                await page.get("need_auth")
            await self.apart(NATRule.objects.all().delete)
            await page.say(t="auth", username="x", password=MARK)
            return await page.get("error"), m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual((said["code"], said["m"], secrets), ("address", GONE, []))


class NoAnswerTests(_Nat):
    def test_it_says_that_there_is_another_address(self):
        nowhere = self.nat(self.ip("127.0.0.9")).external_ip

        async def scene(_m):
            there = await self.answer(self.device_login, at=nowhere.pk)
            with mock.patch.object(terminal_login, "CONNECT_TIMEOUT", 0.2), \
                    mock.patch.object(terminal_login, "SIGN_IN_TIMEOUT", 0.1), \
                    mock.patch.object(asyncssh, "connect", side_effect=TimeoutError):
                late = await self.answer_usual(self.device_login)
                await self.apart(NATRule.objects.all().delete)
                return there, late, await self.answer_usual(self.device_login)

        there, late, alone = self.run_(scene)
        self.assertEqual(there["m"], f"The device can't be reached at 127.0.0.9. {OTHER}")
        self.assertEqual(late["m"], f"The device didn't answer at 127.0.0.1 in time. {OTHER}")
        self.assertEqual(alone["m"], "The device didn't answer at 127.0.0.1 in time.")
