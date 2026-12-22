"""Undoing a merged change set (planning.undo): everything back as it was, with
its ids, and nothing lost that somebody made since."""
from __future__ import annotations

import uuid
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.utils import timezone
from rq import Queue

from api.models import (
    VLAN,
    VRF,
    Cable,
    Device,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
    Rack,
    Site,
    VirtualChassis,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from core.models import Tag, TenantSettings
from customization.models import CustomField
from integrations.models import Webhook

from . import undo as undoing
from .models import ChangeSet, MergeCopy
from .tests_change_sets import _Sets

ALL = ["view", "add", "change", "delete"]


def snapshot(*labels) -> dict:
    """Every row of these tables, but for the moment it was last saved."""
    out = {}
    for label in labels:
        model = apps.get_model(label)
        cols = [f for f in undoing.columns(model) if f.name not in ("updated_at",)]
        out[label] = {str(o.pk): undoing.row_of(o, cols) for o in model._base_manager.all()}
    return out


DOMAIN = ("api.site", "api.rack", "api.device", "api.interface", "api.cable",
          "api.cabletermination", "api.prefix", "api.ipaddress", "api.vlan", "api.vrf",
          "api.interface_tagged_vlans", "core.tag", "core.taggeditem", "api.virtualchassis",
          "api.site_vrfs", "customization.customfield")


class _Undo(_Sets):
    maxDiff = None

    def go(self, cs=None):
        got = self.review(cs)
        self.assertTrue(got["review"]["ok"], [
            (r["name"], r["errors"], r["conflicts"]) for r in got["changes"]
            if r["status"] != "ok"])
        self.merge(got["review"]["token"], cs)

    def undo(self, cs=None, status=201):
        r = self.client.post(f"/api/change-sets/{(cs or self.set).pk}/undo/")
        self.assertEqual(r.status_code, status, r.content)
        return ChangeSet.objects.get(pk=r.json()["id"]) if status == 201 else r.json()

    def undone(self, cs=None):
        """Undo it, or merge it again; every change must have been ready."""
        undo = self.undo(cs)
        got = self.rows(undo)
        self.assertTrue(got["review"]["ok"], [
            (r["name"], r["errors"], r["conflicts"]) for r in got["changes"]
            if r["status"] != "ok"])
        self.merge(got["review"]["token"], undo)
        return undo

    def detail(self, cs=None):
        return self.client.get(f"/api/change-sets/{(cs or self.set).pk}/").json()

    def settle(self, undo, row, keep, field="object"):
        r = self.client.post(
            f"/api/change-sets/{undo.pk}/changes/{row['id']}/settle/",
            {"field": field, "keep": keep}, format="json")
        self.assertEqual(r.status_code, 200, r.content)


class WholeTests(_Undo):
    def test_what_was_added_is_gone_again(self):
        # A container the new prefix is carved from: its address moves in and
        # must move back out, and the gateway made with the prefix must go.
        old = Prefix.objects.create(tenant=self.tenant, cidr="10.20.0.0/16")
        IPAddress.objects.create(tenant=self.tenant, prefix=old, ip_address="10.20.0.9")
        Site.objects.create(tenant=self.tenant, name="Untouched")
        before = snapshot(*DOMAIN)
        site, *_rest = self.office()
        tag = self.post("/api/tags/", {"name": "utr", "slug": "utr"})["id"]
        vlan = self.post("/api/vlans/", {"vlan_id": 20, "name": "Office", "site_id": site["id"],
                                         "tag_ids": [tag]})["id"]
        self.post("/api/prefixes/", {"cidr": "10.20.0.0/24", "site_id": site["id"],
                                     "vlan_id": vlan})
        self.go()
        self.assertEqual(IPAddress.objects.get(ip_address="10.20.0.9").prefix.cidr,
                         "10.20.0.0/24")
        undo = self.undone()
        self.assertEqual(snapshot(*DOMAIN), before)
        got = self.detail()
        self.assertEqual((got["state"], got["undone_by_username"]),
                         ("undone", "admin"))
        self.assertEqual(self.detail(undo)["origin"]["name"], "Office Utrecht")
        self.assertEqual(self.rows()["events"][0]["kind"], "undone")
        self.assertIn("part of Office Utrecht", str(self.undo(undo, status=400)))

    def test_what_was_changed_is_as_before(self):
        for key in ("owner", "floor"):
            CustomField.objects.create(
                tenant=self.tenant, key=key, label=key.title(), type="text",
                applies_to=["device"])
        InterfaceTemplate.objects.create(
            device_type=self.dtype, name="{position}/0/9", type="1000base-t")
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="stack")
        a, b = (Tag.objects.create(tenant=self.tenant, name=n, slug=n) for n in "ab")
        dev = self._device()
        Device.objects.filter(pk=dev.pk).update(
            device_type=self.dtype, virtual_chassis=vc, vc_position=1,
            custom_fields={"owner": "noc", "floor": "1"}, description="old")
        dev.tags.add(a)
        port = Interface.objects.create(device=dev, name="1/0/9", type="1000base-t")
        far = Interface.objects.create(device=dev, name="mgmt", type="1000base-t")
        vlan = VLAN.objects.create(tenant=self.tenant, vlan_id=7, name="v")
        before = snapshot(*DOMAIN)
        self.patch(f"/api/devices/{dev.pk}/", {
            "description": "", "vc_position": 2, "tag_ids": [b.pk],
            "custom_fields": {"owner": "", "floor": "2"}})
        self.patch(f"/api/interfaces/{far.pk}/", {"mode": "tagged",
                                                  "tagged_vlan_ids": [str(vlan.pk)]})
        self.go()
        port.refresh_from_db()
        self.assertEqual(port.name, "2/0/9")
        self.undone()
        after = snapshot(*DOMAIN)
        for rows in (before["core.taggeditem"], after["core.taggeditem"],
                     before["api.interface_tagged_vlans"], after["api.interface_tagged_vlans"]):
            for row in rows.values():
                row.pop("id")
        self.assertEqual(sorted(map(str, before.pop("core.taggeditem").values())),
                         sorted(map(str, after.pop("core.taggeditem").values())))
        self.assertEqual(after, before)

    def test_what_was_deleted_comes_back_with_its_ids(self):
        dev = self._device(name="core")
        other = self._device(name="edge")
        tag = Tag.objects.create(tenant=self.tenant, name="t", slug="t")
        dev.tags.add(tag)
        vlan = VLAN.objects.create(tenant=self.tenant, vlan_id=7, name="v", site=dev.site)
        vrf = VRF.objects.create(tenant=self.tenant, name="red")
        dev.site.vrfs.add(vrf)
        ports = [Interface.objects.create(device=d, name="Gi1", type="1000base-t")
                 for d in (dev, other)]
        ports[1].tagged_vlans.add(vlan)
        r = self.client.post("/api/cables/", {
            "a": [{"kind": "interface", "id": str(ports[0].pk)}],
            "b": [{"kind": "interface", "id": str(ports[1].pk)}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", vlan=vlan,
                                       site=other.site)
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="10.0.0.5",
                                      assigned_interface=ports[0])
        Device.objects.filter(pk=dev.pk).update(primary_ip=ip)
        before = snapshot(*DOMAIN)
        for path in (f"cables/{r.json()['id']}", f"devices/{dev.pk}", f"vlans/{vlan.pk}",
                     f"sites/{dev.site_id}"):
            self.delete(f"/api/{path}/")
        self.go()
        self.assertFalse(Device.objects.filter(pk=dev.pk).exists())
        prefix.refresh_from_db()
        self.assertIsNone(prefix.vlan_id)
        undo = self.undo()
        got = self.rows(undo)
        self.assertEqual([r["kind"] for r in got["changes"]], ["restore"] * 4)
        self.assertEqual(self.detail(undo)["counts"]["restore"], 4)
        self.assertIn("Puts back", str([r["notes"] for r in got["changes"]]))
        self.assertEqual([(r["name"], r["errors"]) for r in got["changes"] if r["errors"]], [])
        self.merge(got["review"]["token"], undo)
        self.assertEqual(snapshot(*DOMAIN), before)

    def test_every_table_is_as_it_was(self):
        """Deletes with all kinds of cascades, compared over every table a
        copy covers, not over the ones thought of here."""
        site = Site.objects.create(tenant=self.tenant, name="HQ")

        def make(path, **body):
            r = self.client.post(f"/api/{path}/", body, format="json")
            self.assertEqual(r.status_code, 201, (path, r.content))
            return r.json()["id"]

        role = str(self.role.pk)
        dev = make("devices", name="host", site_id=str(site.pk), role_id=role,
                   device_type_id=str(self.dtype.pk))
        rear = make("rear-ports", device_id=dev, name="R1", type="lc", positions=2)
        make("front-ports", device_id=dev, name="F1", type="lc", rear_port_id=rear,
             rear_port_position=1)
        make("power-ports", device_id=dev, name="PSU1", type="iec-60320-c14")
        make("inventory-items", device_id=dev, name="Fan")
        make("services", device_id=dev, name="ssh", protocol="tcp", ports=[22])
        ctype = make("cluster-types", name="KVM", slug="kvm")
        cluster = make("clusters", name="C", type_id=ctype, site_id=str(site.pk))
        vm = make("virtual-machines", name="vm1", cluster_id=cluster)
        nic = make("vm-interfaces", vm_id=vm, name="eth0")
        vrf = make("vrfs", name="red", rd="1:1")
        rt = make("route-targets", name="65000:1")
        self.client.patch(f"/api/vrfs/{vrf}/", {"import_target_ids": [rt]}, format="json")
        prefix = make("prefixes", cidr="10.9.0.0/24", vrf_id=vrf, site_id=str(site.pk))
        make("ips", ip_address="10.9.0.7", prefix_id=prefix, assigned_vm_interface_id=nic)
        pool = make("ip-ranges", start_address="10.9.0.50", end_address="10.9.0.60", vrf_id=vrf)
        provider = make("providers", name="KPN", slug="kpn")
        circuit = make("circuits", cid="K1", provider_id=provider,
                       type_id=make("circuit-types", name="Fibre", slug="fibre"))
        make("circuit-terminations", circuit_id=circuit, term_side="A", site_id=str(site.pk))
        panel = make("power-panels", name="PP", site_id=str(site.pk))
        rack = make("racks", name="R", site_id=str(site.pk), u_height=42)
        feed = make("power-feeds", name="A", power_panel_id=panel, rack_id=rack, voltage=230,
                    amperage=16)
        make("locations", name="MER", site_id=str(site.pk))
        labels = [m._meta.label_lower for m in apps.get_models(include_auto_created=True)
                  if m._meta.managed and undoing.wants(m) == "copy"]
        before = snapshot(*labels)
        for path in (f"devices/{dev}", f"virtual-machines/{vm}", f"clusters/{cluster}",
                     f"prefixes/{prefix}", f"ip-ranges/{pool}", f"vrfs/{vrf}", f"circuits/{circuit}", f"power-feeds/{feed}",
                     f"power-panels/{panel}", f"racks/{rack}", f"sites/{site.pk}"):
            self.delete(f"/api/{path}/")
        self.go()
        self.undone()
        after = snapshot(*labels)
        for label in labels:
            self.assertEqual(after[label], before[label], label)

    def test_it_is_logged_searched_and_told_like_any_change(self):
        dev = self._device(name="core")
        self.delete(f"/api/devices/{dev.pk}/")
        self.go()
        Webhook.objects.create(
            tenant=self.tenant, name="W", object_types=["device"], on_create=True,
            on_update=True, on_delete=True, payload_url="https://example.net/hook")
        told = []
        with mock.patch.object(Queue, "enqueue", lambda _q, f, *a, **k: told.append((f, a))):
            with self.captureOnCommitCallbacks(execute=True):
                undo = self.undo()
            self.assertEqual([a for f, a in told if "webhook" in str(f)], [])
            with self.captureOnCommitCallbacks(execute=True):
                self.merge(self.rows(undo)["review"]["token"], undo)
        self.assertEqual([a[1:4] for f, a in told if "webhook" in str(f)],
                         [("created", "device", str(dev.pk))])
        entry = ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(dev.pk)).latest("timestamp")
        self.assertEqual((entry.action, entry.user), ("create", self.admin))
        self.assertIn("Change set Undo Office Utrecht", entry.cause)
        from api.models import SearchEntry

        self.assertTrue(SearchEntry.objects.filter(object_id=dev.pk).exists())

    def test_an_undo_can_be_undone(self):
        dev = self._device(name="core")
        self.delete(f"/api/devices/{dev.pk}/")
        self.patch(f"/api/sites/{dev.site_id}/", {"description": "empty now"})
        self.post("/api/sites/", {"name": "New"})
        self.go()
        merged = snapshot(*DOMAIN)
        self.undone()
        self.undone()
        self.assertEqual(snapshot(*DOMAIN), merged)


