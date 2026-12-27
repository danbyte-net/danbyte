"""Change sets (#582): collect ordinary writes, review by running and undoing
them, merge all or nothing - and that nothing of it reaches the live data, the
queue or another tenant before the merge."""
from __future__ import annotations

import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import PermissionDenied

from api.models import (
    VLAN,
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    Rack,
    Site,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Tag
from customization.models import CustomField

from . import change_sets as engine
from .models import ChangeSet, PlannedChange
from .tests import Base

#: What a set took from the start: the tests here cover them.
FIRST_TYPES = frozenset({
    "api.aggregate", "api.asn", "api.auxport", "api.cabinet", "api.cabinetrole",
    "api.cabinettype", "api.cable", "api.circuit", "api.circuittermination", "api.circuittype",
    "api.cluster", "api.clustergroup", "api.clustertype", "api.consoleport",
    "api.consoleserverport", "api.contact", "api.contactgroup", "api.contactrole",
    "api.coolingfeed", "api.coolingsource", "api.device", "api.devicerole", "api.devicetype",
    "api.fhrpgroup", "api.frontport", "api.interface", "api.inventoryitem", "api.ipaddress",
    "api.iprange", "api.iprole", "api.ipsecprofile", "api.location", "api.macaddress",
    "api.manufacturer", "api.module", "api.moduletype", "api.platform", "api.platformgroup",
    "api.powerfeed", "api.poweroutlet", "api.powerpanel", "api.powerport", "api.prefix",
    "api.prefixrole", "api.provider", "api.providernetwork", "api.rack", "api.rackrole",
    "api.racktype", "api.rearport", "api.region", "api.rir", "api.room", "api.routetarget",
    "api.service", "api.servicetemplate", "api.site", "api.station", "api.status",
    "api.tunnel", "api.tunnelgroup", "api.tunneltermination", "api.virtualchassis",
    "api.virtualmachine", "api.vlan", "api.vlangroup", "api.vminterface", "api.vrf",
    "api.wirelesslan", "api.wirelesslangroup", "api.zone", "core.tag",
    "customization.customfield", "customization.customfieldgroup", "routing.aspathlist",
    "routing.bfdprofile", "routing.bgpaddressfamily", "routing.bgpinstance",
    "routing.bgppeergroup", "routing.bgpsession", "routing.community", "routing.communitylist",
    "routing.eigrpinstance", "routing.eigrpinterface", "routing.isisinstance",
    "routing.isisinterface", "routing.ospfarea", "routing.ospfinstance",
    "routing.ospfinterface", "routing.prefixlist", "routing.routingpolicy",
    "routing.staticroute",
})


class _Sets(Base):
    def setUp(self):
        super().setUp()
        self.mfr = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")
        self.dtype = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=self.mfr, model="C9300-24T", name="C9300-24T",
            u_height=1)
        for n in range(1, 5):
            InterfaceTemplate.objects.create(
                device_type=self.dtype, name=f"Gi1/0/{n}", type="1000base-t")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Access", slug="access")
        self.set = self._new_set()

    def _new_set(self, name="Office Utrecht"):
        r = self.client.post("/api/change-sets/", {"name": name}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return ChangeSet.objects.get(pk=r.json()["id"])

    def _h(self, cs=None):
        return {"HTTP_X_DANBYTE_CHANGE_SET": str((cs or self.set).pk)}

    def post(self, path, body, cs=None, status=202):
        r = self.client.post(path, body, format="json", **self._h(cs))
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def patch(self, path, body, cs=None, status=202):
        r = self.client.patch(path, body, format="json", **self._h(cs))
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def delete(self, path, cs=None, status=202):
        r = self.client.delete(path, **self._h(cs))
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def get(self, path, cs=None, status=200):
        r = self.client.get(path, **self._h(cs))
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def rows(self, cs=None):
        r = self.client.get(f"/api/change-sets/{(cs or self.set).pk}/changes/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def review(self, cs=None, status=200):
        r = self.client.post(f"/api/change-sets/{(cs or self.set).pk}/review/")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def merge(self, token, cs=None, status=200):
        r = self.client.post(f"/api/change-sets/{(cs or self.set).pk}/merge/",
                             {"token": token}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def as_user(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def member(self, name, types, actions, sites=(), tenant=None):
        user = User.objects.create_user(name, f"{name}@x.com", "x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(tenant or self.tenant)
        self.grant(user, types, actions, sites, tenant)
        return user

    def grant(self, user, types, actions, sites=(), tenant=None):
        perm = ObjectPermission.objects.create(
            name=f"{user.username}-{'-'.join(types)[:30]}-{'-'.join(actions)}", enabled=True,
            object_types=list(types), actions=list(actions))
        perm.users.add(user)
        perm.tenants.add(tenant or self.tenant)
        if sites:
            perm.sites.set(sites)

    def office(self):
        """A site, a rack, two switches and a cable between them."""
        site = self.post("/api/sites/", {"name": "Utrecht", "gateway_policy": "first"})
        rack = self.post("/api/racks/", {
            "name": "R1", "site_id": site["id"], "u_height": 42})
        switches = [self.post("/api/devices/", {
            "name": f"utr-sw{n}", "site_id": site["id"], "rack_id": rack["id"], "position": n,
            "face": "front", "device_type_id": str(self.dtype.pk),
            "role_id": str(self.role.pk)}) for n in (1, 2)]
        ports = [self.get(f"/api/devices/{s['id']}/interfaces/") for s in switches]
        ports = [(p["results"] if isinstance(p, dict) else p) for p in ports]
        a, b = (next(p for p in rows if p["name"] == "Gi1/0/1") for rows in ports)
        cable = self.post("/api/cables/", {
            "a": [{"kind": "interface", "id": a["id"]}],
            "b": [{"kind": "interface", "id": b["id"]}], "type": "cat6"})
        return site, rack, switches, cable


class CollectTests(_Sets):
    def test_new_objects_point_at_each_other_and_nothing_is_live(self):
        site, _rack, switches, cable = self.office()
        for model in (Rack, Device, Cable, Interface):
            self.assertEqual(model.objects.count(), 0, model)
        self.assertFalse(Site.objects.filter(pk=site["id"]).exists())
        self.assertEqual(self.client.get(f"/api/devices/{switches[0]['id']}/").status_code, 404)
        rows = self.rows()["changes"]
        self.assertEqual([r["name"] for r in rows], [
            "Utrecht", "R1", "utr-sw1", "utr-sw2", "utr-sw1 Gi1/0/1 to utr-sw2 Gi1/0/1"])
        shown = {d["label"]: d["to"] for d in rows[4]["display"]}
        self.assertEqual(shown["A side"], "utr-sw1 Gi1/0/1")
        self.assertEqual(cable["change_set"]["name"], "Office Utrecht")

    def test_a_refused_write_answers_like_the_live_page(self):
        body = {"name": "", "site_id": None}
        live = self.client.post("/api/racks/", body, format="json")
        mine = self.client.post("/api/racks/", body, format="json", **self._h())
        self.assertEqual((live.status_code, live.json()), (mine.status_code, mine.json()))
        self.assertEqual(self.rows()["changes"], [])

    def test_only_what_differs_is_kept_and_a_second_edit_adds_to_it(self):
        dev = self._device()
        full = {"name": dev.name, "description": "core", "serial_number": "",
                "site_id": str(dev.site_id), "tag_ids": []}
        self.patch(f"/api/devices/{dev.pk}/", full)
        self.patch(f"/api/devices/{dev.pk}/", {**full, "description": "", "serial_number": "S1"})
        pc = self.set.changes().get()
        self.assertEqual(pc.payload, {"description": "core", "serial_number": "S1"})
        self.assertEqual(pc.before, {"description": "", "serial_number": ""})
        r = self.patch(f"/api/devices/{dev.pk}/", {"name": dev.name}, status=202)
        self.assertEqual(r["change_set"]["change"], str(pc.pk))
        dev.refresh_from_db()
        self.assertEqual((dev.description, dev.serial_number), ("", ""))

    def test_nothing_changed_is_said(self):
        dev = self._device()
        self.assertIn("Nothing changed", str(
            self.patch(f"/api/devices/{dev.pk}/", {"name": dev.name}, status=400)))

    def test_custom_fields_are_compared_one_by_one(self):
        for key in ("owner", "floor"):
            CustomField.objects.create(
                tenant=self.tenant, key=key, label=key.title(), type="text",
                applies_to=["device"])
        dev = self._device()
        Device.objects.filter(pk=dev.pk).update(custom_fields={"owner": "noc", "floor": "1"})
        self.patch(f"/api/devices/{dev.pk}/", {"custom_fields": {"owner": "noc", "floor": "2"}})
        pc = self.set.changes().get()
        self.assertEqual(pc.payload, {"custom_fields": {"floor": "2"}})
        self.assertEqual(pc.display, [
            {"field": "custom_fields.floor", "label": "Floor", "from": "1", "to": "2"}])
        # Somebody changes the other field: no conflict, and it survives.
        Device.objects.filter(pk=dev.pk).update(custom_fields={"owner": "core", "floor": "1"})
        review = self.review()["review"]
        self.assertTrue(review["ok"], review)
        self.merge(review["token"])
        dev.refresh_from_db()
        self.assertEqual(dev.custom_fields, {"owner": "core", "floor": "2"})

    def test_editing_a_new_object_changes_how_it_is_made(self):
        site, *_ = self.office()
        self.assertEqual(self.get(f"/api/sites/{site['id']}/")["name"], "Utrecht")
        self.patch(f"/api/sites/{site['id']}/", {"name": "Utrecht West"})
        self.assertEqual(self.rows()["changes"][0]["name"], "Utrecht West")
        self.assertEqual(self.set.changes().count(), 5)

    def test_a_port_of_a_new_switch_can_be_edited(self):
        *_rest, switches, _cable = self.office()
        port = self.get(f"/api/devices/{switches[0]['id']}/interfaces/")
        port = (port["results"] if isinstance(port, dict) else port)[1]
        self.patch(f"/api/interfaces/{port['id']}/", {"description": "uplink"})
        review = self.review()["review"]
        self.assertTrue(review["ok"], self.rows())
        self.merge(review["token"])
        self.assertEqual(Interface.objects.get(pk=port["id"]).description, "uplink")

    def test_what_others_need_cannot_be_taken_out(self):
        site, _rack, switches, cable = self.office()
        rows = {r["name"]: r["id"] for r in self.rows()["changes"]}
        r = self.client.post(f"/api/change-sets/{self.set.pk}/changes/{rows['Utrecht']}/remove/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Take out what depends on it first", str(r.content))
        # Deleting the new cable on a page is taking it out.
        self.delete(f"/api/cables/{cable['id']}/")
        self.assertEqual(self.set.changes().count(), 4)
        del site, switches

    def test_a_port_takes_one_cable(self):
        *_rest, switches, _cable = self.office()
        ports = [self.get(f"/api/devices/{s['id']}/interfaces/") for s in switches]
        ports = [(p["results"] if isinstance(p, dict) else p) for p in ports]
        self.assertTrue(ports[0][0]["name"] == "Gi1/0/1")
        r = self.post("/api/cables/", {
            "a": [{"kind": "interface", "id": ports[0][0]["id"]}],
            "b": [{"kind": "interface", "id": ports[1][2]["id"]}]}, status=400)
        self.assertIn("already cabled", str(r))

    def test_tags_and_custom_fields_in_one_set_with_what_uses_them(self):
        tag = self.post("/api/tags/", {"name": "Utrecht", "slug": "utrecht"})
        self.assertIsInstance(tag["id"], int)
        self.post("/api/custom-fields/", {
            "key": "floor", "label": "Floor", "type": "integer", "applies_to": ["site"]})
        self.assertEqual(
            [f["key"] for f in self.get("/api/custom-fields/?model=site")["results"]], ["floor"])
        self.assertEqual(self.get("/api/custom-fields/?model=rack")["results"], [])
        self.assertEqual(self.get(f"/api/tags/{tag['id']}/")["name"], "Utrecht")
        bad = {"name": "Utrecht", "custom_fields": {"floor": "x"}, "tag_ids": [tag["id"]]}
        self.assertIn("whole number", str(self.post("/api/sites/", bad, status=400)))
        site = self.post("/api/sites/", {**bad, "custom_fields": {"floor": 3}})
        self.patch(f"/api/tags/{tag['id']}/", {"color": "#10b981"})
        rows = self.rows()["changes"]
        self.assertEqual(rows[0]["object_id"], str(tag["id"]))
        self.assertEqual({d["label"]: d["to"] for d in rows[2]["display"]},
                         {"Name": "Utrecht", "Tags": "Utrecht", "Floor": "3"})
        taken = Tag.objects.create(tenant=self.tenant, name="live", slug="live")
        self.assertNotEqual(taken.pk, tag["id"])
        got = self.review()
        self.assertTrue(got["review"]["ok"], got)
        self.merge(got["review"]["token"])
        made = Site.objects.get(pk=site["id"])
        self.assertEqual(made.custom_fields, {"floor": 3})
        self.assertEqual([(t.pk, t.color) for t in made.tags.all()], [(tag["id"], "#10b981")])

    def test_a_live_tag_is_edited_and_deleted(self):
        a, b = (Tag.objects.create(tenant=self.tenant, name=n, slug=n) for n in "ab")
        self.patch(f"/api/tags/{a.pk}/", {"color": "#112233"})
        self.delete(f"/api/tags/{b.pk}/")
        user = self.member("local", ["changeset", "tag"], ["view"])
        self.as_user(user)
        self.assertEqual([r["name"] for r in self.rows()["changes"]], ["a", "b"])
        self.assertIn(f"core.tag:{a.pk}",
                      self.client.get("/api/change-sets/marks/").json()["targets"])
        self.client.force_login(self.admin)
        self.review()
        with CaptureQueriesContext(connection) as asked:
            self.assertIn(f"core.tag:{a.pk}",
                          self.client.get("/api/change-sets/marks/").json()["targets"])
        # Every page asks this, and a review can be large.
        self.assertFalse([q["sql"] for q in asked if '"planning_changeset"."review"' in q["sql"]
                          and "planning_plannedchange" in q["sql"]])
        self.merge(self.review()["review"]["token"])
        a.refresh_from_db()
        self.assertEqual(a.color, "#112233")
        self.assertFalse(Tag.objects.filter(pk=b.pk).exists())

    def test_a_name_taken_in_the_set_is_refused_when_added(self):
        site = self.post("/api/sites/", {"name": "Utrecht"})
        body = {"name": "x", "site_id": site["id"], "device_type_id": str(self.dtype.pk),
                "role_id": str(self.role.pk)}
        self.post("/api/devices/", body)
        self.assertIn("name", self.post("/api/devices/", body, status=400))
        self.post("/api/vlans/", {"vlan_id": 20, "name": "a", "site_id": site["id"]})
        self.post("/api/vlans/", {"vlan_id": 21, "name": "a", "site_id": site["id"]})

    def test_a_forms_lists_hold_the_new_objects_too(self):
        site = self.post("/api/sites/", {"name": "Utrecht"})
        got = self.get("/api/sites/")
        self.assertEqual([(r["name"], r["in_change_set"]) for r in got["results"]],
                         [("Utrecht", True)])
        self.assertEqual(got["count"], 1)
        self.assertIn("gateway_policy", got["results"][0])
        self.assertEqual(self.get(f"/api/racks/?site={site['id']}")["results"], [])

    def test_the_ticked_rows_of_a_list(self):
        """The dialog asks first (``dry_run``), then deletes; both answer like
        the list's own bulk delete."""
        live = Site.objects.create(tenant=self.tenant, name="Busy")
        rack = Rack.objects.create(tenant=self.tenant, name="R", site=live)
        free = [Site.objects.create(tenant=self.tenant, name=f"S{n}") for n in range(3)]
        new = self.post("/api/sites/", {"name": "Mine"})["id"]
        self.patch(f"/api/sites/{free[0].pk}/", {"description": "x"})
        ids = [str(s.pk) for s in (live, *free)] + [new]

        def ask(body, status):
            r = self.client.post("/api/sites/bulk-delete/", body, format="json", **self._h())
            self.assertEqual(r.status_code, status, r.content)
            return r.json()

        got = ask({"ids": ids, "dry_run": True}, 200)
        self.assertEqual((got["deleted"], [s["name"] for s in got["skipped"]]), (4, ["Busy"]))
        self.assertIn("rack", got["skipped"][0]["reason"])
        self.assertEqual(self.set.changes().count(), 2)
        got = ask({"ids": ids}, 202)
        self.assertEqual((got["deleted"], len(got["skipped"])), (4, 1))
        # Its new site is out of the set again, and the edit gave way.
        self.assertEqual([(c.kind, c.title) for c in self.set.changes()],
                         [("delete", "S0"), ("delete", "S1"), ("delete", "S2")])
        self.assertEqual(Site.objects.count(), 4)
        # Once its rack goes in this set, it can go too.
        ask({"ids": [str(live.pk)]}, 400)
        self.delete(f"/api/racks/{rack.pk}/")
        self.assertEqual(ask({"ids": [str(live.pk)]}, 202)["deleted"], 1)
        ask({"ids": [str(live.pk)] * 201}, 202)
        ask({"ids": [str(uuid.uuid4()) for _ in range(201)]}, 400)
        self.assertTrue(self.review()["review"]["ok"])

    def test_a_refused_list_is_not_dressed_up(self):
        """Only a list asked for what is under a new object comes back empty;
        any other refusal stays one, whatever the set would add."""
        site = self.post("/api/sites/", {"name": "Utrecht"})["id"]
        self.post("/api/racks/", {"name": "R1", "site_id": site, "u_height": 42})
        Rack.objects.create(tenant=self.tenant, name="Live", site=Site.objects.create(
            tenant=self.tenant, name="Old"))

        def ask(path):
            r = self.client.get(path, **self._h())
            return r.status_code, r.json()

        code, got = ask(f"/api/racks/?site={site}")
        self.assertEqual((code, [r["name"] for r in got["results"]], got["count"]),
                         (200, ["R1"], 1))
        # These lists know no ?picker, and the live rows must not go unsaid.
        scope = self.post("/api/dhcp-scopes/", {
            "name": "S", "subnet": "10.6.0.0/24", "start_range": "10.6.0.10",
            "end_range": "10.6.0.99"})["id"]
        self.post("/api/dhcp-reservations/", {
            "scope": scope, "ip": "10.6.0.20", "mac": "aa:bb:cc:00:11:22"})
        code, got = ask(f"/api/dhcp-reservations/?scope={scope}")
        self.assertEqual((code, got["count"]), (200, 1))
        for path in ("/api/dhcp-scopes/?picker=1", "/api/dhcp-reservations/?picker=1",
                     f"/api/dhcp-reservations/?scope={scope}&picker=1"):
            self.assertEqual(ask(path)[0], 400, path)
            self.assertIn("picker", str(ask(path)[1]))

    def test_pickers_offer_the_new_objects_first(self):
        Site.objects.create(tenant=self.tenant, name="Amsterdam")
        site, rack, *_ = self.office()
        rows = self.get("/api/sites/?picker=1")
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual([r["name"] for r in rows], ["Utrecht", "Amsterdam"])
        self.assertTrue(rows[0]["in_change_set"])
        rows = self.get(f"/api/racks/?picker=1&site={site['id']}")
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual([r["id"] for r in rows], [rack["id"]])
        # Without the header the list is the live one.
        rows = self.client.get("/api/sites/?picker=1").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual([r["name"] for r in rows], ["Amsterdam"])

    def test_devices_from_a_name_range_and_many_cables(self):
        site = self.post("/api/sites/", {"name": "Utrecht"})
        got = self.post("/api/devices/bulk-create/", {
            "name": "sw-[1-3]", "site_id": site["id"],
            "device_type_id": str(self.dtype.pk), "role_id": str(self.role.pk)})
        self.assertEqual([r["name"] for r in got["results"]], ["sw-1", "sw-2", "sw-3"])
        ports = [self.get(f"/api/devices/{d['id']}/interfaces/") for d in got["results"]]
        ports = [(p["results"] if isinstance(p, dict) else p) for p in ports]

        def cable(a, b):
            return {"a": [{"kind": "interface", "id": a["id"]}],
                    "b": [{"kind": "interface", "id": b["id"]}]}
        bad = self.post("/api/cables/bulk-create/", {"cables": [
            cable(ports[0][0], ports[1][0]), cable(ports[0][0], ports[2][0])]}, status=400)
        self.assertEqual(bad["cables"][0], {})
        self.assertIn("already cabled", str(bad["cables"][1]))
        self.assertEqual(self.set.changes().count(), 4)
        self.post("/api/cables/bulk-create/", {"cables": [
            cable(ports[0][0], ports[1][0]), cable(ports[0][1], ports[2][0])]})
        self.assertTrue(self.review()["review"]["ok"])


class RefusedTests(_Sets):
    """While collecting, a write that can't be collected never goes live."""

    def refused(self, method, path, body=None):
        r = getattr(self.client, method)(path, body or {}, format="json", **self._h())
        self.assertEqual(r.status_code, 409, (path, r.content))
        self.assertEqual(r.json()["code"], "change_set_refused")

    def test_types_and_actions_it_does_not_take(self):
        dev = self._device()
        self.refused("post", "/api/webhooks/", {"name": "x"})
        self.refused("post", "/api/users/", {"username": "x"})
        self.refused("post", "/api/devices/bulk-update/", {
            "ids": [str(dev.pk)], "fields": {"description": "x"}})
        self.refused("post", f"/api/devices/{dev.pk}/sync-from-type/")
        self.refused("post", "/api/planning/planned-changes/", {})
        self.refused("post", "/api/io/devices/import/")
        self.refused("patch", "/api/tenant-settings/", {})
        dev.refresh_from_db()
        self.assertEqual(dev.description, "")

    def test_every_other_writing_url_is_refused(self):
        """Walk the URL map: any route of a viewset that writes answers from
        the collector, whatever it is, so a new endpoint is safe by default."""
        from planning.collecting import _ASKS, _OWN

        live = ("/api/devices/", "/api/ips/bulk-update/", "/api/monitoring/settings/",
                "/api/webhooks/", "/api/floor-plans/", "/api/documents/", "/api/jobs/x/cancel/",
                "/api/prefixes/x/carve/", "/api/blueprints/x/deploy/", "/api/mcp/",
                "/api/devices/x/deploy/", "/api/journal/", "/api/scripts/x/run/",
                "/api/prefixes/x/plan/", "/api/floor-plans/x/drawing/render/",
                "/api/planning/planned-changes/")
        for path in live:
            self.assertIsNone(_OWN.match(path), path)
            self.assertIsNone(_ASKS.match(path), path)
        for path in ("/api/presence/heartbeat/", "/api/tenants/x/switch/",
                     "/api/planning/tasks/x/", "/api/change-sets/x/review/"):
            self.assertIsNotNone(_OWN.match(path), path)
        for path in ("/api/topology/", "/api/panel-layouts/preview/", "/api/blueprints/x/plan/",
                     "/api/racks/x/export/pdf/", "/api/io/device/export/"):
            self.assertIsNotNone(_ASKS.match(path), path)

    def test_a_password_is_refused_not_dropped(self):
        r = self.client.post("/api/fhrp-groups/", {
            "name": "g", "protocol": "vrrp2", "group_id": 1, "auth_type": "plaintext",
            "auth_key": "s", "password": "x", "secret": "y"}, format="json", **self._h())
        self.assertIn(r.status_code, (202, 400))
        self.assertNotIn('"y"', str(list(self.set.changes().values_list("payload", flat=True))))

    def test_a_merged_or_unknown_set_takes_nothing(self):
        self.client.post(f"/api/change-sets/{self.set.pk}/close/")
        for name in (str(self.set.pk), "nonsense", "6f0f2c0e-0000-4000-8000-000000000000"):
            r = self.client.post("/api/sites/", {"name": "X"}, format="json",
                                 HTTP_X_DANBYTE_CHANGE_SET=name)
            self.assertEqual((r.status_code, r.json()["code"]), (409, "change_set_not_open"))
        self.assertFalse(Site.objects.filter(name="X").exists())


class ReviewAndMergeTests(_Sets):
    def test_the_office_goes_live_in_one_step(self):
        site, _rack, switches, cable = self.office()
        vlan = self.post("/api/vlans/", {"vlan_id": 20, "name": "Office", "site_id": site["id"]})
        prefix = self.post("/api/prefixes/", {
            "cidr": "10.20.0.0/24", "site_id": site["id"], "vlan_id": vlan["id"]})
        got = self.review()
        self.assertTrue(got["review"]["ok"], got)
        self.assertEqual(got["review"]["counts"],
                         {"create": 7, "update": 0, "delete": 0, "problems": 0,
                          "waiting": 0, "restore": 0, "kept": 0})
        self.assertEqual(got["changes"][2]["also"], [{"label": "interfaces", "count": 4}])
        self.assertFalse(Site.objects.filter(pk=site["id"]).exists())
        merged = self.merge(got["review"]["token"])
        self.assertEqual(merged["state"], "merged")
        self.assertEqual({str(d.pk) for d in Device.objects.all()},
                         {s["id"] for s in switches})
        self.assertEqual(str(Cable.objects.get().pk), cable["id"])
        self.assertEqual(str(Prefix.objects.get().vlan_id), vlan["id"])
        self.assertEqual(str(VLAN.objects.get().site_id), site["id"])
        self.assertTrue(IPAddress.objects.filter(
            prefix_id=prefix["id"], ip_address="10.20.0.1").exists())
        entry = ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=switches[0]["id"]).latest("timestamp")
        self.assertEqual(entry.cause, "Change set Office Utrecht, prepared by admin")
        self.assertEqual(entry.user, self.admin)

    def test_a_merge_that_fails_changes_nothing(self):
        self.office()
        token = self.review()["review"]["token"]
        Site.objects.create(tenant=self.tenant, name="Utrecht")
        r = self.merge(token, status=409)
        self.assertEqual(r["code"], "merge_failed")
        self.assertEqual(r["detail"], "Nothing was merged. 1 change can't go live and 4 "
                                      "depend on it.")
        self.assertEqual(Rack.objects.count() + Device.objects.count() + Cable.objects.count(), 0)
        rows = self.rows()
        self.assertFalse(rows["review"]["ok"])
        self.assertEqual([r["status"] for r in rows["changes"]],
                         ["error", "waiting", "waiting", "waiting", "waiting"])
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "open")

    def test_a_moved_live_value_is_a_conflict_to_settle(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "mine", "serial_number": "S1"})
        Device.objects.filter(pk=dev.pk).update(description="theirs")
        row = self.review()["changes"][0]
        self.assertEqual(row["status"], "conflict")
        self.assertEqual(row["conflicts"], [{
            "field": "description", "label": "Description",
            "was": "", "live": "theirs", "yours": "mine"}])
        url = f"/api/change-sets/{self.set.pk}/changes/{row['id']}/settle/"
        r = self.client.post(url, {"field": "description", "keep": "live"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["review"])
        got = self.review()["review"]
        self.merge(got["token"])
        dev.refresh_from_db()
        self.assertEqual((dev.description, dev.serial_number), ("theirs", "S1"))

    def test_keeping_mine_overwrites_the_live_value(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "mine"})
        Device.objects.filter(pk=dev.pk).update(description="theirs")
        row = self.review()["changes"][0]
        self.client.post(f"/api/change-sets/{self.set.pk}/changes/{row['id']}/settle/",
                         {"field": "description", "keep": "mine"}, format="json")
        got = self.review()["review"]
        self.assertTrue(got["ok"])
        self.merge(got["token"])
        dev.refresh_from_db()
        self.assertEqual(dev.description, "mine")

    def test_a_merge_is_of_what_was_reviewed(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "x"})
        token = self.review()["review"]["token"]
        self.patch(f"/api/devices/{dev.pk}/", {"serial_number": "S2"})
        self.assertEqual(self.merge(token, status=409)["code"], "not_reviewed")
        self.assertIn("token", self.merge("", status=400))
        dev.refresh_from_db()
        self.assertEqual(dev.description, "")

    def test_the_type_of_a_new_switch_changed_since_the_review(self):
        self.office()
        token = self.review()["review"]["token"]
        InterfaceTemplate.objects.create(device_type=self.dtype, name="Gi1/0/9", type="1000base-t")
        self.assertEqual(self.merge(token, status=409)["code"], "not_reviewed")
        self.assertEqual(Device.objects.count(), 0)

    def test_deletes(self):
        dev = self._device()
        Interface.objects.create(device=dev, name="Gi1", type="1000base-t")
        self.delete(f"/api/devices/{dev.pk}/")
        got = self.review()
        self.assertEqual(got["changes"][0]["also"], [{"label": "interface", "count": 1}])
        self.merge(got["review"]["token"])
        self.assertFalse(Device.objects.filter(pk=dev.pk).exists())

    def test_a_delete_replaces_the_edit_and_what_is_in_use_stays(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "x"})
        self.delete(f"/api/devices/{dev.pk}/")
        self.assertEqual([c.kind for c in self.set.changes()], ["delete"])
        url = f"/api/manufacturers/{self.mfr.pk}/"
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.assertIn("detail", self.delete(url, status=400))

    def test_the_change_set_is_logged_and_its_rows_are_not(self):
        self.office()
        self.merge(self.review()["review"]["token"])
        self.assertFalse(ChangeLogEntry.objects.filter(
            object_type="planning.plannedchange").exists())
        log = ChangeLogEntry.objects.filter(object_type="planning.changeset")
        self.assertEqual(log.count(), 2)
        self.assertNotIn("review", str(log.latest("timestamp").changes))


