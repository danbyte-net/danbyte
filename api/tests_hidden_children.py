"""What a reader can't see isn't named through the object that lists it (#637).

An FHRP group, an Ethernet segment, a stack, an ASN and a discovery profile
can hold rows of several sites. A reader limited to one site gets that
site's rows only, in the lists and in the counts, and an edit of such a list
leaves the rows alone that the editor was not shown."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import SimpleTestCase, override_settings
from rest_framework import serializers
from rest_framework.test import APITestCase

from api.models import (
    ASN,
    Device,
    FHRPGroup,
    FHRPGroupAssignment,
    Interface,
    Prefix,
    Site,
    VirtualChassis,
)
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from discovery.models import InventoryProfile
from integrations.models import IntegrationSettings
from monitoring.models import MonitoringSettings
from routing.models import (
    BGPInstance,
    BGPPeerGroup,
    BGPSession,
    EthernetSegment,
    EthernetSegmentMember,
    OSPFArea,
    OSPFInstance,
    OSPFInterface,
    RPKICache,
)


class HiddenChildrenTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        self.one = Site.objects.create(tenant=t, name="SiteOne")
        self.two = Site.objects.create(tenant=t, name="SiteTwo")
        self.r1 = Device.objects.create(tenant=t, name="router-1", site=self.one)
        self.r2 = Device.objects.create(tenant=t, name="secret-2", site=self.two)
        self.i1 = Interface.objects.create(device=self.r1, name="bond1", type="lag")
        self.i2 = Interface.objects.create(device=self.r2, name="secretbond", type="lag")
        self.admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.limited = self._user("limited", ["view"])
        self.editor = self._user("editor", ["view", "add", "change", "delete"])

    def _user(self, name, actions):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u, role="custom").tenants.add(self.tenant)
        p = ObjectPermission.objects.create(name=name, object_types=["*"], actions=actions)
        p.users.add(u)
        p.tenants.add(self.tenant)
        p.sites.set([self.one])
        return u

    def _as(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _get(self, url, user):
        self._as(user)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, r.content)
        return r

    def _hides(self, url):
        """The limited reader's answer, which must not name the other site's
        rows; the admin's must."""
        for u in (url, url.rsplit("/", 2)[0] + "/"):
            if u != url:  # the list says the same
                self.assertNotIn("secret", self._get(u, self.limited).content.decode().lower())
        self.assertIn("secret", self._get(url, self.admin).content.decode().lower())
        r = self._get(url, self.limited)
        self.assertNotIn("secret", r.content.decode().lower())
        self.assertNotIn(str(self.r2.pk), r.content.decode())
        return r.json()

    def _group(self):
        g = FHRPGroup.objects.create(tenant=self.tenant, name="gw", protocol="vrrp3", group_id=1)
        for i in (self.i1, self.i2):
            FHRPGroupAssignment.objects.create(fhrp_group=g, interface=i, priority=100)
        return g

    def _segment(self):
        s = EthernetSegment.objects.create(
            tenant=self.tenant, name="srv1", es_id=1, sys_mac="44:38:39:ff:00:01",
            df_preference=500)
        for n, i in enumerate((self.i1, self.i2), 1):
            EthernetSegmentMember.objects.create(segment=s, interface=i, df_preference=n)
        return s

    def test_fhrp_group(self):
        g = self._group()
        body = self._hides(f"/api/fhrp-groups/{g.pk}/")
        self.assertEqual([a["interface"]["name"] for a in body["assignments"]], ["bond1"])
        self.assertEqual(body["assignment_count"], 1)
        self.assertEqual(
            self._get(f"/api/fhrp-groups/{g.pk}/", self.admin).json()["assignment_count"], 2)

    def test_ethernet_segment(self):
        s = self._segment()
        body = self._hides(f"/api/routing/ethernet-segments/{s.pk}/")
        self.assertEqual([i["name"] for i in body["interfaces"]], ["bond1"])
        self.assertEqual([m["device"]["name"] for m in body["members"]], ["router-1"])
        self.assertEqual(body["device_count"], 1)
        full = self._get(f"/api/routing/ethernet-segments/{s.pk}/", self.admin).json()
        self.assertEqual((len(full["interfaces"]), full["device_count"]), (2, 2))

    def test_editing_a_segment_keeps_the_ports_the_editor_is_not_shown(self):
        s = self._segment()
        url = f"/api/routing/ethernet-segments/{s.pk}/"
        self._as(self.editor)
        r = self.client.patch(url, {"interface_ids": [str(self.i1.pk)]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            dict(s.members.values_list("interface__name", "df_preference")),
            {"bond1": 1, "secretbond": 2})
        r = self.client.patch(
            url, {"member_df_preferences": {str(self.i2.pk): 9}}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        # Who sees all of them still takes a port out.
        self._as(self.admin)
        r = self.client.patch(url, {"interface_ids": [str(self.i1.pk)]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(s.members.count(), 1)

    def test_virtual_chassis(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="stack", master=self.r1)
        for n, d in enumerate((self.r1, self.r2), 1):
            Device.objects.filter(pk=d.pk).update(virtual_chassis=vc, vc_position=n)
        body = self._hides(f"/api/virtual-chassis/{vc.pk}/")
        self.assertEqual([m["name"] for m in body["members"]], ["router-1"])
        self.assertEqual(body["member_count"], 1)
        for user, n in ((self.limited, 1), (self.admin, 2)):
            device = self._get(f"/api/devices/{self.r1.pk}/", user).json()
            self.assertEqual(device["virtual_chassis"]["member_count"], n)

    def test_asn_sites(self):
        Site.objects.filter(pk=self.two.pk).update(name="secret site")
        asn = ASN.objects.create(tenant=self.tenant, asn=65001)
        asn.sites.set([self.one, self.two])
        body = self._hides(f"/api/asns/{asn.pk}/")
        self.assertEqual([s["name"] for s in body["sites"]], ["SiteOne"])
        self._as(self.editor)
        r = self.client.patch(f"/api/asns/{asn.pk}/", {"site_ids": []}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(asn.sites.all()), [self.two])

    def test_arp_source_devices(self):
        MonitoringSettings.for_tenant(self.tenant).arp_source_devices.set([self.r1, self.r2])
        body = self._get("/api/monitoring/settings/", self.limited).json()
        self.assertEqual(body["arp_source_devices"], [str(self.r1.pk)])
        self.assertEqual([d["name"] for d in body["arp_source_devices_detail"]], ["router-1"])
        body = self._get("/api/monitoring/settings/", self.admin).json()
        self.assertEqual(len(body["arp_source_devices"]), 2)

    @override_settings(DISCOVERY_ENABLED=True)
    def test_discovery_profile_scope(self):
        IntegrationSettings.objects.create(tenant=self.tenant, discovery_enabled=True)
        p = InventoryProfile.objects.create(tenant=self.tenant, name="p")
        p.devices.set([self.r1, self.r2])
        p.prefixes.set([Prefix.objects.create(
            tenant=self.tenant, cidr="10.9.0.0/24", site=self.two)])
        url = f"/api/discovery/profiles/{p.pk}/"
        body = self._hides(url)
        self.assertEqual(body["device_ids"], [str(self.r1.pk)])
        self.assertEqual(body["scope"]["prefixes"], [])
        self.assertTrue(body["scope"]["hidden"])
        self.assertFalse(self._get(url, self.admin).json()["scope"]["hidden"])
        self._as(self.editor)
        r = self.client.patch(url, {"device_ids": [str(self.r1.pk)], "prefix_ids": []},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((p.devices.count(), p.prefixes.count()), (2, 1))

    def test_routing_counts(self):
        t = self.tenant
        area = OSPFArea.objects.create(tenant=t, name="a", area_id="0.0.0.0")
        group = BGPPeerGroup.objects.create(tenant=t, name="g")
        cache = RPKICache.objects.create(tenant=t, name="c", address="192.0.2.1", port=323)
        asn = ASN.objects.create(tenant=t, asn=65001)
        for n, (d, i) in enumerate(((self.r1, self.i1), (self.r2, self.i2)), 1):
            ospf = OSPFInstance.objects.create(tenant=t, device=d, process_id=1)
            OSPFInterface.objects.create(instance=ospf, interface=i, area=area)
            bgp = BGPInstance.objects.create(tenant=t, device=d, asn=asn)
            bgp.rpki_caches.set([cache])
            BGPSession.objects.create(tenant=t, instance=bgp, peer_group=group, name=f"s{n}",
                                      remote_address=f"192.0.2.{n + 10}", remote_asn=65002)
        for url, field in ((f"/api/routing/ospf-areas/{area.pk}/", "interface_count"),
                           (f"/api/routing/bgp-peer-groups/{group.pk}/", "session_count"),
                           (f"/api/routing/rpki-caches/{cache.pk}/", "bgp_instance_count")):
            with self.subTest(url):
                self.assertEqual(self._get(url, self.admin).json()[field], 2)
                self.assertEqual(self._get(url, self.limited).json()[field], 1)


#: Nested lists of rows that are at a site, under an object that isn't, and
#: that may show them all. Each with its reason.
NOT_CUT = {
    ("bgppeergroup", "afs"): "a peer group's families are part of the catalog row",
    ("configcontext", "sites"): (
        "no sites means every site, so a cut list would say the opposite"),
}


class NestedListGuardTests(SimpleTestCase):
    """A serializer of a tenant-wide object that nests a list of site-bound
    rows cuts it to what the reader may view."""

    def test_nested_site_bound_lists_are_cut(self):
        from django.urls import get_resolver

        from api.serializers import ViewableListSerializer
        from auth_api.site_paths import SITE_PATHS

        list(get_resolver().url_patterns)  # imports every serializer module

        def classes(cls):
            for sub in cls.__subclasses__():
                yield sub
                yield from classes(sub)

        open_lists, seen = set(), set()
        for cls in set(classes(serializers.ModelSerializer)):
            model = getattr(getattr(cls, "Meta", None), "model", None)
            if model is None or model._meta.model_name in SITE_PATHS or ".tests" in cls.__module__:
                continue
            for name, field in cls().fields.items():
                if not isinstance(field, serializers.ListSerializer) or field.write_only:
                    continue
                child = getattr(getattr(field.child, "Meta", None), "model", None)
                if child is None or child._meta.model_name not in SITE_PATHS:
                    continue
                key = (model._meta.model_name, name)
                seen.add(key)
                if not isinstance(field, ViewableListSerializer) and not hasattr(
                        type(field), "cut_to_reader"):
                    open_lists.add(key)
        self.assertGreaterEqual(len(seen), 6)
        self.assertEqual(
            open_lists, set(NOT_CUT),
            "These nested lists can name rows of sites the reader can't see. Use "
            "ViewableListSerializer, or add them to NOT_CUT with the reason.")
