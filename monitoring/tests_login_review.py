"""What a review of logins and sessions found (December 2026), each as the way
in it was: a changed address, a key somebody uploads, a copied cookie, an API
token. In every one the machine a login would be sent to belongs to somebody
else, and what counts is whether the password reached it."""
from __future__ import annotations

import asyncio
from unittest import mock

import asyncssh
from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Device, IPAddress, Site
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, UserProfile, generate_api_key, hash_api_key
from core.models import DeploymentSettings, TenantSettings
from danbyte_checks.ssh import SshChecker

from . import host_key_trust, terminal_login
from . import personal_logins as own
from .models import (
    CheckTemplate,
    DeviceCredential,
    HostKeyAcceptance,
    SSHHostKey,
    TrustedHost,
)
from .resolver import ResolvedCheck
from .tests_terminal_login import MARK, Machine, _Logins

KEYS = "/api/monitoring/ssh-host-keys/"


class _Review(_Logins):
    def setUp(self):
        super().setUp()
        self.client = APIClient(HTTP_HOST="danbyte.test")
        self.client.cookies["sessionid"] = self.key

    def token(self, **over):
        key = generate_api_key()
        ApiToken.objects.create(user=self.ann, tenant=self.tenant, name="ci",
                                key_hash=hash_api_key(key), prefix=key[:11], **over)
        client = APIClient(HTTP_HOST="danbyte.test")
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        return client

    def move(self, to="127.0.0.2"):
        from django.db import connection

        IPAddress.objects.filter(pk=self.device.primary_ip_id).update(ip_address=to)
        connection.close()

    def upload(self, client, m, device=None):
        return client.post(KEYS, {"device": str((device or self.device).pk),
                                  "public_key_line": f"{m.key_type} {m.key}"}, format="json")

    def apart(self, fn, *args, **kwargs):
        return asyncio.to_thread(fn, *args, **kwargs)


