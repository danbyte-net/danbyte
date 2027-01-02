"""Interfaces back to what their device type says (#632, api.port_reset)."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import (
    VLAN,
    VRF,
    Device,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from core.models import Organization, Tenant

URL = "/api/interfaces/reset/"


class PortResetTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="U", slug="u")
        self.c = self.client_for(User.objects.create_superuser("reset-admin", password="x"))
        self.dt = DeviceType.objects.create(tenant=self.tenant, name="SW")
        InterfaceTemplate.objects.create(
            device_type=self.dt, name="Gi{position}/0/1", type="1000base-t", poe_mode="pse",
            description="Front")
        self.dev = Device.objects.create(
            tenant=self.tenant, name="sw1", device_type=self.dt, vc_position=2)
        Interface.objects.filter(device=self.dev).delete()
        self.v10 = VLAN.objects.create(tenant=self.tenant, vlan_id=10, name="v10")
        self.v20 = VLAN.objects.create(tenant=self.tenant, vlan_id=20, name="v20")
        self.vrf = VRF.objects.create(tenant=self.tenant, name="red")
        self.lag = Interface.objects.create(device=self.dev, name="Po1", type="lag")
        self.port = Interface.objects.create(
            device=self.dev, name="Gi2/0/1", type="10gbase-x-sfpp", enabled=False, mtu=9000,
            speed="10G", description="old server", mode="tagged", vlan=self.v10, vrf=self.vrf,
            lag=self.lag, label="7", mac_address="00:11:22:33:44:55", is_uplink=True,
            macsec_enabled=True, macsec_cipher="gcm-aes-128")
        self.port.tagged_vlans.set([self.v20])

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        s = c.session
        s["tenant_id"] = str(self.tenant.id)
        s.save()
        return c

    def post(self, *ports, client=None, **extra):
        return (client or self.c).post(
            URL, {"ids": [str(p.pk) for p in ports], **extra}, format="json")

    def test_a_dry_run_says_what_changes_and_changes_nothing(self):
        r = self.post(self.port, self.lag, dry_run=True)
        self.assertEqual(r.status_code, 200, r.content)
        ports = {p["name"]: p for p in r.json()["ports"]}
        self.assertEqual(ports["Po1"]["changes"], [])
        self.assertIn("doesn't have this port", ports["Po1"]["error"])
        changes = {c["label"]: (c["old"], c["new"]) for c in ports["Gi2/0/1"]["changes"]}
        self.assertEqual(changes["Description"], ("old server", "Front"))
        self.assertEqual(changes["Enabled"], ("No", "Yes"))
        self.assertEqual(changes["MTU"], ("9000", ""))
        self.assertEqual(changes["LAG"][1], "")
        self.assertIn("20", changes["Tagged VLANs"][0])
        self.assertNotIn("Label", changes)
        self.port.refresh_from_db()
        self.assertEqual(self.port.mtu, 9000)

    def test_the_configuration_goes_and_the_rest_stays(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="10.0.0.1",
                                      assigned_interface=self.port)
        r = self.post(self.port, self.lag)
        self.assertEqual((r.status_code, r.json()), (200, {"updated": 1}))
        p = Interface.objects.get(pk=self.port.pk)
        self.assertEqual((p.type, p.enabled, p.poe_mode, p.description),
                         ("1000base-t", True, "pse", "Front"))
        self.assertEqual((p.mtu, p.speed, p.mode, p.vlan, p.vrf, p.lag),
                         (None, "", "", None, None, None))
        self.assertEqual((p.macsec_enabled, p.macsec_cipher), (False, ""))
        self.assertEqual(p.tagged_vlans.count(), 0)
        self.assertEqual((p.name, p.label, p.mac_address, p.is_uplink),
                         ("Gi2/0/1", "7", "00:11:22:33:44:55", True))
        ip.refresh_from_db()
        self.assertEqual(ip.assigned_interface_id, p.pk)
        self.assertEqual(Interface.objects.get(pk=self.lag.pk).type, "lag")

    def test_it_is_in_the_change_log(self):
        ChangeLogEntry.objects.all().delete()
        self.post(self.port)
        changes = {}
        for e in ChangeLogEntry.objects.filter(object_id=str(self.port.pk)):
            changes.update(e.changes)
        self.assertEqual(changes["mtu"], {"old": 9000, "new": None})
        self.assertIn("20", changes["tagged_vlans"]["old"][0])

    def test_a_second_time_changes_nothing(self):
        self.post(self.port)
        self.assertEqual(self.post(self.port, dry_run=True).json()["ports"][0]["changes"], [])
        self.assertEqual(self.post(self.port).json(), {"updated": 0})

    def test_only_with_change_on_interfaces(self):
        user = User.objects.create_user("reset-viewer", password="x")
        perm = ObjectPermission.objects.create(
            name="look", object_types=["interface", "device"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        c = self.client_for(user)
        self.assertEqual(self.post(self.port, client=c).status_code, 403)
        self.assertEqual(self.post(self.port, client=c, dry_run=True).status_code, 403)
        self.port.refresh_from_db()
        self.assertEqual(self.port.mtu, 9000)

    def test_another_tenants_port_is_not_there(self):
        dev = Device.objects.create(tenant=self.other, name="x")
        theirs = Interface.objects.create(device=dev, name="Gi2/0/1", mtu=1400)
        self.assertEqual(self.post(theirs, dry_run=True).json()["ports"], [])
        self.assertEqual(self.post(theirs).json(), {"updated": 0})
        theirs.refresh_from_db()
        self.assertEqual(theirs.mtu, 1400)

    def test_the_settings_of_a_bond_are_cleared(self):
        """(#670)"""
        InterfaceTemplate.objects.create(device_type=self.dt, name="Po1", type="lag")
        Interface.objects.filter(pk=self.lag.pk).update(
            lag_mode="802.3ad", lag_hash_policy="layer3+4", lag_miimon=100, evpn_mh_uplink=True)
        labels = {c["label"] for c in self.post(self.lag, dry_run=True).json()["ports"][0]["changes"]}
        self.assertEqual(labels, {"Bond mode", "Hash policy", "MII monitor interval",
                                  "EVPN multihoming uplink"})
        self.assertEqual(self.post(self.lag).status_code, 200)
        self.lag.refresh_from_db()
        self.assertEqual((self.lag.lag_mode, self.lag.lag_hash_policy, self.lag.lag_miimon,
                          self.lag.evpn_mh_uplink), ("", "", None, False))
