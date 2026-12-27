"""``/api/devices/<id>/addresses/`` and the same of a VM: where a machine can be
reached, the outside address of a static 1:1 NAT rule included."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from auth_api.models import ObjectPermission, UserProfile

from .models import Cluster, ClusterType, Device, IPAddress, NATRule, VirtualMachine
from .tests_nat_rules import _Base


class AddressesTests(_Base):
    def setUp(self):
        super().setUp()
        kind = ClusterType.objects.create(tenant=self.tenant, name="Azure", slug="azure")
        cluster = Cluster.objects.create(tenant=self.tenant, name="c1", type=kind)
        self.vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="web1", cluster=cluster, site=self.site,
            primary_ip=self.private)
        self.private.assigned_vm = self.vm
        self.private.save()
        self.rule = self.nat()

    def nat(self, **over):
        return NATRule.objects.create(**{
            "tenant": self.tenant, "name": "web1 (nic0)", "kind": "static", "protocol": "any",
            "external_ip": self.public, "internal_ip": self.private, **over})

    def of(self, path="virtual-machines", pk=None):
        r = self.client.get(f"/api/{path}/{pk or self.vm.pk}/addresses/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def act_as(self, *grants):
        """Somebody with ``(types, actions, sites)`` grants."""
        user = get_user_model().objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for types, actions, sites in grants:
            p = ObjectPermission.objects.create(
                name=str(types), object_types=types, actions=actions)
            p.users.add(user)
            p.tenants.add(self.tenant)
            p.sites.set(sites)
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()

    def test_a_vm_has_the_public_address_beside_its_own(self):
        got = self.of()
        self.assertEqual(
            [(a["kind"], a["address"], a["public"]) for a in got["addresses"]],
            [("primary", "10.10.20.15", False), ("nat", "203.0.113.10", True)])
        self.assertEqual(got["addresses"][1]["rule_id"], str(self.rule.pk))
        self.assertEqual(got["addresses"][1]["id"], str(self.public.pk))
        self.assertEqual([r["name"] for r in got["nat_rules"]], ["web1 (nic0)"])

    def test_it_is_no_address_of_the_vm(self):
        self.assertEqual(self.client.get(
            f"/api/virtual-machines/{self.vm.pk}/").json()["ip_count"], 1)
        self.assertEqual(self.client.get(
            f"/api/ips/?virtual_machine={self.vm.pk}").json()["count"], 1)

    def test_a_device_the_same_way(self):
        device = Device.objects.create(tenant=self.tenant, name="r1", site=self.site)
        inside = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.10.20.16", prefix=self.prefix,
            assigned_device=device)
        outside = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.10.20.99", prefix=self.prefix)
        self.nat(internal_ip=inside, external_ip=outside)
        got = self.of("devices", device.pk)["addresses"]
        self.assertEqual([(a["kind"], a["address"], a["public"]) for a in got],
                         [("nat", "10.10.20.99", False)])

    def test_the_machine_the_rule_and_both_addresses_have_to_be_seen(self):
        self.act_as((["virtualmachine", "natrule"], ["view"], []))
        got = self.of()
        self.assertEqual((len(got["addresses"]), got["nat_rules"]), (1, []))
        ObjectPermission.objects.update(object_types=["natrule", "ipaddress"])
        self.assertEqual(self.client.get(
            f"/api/virtual-machines/{self.vm.pk}/addresses/").status_code, 403)
        ObjectPermission.objects.update(object_types=["natrule", "ipaddress", "virtualmachine"])
        self.assertEqual(len(self.of()["nat_rules"]), 1)

    def test_a_vm_of_another_tenant_is_not_there(self):
        from core.models import Tenant

        other = Tenant.objects.create(org=self.org, name="Other", slug="other")
        VirtualMachine.objects.filter(pk=self.vm.pk).update(tenant=other)
        self.assertEqual(self.client.get(
            f"/api/virtual-machines/{self.vm.pk}/addresses/").status_code, 404)

    def test_more_rules_ask_no_more_of_the_database(self):
        self.of()
        with CaptureQueriesContext(connection) as one:
            self.of()
        for n in range(20, 28):
            self.nat(name=f"r{n}", external_ip=IPAddress.objects.create(
                tenant=self.tenant, ip_address=f"203.0.113.{n}", prefix=self.public.prefix))
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(self.of()["nat_rules"]), 9)
        self.assertLessEqual(len(many), len(one) + 1)
