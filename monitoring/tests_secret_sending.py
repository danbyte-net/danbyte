"""Who says where a kept secret goes (core.secret_routes): the ways a second
review found (December 2026), each tried as the thief, the token and the
colleague it is about."""
from __future__ import annotations

import asyncio
import json
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import Cluster, ClusterType, Device, IPAddress, VirtualMachine
from auth_api.models import (
    ApiToken,
    IdentityProvider,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from auth_api.proof_testing import proved
from core.models import DeploymentSettings
from discovery import tests_outposts as outposts
from prtg.tests import test_registration as prtg_tests

from . import host_key_trust
from .models import (
    CheckState,
    CheckTemplate,
    DeviceCredential,
    HostKeyAcceptance,
    MonitoringEngine,
    MonitoringSettings,
    SnmpProfile,
    SSHHostKey,
    StoredSecret,
)
from .resolver import ResolvedCheck
from .tests_login_review import TokenTests as _Tokens
from .tests_login_review import _Review
from .tests_ssh_fake import PASSWORD
from .tests_terminal_login import MARK, Machine

KEYS = "/api/monitoring/ssh-host-keys/"


def token_of(user, tenant, **over):
    key = generate_api_key()
    ApiToken.objects.create(user=user, tenant=tenant, name="ci", key_hash=hash_api_key(key),
                            prefix=key[:11], **over)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
    return client


class ExternalLoginTests(_Review):
    """What was typed counts only where it becomes the secret."""

    def setUp(self):
        super().setUp()
        StoredSecret.objects.update_or_create(
            tenant=self.tenant, ref="team/sw1", defaults={"value": {"password": PASSWORD}})
        DeviceCredential.objects.filter(pk=self.cred.pk).update(
            secret_managed=False, secret_path="team/sw1", secret_provider="local")
        self.mine = Device.objects.create(tenant=self.tenant, name="mine", site=self.site)
        self.grant(self.ann, ["devicecredential", "sharedcredential", "sshhostkey"],
                   ["view", "add", "change"])
        self.url = f"/api/monitoring/device-credentials/{self.cred.pk}/"
        self.proof()

    def test_junk_does_not_move_it(self):
        for client, code in ((self.client, "proof_required"), (self.token(), "token_no_secrets")):
            for field in ("password", "private_key", "passphrase"):
                r = client.patch(self.url, {"device": str(self.mine.pk), field: "junk"},
                                 format="json")
                self.assertEqual((r.status_code, r.json()["code"]), (403, code), field)
        self.cred.refresh_from_db()
        self.assertEqual(self.cred.device_id, self.device.pk)

    def test_nor_widens_a_shared_one(self):
        row = self.shared(all_hosts=False, secret_managed=False)
        type(row).objects.filter(pk=row.pk).update(secret_managed=False, secret_path="team/sw1")
        r = self.client.patch(f"/api/monitoring/shared-credentials/{row.pk}/",
                              {"all_hosts": True, "password": "junk"}, format="json")
        self.assertEqual((r.status_code, r.json()["code"]), (403, "proof_required"))

    def test_pointing_a_new_one_at_a_path_asks_too(self):
        User.objects.filter(pk=self.ann.pk).update(is_superuser=True)
        body = {"device": str(self.mine.pk), "name": "x", "kind": "ssh_password",
                "username": "u", "secret_managed": False, "secret_provider": "local",
                "secret_path": "team/sw1", "password": "junk"}
        r = self.client.post("/api/monitoring/device-credentials/", body, format="json")
        self.assertEqual((r.status_code, r.json().get("code")), (403, "proof_required"))

    def test_the_whole_way_with_a_copied_cookie(self):
        """No shared login in the tenant, so no other step asks."""
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=self.device.primary_ip.prefix,
                                      ip_address="127.0.0.2")
        Device.objects.filter(pk=self.mine.pk).update(primary_ip=ip)

        async def scene(m):
            def go():
                self.upload(self.client, m, self.mine)
                host_key_trust.accept(SSHHostKey.objects.get(device=self.mine), ports=[m.port])
                self.client.patch(self.url, {"device": str(self.mine.pk), "password": "junk"},
                                  format="json")
            await self.apart(go)
            await self.answer(f"device:{self.cred.pk}", device=self.mine)
            return m.secrets

        self.assertEqual(self.run_(scene, machine=Machine(password=PASSWORD), accept=False), [])


