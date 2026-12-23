"""A login of one's own picked for one machine: which is offered first, who is
told of it, and what it never does."""
from __future__ import annotations

import json

from django.db import IntegrityError, transaction

from api.models import (
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    DeviceType,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
    VirtualMachine,
)
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, ObjectPermission, generate_api_key, hash_api_key
from auth_api.proof_testing import proved
from core.models import Tag, Tenant

from .models import (
    DeviceCredential,
    LoginChoice,
    LoginPick,
    PersonalLogin,
    SharedCredential,
    TrustedHost,
)
from .tests_personal_logins import URL, _Base, settings

HERE = "/api/me/logins/here/"


class _Picks(_Base):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(tenant=self.tenant, name="HQ")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ips = [IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address=f"10.0.0.{n}")
               for n in (1, 2, 3)]
        self.sw1, self.sw2 = (Device.objects.create(
            tenant=self.tenant, name=f"sw{n}", site=self.site, role=self.role,
            primary_ip=ips[n - 1]) for n in (1, 2))
        kind = ClusterType.objects.create(tenant=self.tenant, name="KVM", slug="kvm")
        cluster = Cluster.objects.create(tenant=self.tenant, name="C", type=kind)
        self.vm = VirtualMachine.objects.create(tenant=self.tenant, name="web1", cluster=cluster,
                                                primary_ip=ips[2])
        self.may(self.user)
        self.login = self.save_one()

    def may(self, user, actions=("view", "connect"), types=("device", "virtualmachine"), **limit):
        p = ObjectPermission.objects.create(
            name=f"{user} {types} {actions}", object_types=list(types), actions=list(actions),
            **limit)
        p.users.add(user)
        p.tenants.add(self.tenant)
        return p

    def at(self, host):
        return f"{HERE}?{'device' if isinstance(host, Device) else 'virtual_machine'}={host.pk}"

    def here(self, host=None, client=None):
        r = (client or self.client).get(self.at(host or self.sw1))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def pick(self, login=None, host=None, client=None):
        return (client or self.client).put(
            self.at(host or self.sw1), {"login": str((login or self.login).pk)}, format="json")