class SinceTests(_Undo):
    """Only what nobody touched since goes back without being asked."""

    def test_a_field_changed_since_is_a_conflict(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "merged", "serial_number": "S1"})
        self.go()
        Device.objects.filter(pk=dev.pk).update(description="by hand")
        undo = self.undo()
        row = self.rows(undo)["changes"][0]
        self.assertEqual(row["conflicts"], [{"field": "description", "label": "Description",
                                             "was": "merged", "live": "by hand", "yours": ""}])
        self.settle(undo, row, "live", "description")
        self.go(undo)
        dev.refresh_from_db()
        self.assertEqual((dev.description, dev.serial_number), ("by hand", ""))

    def test_an_edited_new_object_is_not_deleted_silently(self):
        _site, _rack, switches, _cable = self.office()
        self.go()
        Device.objects.filter(pk=switches[0]["id"]).update(description="patched")
        Interface.objects.filter(device_id=switches[0]["id"], name="Gi1/0/2").update(
            description="uplink")
        undo = self.undo()
        got = self.rows(undo)
        row = next(r for r in got["changes"] if r["name"] == "utr-sw1")
        self.assertEqual({(c["label"], c["live"]) for c in row["conflicts"]},
                         {("Description", "patched"), ("Gi1/0/2 description", "uplink")})
        self.assertFalse(got["review"]["ok"])
        # What it sits in waits for the choice.
        self.assertEqual({r["name"]: r["errors"] for r in got["changes"]
                          if r["status"] == "waiting"},
                         {"R1": ["Waits for utr-sw1."], "Utrecht": ["Waits for utr-sw1."]})
        # Deleting it all the same is a choice of its own, asked again when
        # something else changed.
        self.settle(undo, row, "mine")
        self.assertTrue(self.review(undo)["review"]["ok"])
        Device.objects.filter(pk=switches[0]["id"]).update(description="patched twice")
        got = self.review(undo)
        self.assertFalse(got["review"]["ok"])
        row = next(r for r in got["changes"] if r["name"] == "utr-sw1")
        self.settle(undo, row, "live")
        self.assertTrue(self.review(undo)["review"]["ok"])

    def network(self):
        """An office with VLANs and addresses, merged; one address is on the
        first switch, whose port is in the second VLAN."""
        site, _rack, switches, _cable = self.office()
        sw = switches[0]["id"]
        for n in (10, 20, 30):
            self.post("/api/vlans/", {"vlan_id": n, "name": f"v{n}", "site_id": site["id"]})
        ids = {pc.title: str(pc.object_id) for pc in self.set.changes()}
        vlans = [next(i for t, i in ids.items() if f"v{n}" in t) for n in (10, 20, 30)]
        prefix = self.post("/api/prefixes/", {
            "cidr": "10.20.0.0/24", "site_id": site["id"], "vlan_id": vlans[0]})["id"]
        self.post("/api/prefixes/", {"cidr": "10.30.0.0/24", "site_id": site["id"]})
        self.post("/api/ips/", {"ip_address": "10.20.0.5", "prefix_id": prefix,
                                "assigned_device_id": sw})
        self.go()
        Interface.objects.filter(device_id=sw, name="Gi1/0/2").update(vlan_id=vlans[1])
        return sw

    def by_name(self, undo):
        return {r["name"]: r for r in self.rows(undo)["changes"]}

    def test_keeping_one_keeps_what_it_needs(self):
        sw = self.network()
        before = snapshot(*DOMAIN)
        undo = self.undo()
        rows = self.by_name(undo)
        self.assertEqual({n for n, r in rows.items() if r["status"] == "conflict"},
                         {"utr-sw1"})
        self.settle(undo, rows["utr-sw1"], "live")
        # At once, without another review, and nothing else is asked.
        rows = self.by_name(undo)
        kept = {n for n, r in rows.items() if r["kept"]}
        self.assertEqual(len(kept), 7, kept)
        self.assertTrue({"utr-sw1", "R1", "Utrecht", "10.20.0.0/24"} <= kept)
        self.assertEqual({r["status"] for n, r in rows.items() if n in kept}, {"kept"})
        for name in ("rack R1", "site Utrecht", "prefix 10.20.0.0/24", "v10", "v20"):
            self.assertIn(name, rows["utr-sw1"]["kept"]["also"])
        self.assertNotIn("v30", rows["utr-sw1"]["kept"]["also"])
        self.assertEqual(rows["R1"]["kept"], {"chosen": False, "for": "device utr-sw1"})
        got = self.review(undo)
        self.assertTrue(got["review"]["ok"], got)
        self.assertEqual({r["name"] for r in got["changes"] if r["kept"]}, kept)
        n = self.client.get(f"/api/change-sets/{undo.pk}/").json()["counts"]
        self.assertEqual((n["kept"], n["delete"], got["review"]["counts"]["kept"]),
                         (7, len(rows) - 7, 7))
        # Only what goes is named: not the kept switch, address or VLANs.
        self.assertEqual(got["in_words"], [
            "Deletes 1 VLAN, 1 cable, 1 device and 1 prefix."])
        self.merge(got["review"]["token"], undo)
        # The switch is as it was, with its address, and the rest is gone.
        after = snapshot(*DOMAIN)
        self.assertEqual(after["api.device"], {sw: before["api.device"][sw]})
        ports = {pk: r for pk, r in before["api.interface"].items() if r["device_id"] == sw}
        self.assertEqual(after["api.interface"], ports)
        self.assertEqual({r["cidr"] for r in after["api.prefix"].values()}, {"10.20.0.0/24"})
        self.assertEqual({r["vlan_id"] for r in after["api.vlan"].values()}, {10, 20})
        self.assertEqual(after["api.cable"], {})
        self.assertEqual(IPAddress.objects.get(ip_address="10.20.0.5").assigned_device_id,
                         uuid.UUID(sw))
        self.assertEqual({pc.state for pc in undo.changes() if pc.made.get("kept")},
                         {"cancelled"})

    def test_the_choice_can_be_taken_back(self):
        self.network()
        undo = self.undo()
        row = self.by_name(undo)["utr-sw1"]
        self.settle(undo, row, "live")
        self.settle(undo, row, "ask")
        rows = self.by_name(undo)
        self.assertEqual([n for n, r in rows.items() if r["kept"]], [])
        # What was asked before is asked again, without a review in between.
        self.assertEqual(rows["utr-sw1"]["status"], "conflict")
        # Taking its row out is the same as keeping it.
        r = self.client.post(f"/api/change-sets/{undo.pk}/changes/{row['id']}/remove/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self.by_name(undo)["R1"]["kept"])

    def test_a_kept_object_that_needs_a_deleted_one(self):
        self.network()
        rack = Rack.objects.get(name="R1")
        Rack.objects.filter(pk=rack.pk).update(description="edited")
        undo = self.undo()
        rows = self.by_name(undo)
        # Both chosen off the one review.
        self.settle(undo, rows["R1"], "mine")
        self.settle(undo, rows["utr-sw1"], "live")
        for got in (self.rows(undo), self.review(undo)):
            rows = {r["name"]: r for r in got["changes"]}
            self.assertFalse(got["review"]["ok"])
            self.assertEqual((rows["R1"]["status"], rows["utr-sw1"]["status"]),
                             ("conflict", "conflict"))
            self.assertEqual(rows["R1"]["errors"], [
                "You chose to delete it, but device utr-sw1 needs it and you keep that."])
            self.assertEqual(rows["utr-sw1"]["errors"], [
                "It needs rack R1, which you chose to delete."])
        self.settle(undo, rows["R1"], "live")
        rows = self.by_name(undo)
        self.assertEqual((rows["R1"]["kept"]["chosen"], rows["utr-sw1"]["status"]),
                         (True, "kept"))
        self.assertTrue(self.review(undo)["review"]["ok"])

    def test_a_choice_is_no_way_past_the_review(self):
        self.network()
        undo = self.undo()
        token = self.rows(undo)["review"]["token"]
        self.settle(undo, self.by_name(undo)["utr-sw1"], "live")
        review = self.rows(undo)["review"]
        self.assertEqual((review["ok"], review["stale"], review["token"]), (False, True, ""))
        r = self.client.post(f"/api/change-sets/{undo.pk}/merge/", {"token": token or "x"},
                             format="json")
        self.assertEqual(r.status_code, 409, r.content)

    def test_all_of_it_kept_is_nothing_to_undo(self):
        self.post("/api/sites/", {"name": "A"})
        self.go()
        undo = self.undo()
        self.settle(undo, self.rows(undo)["changes"][0], "live")
        got = self.review(undo)
        self.assertEqual((got["review"]["ok"], got["review"]["errors"]), (
            False, ["All of it is kept, so there is nothing to put back."]))

    def test_what_others_use_is_named(self):
        site, rack, switches, _cable = self.office()
        prefix = self.post("/api/prefixes/", {
            "cidr": "10.20.0.0/24", "site_id": site["id"]})["id"]
        self.go()
        theirs = self._device(name="theirs")
        Device.objects.filter(pk=theirs.pk).update(rack_id=rack["id"])
        far = Interface.objects.create(device=theirs, name="Gi9", type="1000base-t")
        near = Interface.objects.get(device_id=switches[1]["id"], name="Gi1/0/3")
        r = self.client.post("/api/cables/", {
            "label": "C-99", "a": [{"kind": "interface", "id": str(near.pk)}],
            "b": [{"kind": "interface", "id": str(far.pk)}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        IPAddress.objects.create(tenant=self.tenant, prefix_id=prefix, ip_address="10.20.0.77")
        got = self.rows(self.undo())
        said = {r["name"]: r["conflicts"][0]["live"] for r in got["changes"] if r["conflicts"]}
        self.assertEqual(said, {
            "utr-sw2": "cable C-99", "R1": "device theirs",
            "10.20.0.0/24": "IP address 10.20.0.77/24"})
        self.assertTrue(Cable.objects.filter(label="C-99").exists())

    def test_a_new_object_already_deleted_by_hand(self):
        self.post("/api/sites/", {"name": "A"})
        b = self.post("/api/sites/", {"name": "B"})["id"]
        self.go()
        Site.objects.filter(pk=b).delete()
        undo = self.undo()
        got = self.rows(undo)
        self.assertEqual([r["notes"] for r in got["changes"]], [["Already gone"], []])
        self.merge(got["review"]["token"], undo)
        self.assertFalse(Site.objects.filter(name="A").exists())

    def test_a_deleted_object_whose_place_was_taken(self):
        dev = self._device(name="core")
        rack = Rack.objects.create(tenant=self.tenant, name="R", site=dev.site, u_height=42)
        Device.objects.filter(pk=dev.pk).update(rack=rack, position=10, face="front")
        self.delete(f"/api/devices/{dev.pk}/")
        self.go()
        new = self._device(name="new")
        Device.objects.filter(pk=new.pk).update(
            rack=rack, position=10, face="front", site=dev.site)
        row = self.rows(self.undo())["changes"][0]
        self.assertEqual(row["status"], "error", row)
        self.assertIn("Position", str(row["errors"]))
        Device.objects.filter(pk=new.pk).update(name="core", position=20)
        row = self.rows(self.undo())["changes"][0]
        self.assertIn("already exists", str(row["errors"]))
        self.assertFalse(Device.objects.filter(pk=dev.pk).exists())

    def test_a_link_to_what_is_gone_stays_empty_and_is_said(self):
        dev = self._device(name="core")
        rack = Rack.objects.create(tenant=self.tenant, name="R", site=dev.site, u_height=42)
        Device.objects.filter(pk=dev.pk).update(rack=rack)
        self.delete(f"/api/devices/{dev.pk}/")
        self.go()
        rack.delete()
        undo = self.undo()
        self.assertIn("Its Rack no longer exists, so that is left empty",
                      self.rows(undo)["changes"][0]["notes"])
        self.go(undo)
        self.assertIsNone(Device.objects.get(pk=dev.pk).rack_id)

    def test_one_that_fails_halfway_changes_nothing(self):
        dev = self._device(name="core")
        self.office()
        self.delete(f"/api/devices/{dev.pk}/")
        self.patch(f"/api/sites/{dev.site_id}/", {"description": "x"})
        self.go()
        merged = snapshot(*DOMAIN)
        undo = self.undo()
        token = self.rows(undo)["review"]["token"]
        real = undoing.Undoing.put_back
        calls = []

        def fails(self, pc, order):
            calls.append(pc)
            if len(calls) == 5:
                from rest_framework.exceptions import ValidationError
                raise ValidationError("no")
            return real(self, pc, order)

        with mock.patch.object(undoing.Undoing, "put_back", fails):
            self.assertEqual(self.merge(token, undo, status=409)["code"], "merge_failed")
        self.assertEqual(len(calls) >= 5, True)
        self.assertEqual(snapshot(*DOMAIN), merged)
        self.assertEqual(self.detail(undo)["state"], "open")
        self.assertEqual(self.rows()["events"][0]["kind"], "merged")
        self.go(undo)
        self.assertEqual(Device.objects.get().name, "core")


class NotCopiedTests(_Undo):
    def test_secrets_and_rights_are_not_kept_and_the_page_says_so(self):
        from monitoring.models import CheckTemplate, RedfishEndpoint

        dev = self._device(name="core")
        site = dev.site
        RedfishEndpoint.objects.create(tenant=self.tenant, device=dev, host="10.0.0.9",
                                       secret_params={"password": "hunter2"})
        CheckTemplate.objects.first()
        user = self.member("local", ["site"], ["view"], sites=[site])
        self.delete(f"/api/devices/{dev.pk}/")
        self.delete(f"/api/sites/{site.pk}/")
        self.go()
        kept = str(MergeCopy.objects.get(change_set=self.set).data)
        self.assertNotIn("hunter2", kept)
        self.assertNotIn("secret_params", kept)
        undo = self.undo()
        lost = {r["name"]: r["lost"] for r in self.rows(undo)["changes"]}
        self.assertIn("Stored password or key of", str(lost["core"]))
        self.assertIn("who had rights on it", lost[site.name])
        self.go(undo)
        self.assertEqual(RedfishEndpoint.objects.get().secret_params, {})
        self.assertFalse(ObjectPermission.objects.filter(users=user, sites=site).exists())

    def test_the_copy_is_never_in_an_answer(self):
        self.office()
        self.go()
        for path in ("", "changes/", "touched/"):
            r = self.client.get(f"/api/change-sets/{self.set.pk}/{path}")
            self.assertNotIn("left_parts", r.content.decode())


class WhenTests(_Undo):
    def test_merged_before_this_or_too_long_ago(self):
        self.post("/api/sites/", {"name": "A"})
        self.go()
        got = self.detail()["undo"]
        self.assertEqual(got["blocked"], "")
        self.assertTrue(got["until"])
        later = timezone.now() + timedelta(days=undoing.KEEP_DAYS + 1)
        # An undo being prepared holds on to the copy.
        undo = self.undo()
        self.assertEqual(undoing.clean_up(later), 0)
        self.client.post(f"/api/change-sets/{undo.pk}/close/")
        self.assertEqual(undoing.clean_up(later), 1)
        self.assertIsNone(MergeCopy.objects.get().data)
        self.assertIn("30 days", self.detail()["undo"]["blocked"])
        self.assertIn("30 days", str(self.undo(status=400)))
        MergeCopy.objects.all().delete()
        self.assertIn("before merges could be undone", self.detail()["undo"]["blocked"])

    def test_a_merge_goes_on_when_it_cannot_be_followed(self):
        self.post("/api/sites/", {"name": "A"})
        with mock.patch.object(undoing, "written_values", side_effect=RuntimeError("no")), \
                self.assertLogs("planning.undo", "ERROR"):
            self.go()
        self.assertTrue(Site.objects.filter(name="A").exists())
        self.assertIn("could be followed", self.detail()["undo"]["blocked"])

    def test_the_same_undo_is_opened_twice_and_takes_nothing_else(self):
        self.post("/api/sites/", {"name": "A"})
        self.go()
        undo = self.undo()
        self.assertEqual(self.undo().pk, undo.pk)
        r = self.client.post("/api/sites/", {"name": "B"}, format="json", **self._h(undo))
        self.assertEqual(r.status_code, 409)
        self.assertFalse(Site.objects.filter(name="B").exists())

    def test_an_open_set_has_nothing_to_undo(self):
        self.undo(status=400)
        self.assertIsNone(self.detail()["undo"])


class WhoTests(_Undo):
    def test_another_tenant(self):
        self.office()
        self.go()
        self.client.force_login(self.member(
            "out", ["*"], [*ALL, "merge", "approve"], tenant=self.other))
        self.assertEqual(self.client.post(
            f"/api/change-sets/{self.set.pk}/undo/").status_code, 404)

    def test_a_site_limited_person(self):
        here = Site.objects.create(tenant=self.tenant, name="Here")
        there = Site.objects.create(tenant=self.tenant, name="There")
        for s in (here, there):
            self.post("/api/racks/", {"name": f"R-{s.name}", "site_id": str(s.pk)})
        self.go()
        local = self.member("local", ["changeset", "site", "rack", "prefix", "vlan"],
                            [*ALL, "merge"], sites=[here])
        self.as_user(local)
        self.assertEqual(self.client.post(
            f"/api/change-sets/{self.set.pk}/undo/").status_code, 403)
        # All of it at their site, but it must put a link back at another.
        self.client.force_login(self.admin)
        vlan = VLAN.objects.create(tenant=self.tenant, vlan_id=7, name="v", site=here)
        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", vlan=vlan, site=there)
        cs = self._new_set("Second")
        self.delete(f"/api/vlans/{vlan.pk}/", cs)
        self.go(cs)
        self.as_user(local)
        row = self.rows(self.undo(cs))["changes"][0]
        self.assertEqual(row["errors"], [
            "You may not change every Prefix this has to put back."])

    def test_rights_are_those_of_now(self):
        dev = self._device(name="core")
        self.delete(f"/api/devices/{dev.pk}/")
        self.go()
        self.as_user(self.member("weak", ["changeset", "device"],
                                 ["view", "change", "merge"]))
        self.assertEqual(self.client.post(
            f"/api/change-sets/{self.set.pk}/undo/").status_code, 403)
        user = self.member("some", ["changeset"], [*ALL, "merge"])
        self.grant(user, ["device", "site"], ["view", "change"])
        self.as_user(user)
        self.assertEqual(self.rows(self.undo())["changes"][0]["status"], "error")

    def test_the_second_person_approves_an_undo_too(self):
        self.post("/api/sites/", {"name": "A"})
        self.go()
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        undo = self.undo()
        token = self.rows(undo)["review"]["token"]
        self.assertEqual(self.merge(token, undo, status=409)["code"], "not_approved")
        self.assertTrue(Site.objects.filter(name="A").exists())