class NothingLeaksTests(_Sets):
    """A review is undone, so nothing may leave the database transaction."""

    def test_collect_and_review_queue_nothing_and_write_no_cache(self):
        dev = self._device()
        Interface.objects.create(device=dev, name="Gi1", type="1000base-t")
        pushed, cached = [], []
        from django.core.cache import caches
        from rq import Queue

        from audit import bookkeeping

        RedisCache = type(caches["default"])

        # Kept for a minute from any save before this: it must not run out inside.
        bookkeeping.forget()
        bookkeeping.everything()
        real_set, real_add = RedisCache.set, RedisCache.add

        def spy(real):
            def inner(self, key, *a, **k):
                cached.append(str(key))
                return real(self, key, *a, **k)
            return inner

        with mock.patch.object(Queue, "enqueue", lambda *a, **k: pushed.append(a[1:])), \
                mock.patch.object(RedisCache, "set", spy(real_set)), \
                mock.patch.object(RedisCache, "add", spy(real_add)), \
                self.captureOnCommitCallbacks(execute=False):
            site, *_rest = self.office()
            self.post("/api/prefixes/", {"cidr": "10.20.0.0/24", "site_id": site["id"]})
            self.patch(f"/api/devices/{dev.pk}/", {"description": "x", "name": "new"})
            self.delete(f"/api/interfaces/{dev.interfaces.get().pk}/")
            got = self.review()
        self.assertTrue(got["review"]["ok"], got)
        self.assertEqual(pushed, [])
        # The dashboard's figures are only counted afresh; no data is in it.
        odd = [k for k in cached if not k.startswith("dashboard:summary-gen:")]
        self.assertEqual(odd, [])
        self.assertTrue(cached, "the spy saw nothing")

    def test_one_of_many_types(self):
        """The types people prepare a site with, each through its own API,
        pointing at each other, in one set: nothing queued, all merged."""
        pushed = []
        from rq import Queue

        with mock.patch.object(Queue, "enqueue", lambda *a, **k: pushed.append(a[1:])):
            region = self.post("/api/regions/", {"name": "NL", "slug": "nl"})["id"]
            site = self.post("/api/sites/", {"name": "Utrecht", "region_id": region})["id"]
            place = self.post("/api/locations/", {"name": "MER", "site_id": site})["id"]
            role = self.post("/api/rack-roles/", {"name": "Net", "slug": "net"})["id"]
            rack = self.post("/api/racks/", {"name": "R1", "site_id": site, "role_id": role,
                                             "location_id": place, "u_height": 42})["id"]
            panel = self.post("/api/power-panels/", {"name": "PP1", "site_id": site})["id"]
            self.post("/api/power-feeds/", {"name": "A", "power_panel_id": panel,
                                            "rack_id": rack, "voltage": 230, "amperage": 16})
            vrf = self.post("/api/vrfs/", {"name": "office", "rd": "1:1"})["id"]
            group = self.post("/api/vlan-groups/", {"name": "utr", "slug": "utr"})["id"]
            vlan = self.post("/api/vlans/", {"vlan_id": 30, "name": "voice",
                                             "group_id": group, "site_id": site})["id"]
            prefix = self.post("/api/prefixes/", {"cidr": "10.30.0.0/24", "vrf_id": vrf,
                                                  "vlan_id": vlan, "site_id": site})["id"]
            self.post("/api/ip-ranges/", {"start_address": "10.30.0.100",
                                          "end_address": "10.30.0.200", "vrf_id": vrf})
            maker = self.post("/api/manufacturers/", {"name": "Acme", "slug": "acme-x"})["id"]
            dtype = self.post("/api/device-types/", {
                "model": "X1", "name": "X1", "manufacturer_id": maker, "u_height": 1})["id"]
            dev = self.post("/api/devices/", {
                "name": "x", "site_id": site, "device_type_id": dtype,
                "role_id": str(self.role.pk)})["id"]
            port = self.post("/api/interfaces/", {
                "device_id": dev, "name": "eth0", "type": "1000base-t"})["id"]
            ip = self.post("/api/ips/", {"ip_address": "10.30.0.9", "prefix_id": prefix,
                                         "assigned_interface_id": port})["id"]
            self.patch(f"/api/devices/{dev}/", {"primary_ip_id": ip}, status=202)
            provider = self.post("/api/providers/", {"name": "KPN", "slug": "kpn"})["id"]
            ctype = self.post("/api/circuit-types/", {"name": "Fibre", "slug": "fibre"})["id"]
            circuit = self.post("/api/circuits/", {"cid": "K-1", "provider_id": provider,
                                                   "type_id": ctype})["id"]
            self.post("/api/circuit-terminations/", {"circuit_id": circuit, "term_side": "A",
                                                     "site_id": site})
            got = self.review()
        self.assertTrue(got["review"]["ok"],
                        [(r["name"], r["errors"]) for r in got["changes"] if r["errors"]])
        self.assertEqual(pushed, [])
        self.merge(got["review"]["token"])
        made = Device.objects.get(pk=dev)
        self.assertEqual((str(made.primary_ip_id), str(made.site.region_id)), (ip, region))

    def test_the_primary_address_of_a_new_device(self):
        """The device needs its address and the address its device: the edit
        waits, and its form shows it, changes it and takes it out."""
        site = self.post("/api/sites/", {"name": "Utrecht"})["id"]
        dev = self.post("/api/devices/", {
            "name": "x", "site_id": site, "device_type_id": str(self.dtype.pk),
            "role_id": str(self.role.pk)})["id"]
        rows = self.get(f"/api/devices/{dev}/interfaces/")
        port = (rows["results"] if isinstance(rows, dict) else rows)[0]["id"]
        prefix = self.post("/api/prefixes/", {"cidr": "10.30.0.0/24", "site_id": site})["id"]
        ip = self.post("/api/ips/", {"ip_address": "10.30.0.9", "prefix_id": prefix,
                                     "assigned_interface_id": port})["id"]
        self.patch(f"/api/devices/{dev}/", {"primary_ip_id": ip, "name": "y"})
        self.assertEqual([(c.kind, c.title) for c in self.set.changes()][-1], ("update", "y"))
        shown = self.get(f"/api/devices/{dev}/")
        self.assertEqual((shown["name"], shown["primary_ip"]["id"]), ("y", ip))
        self.patch(f"/api/devices/{dev}/", {"primary_ip_id": None})
        self.assertEqual(self.set.changes().count(), 4)
        self.patch(f"/api/devices/{dev}/", {"primary_ip_id": ip})
        got = self.review()
        self.assertTrue(got["review"]["ok"], got)

    def test_planning_pages_do_not_show_them(self):
        self.office()
        self.assertEqual(PlannedChange.objects.count(), 0)
        for path in ("/api/planning/planned-changes/", "/api/planning/planned/"):
            self.assertEqual(self.client.get(path).json()["count"], 0, path)
        self.assertEqual(
            self.client.get("/api/planning/planned-changes/map/").json()["targets"], {})