class FirstKeyTests(_Review):
    def test_a_machine_of_ones_own_gets_no_shared_login(self):
        """*add* rights, their own password for the proof, no *reveal*."""
        shared = self.shared()
        self.grant(self.ann, ["sharedcredential"], ["use"])
        self.grant(self.ann, ["device", "ipaddress", "sshhostkey"], ["view", "add"])
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=self.device.primary_ip.prefix,
                                      ip_address="127.0.0.2")
        mine = Device.objects.create(tenant=self.tenant, name="mine", site=self.site,
                                     primary_ip=ip)

        async def scene(m):
            r = await self.apart(self.upload, self.client, m, mine)
            await self.answer(f"shared:{shared.pk}", device=mine)
            return r.status_code, m.secrets

        self.assertEqual(self.run_(scene, accept=False), (403, []))

    def test_add_is_for_machines_nothing_signs_in_to(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "add"])
        self.cred.delete()

        async def scene(m):
            return (await self.apart(self.upload, self.client, m)).status_code

        self.assertEqual(self.run_(scene, accept=False), 201)


@override_settings(DISCOVERY_ENABLED=True)
class ChosenLoginTests(_Review):
    """A discovery profile with a login of its own."""

    _profile, _run = _Tokens._profile, _Tokens._run

    def setUp(self):
        super().setUp()
        self.cred.delete()
        self.login = self.shared(all_hosts=False)
        self.grant(self.ann, ["inventoryprofile", "devicecredential", "site"],
                   ["view", "add", "change", "scan"])
        self.grant(self.ann, ["sharedcredential"], ["view"])

    def _pick(self, client, profile, **body):
        return client.patch(f"/api/discovery/profiles/{profile.pk}/", {
            "shared_credential_id": str(self.login.pk), "authorisation": "me", **body},
            format="json")

    def test_choosing_it_and_changing_the_hosts_ask(self):
        p = self._profile()
        self.proof()
        self.assertEqual(self._pick(self.client, p).json()["code"], "proof_required")
        self.assertEqual(self._pick(self.token(), p).json()["code"], "token_no_secrets")
        r = self.token().post("/api/discovery/profiles/", {
            "name": "new", "shared_credential_id": str(self.login.pk),
            "site_ids": [str(self.site.pk)]}, format="json")
        self.assertEqual(r.json()["code"], "token_no_secrets")
        self.proof(ago=0)
        self.assertEqual(self._pick(self.client, p).status_code, 200)
        self.proof()
        r = self.client.patch(f"/api/discovery/profiles/{p.pk}/", {"site_ids": []}, format="json")
        self.assertEqual(r.json()["code"], "proof_required")
        r = self.client.patch(f"/api/discovery/profiles/{p.pk}/", {"description": "x"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def _sent(self, client):
        p = self._profile()

        async def scene(m):
            def go():
                r = self._pick(client, p)
                self.assertEqual(r.status_code, 200, r.content)
                # Its key, for the port the profile's login uses now.
                host_key_trust.accept(SSHHostKey.objects.get(), ports=[m.port])
                self._run(client, p)
            await self.apart(go)
            return m.secrets

        return self.run_(scene)

    def test_it_stays_in_its_scope(self):
        self.assertEqual(self._sent(self.client), [])
        from discovery.models import InventoryHostResult

        self.assertIn("doesn't cover it", InventoryHostResult.objects.get().message)

    def test_unless_who_chose_it_may_widen_that(self):
        self.grant(self.ann, ["sharedcredential"], ["change"])
        self.assertEqual(self._sent(self.client), [MARK])

    def test_a_profile_from_before_goes_on(self):
        p = self._profile(shared_credential=self.login)
        import_module("discovery.migrations.0012_login_beyond_scope").keep_as_it_was(apps, None)
        p.refresh_from_db()
        self.assertTrue(p.login_beyond_scope)


class CheckKeyTests(_Review):
    """SSH checks at a virtual machine, and at an address of no machine."""

    def _state(self, port, **detail):
        t = CheckTemplate.objects.create(
            tenant=self.tenant, name="shell", kind="ssh", params={"port": port},
            secret_params={"username": "u", "password": MARK})
        return CheckState.objects.create(tenant=self.tenant, template=t, status="up",
                                         target_ip_id=self.device.primary_ip_id,
                                         last_detail=detail)

    def _vm(self):
        cluster = Cluster.objects.create(tenant=self.tenant, name="c", type=ClusterType.objects
                                         .create(tenant=self.tenant, name="ct", slug="ct"))
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="v", cluster=cluster)
        IPAddress.objects.filter(pk=self.device.primary_ip_id).update(assigned_vm=vm)
        return vm

    def _keep(self):
        import_module(
            "monitoring.migrations.0133_keep_checks_signing_in").keep_checks_signing_in(apps, None)

    def _secret(self, state):
        rc = ResolvedCheck(template=state.template, assignment=None, source="direct")
        host_key_trust.for_check(rc, IPAddress.objects.get(pk=state.target_ip_id))
        return rc.secret_params.get("password")

    SHOWN = {"host_key": {"key_type": "ssh-ed25519", "public_key": "AAAA",
                          "fingerprint": "SHA256:shown"}}

    def test_the_upgrade_keeps_the_key_noted_for_a_virtual_machine(self):
        vm = self._vm()
        SSHHostKey.objects.create(
            tenant=self.tenant, virtual_machine=vm, key_type="ssh-ed25519", public_key="AAAA",
            fingerprint_sha256="SHA256:a", observed=True, last_seen=timezone.now())
        state = self._state(22)
        self.assertIsNone(self._secret(state))
        self._keep()
        self.assertEqual(self._secret(state), MARK)
        self.assertEqual(HostKeyAcceptance.objects.get().checks_only, True)

    def test_and_the_one_the_check_wrote_down_itself(self):
        state = self._state(2222, **self.SHOWN)
        self._keep()
        key = SSHHostKey.objects.get()
        self.assertEqual((key.ip_address_id, key.uploaded), (state.target_ip_id, False))
        self.assertEqual(self._secret(state), MARK)
        self._keep()  # again changes nothing
        self.assertEqual(HostKeyAcceptance.objects.count(), 1)

    def test_the_others_are_counted_and_listed(self):
        from core.upgrade_notes import NOTES

        note = next(n for n in NOTES if n.id == "0.22.0-ssh-checks")
        self.assertTrue(note.check())
        state = self._state(22)
        self.assertFalse(note.check())
        self.assertIn("1 check does not sign in", note.says())
        self.assertIn("sign_in=waiting", note.as_dict()["page"])
        self.grant(self.ann, ["ipaddress"], ["view"])
        got = self.client.get("/api/monitoring/checks/?sign_in=waiting").json()
        self.assertEqual([r["id"] for r in got["results"]], [str(state.pk)])
        CheckTemplate.objects.update(secret_params={})
        self.assertTrue(note.check())

    def test_a_key_can_be_accepted_for_an_address_of_no_machine(self):
        """Same rule: *change* and the proof, and only at that address."""
        self.grant(self.ann, ["ipaddress", "sshhostkey"], ["view", "add"])

        async def scene(m):
            state = await self.apart(self._state, m.port)
            body = {"ip_address": str(state.target_ip_id), "public_key_line":
                    f"{m.key_type} {m.key}"}
            post = lambda: self.client.post(KEYS, body, format="json")  # noqa: E731
            no_right = await self.apart(post)
            await self.apart(self.grant, self.ann, ["sshhostkey"], ["change"])
            await self.apart(self.proof)
            no_proof = await self.apart(post)
            await self.apart(self.proof, ago=0)
            yes = await self.apart(post)
            before = await self.apart(self._secret, state)
            await self.apart(self.move)
            return (no_right.status_code, no_proof.json().get("code"), yes.json(), before,
                    await self.apart(self._secret, state), str(m.port))

        no_right, no_proof, yes, before, after, port = self.run_(scene, accept=False)
        self.assertEqual((no_right, no_proof), (403, "proof_required"))
        self.assertTrue(yes["accepted_here"])
        self.assertIn(f"127.0.0.1 port {port}", yes["accepted_for"])
        self.assertEqual((before, after), (MARK, None))

    def test_the_key_of_a_machine_goes_on_the_machine(self):
        self.grant(self.ann, ["ipaddress", "sshhostkey"], ["view", "add", "change"])
        self._vm()
        r = self.client.post(KEYS, {"ip_address": str(self.device.primary_ip_id),
                                    "public_key_line": "ssh-ed25519 AAAA"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_what_such_a_check_sees_is_there_to_accept(self):
        from .models import CheckResult
        from .ssh_host_keys import record_ssh_results

        state = self._state(22)
        rows = [CheckResult(tenant=self.tenant, target_ip=state.target_ip, kind="ssh",
                            template=state.template, status="degraded", detail=self.SHOWN)]
        record_ssh_results(rows)
        self.assertEqual(SSHHostKey.objects.get().ip_address_id, state.target_ip_id)
        SSHHostKey.objects.all().delete()
        CheckTemplate.objects.update(secret_params={})
        rows[0].template.refresh_from_db()
        record_ssh_results(rows)
        self.assertFalse(SSHHostKey.objects.exists())


class PrtgTests(prtg_tests._Plan):
    """Sending what Danbyte keeps to PRTG is as good as reading it."""

    def setUp(self):
        super().setUp()
        DeploymentSettings.objects.update_or_create(
            pk=DeploymentSettings.load().pk, defaults={"secrets_provider": "local"})
        self.dev = self.device("win1", "10.0.0.7")
        self.login = DeviceCredential.objects.create(
            tenant=self.tenant, device=self.dev, name="svc", kind="windows_login",
            username="LAB\\svc")
        self.login.store_managed_secret({"password": MARK})
        self.login.save()
        prtg_tests.policy(self.conn, "all", self.ping)
        type(self.conn).objects.filter(pk=self.conn.pk).update(
            url="https://prtg.corp.example", api_v2_url="", credentials={"api_key": "real"},
            send_credentials=True)
        self.conn.refresh_from_db()
        self.url = f"/api/prtg/connections/{self.conn.pk}/"

    def who(self, *actions, proof=True):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(
            name=user.username, object_types=["*"], actions=["view", "add", "change", *actions])
        grant.users.add(user)
        grant.tenants.add(self.tenant)
        client = APIClient()
        client.force_login(user)
        session = client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()
        if proof:
            proved(client)
        client.user = user
        return client

    HERE = {"url": "https://mine.example", "api_key": "mine"}

    def patch(self, client, **body):
        r = client.patch(self.url, body, format="json")
        self.conn.refresh_from_db()
        return r

    def test_an_operator_who_repoints_it_stops_the_sending(self):
        op = self.who()
        for body in (self.HERE, {"api_key": "other"}, {"verify_tls": False, "api_key": "z"}):
            type(self.conn).objects.update(logins_held=False, verify_tls=True)
            self.conn.refresh_from_db()
            self.assertEqual(self.patch(op, **body).status_code, 200)
            self.assertTrue(self.conn.logins_held, body)
        r = self.patch(op, logins_held=False)
        self.assertEqual((r.status_code, r.json()["code"]), (403, "reveal_required"))
        # What isn't about where it goes changes nothing.
        type(self.conn).objects.update(logins_held=False)
        self.conn.refresh_from_db()
        self.patch(op, name="PRTG 2")
        self.assertFalse(self.conn.logins_held)

    def test_turning_it_on_and_placing_a_login_take_reveal(self):
        type(self.conn).objects.update(send_credentials=False)
        op = self.who()
        self.assertEqual(self.patch(op, send_credentials=True).json()["code"], "reveal_required")
        r = op.post("/api/prtg/connections/", {**self.HERE, "name": "x", "send_credentials": True},
                    format="json")
        self.assertEqual(r.json()["code"], "reveal_required")
        place = {"windowsconnection": {"mode": "device"}}
        r = op.patch(f"/api/prtg/profiles/{self.ping.pk}/",
                     {"credential_placement": place}, format="json")
        self.assertEqual((r.status_code, r.json().get("code")), (403, "reveal_required"), r.content)

    def test_who_may_reveal_proves_it_and_it_goes_on(self):
        boss = self.who("reveal", proof=False)
        self.assertEqual(self.patch(boss, **self.HERE).json()["code"], "proof_required")
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.url, "https://prtg.corp.example")
        proved(boss)
        self.assertEqual(self.patch(boss, **self.HERE).status_code, 200)
        self.assertFalse(self.conn.logins_held)
        type(self.conn).objects.update(logins_held=True)
        self.assertEqual(self.patch(boss, logins_held=False).status_code, 200)
        self.assertFalse(self.conn.logins_held)

    def test_a_token_needs_the_switch(self):
        boss = self.who("reveal").user
        self.patch(token_of(boss, self.tenant), **self.HERE)
        self.assertTrue(self.conn.logins_held)
        r = self.patch(token_of(boss, self.tenant), logins_held=False)
        self.assertEqual(r.json()["code"], "token_no_secrets")
        r = self.patch(token_of(boss, self.tenant, reads_secrets=True), logins_held=False)
        self.assertEqual(r.status_code, 200, r.content)

    def test_reveal_on_one_site_is_not_reveal_on_all(self):
        boss = self.who("reveal")
        ObjectPermission.objects.get(users=boss.user).sites.add(
            type(self.dev.site or prtg_tests.Site(tenant=self.tenant))._default_manager.create(
                tenant=self.tenant, name="Elsewhere"))
        self.patch(boss, **self.HERE)
        self.assertTrue(self.conn.logins_held or self.conn.url != self.HERE["url"])

    def test_nothing_arrives_while_it_waits(self):
        from prtg.client_v2 import PrtgV2Client

        op = self.who()
        self.patch(op, url=self.fake.url, api_v2_url=self.fake.v2_url, api_key=self.fake.api_key)
        fast = lambda conn, **k: PrtgV2Client(  # noqa: E731
            conn.v2_base, conn.api_key, write_gap=0, poll_seconds=0, parent_wait_seconds=2)
        with mock.patch("prtg.client_v2.PrtgV2Client.for_connection", side_effect=fast), \
                mock.patch("prtg.client.PAGE_GAP_SECONDS", 0):
            op.post(f"{self.url}check-writes/")
            r = op.post("/api/prtg/changes/apply-object/", {"device": str(self.dev.pk)},
                        format="json")
        self.assertLess(r.status_code, 500, r.content)
        self.assertTrue(self.fake.v2_calls, "it did talk to that server")
        self.assertNotIn(MARK, json.dumps(self.fake.v2_calls, default=str)
                         + json.dumps(self.fake.device_settings, default=str))


class ZabbixTests(TestCase):
    def setUp(self):
        from core.models import Organization, Tenant
        from integrations.models import IntegrationSettings
        from zabbix.models import ZabbixConnection

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"zabbix_enabled": True})
        SnmpProfile.objects.create(tenant=self.tenant, name="ro", slug="ro", version="v2c",
                                   secret_params={"community": MARK})
        self.conn = ZabbixConnection.objects.create(
            tenant=self.tenant, name="z", url="https://zabbix.corp.example",
            credentials={"token": "real"}, send_snmp_credentials=True)
        self.url = f"/api/zabbix/connections/{self.conn.pk}/"

    who = PrtgTests.who
    patch = PrtgTests.patch

    def test_the_same_rule(self):
        from zabbix.provision import sends_logins

        op, boss = self.who(), self.who("reveal")
        self.assertEqual(self.patch(op, url="https://mine.example", token="t").status_code, 200)
        self.assertTrue(self.conn.logins_held)
        self.assertFalse(sends_logins(self.conn))
        self.assertEqual(self.patch(op, logins_held=False).json()["code"], "reveal_required")
        self.assertEqual(self.patch(token_of(boss.user, self.tenant), logins_held=False)
                         .json()["code"], "token_no_secrets")
        self.assertEqual(self.patch(boss, logins_held=False).status_code, 200)
        self.assertTrue(sends_logins(self.conn))
        type(self.conn).objects.update(send_snmp_credentials=False)
        r = self.patch(op, send_snmp_credentials=True)
        self.assertEqual(r.json()["code"], "reveal_required")