class PickTests(_Picks):
    def test_pick_change_and_take_away(self):
        for host in (self.sw1, self.vm):
            with self.subTest(host=host.name):
                r = self.pick(host=host)
                self.assertEqual(r.status_code, 200, r.content)
                me = f"personal:{self.login.pk}"
                self.assertEqual((r.json()["best"], r.json()["why"]), (me, "picked"))
                # Connect's own list says the same.
                param = self.at(host).partition("?")[2]
                self.assertEqual(self.client.get(
                    f"/api/monitoring/terminal-logins/?{param}").json()["best"], me)
                other = self.save_one(name=f"key {host.name}")
                self.assertEqual(self.pick(other, host).json()["best"], f"personal:{other.pk}")
                self.assertEqual(LoginPick.objects.filter(owner=self.user).count(), 1)
                self.assertEqual(self.client.delete(self.at(host)).json()["why"], "")
                other.delete()
        self.assertFalse(LoginPick.objects.exists())

    def test_the_narrowest_comes_first(self):
        tag = Tag.objects.create(tenant=self.tenant, name="edge", slug="edge")
        self.sw1.tags.add(tag)
        by = {n: self.save_one(name=n) for n in (
            "a-site", "b-role", "c-type", "c-tag", "d-picked")}
        kind = DeviceType.objects.create(tenant=self.tenant, name="C9300")
        Device.objects.filter(pk=self.sw1.pk).update(device_type=kind)
        by["a-site"].default_sites.add(self.site)
        for name, rule, add in (
                ("a-site", "site", lambda: None),
                ("b-role", "role", lambda: by["b-role"].default_roles.add(self.role)),
                ("c-type", "device_type",
                 lambda: by["c-type"].default_device_types.add(kind)),
                ("c-tag", "tag", lambda: by["c-tag"].default_tags.add(tag)),
                ("d-picked", "picked", lambda: self.pick(by["d-picked"]))):
            add()
            got = self.here()
            self.assertEqual((got["best"], got["why"]), (f"personal:{by[name].pk}", rule))
        # What was used last goes before a rule, not before a pick.
        LoginChoice.objects.create(owner=self.user, device=self.sw1,
                                   choice=f"personal:{self.login.pk}")
        self.assertEqual(self.here()["why"], "picked")
        self.client.delete(self.at(self.sw1))
        self.assertEqual(self.here()["why"], "last")
        # A pick that can't be used is passed over.
        self.pick(by["d-picked"])
        PersonalLogin.objects.filter(pk=by["d-picked"].pk).update(secret_ref="")
        self.assertEqual(self.here()["why"], "last")

    def test_in_the_form(self):
        self.may(self.user, ("view",), ("tag",))
        tag = Tag.objects.create(tenant=self.tenant, name="edge", slug="edge")
        login = self.save_one(name="b", default_device_ids=[str(self.sw1.pk), str(self.sw2.pk)],
                              default_virtual_machine_ids=[str(self.vm.pk)],
                              default_tag_ids=[tag.pk])
        row = next(x for x in self.client.get(URL).json()["logins"] if x["name"] == "b")
        self.assertEqual([[o["name"] for o in row[k]] for k in (
            "default_devices", "default_virtual_machines", "default_tags")],
            [["sw1", "sw2"], ["web1"], ["edge"]])
        # Picking a machine asks nothing, and takes it from the login that had it.
        r = self.client.patch(f"{URL}{self.login.pk}/", {"default_device_ids": [str(self.sw1.pk)]},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({(p.device_id, p.login_id) for p in LoginPick.objects.filter(
            device__isnull=False)}, {(self.sw1.pk, self.login.pk), (self.sw2.pk, login.pk)})
        self.client.patch(f"{URL}{login.pk}/", {"default_device_ids": []}, format="json")
        self.assertEqual(LoginPick.objects.filter(login=login).count(), 1)  # the VM

    def test_a_device_type(self):
        maker = Manufacturer.objects.create(tenant=self.tenant, name="Cisco")
        kind = DeviceType.objects.create(tenant=self.tenant, name="C9300", manufacturer=maker)
        other = Tenant.objects.create(org=self.org, name="Two", slug="two")
        away = DeviceType.objects.create(tenant=other, name="Away")
        Device.objects.filter(pk=self.sw1.pk).update(device_type=kind)
        url, body = f"{URL}{self.login.pk}/", {"default_device_type_ids": [str(kind.pk)]}

        # One the person can't see is refused, before anything is asked.
        self.assertEqual(self.client.patch(url, body, format="json").status_code, 400)
        self.may(self.user, ("view",), ("devicetype",))
        self.assertEqual(self.client.patch(
            url, {"default_device_type_ids": [str(away.pk)]}, format="json").status_code, 400)
        r = self.client.patch(url, body, format="json")
        self.assertEqual(r.json().get("code"), "proof_required")
        proved(self.client)
        r = self.client.patch(url, body, format="json")
        self.assertEqual([t["name"] for t in r.json()["default_device_types"]], ["Cisco C9300"])
        self.assertEqual(self.here()["why"], "device_type")
        for host in (self.sw2, self.vm):  # of no type; a VM never has one
            self.assertEqual(self.here(host)["why"], "only")

        # Deleting the type tells an administrator nothing, and takes it along.
        root = self.signed_in(self.person("root", superuser=True))
        Device.objects.filter(pk=self.sw1.pk).update(device_type=None)
        for dry in (True, False):
            r = root.post("/api/device-types/bulk-delete/",
                          {"ids": [str(kind.pk)], "dry_run": dry}, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertNotIn("login", r.content.decode().lower())
        self.assertFalse(DeviceType.objects.filter(pk=kind.pk).exists())
        self.assertFalse(self.login.default_device_types.exists())

    def test_one_row_is_one_machine(self):
        for hosts in ({}, {"device": self.sw1, "virtual_machine": self.vm}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                LoginPick.objects.create(owner=self.user, login=self.login, **hosts)


class SightTests(_Picks):
    def test_a_machine_out_of_sight_reads_like_none(self):
        other = Tenant.objects.create(org=self.org, name="Two", slug="two")
        theirs = Device.objects.create(tenant=other, name="theirs")
        ObjectPermission.objects.all().delete()
        self.may(self.user, types=("virtualmachine",))
        answers = set()
        for pk in (self.sw1.pk, theirs.pk, "7d3f5a52-0000-4000-8000-000000000000", "nope", ""):
            for call in ("get", "put", "delete"):
                r = getattr(self.client, call)(f"{HERE}?device={pk}",
                                               {"login": str(self.login.pk)}
                                               if call == "put" else None, format="json")
                answers.add((r.status_code, r.content))
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers.pop()[0], 404)
        for pk in (self.sw1.pk, theirs.pk):
            r = self.client.patch(f"{URL}{self.login.pk}/", {"default_device_ids": [str(pk)]},
                                  format="json")
            self.assertEqual((r.status_code, r.json()),
                             (400, {"default_device_ids": ["Not found in this tenant."]}))
        self.assertFalse(LoginPick.objects.exists())

    def test_a_pick_tells_nothing_once_the_machine_is_out_of_sight(self):
        self.pick()
        self.pick(host=self.sw2)
        other = Tenant.objects.create(org=self.org, name="Two", slug="two")
        self.user.profile.tenants.add(other)
        self.may(self.user).tenants.set([other])
        Device.objects.filter(pk=self.sw2.pk).update(tenant=other)
        body = self.client.get(URL).content.decode()
        self.assertIn("sw1", body)
        self.assertNotIn("sw2", body)
        # In its new tenant the login doesn't exist, and nor does the pick.
        got = self.here(self.sw2, client=self.signed_in(self.user, other))
        self.assertEqual((got["logins"], got["best"]), ([], ""))
        ObjectPermission.objects.all().delete()
        self.assertNotIn("sw1", self.client.get(URL).content.decode())
        # Saving the form keeps what it didn't show, and says nothing of it.
        r = self.client.patch(f"{URL}{self.login.pk}/", {
            "note": "x", "default_device_ids": [], "default_virtual_machine_ids": []},
            format="json")
        self.assertEqual((r.status_code, r.json()["default_devices"]), (200, []))
        self.assertEqual(LoginPick.objects.count(), 2)

    def test_it_goes_with_the_machine_the_login_and_the_person(self):
        for what in (self.sw1, self.vm):
            self.pick(host=what)
            what.delete()
            self.assertFalse(LoginPick.objects.exists())
        self.pick(host=self.sw2)
        self.assertEqual(self.client.delete(f"{URL}{self.login.pk}/").status_code, 204)
        self.assertFalse(LoginPick.objects.exists())
        self.login = self.save_one()
        self.pick(host=self.sw2)
        self.user.delete()
        self.assertFalse(LoginPick.objects.exists())


class OthersTests(_Picks):
    def test_nobody_elses_login_or_pick(self):
        self.pick()
        bob, root = self.person("bob"), self.person("root", superuser=True)
        self.may(bob)
        for user in (bob, root):
            client = self.signed_in(user)
            self.assertEqual(self.here(client=client)["logins"], [])
            r = self.pick(client=client)
            self.assertEqual((r.status_code, r.json()["detail"]), (404, "No such login."))
            client.delete(self.at(self.sw1))
            self.assertEqual(LoginPick.objects.get().owner, self.user)
            theirs = self.save_one(client)
            self.assertEqual(self.pick(theirs, client=client).status_code, 200)
            self.assertEqual([x["choice"] for x in self.here(client=client)["logins"]],
                             [f"personal:{theirs.pk}"])
            theirs.delete()
        self.assertEqual(self.here()["why"], "picked")

    def test_nothing_about_the_machine_tells_an_administrator(self):
        login = self.save_one(name="Marked-Name", username="marked-name")
        n = ChangeLogEntry.objects.count()
        self.pick(login)
        self.client.patch(f"{URL}{login.pk}/", {"default_device_ids": [
            str(self.sw1.pk), str(self.sw2.pk)]}, format="json")
        self.client.delete(self.at(self.sw1))
        self.pick(login)
        self.assertEqual(ChangeLogEntry.objects.count(), n)  # on nobody's history
        for m in (TrustedHost, LoginChoice):
            m.objects.create(owner=self.user, device=self.sw1, **(
                {"address": "10.0.0.1", "port": 22, "fingerprint": "x"} if m is TrustedHost
                else {"choice": f"personal:{login.pk}"}))
        root = self.signed_in(self.person("root", superuser=True))
        for path in (f"/api/devices/{self.sw1.pk}/", "/api/devices/", "/api/io/device/export/?fmt=csv",
                     f"/api/changelog/?object_id={self.sw1.pk}", self.at(self.sw1),
                     f"/api/monitoring/terminal-logins/?device={self.sw1.pk}",
                     f"/api/people/{self.user.pk}/access/"):
            r = root.get(path)
            self.assertEqual(r.status_code, 200, path)
            text = (b"".join(r.streaming_content) if r.streaming else r.content).decode().lower()
            for word in ("marked-name", str(login.pk), "login pick", "loginpick"):
                self.assertNotIn(word, text, path)
        # Asked what deleting it takes along.
        r = root.post("/api/devices/bulk-delete/", {"ids": [str(self.sw1.pk)], "dry_run": True},
                      format="json")
        self.assertEqual(r.status_code, 200, r.content)
        text = json.dumps(r.json()).lower()
        for word in ("login pick", "login choice", "trusted host"):
            self.assertNotIn(word, text)

    def test_a_token_is_no_person(self):
        key = generate_api_key()
        ApiToken.objects.create(user=self.user, tenant=self.tenant, name="ci",
                                key_hash=hash_api_key(key), prefix=key[:11])
        self.client.logout()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        for call in ("get", "put", "delete"):
            r = getattr(self.client, call)(self.at(self.sw1), {"login": str(self.login.pk)}
                                           if call == "put" else None, format="json")
            self.assertIn(r.status_code, (401, 403))


class TabTests(_Picks):
    def test_what_else_is_offered(self):
        """The machine's and the shared ones, for who may connect; without the
        right, one's own only."""
        DeviceCredential.objects.create(tenant=self.tenant, device=self.sw1, name="netadmin",
                                        kind="ssh_password", username="hidden-user")
        SharedCredential.objects.create(tenant=self.tenant, name="ops", kind="ssh_password",
                                        username="ops", all_hosts=True)
        got = self.here()
        self.assertEqual([(x["source"], x["name"]) for x in got["logins"]],
                         [("personal", "AD admin"), ("device", "netadmin")])
        self.assertNotIn("hidden-user", json.dumps(got))
        self.may(self.user, ("use",), ("sharedcredential",))
        self.assertEqual(len(self.here()["logins"]), 3)
        ObjectPermission.objects.all().delete()
        self.may(self.user, ("view",))
        got = self.here()
        self.assertEqual(([x["source"] for x in got["logins"]], got["may_connect"]),
                         (["personal"], False))
        # Picking where one may not connect is allowed, and opens nothing.
        self.assertEqual(self.pick().json()["why"], "picked")
        self.assertEqual(self.client.get(
            f"/api/monitoring/terminal-logins/?device={self.sw1.pk}").status_code, 404)

    def test_when_there_is_nothing_to_use_one_with(self):
        self.pick()
        self.assertTrue(self.here()["own"])
        for off, on in (({"personal_logins": "off"}, {"personal_logins": "on"}),
                        ({"ssh_terminal_enabled": False}, {"ssh_terminal_enabled": True})):
            settings(**off)
            got = self.here()
            self.assertEqual((got["own"], got["may_save"], got["logins"]), (False, False, []))
            settings(**on)
        settings(personal_logins="off")
        self.assertEqual(self.pick().status_code, 403)
        settings(personal_logins="on")
        Device.objects.filter(pk=self.sw1.pk).update(primary_ip=None)
        self.assertFalse(self.here()["own"])

    def test_sites_still_ask(self):
        """A pick asks nothing; what goes for many machines does, as before."""
        self.may(self.user, ("view",), ("site",))
        body = {"default_site_ids": [str(self.site.pk)]}
        r = self.client.patch(f"{URL}{self.login.pk}/", body, format="json")
        self.assertEqual(r.json().get("code"), "proof_required")
        proved(self.client)
        self.assertEqual(self.client.patch(f"{URL}{self.login.pk}/", body,
                                           format="json").status_code, 200)