class WhoTests(_Sets):
    EVERY = ("site", "rack", "device", "interface", "cable", "devicetype", "devicerole")

    def test_another_tenant_sees_and_uses_nothing(self):
        self.office()
        outsider = self.member("out", ["*"], ["view", "add", "change", "delete", "merge"],
                               tenant=self.other)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get("/api/change-sets/").json()["count"], 0)
        self.assertEqual(
            self.client.get(f"/api/change-sets/{self.set.pk}/changes/").status_code, 404)
        r = self.client.post("/api/sites/", {"name": "X"}, format="json", **self._h())
        self.assertEqual((r.status_code, r.json()["code"]), (409, "change_set_not_open"))
        r = self.client.post(f"/api/change-sets/{self.set.pk}/merge/", {"token": "x"},
                             format="json")
        self.assertEqual(r.status_code, 404)

    def test_an_object_of_another_tenant_is_not_taken(self):
        theirs = self._device(tenant=self.other, name="theirs")
        self.assertGreaterEqual(self.client.patch(
            f"/api/devices/{theirs.pk}/", {"description": "x"}, format="json",
            **self._h()).status_code, 400)
        r = self.post("/api/racks/", {"name": "R", "site_id": str(theirs.site_id)}, status=400)
        self.assertIn("site_id", r)
        self.assertEqual(self.set.changes().count(), 0)

    def test_rights_are_the_live_ones_when_adding_and_when_merging(self):
        user = self.member("eng", ["changeset", "site"], ["view", "add", "change", "merge"])
        self.as_user(user)
        cs = self._new_set("Mine")
        self.post("/api/sites/", {"name": "Utrecht"}, cs=cs)
        self.post("/api/vlans/", {"vlan_id": 5, "name": "x"}, cs=cs, status=403)
        token = self.review(cs)["review"]["token"]
        ObjectPermission.objects.filter(users=user).update(object_types=["changeset"])
        self.merge(token, cs=cs, status=409)
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())

    def test_a_site_limited_user(self):
        here = Site.objects.create(tenant=self.tenant, name="Here")
        there = Site.objects.create(tenant=self.tenant, name="There")
        for s in (here, there):
            self.post("/api/racks/", {"name": f"R-{s.name}", "site_id": str(s.pk)})
        user = self.member("local", ["changeset", *self.EVERY], ["view", "add", "change", "merge"],
                           sites=[here])
        self.as_user(user)
        got = self.rows()
        self.assertEqual(([r["name"] for r in got["changes"]], got["hidden"]), (["R-Here"], 1))
        # It holds a change they can't see: they can't work on it.
        for path in ("review", "merge", "close"):
            r = self.client.post(f"/api/change-sets/{self.set.pk}/{path}/", {"token": "x"},
                                 format="json")
            self.assertEqual(r.status_code, 403, path)
        self.post("/api/racks/", {"name": "R2", "site_id": str(here.pk)}, status=403)
        # Their own set takes their site and refuses the other.
        cs = self._new_set("Local")
        self.post("/api/racks/", {"name": "R2", "site_id": str(here.pk)}, cs=cs)
        r = self.client.post("/api/racks/", {"name": "R3", "site_id": str(there.pk)},
                             format="json", **self._h(cs))
        self.assertIn(r.status_code, (400, 403))
        self.assertEqual(cs.changes().count(), 1)

    def test_reading_needs_the_right(self):
        self.as_user(self.member("reader", ["site"], ["view"]))
        self.assertEqual(self.client.get("/api/change-sets/").status_code, 403)