class AcceptedForAnAddressTests(_Review):
    """Findings 1, 2 and 9."""

    def test_an_accepted_key_does_not_follow_the_machine_to_another_address(self):
        """The same key answers there; still nobody said that address is it."""
        me = self.personal()
        shared = self.shared()
        self.grant(self.ann, ["sharedcredential"], ["use"])

        async def scene(m):
            await self.apart(self.move)
            return [await self.answer(c) for c in (
                f"device:{self.cred.pk}", f"shared:{shared.pk}", f"personal:{me.pk}")], m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual([m["code"] for m in said],
                         ["hostkey_nobody", "hostkey_nobody", "hostkey_confirm"])
        self.assertIn("accepted for another address or port", said[0]["m"])
        self.assertEqual((said[2]["changed"], said[2]["address"]), ("address", "127.0.0.2"))
        self.assertEqual(secrets, [])

    def test_nor_to_another_port(self):
        async def scene(m):
            await self.apart(HostKeyAcceptance.objects.exclude(port=22).delete)
            return await self.answer(f"device:{self.cred.pk}"), m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual((said["code"], secrets), ("hostkey_nobody", []))

    def test_accepting_it_there_asks_for_the_proof_and_goes_on(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "change"])
        choice = f"device:{self.cred.pk}"

        async def scene(m):
            await self.apart(self.move)
            asked = await self.answer(choice)
            await self.apart(self.proof)
            unproved = await self.answer(choice, accept=m.fingerprint)
            nothing = list(m.secrets)
            await self.apart(self.proof, ago=0)
            return asked, unproved, nothing, await self.answer(choice, accept=m.fingerprint)

        asked, unproved, nothing, after = self.run_(scene)
        self.assertEqual((asked["code"], asked["changed"]), ("hostkey_confirm", "address"))
        self.assertEqual((unproved["code"], nothing), ("proof_required", []))
        self.assertEqual(after["t"], "ready")
        self.assertEqual({a.address for a in HostKeyAcceptance.objects.all()},
                         {"127.0.0.1", "127.0.0.2"})
        # The first address keeps its own: it was accepted there.
        self.assertEqual(HostKeyAcceptance.objects.get(address="127.0.0.2").accepted_by, self.ann)

    def test_a_copied_cookie_sends_no_personal_login_to_a_new_machine(self):
        me = self.personal()

        async def scene(m):
            await self.apart(self.proof)
            first = await self.answer(f"personal:{me.pk}")
            yes = await self.answer(f"personal:{me.pk}", accept=m.fingerprint)
            return first["code"], yes["code"], m.secrets

        self.assertEqual(self.run_(scene, accept=False),
                         ("hostkey_confirm", "proof_required", []))
        self.assertFalse(TrustedHost.objects.exists())

    def test_adding_a_key_beside_an_accepted_one_takes_change(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "add"])
        real = Machine()

        async def scene(m):
            await self.apart(self._real_key, real)
            before = await self.apart(self.upload, self.client, m)
            await self.answer(f"device:{self.cred.pk}")
            await self.apart(self.grant, self.ann, ["sshhostkey"], ["change"])
            return before.status_code, m.secrets, (
                await self.apart(self.upload, self.client, m)).status_code

        self.assertEqual(self.run_(scene, accept=False), (403, [], 200))

    _real_key = __import__(
        "monitoring.tests_terminal_login", fromlist=["x"]).HostKeyTests._real_key

    def test_a_first_key_takes_the_proof(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "add", "change"])

        async def scene(m):
            await self.apart(self.proof)
            no = await self.apart(self.upload, self.client, m)
            await self.apart(self.proof, ago=0)
            return no.json(), (await self.apart(self.upload, self.client, m)).json()

        no, yes = self.run_(scene, accept=False)
        self.assertEqual(no["code"], "proof_required")
        self.assertTrue(yes["accepted_here"])

    def test_accept_observed_accepts_a_moved_key_again(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "change"])

        async def scene(_m):
            await self.apart(self.move)
            row = await self.apart(SSHHostKey.objects.get)
            url = f"{KEYS}{row.pk}/"
            before = await self.apart(self.client.get, url)
            await self.apart(self.proof)
            no = await self.apart(self.client.post, f"{url}accept-observed/")
            await self.apart(self.proof, ago=0)
            after = await self.apart(self.client.post, f"{url}accept-observed/")
            return before.json(), no.json(), after.json()

        before, no, after = self.run_(scene)
        self.assertEqual((before["uploaded"], before["accepted_here"]), (True, False))
        self.assertEqual(no["code"], "proof_required")
        self.assertTrue(after["accepted_here"])
        self.assertEqual(len(after["accepted_for"]), 4)  # two addresses, 22 and the login's port
        entry = ChangeLogEntry.objects.filter(object_type="monitoring.sshhostkey").latest(
            "timestamp")
        self.assertIn("127.0.0.2", entry.changes["accepted_for"]["new"])
        self.assertEqual(entry.user, self.ann)

    def test_a_typed_password_asks_when_somebody_moved_the_machine(self):
        """A colleague edits the address and accepts a key of their own there."""
        real = terminal_login.open_ssh
        ports = []

        async def on_port(pick, *args, **kwargs):
            pick.port = ports[0]  # typed logins go to 22, which takes root to listen on
            return await real(pick, *args, **kwargs)

        async def scene(m):
            ports.append(m.port)
            out = [await self._typed(m)]
            await self.apart(self.move)
            row = await self.apart(SSHHostKey.objects.get)
            await self.apart(host_key_trust.accept, row)
            await self.apart(m.tries.clear)
            out.append(await self._typed(m))
            return out, m.secrets

        with mock.patch.object(terminal_login, "open_ssh", on_port):
            (first, moved), secrets = self.run_(scene)
        self.assertEqual(first["t"], "ready")
        self.assertEqual((moved["code"], moved["changed"], secrets),
                         ("hostkey_confirm", "address", []))

    async def _typed(self, _m):
        page = self.ask("typed")
        await page.open()
        await page.get("need_auth")
        await page.say(t="auth", username="ann", password=MARK)
        while True:
            msg = await page.get(None)
            if msg["t"] in ("ready", "error"):
                return msg