@override_settings(DISCOVERY_ENABLED=True)
class OutpostTests(outposts.AuthMixin, APITestCase, outposts.OutpostBase):
    """An Outpost is handed the logins of what it is put in front of."""

    def setUp(self):
        super().setUp()
        self.token = token_of(self.su, self.tenant)
        self.thief = APIClient()
        self.thief.force_login(self.su)
        session = self.thief.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()
        self.host("a", "10.0.0.1", site=self.site)
        self.remote = MonitoringEngine.objects.create(
            tenant=self.tenant, name="far", slug="far", kind="remote")

    def refused(self, method, url, body, both=True):
        for client, code in ((self.token, "token_no_secrets"), (self.thief, "proof_required")):
            r = getattr(client, method)(url, body, format="json")
            self.assertEqual((r.status_code, r.json().get("code")), (403, code), (url, r.content))

    def allowed(self, method, url, body):
        proved(self.thief)
        r = getattr(self.thief, method)(url, body, format="json")
        self.assertLess(r.status_code, 300, r.content)
        proved(self.thief, ago=1000)

    def test_a_new_enrolment(self):
        url = f"/api/monitoring/engines/{self.remote.pk}/enroll/"
        self.refused("post", url, {})
        self.allowed("post", url, {})

    def test_where_one_over_ssh_is(self):
        self.refused("patch", f"/api/monitoring/engines/{self.remote.pk}/",
                     {"transport": "ssh", "ssh_host": "10.9.9.9"})
        r = self.token.patch(f"/api/monitoring/engines/{self.remote.pk}/", {"name": "x"},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_what_is_put_behind_one(self):
        for scope, pk in (("site", self.site.pk),):
            url = f"/api/monitoring/engine-binding/{scope}/{pk}/"
            self.refused("put", url, {"engine_id": str(self.remote.pk)})
            self.allowed("put", url, {"engine_id": str(self.remote.pk)})
            # Once more the same is no change; nor is a word about anything else.
            r = self.token.put(url, {"engine_id": str(self.remote.pk)}, format="json")
            self.assertEqual(r.status_code, 200)
            self.refused("put", url, {"engine_id": None})
        self.refused("patch", "/api/monitoring/settings/",
                     {"default_engine": str(self.remote.pk)})
        self.assertIsNone(MonitoringSettings.for_tenant(self.tenant).default_engine_id)

    def test_a_discovery_profile(self):
        p = self.profile()
        p.sites.add(self.site)
        self.refused("patch", f"/api/discovery/profiles/{p.pk}/", {
            "runs_on": "outpost", "outpost_id": str(self.remote.pk), "authorisation": "x"})

    def test_what_they_run(self):
        self.refused("post", "/api/monitoring/outpost-releases/",
                     {"version": "9", "source": "git", "git_url": "https://x.example/r"})

    def test_with_nothing_kept_it_asks_nothing(self):
        DeviceCredential.objects.all().delete()
        r = self.token.post(f"/api/monitoring/engines/{self.remote.pk}/enroll/")
        self.assertEqual(r.status_code, 200)

    def test_another_secret_store(self):
        """It is given every login kept from then on."""
        DeploymentSettings.objects.update_or_create(
            pk=DeploymentSettings.load().pk, defaults={"secrets_provider": "local"})
        self.refused("put", "/api/deployment/email/", {
            "secrets_provider": "vault", "vault_addr": "https://mine.example",
            "vault_token": "t"})


class UpgradeCardTests(TestCase):
    def test_auth_time_is_named_where_somebody_needs_it(self):
        from core.upgrade_notes import NOTES

        note = next(n for n in NOTES if n.id == "0.22.0-auth-time")
        self.assertTrue(note.check())
        idp = IdentityProvider.objects.create(name="Entra", slug="entra", protocol="oidc",
                                              enabled=True, oidc_issuer="https://i.example")
        user = User.objects.create_user("sso")
        UserProfile.objects.create(user=user, auth_source="sso", sso_provider=idp)
        self.assertFalse(note.check())
        self.assertIn("1 person signs in that way", note.says())