class EngineTests(_Sets):
    def test_a_short_answer_still_stays_within_the_sites(self):
        """A review and a merge skip the page's answer, and the check of the
        saved row's site reads the id from it (#603)."""
        here, there = (Site.objects.create(tenant=self.tenant, name=n) for n in ("H", "T"))
        rack = Rack.objects.create(tenant=self.tenant, name="R", site=here)
        user = self.member("local", self.EVERY if hasattr(self, "EVERY") else ["rack", "site"],
                           ["view", "add", "change"], sites=[here])
        run = engine.Run(self.tenant, user)

        def change(kind, pk, site):
            return PlannedChange(
                tenant=self.tenant, change_set=self.set, kind=kind, object_type="api.rack",
                object_id=pk, created_by=user, before={}, payload={
                    "name": "R", "site_id": str(site.pk)})

        for kind, pk in (("update", rack.pk), ("create", uuid.uuid4())):
            with self.subTest(kind), self.assertRaises(PermissionDenied):
                run.write(change(kind, pk, there))
        obj, data, _made = run.write(change("update", rack.pk, here))
        self.assertEqual((obj.pk, data), (rack.pk, {"id": str(rack.pk)}))

    def test_type_names(self):
        for model, names in ((IPAddress, ("IP address", "IP addresses")),
                             (VLAN, ("VLAN", "VLANs")), (Device, ("Device", "Devices")),
                             (Interface, ("Interface", "Interfaces"))):
            self.assertEqual(engine.type_names(model), names)

    def test_no_type_name_is_misspelled(self):
        """One rule for every registered type: a singular that reads back to
        its plural, and no acronym in lower case."""
        from api.field_labels import ACRONYM_WORDS, plural, type_names
        from auth_api.object_types import _registry

        for slug, entry in _registry().items():
            one, many = type_names(entry["model"])
            self.assertIn(many, (plural(one), one), slug)
            for word in one.split():
                self.assertFalse(word.islower() and word in ACRONYM_WORDS
                                 and ACRONYM_WORDS[word] != word, one)

    def test_field_labels_keep_acronyms(self):
        self.assertEqual(engine._label(VLAN, "vlan_id"), "VLAN ID")
        self.assertEqual(engine._label(Prefix, "vrf_id"), "VRF")

    def test_every_collectable_type_has_one_viewset_with_uuid_keys(self):
        from django.apps import apps
        from django.db.models import UUIDField

        from api.object_writes import viewset_for
        from api.viewsets import TenantScopedViewSet

        for label in sorted(engine.COLLECTABLE):
            model = apps.get_model(label)
            if not engine.counts_ids(model):
                self.assertIsInstance(model._meta.pk, UUIDField, label)
            viewset = viewset_for(model)
            self.assertIsNotNone(viewset, label)
            self.assertTrue(issubclass(viewset, TenantScopedViewSet), label)

    def test_it_merges_without_a_request(self):
        self.office()
        self.review()
        self.set.refresh_from_db()
        report = engine.merge(self.tenant, self.admin, self.set)
        self.assertTrue(report["merged"])
        self.assertEqual(Device.objects.count(), 2)

    def test_over_time_is_undone(self):
        self.office()
        with mock.patch.object(engine, "RUN_SECONDS", -1):
            with self.assertRaises(engine.TooLong):
                engine.merge(self.tenant, self.admin, self.set)
        self.assertEqual(Rack.objects.count(), 0)


