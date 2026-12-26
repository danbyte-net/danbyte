"""The list of shared logins with its number of hosts, and the page of one."""
from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import Device, IPAddress, Prefix, VirtualMachine
from auth_api.models import ObjectPermission, UserProfile

from . import shared_login_hosts
from .credentials import CredentialResolver, matching_hosts
from .models import HostKeyAcceptance, SSHHostKey
from .tests_shared_credentials import _Api


class PageTests(_Api):
    def get(self, row, tail="used-on/", **q):
        r = self.client.get(f"{self.URL}{row.pk}/{tail}", q)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def person(self, name, *types, sites=(), actions=("view",), tenant=None):
        user = User.objects.filter(username=name).first() or User.objects.create_user(name)
        UserProfile.objects.get_or_create(user=user, defaults={"role": "custom"})[0].tenants.add(
            tenant or self.tenant)
        if types:
            p = ObjectPermission.objects.create(
                name=f"{name}-{types}-{actions}", object_types=list(types), actions=list(actions))
            p.users.add(user)
            p.tenants.add(tenant or self.tenant)
            p.sites.set(sites)
        return user

    def test_the_number_is_the_one_the_rule_gives(self):
        """In SQL for a whole page, and host by host where a login is picked."""
        self.a.tags.add(self.tag)
        self.v.tags.add(self.tag)
        self.shared("nothing")
        self.shared("all", all_hosts=True)
        self.shared("vms", all_hosts=True, applies_to_devices=False)
        self.shared("tag-site", tags=[self.tag], sites=[self.hq])
        self.shared("type", device_types=[self.dtype])
        hand = self.shared("hand", roles=[self.switch])
        hand.devices.add(self.a, self.b)
        self.shared("only-vm-by-hand", applies_to_vms=False).virtual_machines.add(self.v)
        self.login(self.su)
        rows = self.client.get(self.URL).json()["results"]
        got = {r["name"]: r["hosts"]["count"] for r in rows}
        self.assertEqual(got, {"nothing": 0, "all": 3, "vms": 1, "tag-site": 2, "type": 1,
                               "hand": 2, "only-vm-by-hand": 1})
        resolver = CredentialResolver(self.tenant, kinds=("ssh_password",))
        for s in resolver._sets:
            names = {h.name for h in (self.a, self.b, self.v) if resolver.matches(
                s, "virtual_machine" if h is self.v else "device", h)}
            self.assertEqual(len(names), got[s.row.name], s.row.name)
            self.assertEqual({h.name for qs in matching_hosts(s.row) for h in qs}, names)
            self.assertEqual({h["name"] for h in self.get(s.row)["results"]}, names)

    def test_more_logins_ask_no_more(self):
        self.login(self.su)

        def queries():
            with CaptureQueriesContext(connection) as seen:
                self.client.get(self.URL)
            return len(seen)

        self.shared("one", roles=[self.linux], tags=[self.tag])
        queries()
        few = queries()
        for n in range(20):
            self.shared(f"n{n}", roles=[self.linux], tags=[self.tag])
        self.assertLessEqual(queries(), few)

    def test_hosts_out_of_sight_are_only_counted(self):
        row = self.shared("s", all_hosts=True)
        self.person("ed", "sharedcredential")
        self.login(self.person("ed", "device", sites=[self.hq]))
        got = self.get(row)
        self.assertEqual(([h["name"] for h in got["results"]], got["total"], got["hidden"]),
                         (["a"], 1, 2))
        self.assertNotIn("Branch", str(got))
        self.assertEqual(self.client.get(self.URL).json()["results"][0]["hosts"],
                         {"count": 1, "hidden": 2})
        other = self.shared("theirs", tenant=self.other, all_hosts=True)
        self.assertEqual(self.client.get(f"{self.URL}{other.pk}/used-on/").status_code, 404)
        self.login(self.person("nobody"))
        self.assertIn(self.client.get(f"{self.URL}{row.pk}/used-on/").status_code, (403, 404))

    def test_a_row_says_why_and_how(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="10.0.0.5")
        Device.objects.filter(pk=self.a.pk).update(primary_ip=ip)
        row = self.shared("s", roles=[self.linux], port=2222)
        row.devices.add(self.b)
        key = SSHHostKey.objects.create(tenant=self.tenant, device=self.a, uploaded=True,
                                        key_type="ssh-ed25519", public_key="AAAA",
                                        fingerprint_sha256="SHA256:x")
        accepted = HostKeyAcceptance.objects.create(key=key, address="10.0.0.5", port=22)
        for _ in range(2):
            shared_login_hosts.used(row.pk, device_id=self.a.pk)
        shared_login_hosts.used(row.pk, virtual_machine_id=self.v.pk)
        self.login(self.su)
        a, b, v = self.get(row)["results"]
        self.assertEqual((a["address"], a["key"], a["times_used"], a["by_hand"], a["why"]), (
            "10.0.0.5", "not_accepted", 2, False,
            [{"by": "role", "name": "Linux", "color": "#00aa00"}]))
        self.assertEqual((b["by_hand"], b["why"][0]["by"], b["last_used_at"]),
                         (True, "host", None))
        self.assertEqual((v["kind"], v["times_used"]), ("virtualmachine", 1))
        accepted.port = 2222
        accepted.save()
        self.assertEqual(self.get(row)["results"][0]["key"], "accepted")
        one = self.get(row, "")
        self.assertEqual((one["times_used"], one["hosts"]["count"]), (3, 3))
        self.assertTrue(one["last_used_at"])

    def test_search_filters_and_pages(self):
        for n in range(30):
            Device.objects.create(tenant=self.tenant, name=f"n{n:02}", site=self.branch)
        row = self.shared("s", all_hosts=True)
        row.devices.add(self.b)
        self.login(self.su)
        names = lambda **q: [h["name"] for h in self.get(row, **q)["results"]]  # noqa: E731
        self.assertEqual(names(page_size=3), ["a", "b", "n00"])
        self.assertEqual(names(page_size=3, page=11), ["n28", "n29", "v"])
        self.assertEqual(names(search="n1", page_size=2), ["n10", "n11"])
        self.assertEqual(names(kind="virtualmachine"), ["v"])
        self.assertEqual(names(site=str(self.hq.pk)), ["a", "v"])
        self.assertEqual(names(role="none", search="n0", page_size=1), ["n00"])
        self.assertEqual(names(by="hand"), ["b"])
        self.assertEqual(self.get(row, by="rule")["count"], 33)
        facets = self.get(row, search="v")["facets"]
        self.assertEqual({f["name"]: f["count"] for f in facets["site"]}, {"HQ": 2, "Branch": 31})
        for bad in ({"site": "x"}, {"page": "x"}, {"by": "x"}):
            self.assertEqual(self.client.get(f"{self.URL}{row.pk}/used-on/", bad).status_code, 400)

    def test_who_may_use_it(self):
        row = self.shared("s", sites=[self.hq])
        ops = Group.objects.create(name="Ops")
        ops.user_set.add(self.person("in-ops"))
        grant = ObjectPermission.objects.create(name="g", object_types=["sharedcredential"],
                                                actions=["use", "reveal"])
        grant.groups.add(ops)
        self.person("site-user", "sharedcredential", actions=["use", "reveal"],
                    sites=[self.branch])
        self.person("viewer", "sharedcredential")
        self.person("elsewhere", "sharedcredential", actions=["use"], tenant=self.other)
        only = self.person("not-this-one", "sharedcredential", actions=["use"])
        ObjectPermission.objects.filter(users=only).update(constraints={"name": "other"})
        self.login(self.su)
        got = {(h["kind"], h["name"]): (h["use"], h["reveal"])
               for h in self.get(row, "who/")["results"]}
        self.assertEqual(got, {("group", "Ops"): ([], []),
                               ("user", "site-user"): (["Branch"], None)})
        self.login(self.person("viewer"))
        self.assertEqual(self.client.get(f"{self.URL}{row.pk}/who/").status_code, 403)

    def test_a_use_goes_with_its_host_and_its_login(self):
        row = self.shared("s", all_hosts=True)
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="x", cluster=self.cluster)
        shared_login_hosts.used(row.pk, virtual_machine_id=vm.pk)
        vm.delete()
        self.assertEqual(row.uses.count(), 0)
        gone = row.pk
        row.delete()
        shared_login_hosts.used(gone, device_id=self.a.pk)  # a session outlived it