class UsingOnesOwnTests(_Review):
    """Decision 2: about once in twelve hours."""

    def _uses(self, ago):
        me = self.personal()

        async def scene(m):
            await self.answer(f"personal:{me.pk}", accept=m.fingerprint)
            await self.apart(self.proof, ago=ago)
            return await self.answer(f"personal:{me.pk}"), len(m.secrets)

        return self.run_(scene)

    def test_not_on_every_connect(self):
        said, sent = self._uses(11 * 3600)
        self.assertEqual((said["t"], sent), ("ready", 2))

    def test_after_twelve_hours_again(self):
        said, sent = self._uses(12 * 3600 + 5)
        self.assertEqual((said["code"], sent), ("proof_required", 1))

    def test_an_install_can_leave_it_out(self):
        DeploymentSettings.objects.update_or_create(pk=DeploymentSettings.load().pk,
                                                    defaults={"personal_login_ask": False})
        said, _sent = self._uses(None)
        self.assertEqual(said["t"], "ready")

    def test_the_kept_logins_of_a_machine_ask_nothing(self):
        async def scene(_m):
            await self.apart(self.proof)
            return await self.answer(f"device:{self.cred.pk}")

        self.assertEqual(self.run_(scene)["t"], "ready")


class MovingAKeptLoginTests(_Review):
    def test_to_another_machine(self):
        self.grant(self.ann, ["devicecredential"], ["view", "change"])
        mine = Device.objects.create(tenant=self.tenant, name="mine", site=self.site)
        url = f"/api/monitoring/device-credentials/{self.cred.pk}/"
        self.proof()
        for body in ({"device": str(mine.pk)}, {"port": 2222}):
            r = self.client.patch(url, body, format="json")
            self.assertEqual((r.status_code, r.json()["code"]), (403, "proof_required"), body)
        r = self.token().patch(url, {"device": str(mine.pk)}, format="json")
        self.assertEqual((r.status_code, r.json()["code"]), (403, "token_no_secrets"))
        self.cred.refresh_from_db()
        self.assertEqual(self.cred.device_id, self.device.pk)
        # What isn't about where it goes, or brings its own password, asks nothing.
        self.assertEqual(self.client.patch(url, {"username": "x"}, format="json").status_code, 200)
        r = self.client.patch(url, {"device": str(mine.pk), "password": "typed-new"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_set_login_and_a_wider_scope(self):
        self.grant(self.ann, ["sharedcredential", "device"], ["view", "change"])
        row = self.shared(all_hosts=False)
        url = f"/api/monitoring/shared-credentials/{row.pk}/"
        hosts = {"device_ids": [str(self.device.pk)]}
        self.proof()
        for client, code in ((self.client, "proof_required"), (self.token(), "token_no_secrets")):
            for send, path, body in ((client.post, f"{url}hosts/", hosts),
                                     (client.patch, url, {"all_hosts": True}),
                                     (client.patch, url, {"site_ids": [str(self.site.pk)]})):
                r = send(path, body, format="json")
                self.assertEqual((r.status_code, r.json().get("code")), (403, code), path)
        self.assertEqual(self.client.patch(url, {"description": "x"}, format="json").status_code,
                         200)
        self.proof(ago=0)
        self.assertEqual(self.client.post(f"{url}hosts/", hosts, format="json").status_code, 200)
        self.proof()
        # Taking it away sends nothing anywhere.
        r = self.client.post(f"{url}hosts/", {**hosts, "remove": True}, format="json")
        self.assertEqual(r.status_code, 200)


@override_settings(DISCOVERY_ENABLED=True)
class TokenTests(_Review):
    """Finding 3."""

    def _profile(self, **over):
        from discovery.models import InventoryProfile
        from integrations.models import IntegrationSettings

        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"discovery_enabled": True})
        p = InventoryProfile.objects.create(**{
            "tenant": self.tenant, "name": "n", "enabled": True, "authorisation": "Change 42",
            "authorised_by_name": "r", "authorised_at": timezone.now(), **over})
        p.sites.add(self.site)
        return p

    def _run(self, client, profile, **body):
        from discovery import runner
        from discovery.models import InventoryRun

        with mock.patch.object(runner, "enqueue"):
            r = client.post(f"/api/discovery/profiles/{profile.pk}/run/", body, format="json")
        if r.status_code == 202:
            runner.execute(str(InventoryRun.objects.latest("created_at").pk))
        return r

    def _rights(self):
        self.grant(self.ann, ["ipaddress", "sshhostkey"], ["view", "add", "change", "delete"])
        self.grant(self.ann, ["inventoryprofile", "devicecredential", "sharedcredential"],
                   ["view", "scan"])

    def test_a_token_without_the_switch_has_nothing_sent(self):
        self._rights()
        profile, token = self._profile(), self.token()

        def go(m):
            self.assertEqual(token.patch(f"/api/ips/{self.device.primary_ip_id}/", {
                "ip_address": "127.0.0.2"}, format="json").status_code, 200)
            row = SSHHostKey.objects.get()
            said = [self.upload(token, m), token.post(f"{KEYS}{row.pk}/accept-observed/"),
                    token.delete(f"{KEYS}{row.pk}/"),
                    token.post("/api/discovery/host-keys/accept/", {"ids": [str(row.pk)]},
                               format="json"),
                    self._run(token, profile, accept_new_host_keys=True)]
            for r in said:
                self.assertEqual((r.status_code, r.json()["code"]), (403, "token_no_secrets"))
            self.assertEqual(self._run(token, profile).status_code, 202)

        async def scene(m):
            await self.apart(go, m)
            return m.secrets

        self.assertEqual(self.run_(scene), [])
        from discovery.models import InventoryHostResult

        kim = self.person("kim")
        self.grant(kim, ["sshhostkey"], ["change"])
        h = InventoryHostResult.objects.get()
        self.assertEqual(h.status, "host_key_refused")
        self.assertIn("another address or port", h.message)
        self.grant(self.ann, ["device"], ["view"])
        r = self.client.get(f"/api/discovery/runs/{h.run_id}/hosts/").json()["results"][0]
        self.assertIn("kim", r["can_accept_key"])

    def test_first_use_is_for_a_machine_nobody_knows(self):
        """Not for one that moved, whoever presses Run now."""
        self._rights()
        profile = self._profile()

        async def scene(m):
            await self.apart(self.move)
            r = await self.apart(self._run, self.client, profile, accept_new_host_keys=True)
            return r.status_code, m.secrets

        self.assertEqual(self.run_(scene), (202, []))

    def test_first_use_asks_for_the_proof_and_counts_where_it_was_read(self):
        self._rights()
        profile = self._profile()

        async def scene(m):
            await self.apart(self.proof)
            no = await self.apart(self._run, self.client, profile, accept_new_host_keys=True)
            await self.apart(self.proof, ago=0)
            await self.apart(self._run, self.client, profile, accept_new_host_keys=True)
            return no.json()["code"], m.port

        code, port = self.run_(scene, accept=False)
        self.assertEqual(code, "proof_required")
        a = HostKeyAcceptance.objects.get()
        self.assertEqual((a.address, a.port, a.accepted_by), ("127.0.0.1", port, self.ann))

    def test_a_schedule_takes_scan_to_set_up(self):
        """Editing a profile is not running it: a schedule would do it for you."""
        self.grant(self.ann, ["inventoryprofile", "site"], ["view", "add", "change"])
        profile = self._profile(authorisation="", authorised_at=None, interval_hours=1)
        url = f"/api/discovery/profiles/{profile.pk}/"
        r = self.client.patch(url, {"authorisation": "me"}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        authorised = self._profile(name="b", enabled=False, interval_hours=1)
        url2 = f"/api/discovery/profiles/{authorised.pk}/"
        self.assertEqual(self.client.patch(url2, {"enabled": True}, format="json").status_code, 403)
        r = self.client.post("/api/discovery/profiles/bulk-update/", {
            "ids": [str(authorised.pk)], "fields": {"enabled": True}}, format="json")
        authorised.refresh_from_db()
        self.assertFalse(authorised.enabled, r.content)
        manual = self._profile(name="c", interval_hours=0)
        r = self.client.patch(f"/api/discovery/profiles/{manual.pk}/", {"interval_hours": 1},
                              format="json")
        self.assertEqual(r.status_code, 403)
        # The rest of a profile stays theirs to edit, and to stop.
        self.assertEqual(self.client.patch(url, {"description": "x"}, format="json").status_code,
                         200)
        self.grant(self.ann, ["inventoryprofile"], ["scan"])
        self.assertEqual(self.client.patch(url, {"authorisation": "me"}, format="json").status_code,
                         200)

    def test_a_certificate_request_key_follows_the_switch(self):
        """Finding 8."""
        from .models import CertificateRequest

        self.grant(self.ann, ["certificaterequest"], ["view", "change"])
        req = CertificateRequest.objects.create(
            tenant=self.tenant, common_name="www", csr_pem="x")
        url = f"/api/monitoring/certificate-requests/{req.pk}/private-key/"
        with mock.patch("monitoring.csr.get_private_key", return_value="KEY"):
            r = self.token().get(url)
            self.assertEqual((r.status_code, r.json()["code"]), (403, "token_no_secrets"))
            r = self.token(reads_secrets=True).get(url)
            self.assertEqual((r.status_code, r.json()), (200, {"private_key": "KEY"}))
        entry = ChangeLogEntry.objects.filter(action="reveal").latest("timestamp")
        self.assertIn("token", entry.changes)
        from auth_api.token_api import may_reveal_something

        self.assertTrue(may_reveal_something(self.ann, self.tenant))


class GrantTests(_Review):
    """Findings 5 and 10."""

    def test_two_grants_do_not_add_up(self):
        self.shared(name="A")
        b = self.shared(name="B")
        away = Site.objects.create(tenant=self.tenant, name="Away")
        far = Device.objects.create(tenant=self.tenant, name="far", site=away)
        for name, site in (("A", self.site), ("B", away)):
            g = self.grant(self.ann, ["sharedcredential"], ["use"], sites=[site])
            g.constraints = {"name": name}
            g.save()
        self.assertEqual(terminal_login.shared_for(self.ann, self.tenant, far), [b])

    def test_user_names_are_for_who_may_view_logins(self):
        self.shared()
        self.grant(self.ann, ["sharedcredential"], ["use"])
        url = f"/api/monitoring/terminal-logins/?device={self.device.pk}"
        names = lambda: {o["username"] for o in  # noqa: E731
                         self.client.get(url).json()["logins"]}
        self.assertEqual(names(), {""})
        self.grant(self.ann, ["devicecredential", "sharedcredential"], ["view"])
        self.assertEqual(names(), {"ops", self.cred.username})


class DirectoryTests(_Review):
    """Finding 11 and decision 8."""

    URL = "/api/personal-logins/locks/preview/"

    def setUp(self):
        super().setUp()
        self.ts, _ = TenantSettings.objects.get_or_create(tenant=self.tenant)
        self.ts.ldap_server_uri, self.ts.ldap_start_tls = "ldap://real.example", True
        self.ts.save()
        UserProfile.objects.filter(user=self.ann).update(
            auth_source="ldap", ldap_source_tenant=self.tenant)
        self.me = self.personal()

    def _locked(self, **values):
        moved = own.people_locked_by("tenant", self.ts, values)
        for field, value in values.items():
            setattr(self.ts, field, value)
        self.ts.save()
        self.me.refresh_from_db()
        self.assertEqual(moved, int(self.me.locked_at is not None), "the page would say so")
        return self.me.locked_at is not None

    def test_plain_text_where_it_was_encrypted(self):
        self.assertTrue(self._locked(ldap_start_tls=False))

    def test_no_certificate_check_where_there_was_one(self):
        self.assertTrue(self._locked(ldap_ignore_cert=True))

    def test_another_address(self):
        self.assertTrue(self._locked(ldap_server_uri="ldap://evil.example"))

    def test_stricter_locks_nothing(self):
        TenantSettings.objects.filter(pk=self.ts.pk).update(
            ldap_start_tls=False, ldap_ignore_cert=True)
        self.ts.refresh_from_db()
        self.assertFalse(self._locked(ldap_start_tls=True, ldap_ignore_cert=False))

    def test_the_number_is_for_administrators(self):
        body = {"source": "tenant", "values": {"ldap_start_tls": False}}
        self.assertEqual(self.client.post(self.URL, body, format="json").status_code, 403)
        with mock.patch("auth_api.permissions.can_manage_admin", return_value=True):
            r = self.client.post(self.URL, body, format="json")
        self.assertEqual((r.status_code, r.json()), (200, {"people": 1}))
        r = self.client.post(self.URL, {**body, "source": "deployment"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.me.refresh_from_db()
        self.assertIsNone(self.me.locked_at)


class CheckTests(_Review):
    """SSH checks sign in with nobody watching."""

    def _check(self):
        t = CheckTemplate.objects.create(
            tenant=self.tenant, name="shell", kind="ssh", params={"port": self.port},
            secret_params={"username": "u", "password": MARK})
        rc = ResolvedCheck(template=t, assignment=None, source="direct")
        host_key_trust.for_check(rc, IPAddress.objects.get(pk=self.device.primary_ip_id))
        return rc

    def _ran(self, m, rc, address):
        return SshChecker().run(address, rc.run_params, rc.secret_params, 5000)

    def _scene(self, move):
        async def scene(m):
            self.port = m.port
            if move:
                await self.apart(self.move)
            rc = await self.apart(self._check)
            address = "127.0.0.2" if move else "127.0.0.1"
            return await self._ran(m, rc, address), rc.secret_params, m.secrets
        return scene

    def setUp(self):
        super().setUp()
        IPAddress.objects.filter(pk=self.device.primary_ip_id).update(assigned_device=self.device)

    def test_signs_in_where_the_key_is_accepted(self):
        out, _secret, secrets = self.run_(self._scene(False))
        self.assertEqual((out.status, secrets), ("up", [MARK]))

    def test_and_nowhere_else(self):
        out, secret, secrets = self.run_(self._scene(True))
        self.assertEqual((out.status, secret, secrets), ("degraded", {}, []))
        self.assertIn("nobody accepted this SSH host key", out.detail["error"])
        # The key it showed is there to be looked at and accepted.
        self.assertTrue(out.detail["host_key"]["fingerprint"].startswith("SHA256:"))


class CheckerTests(SimpleTestCase):
    def test_another_key_gets_no_password(self):
        async def go():
            async with Machine() as m:
                other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
                out = await SshChecker().run(
                    "127.0.0.1", {"port": m.port, "host_keys": [other]},
                    {"username": "u", "password": MARK}, 5000)
                return out, m.secrets

        out, secrets = asyncio.run(go())
        self.assertEqual((out.status, secrets), ("degraded", []))
        self.assertIn("isn't the SSH host key", out.detail["error"])


class UpgradeTests(_Review):
    """What was accepted before is bound to where the machine is now."""

    def test_accepted_keys_are_bound_and_the_others_serve_checks_only(self):
        from importlib import import_module

        from django.apps import apps

        bind = import_module(
            "monitoring.migrations.0131_host_key_acceptance").bind_accepted_keys
        IPAddress.objects.filter(pk=self.device.primary_ip_id).update(assigned_device=self.device)
        DeviceCredential.objects.filter(pk=self.cred.pk).update(port=2222)
        key = SSHHostKey.objects.create(
            tenant=self.tenant, device=self.device, key_type="ssh-ed25519", public_key="AAAA",
            fingerprint_sha256="SHA256:a", uploaded=True)
        bind(apps, None)
        self.assertEqual({(a.address, a.port, a.checks_only) for a in key.acceptances.all()},
                         {("127.0.0.1", 22, False), ("127.0.0.1", 2222, False)})
        HostKeyAcceptance.objects.all().delete()
        SSHHostKey.objects.update(uploaded=False, observed=True, last_seen=timezone.now())
        from .models import CheckState

        t = CheckTemplate.objects.create(tenant=self.tenant, name="shell", kind="ssh",
                                         secret_params={"password": "x"})
        CheckState.objects.create(tenant=self.tenant, template=t,
                                  target_ip_id=self.device.primary_ip_id)
        bind(apps, None)
        self.assertEqual({(a.address, a.port, a.checks_only) for a in key.acceptances.all()},
                         {("127.0.0.1", 22, True)})
        # Which no stored login follows.
        self.assertEqual(host_key_trust.accepted_at(self.tenant, [self.device.pk]), {})