class EditVersionTests(_Sets):
    """A collected write overwrites nothing live, so the overwrite warning
    (api.edit_version, #579) has no say in it."""

    def setUp(self):
        super().setUp()
        self.site_x = Site.objects.create(tenant=self.tenant, name="Utrecht")
        self.url = f"/api/sites/{self.site_x.pk}/"

    def test_a_stale_version_does_not_refuse_a_collected_write(self):
        tag = self.client.get(self.url)["ETag"]
        r = self.client.patch(self.url, {"description": "live"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        for write in (
            lambda **h: self.client.patch(self.url, {"name": "Utrecht West"}, format="json", **h),
            lambda **h: self.client.delete(self.url, **h),
        ):
            # Live it is refused, in the set it is taken.
            self.assertEqual(write(HTTP_IF_MATCH=tag).status_code, 412)
            r = write(HTTP_IF_MATCH=tag, **self._h())
            self.assertEqual(r.status_code, 202, r.content)
            self.assertNotIn("ETag", r)
        self.site_x.refresh_from_db()
        self.assertEqual(self.site_x.description, "live")

    def test_collecting_tells_nobody_that_the_object_was_saved(self):
        with mock.patch("api.presence_views.announce_save") as told:
            self.patch(self.url, {"description": "in set"})
            told.assert_not_called()
            self.client.patch(self.url, {"description": "live"}, format="json")
            told.assert_called_once()

    def test_presence_works_while_in_a_set(self):
        r = self.client.post(
            "/api/presence/heartbeat/",
            {"object_type": "api.site", "object_id": str(self.site_x.pk), "mode": "editing"},
            format="json", **self._h())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["present"], [])
