"""Overwrite protection: ``ETag`` / ``If-Match`` on single objects (#579)."""
from __future__ import annotations

import threading
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.edit_version import EditVersionMixin, State, tracked_fields
from api.models import (
    VLAN,
    Cable,
    CableTermination,
    Device,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    Service,
    Site,
)
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tag, Tenant
from core.text_testing import without_ids
from customization.models import CustomField
from monitoring.models import Silence


class _TwoPeople(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="T", slug="t")
        self.site = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.anna = self.person("anna", "Anna", "Holm")
        self.ben = self.person("ben", "Ben", "Friis")
        grant = ObjectPermission.objects.create(
            name="all", object_types=["*"], actions=["view", "add", "change", "delete"]
        )
        grant.tenants.add(self.tenant)
        grant.users.add(self.anna, self.ben)
        self.a, self.b = self.client_for(self.anna), self.client_for(self.ben)
        self.device = Device.objects.create(
            tenant=self.tenant, name="sw-01", site=self.site, serial_number="S1"
        )
        self.url = f"/api/devices/{self.device.pk}/"

    def person(self, username, first, last, tenant=None):
        u = User.objects.create_user(
            username, password="x", first_name=first, last_name=last
        )
        UserProfile.objects.create(user=u, role="custom").tenants.add(tenant or self.tenant)
        return u

    def client_for(self, user, tenant=None):
        c = APIClient()
        c.force_login(user)
        s = c.session
        s["current_tenant_id"] = str((tenant or self.tenant).pk)
        s.save()
        return c

    def tag(self, client=None, url=None):
        r = (client or self.b).get(url or self.url)
        self.assertEqual(r.status_code, 200, r.content)
        return r["ETag"]

    def patch(self, client, body, tag=None, url=None):
        extra = {"HTTP_IF_MATCH": tag} if tag else {}
        return client.patch(url or self.url, body, format="json", **extra)

    def conflict(self, body, tag, url=None, client=None):
        r = self.patch(client or self.b, body, tag, url)
        self.assertEqual(r.status_code, 412, r.content)
        data = r.json()
        return r, data, {f["field"]: f for f in data["fields"]}


class WithoutIfMatchTests(_TwoPeople):
    """A script sends no ``If-Match``. Its edit must still not undo what is saved
    between its reading and its writing (#617)."""

    def meanwhile(self, **changes):
        """What somebody else saves right after the object was read."""
        real = EditVersionMixin._hold

        def hold(view, obj):
            type(obj)._base_manager.filter(pk=obj.pk).update(**changes)
            return real(view, obj)

        return mock.patch.object(EditVersionMixin, "_hold", hold)

    def test_only_the_sent_fields_change(self):
        for method in ("patch", "put"):
            with self.subTest(method), self.meanwhile(comments=f"by {method}"):
                body = {"description": method}
                if method == "put":
                    body |= {"name": "sw-01", "site_id": str(self.site.pk)}
                r = getattr(self.a, method)(self.url, body, format="json")
                self.assertEqual(r.status_code, 200, r.content)
            self.device.refresh_from_db()
            self.assertEqual(self.device.description, method)
            if method == "patch":
                self.assertEqual(self.device.comments, "by patch")

    def test_an_address_keeps_its_new_number(self):
        status = status_for(self.tenant)
        old = Prefix.objects.create(tenant=self.tenant, cidr="10.120.1.0/24", status=status)
        new = Prefix.objects.create(tenant=self.tenant, cidr="10.121.1.0/24", status=status)
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=old, ip_address="10.120.1.7")
        with self.meanwhile(ip_address="10.121.1.7", prefix=new):
            r = self.a.patch(f"/api/ips/{ip.pk}/", {"description": "x"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        ip.refresh_from_db()
        self.assertEqual((str(ip.ip_address), ip.prefix_id, ip.description),
                         ("10.121.1.7", new.pk, "x"))

    def test_what_moved_out_of_sight_is_not_written(self):
        elsewhere = Tenant.objects.create(org=self.org, name="E", slug="e")
        with self.meanwhile(tenant=elsewhere):
            r = self.a.patch(self.url, {"description": "x"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.device.refresh_from_db()
        self.assertEqual(self.device.description, "")

    def test_a_refused_edit_leaves_nothing(self):
        r = self.a.patch(self.url, {"site_id": "00000000-0000-0000-0000-000000000000"},
                         format="json")
        self.assertEqual(r.status_code, 400)


class HeaderTests(_TwoPeople):
    def test_read_and_write_carry_the_same_version(self):
        tag = self.tag()
        self.assertEqual(tag, self.tag(self.a))
        r = self.patch(self.b, {"description": "core"}, tag)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotEqual(r["ETag"], tag)
        self.assertEqual(r["ETag"], self.tag())

    def test_follow_up_save_with_the_returned_version_passes(self):
        r = self.patch(self.b, {"description": "one"}, self.tag())
        r = self.patch(self.b, {"description": "two"}, r["ETag"])
        self.assertEqual(r.status_code, 200, r.content)

    def test_without_if_match_the_last_write_still_wins(self):
        self.patch(self.a, {"description": "a"})
        r = self.patch(self.b, {"description": "b"})
        self.assertEqual(r.status_code, 200)

    def test_weak_tag_star_and_list(self):
        tag = self.tag()
        for value in (f"W/{tag}", "*", f'"other", {tag}'):
            r = self.patch(self.b, {"description": "same"}, value)
            self.assertEqual(r.status_code, 200, value)
            self.patch(self.b, {"description": ""})

    def test_gzip_marks_it_weak_and_it_still_matches(self):
        r = self.b.get(self.url, HTTP_ACCEPT_ENCODING="gzip")
        self.assertTrue(r["ETag"].startswith("W/"))
        self.assertEqual(self.patch(self.b, {"description": "x"}, r["ETag"]).status_code, 200)

    def test_unreadable_tag_is_a_conflict_without_a_breakdown(self):
        for value in ('"nonsense"', "nonsense", '"AAAA.AAAA.AA"'):
            r = self.patch(self.b, {"description": "x"}, value)
            self.assertEqual(r.status_code, 412, value)
            self.assertFalse(r.json()["comparable"])
        self.device.refresh_from_db()
        self.assertEqual(self.device.description, "")

    def test_put_and_delete(self):
        m = Manufacturer.objects.create(tenant=self.tenant, name="Moxa", slug="moxa")
        url = f"/api/manufacturers/{m.pk}/"
        tag = self.tag(url=url)
        self.patch(self.a, {"name": "MOXA"}, url=url)
        r = self.b.put(url, {"name": "Moxa Inc"}, format="json", HTTP_IF_MATCH=tag)
        self.assertEqual(r.status_code, 412)
        r = self.b.delete(url, HTTP_IF_MATCH=tag)
        self.assertEqual(r.status_code, 412, r.content)
        self.assertTrue(Manufacturer.objects.filter(pk=m.pk).exists())
        r = self.b.delete(url, HTTP_IF_MATCH=r["ETag"])
        self.assertEqual(r.status_code, 204, r.content)

    def test_another_tenants_object_stays_not_found(self):
        other = Tenant.objects.create(org=self.org, name="X", slug="x")
        d = Device.objects.create(tenant=other, name="secret-sw")
        r = self.patch(self.b, {"name": "x"}, '"whatever"', f"/api/devices/{d.pk}/")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn("ETag", r)


class ConflictTests(_TwoPeople):
    def test_different_fields_name_both_changes(self):
        tag = self.tag()
        self.patch(self.a, {"description": "from Anna"})
        body = {"name": "sw-01", "description": "", "serial_number": "S2"}
        r, data, f = self.conflict(body, tag)
        self.assertEqual({k: v["changed"] for k, v in f.items()},
                         {"description": "theirs", "serial_number": "yours"})
        self.assertEqual(f["description"]["label"], "Description")
        self.assertEqual(data["changed_by"]["name"], "Anna Holm")
        self.assertFalse(data["changed_by"]["you"])
        self.assertIsNotNone(data["changed_at"])
        self.assertEqual(data["current"]["description"], "from Anna")
        # Nothing was written, and the answer's version is the one to go on.
        self.device.refresh_from_db()
        self.assertEqual(self.device.serial_number, "S1")
        r = self.patch(self.b, {"serial_number": "S2"}, r["ETag"])
        self.assertEqual(r.status_code, 200)
        self.device.refresh_from_db()
        self.assertEqual((self.device.description, self.device.serial_number),
                         ("from Anna", "S2"))

    def test_same_field_shows_yours_and_theirs(self):
        other = Site.objects.create(tenant=self.tenant, name="Odense")
        third = Site.objects.create(tenant=self.tenant, name="Vejle")
        tag = self.tag()
        self.patch(self.a, {"serial_number": "S-anna", "site_id": str(other.pk)})
        _, _, f = self.conflict({"serial_number": "S-ben", "site_id": str(third.pk)}, tag)
        self.assertEqual(f["serial_number"]["changed"], "both")
        self.assertEqual((f["serial_number"]["yours"], f["serial_number"]["theirs"]),
                         ("S-ben", "S-anna"))
        self.assertEqual((f["site_id"]["yours"], f["site_id"]["theirs"]), ("Vejle", "Odense"))

    def test_both_made_the_same_change(self):
        tag = self.tag()
        self.patch(self.a, {"serial_number": "S9"})
        _, _, f = self.conflict({"serial_number": "S9"}, tag)
        self.assertEqual(f["serial_number"]["changed"], "theirs")

    def test_values_are_compared_as_the_field_reads_them(self):
        """A form sends "5.0" and " name "; neither is a change."""
        d = self.device
        Device.objects.filter(pk=d.pk).update(position=5, latitude="56.100000")
        tag = self.tag()
        self.patch(self.a, {"description": "x"})
        _, _, f = self.conflict(
            {"name": " sw-01 ", "position": 5, "latitude": "56.1",
             "site_id": str(self.site.pk).upper(), "description": ""}, tag)
        self.assertEqual(set(f), {"description"})

    def test_a_value_the_object_derives_is_not_yours(self):
        """``protocol_ports`` is empty in the row and answered from the port
        list; a form sends back what it was shown."""
        s = Service.objects.create(
            tenant=self.tenant, device=self.device, name="ssh", protocol="tcp", ports=[22])
        url = f"/api/services/{s.pk}/"
        shown = self.b.get(url).json()["protocol_ports"]
        tag = self.tag(url=url)
        self.patch(self.a, {"name": "ssh-admin"}, url=url)
        _, _, f = self.conflict(
            {"name": "ssh", "protocol_ports": shown, "description": "x"}, tag, url)
        self.assertEqual({k: v["changed"] for k, v in f.items()},
                         {"name": "theirs", "description": "yours"})

    def test_a_link_the_type_never_answers_with_is_not_yours(self):
        """A port template's form sends its device type, which no answer holds."""
        maker = Manufacturer.objects.create(tenant=self.tenant, name="Moxa", slug="moxa")
        dtype = DeviceType.objects.create(tenant=self.tenant, manufacturer=maker, model="M1")
        t = InterfaceTemplate.objects.create(device_type=dtype, name="e1")
        url = f"/api/interface-templates/{t.pk}/"
        tag = self.tag(url=url)
        self.assertNotIn("device_type", self.b.get(url).json())
        self.patch(self.a, {"mgmt_only": True}, url=url)
        _, _, f = self.conflict({"device_type_id": str(dtype.pk), "mgmt_only": False,
                                 "description": "uplink"}, tag, url)
        self.assertEqual({k: v["changed"] for k, v in f.items()},
                         {"mgmt_only": "theirs", "description": "yours"})

    def test_a_time_without_its_seconds_is_not_yours(self):
        """A date and time field in a form drops the seconds."""
        s = Silence.objects.create(
            tenant=self.tenant, starts_at=timezone.now(),
            ends_at=timezone.now() + timedelta(hours=1, seconds=17))
        url = f"/api/monitoring/silences/{s.pk}/"
        tag = self.tag(url=url)
        self.patch(self.a, {"reason": "patching"}, url=url)
        r, _, f = self.conflict(
            {"ends_at": s.ends_at.strftime("%Y-%m-%dT%H:%MZ"), "reason": ""}, tag, url)
        self.assertEqual(set(f), {"reason"}, r.content)

    def test_a_foreign_id_in_the_payload_is_not_named(self):
        other = Tenant.objects.create(org=self.org, name="X", slug="x")
        foreign = Site.objects.create(tenant=other, name="Secret bunker")
        tag = self.tag()
        self.patch(self.a, {"site_id": None})
        r, _, f = self.conflict({"site_id": str(foreign.pk)}, tag)
        self.assertNotIn("Secret bunker", r.content.decode())
        self.assertEqual(f["site_id"]["changed"], "both")

    def test_tags_merge_one_by_one(self):
        t = {n: Tag.objects.create(tenant=self.tenant, name=n, slug=n)
             for n in ("old", "keep", "anna", "ben")}
        self.device.tags.set([t["old"], t["keep"]])
        tag = self.tag()
        self.patch(self.a, {"tag_ids": [t["old"].pk, t["keep"].pk, t["anna"].pk]})
        # Ben takes "old" away and adds his own; Anna's stays.
        r, data, f = self.conflict({"tag_ids": [t["keep"].pk, t["ben"].pk]}, tag)
        self.assertEqual(set(f["tag_ids"]["merged"]),
                         {t["keep"].pk, t["anna"].pk, t["ben"].pk})
        self.assertEqual(data["changed_by"]["name"], "Anna Holm")
        r = self.patch(self.b, {"tag_ids": f["tag_ids"]["merged"]}, r["ETag"])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(self.device.tags.names()), {"keep", "anna", "ben"})

    def test_tag_order_is_no_change(self):
        ts = [Tag.objects.create(tenant=self.tenant, name=n, slug=n) for n in "xyz"]
        self.device.tags.set(ts)
        tag = self.tag()
        r = self.patch(self.b, {"tag_ids": [t.pk for t in reversed(ts)]}, tag)
        self.assertEqual(r["ETag"], tag)

    def test_custom_fields_merge_by_key(self):
        for key in ("owner", "rackno", "zone"):
            CustomField.objects.create(
                tenant=self.tenant, key=key, label=key.title(), type="text",
                applies_to=["device"])
        self.patch(self.a, {"custom_fields": {"owner": "ops", "zone": "z1"}})
        tag = self.tag()
        self.patch(self.a, {"custom_fields": {"owner": "net", "zone": "z1"}})
        # Ben changes another field: Anna's owner stays, nothing to choose.
        _, _, f = self.conflict(
            {"custom_fields": {"owner": "ops", "zone": "z1", "rackno": "4"}}, tag)
        self.assertEqual(f["custom_fields"]["merged"],
                         {"owner": "net", "zone": "z1", "rackno": "4"})
        self.assertNotIn("items", f["custom_fields"])
        self.assertEqual((f["custom_fields"]["yours_parts"], f["custom_fields"]["theirs_parts"]),
                         (["Rackno"], ["Owner"]))
        # Ben removes one and changes the one Anna changed.
        _, _, f = self.conflict({"custom_fields": {"owner": "sec"}}, tag)
        self.assertEqual(f["custom_fields"]["merged"], {"owner": "sec"})
        item, = f["custom_fields"]["items"]
        self.assertEqual((item["label"], item["yours"], item["theirs"]),
                         ("Owner", "sec", "net"))

    def test_cable_ends(self):
        ports = [Interface.objects.create(device=self.device, name=f"e{i}") for i in range(4)]
        cable = Cable.objects.create(tenant=self.tenant, label="c1")
        for end, p in (("A", ports[0]), ("B", ports[1])):
            CableTermination.objects.create(cable=cable, end=end, interface=p)
        url = f"/api/cables/{cable.pk}/"
        tag = self.tag(url=url)
        ends = {"a": [{"kind": "interface", "id": str(ports[0].pk)}],
                "b": [{"kind": "interface", "id": str(ports[2].pk)}]}
        r = self.patch(self.a, ends, url=url)
        self.assertEqual(r.status_code, 200, r.content)
        ends["b"][0]["id"] = str(ports[1].pk)
        _, _, f = self.conflict({**ends, "label": "c2"}, tag, url)
        self.assertEqual({k: v["changed"] for k, v in f.items()},
                         {"b": "theirs", "label": "yours"})

    def test_bulk_edit_in_between_counts(self):
        """Bulk edits leave ``updated_at`` alone and are still a change."""
        iface = Interface.objects.create(device=self.device, name="e1", description="old")
        url = f"/api/interfaces/{iface.pk}/"
        tag = self.tag(url=url)
        r = self.a.post("/api/interfaces/bulk-update/",
                        {"ids": [str(iface.pk)], "fields": {"description": "bulk"}},
                        format="json")
        self.assertEqual(r.status_code, 200, r.content)
        _, data, f = self.conflict({"description": "old", "mtu": 9000}, tag, url)
        self.assertEqual(f["description"]["changed"], "theirs")
        self.assertEqual(data["changed_by"]["name"], "Anna Holm")

    def test_changer_the_reader_may_not_see_is_not_named(self):
        tag = self.tag()
        self.patch(self.a, {"description": "x"})
        User.objects.filter(pk=self.anna.pk).update(is_active=False)
        r, data, _ = self.conflict({"serial_number": "S2"}, tag)
        self.assertEqual(data["changed_by"], {"hidden": True})
        body = r.content.decode().lower()
        self.assertNotIn("anna", body)
        self.assertNotIn(f'"id":{self.anna.pk}', body)

    def test_your_own_other_tab(self):
        tag = self.tag()
        self.patch(self.b, {"description": "tab one"})
        _, data, _ = self.conflict({"serial_number": "S2"}, tag)
        self.assertTrue(data["changed_by"]["you"])


class HiddenFieldTests(_TwoPeople):
    def test_a_link_out_of_reach_reads_hidden(self):
        """Ben sees the address, not the device Anna put it on."""
        far = Site.objects.create(tenant=self.tenant, name="Far")
        dev = Device.objects.create(tenant=self.tenant, name="payroll-srv", site=far)
        prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/24", status=status_for(self.tenant))
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.5", prefix=prefix,
            status=status_for(self.tenant), site=self.site)
        carl = self.person("carl", "Carl", "Lund")
        g = ObjectPermission.objects.create(
            name="ips", object_types=["ipaddress", "device"], actions=["view", "change"])
        g.tenants.add(self.tenant)
        g.users.add(carl)
        g.sites.add(self.site)
        c = self.client_for(carl)
        url = f"/api/ips/{ip.pk}/"
        tag = self.tag(c, url)
        r = self.patch(self.a, {"assigned_device_id": str(dev.pk)}, url=url)
        self.assertEqual(r.status_code, 200, r.content)
        r, _, f = self.conflict({"assigned_device_id": str(self.device.pk)}, tag, url, c)
        self.assertEqual(f["assigned_device_id"]["theirs"], "Hidden")
        self.assertNotIn("payroll-srv", r.content.decode())
        self.assertNotIn(str(dev.pk), r.content.decode())
        # His form shows the device as empty and sends that back: not a change
        # of his, so Anna's device stays.
        _, _, f = self.conflict(
            {"assigned_device_id": None, "description": "x"}, tag, url, c)
        self.assertEqual({k: v["changed"] for k, v in f.items()},
                         {"assigned_device_id": "theirs", "description": "yours"})

    def test_a_field_the_reader_is_not_shown_is_not_listed(self):
        from api.models import SupportContract

        maker = Manufacturer.objects.create(tenant=self.tenant, name="Moxa", slug="moxa")
        contract = SupportContract.objects.create(
            tenant=self.tenant, manufacturer=maker, contract_number="C1")
        carl = self.person("carl", "Carl", "Lund")
        g = ObjectPermission.objects.create(
            name="contracts", object_types=["supportcontract"], actions=["view", "change"])
        g.tenants.add(self.tenant)
        g.users.add(carl)
        cost = ObjectPermission.objects.create(
            name="cost", object_types=["supportcontract"], actions=["view_cost"])
        cost.tenants.add(self.tenant)
        cost.users.add(self.anna)
        c = self.client_for(carl)
        url = f"/api/support-contracts/{contract.pk}/"
        tag = self.tag(c, url)
        r = self.patch(self.a, {"cost": "99123.00", "currency": "EUR"}, url=url)
        self.assertEqual(r.status_code, 200, r.content)
        r, _, f = self.conflict({"contract_number": "C2"}, tag, url, c)
        self.assertEqual(set(f), {"contract_number"})
        self.assertNotIn("99123", without_ids(r))
        # Nor does a guess at it get a different answer when it is right.
        for guess in ("99123.00", "1.00"):
            _, _, f = self.conflict({"cost": guess}, tag, url, c)
            self.assertEqual(
                {k: v for k, v in f["cost"].items() if k not in ("changed_at", "yours")},
                {"field": "cost", "label": "Cost", "changed": "both", "sent": True,
                 "theirs": "Changed", "automatic": False,
                 "changed_by": f["cost"]["changed_by"]})


class MachineWriteTests(_TwoPeople):
    """What monitoring, discovery and SNMP write must never look like
    somebody else's edit."""

    def setUp(self):
        super().setUp()
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/24", status=status_for(self.tenant))
        self.ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.5", prefix=self.prefix,
            status=status_for(self.tenant), dns_name="old.example")
        self.ip_url = f"/api/ips/{self.ip.pk}/"

    def test_a_check_run_leaves_the_version_alone(self):
        from danbyte_checks.base import CheckOutcome
        from monitoring.models import CheckState, CheckTemplate
        from monitoring.worker import ingest_results

        t = CheckTemplate.objects.create(tenant=self.tenant, name="Ping", slug="ping", kind="icmp")
        st = CheckState.objects.create(
            tenant=self.tenant, target_ip=self.ip, template=t, kind="icmp",
            next_run=timezone.now(), in_flight=True)
        tag = self.tag(url=self.ip_url)
        before = self.b.get(self.ip_url).json()
        self.assertEqual(ingest_results({str(st.pk): CheckOutcome("up", 1.0, {})}), 1)
        self.assertNotEqual(self.b.get(self.ip_url).json()["last_seen"], before["last_seen"])
        self.assertEqual(self.tag(url=self.ip_url), tag)
        r = self.patch(self.b, {"description": "mine"}, tag, self.ip_url)
        self.assertEqual(r.status_code, 200, r.content)

    def test_discovery_stamps_leave_the_version_alone(self):
        url = f"/api/prefixes/{self.prefix.pk}/"
        tag = self.tag(url=url)
        Prefix.objects.filter(pk=self.prefix.pk).update(
            last_discovered_at=timezone.now(), updated_at=timezone.now())
        IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.9", prefix=self.prefix,
            status=status_for(self.tenant), discovered=True)
        self.assertEqual(self.tag(url=url), tag)

    def test_machine_only_columns_of_a_device_leave_it_alone(self):
        tag = self.tag()
        Device.objects.filter(pk=self.device.pk).update(
            updated_at=timezone.now(), software_version_seen_at=timezone.now())
        Interface.objects.create(device=self.device, name="Gi1/0/1")
        self.assertEqual(self.tag(), tag)

    def test_a_name_from_reverse_dns_is_marked_automatic(self):
        """An editable field a machine wrote does move the version - a script
        would overwrite it - but it is no person's edit, so a form keeps both
        without asking."""
        self.patch(self.a, {"dns_name": "anna.example"}, url=self.ip_url)
        tag = self.tag(url=self.ip_url)
        self.ip.refresh_from_db()
        self.ip.dns_name = "ptr.example"
        IPAddress.objects.bulk_update([self.ip], ["dns_name"])
        _, data, f = self.conflict(
            {"dns_name": "anna.example", "description": "mine"}, tag, self.ip_url)
        # Not blamed on Anna, who set the name before that.
        self.assertTrue(f["dns_name"]["automatic"])
        self.assertIsNone(data["changed_by"])

    def test_an_snmp_write_is_automatic(self):
        from monitoring.snmp_drift import apply_drift_action

        iface = Interface.objects.create(device=self.device, name="e1", speed="1G")
        url = f"/api/interfaces/{iface.pk}/"
        tag = self.tag(url=url)
        self.assertTrue(apply_drift_action(self.device, self.tenant, {
            "kind": "interface_mismatch", "interface_id": str(iface.pk),
            "field": "speed", "observed": "10G"}))
        entry = ChangeLogEntry.objects.filter(object_id=str(iface.pk)).latest("timestamp")
        self.assertIsNone(entry.user_id)
        _, data, f = self.conflict({"speed": "1G", "description": "x"}, tag, url)
        self.assertTrue(f["speed"]["automatic"])
        self.assertIsNone(data["changed_by"])


class BulkVersionTests(_TwoPeople):
    def setUp(self):
        super().setUp()
        self.vlans = [
            VLAN.objects.create(tenant=self.tenant, vlan_id=n, name=f"v{n}", site=self.site)
            for n in (10, 20, 30)
        ]

    def _tags(self):
        return {str(v.pk): self.tag(url=f"/api/vlans/{v.pk}/") for v in self.vlans}

    def _bulk(self, versions, path="vlans", ids=None, fields=None):
        return self.b.post(f"/api/{path}/bulk-update/", {
            "ids": ids or [str(v.pk) for v in self.vlans],
            "fields": fields or {"description": "bulk"}, "versions": versions,
        }, format="json")

    def test_changed_rows_are_skipped_and_named(self):
        versions = self._tags()
        self.patch(self.a, {"description": "Anna's"}, url=f"/api/vlans/{self.vlans[1].pk}/")
        r = self._bulk(versions)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["updated"], 2)
        self.assertEqual([s["id"] for s in r.json()["skipped"]], [str(self.vlans[1].pk)])
        self.assertEqual(
            [VLAN.objects.get(pk=v.pk).description for v in self.vlans],
            ["bulk", "Anna's", "bulk"])

    def test_all_skipped_writes_nothing(self):
        versions = self._tags()
        VLAN.objects.update(description="moved on")
        r = self._bulk(versions)
        self.assertEqual((r.json()["updated"], len(r.json()["skipped"])), (0, 3))

    def test_shared_component_endpoint(self):
        i = [Interface.objects.create(device=self.device, name=f"e{n}") for n in (1, 2)]
        versions = {str(x.pk): self.tag(url=f"/api/interfaces/{x.pk}/") for x in i}
        self.patch(self.a, {"mtu": 9000}, url=f"/api/interfaces/{i[0].pk}/")
        r = self._bulk(versions, "interfaces", [str(x.pk) for x in i], {"mtu": 1500})
        self.assertEqual((r.json()["updated"], [s["name"] for s in r.json()["skipped"]]),
                         (1, [str(i[0])]))

    def test_another_tenants_row_is_not_named(self):
        other = Tenant.objects.create(org=self.org, name="X", slug="x")
        v = VLAN.objects.create(tenant=other, vlan_id=99, name="secret-vlan")
        r = self._bulk({str(v.pk): '"x"'})
        self.assertEqual(r.json()["skipped"], [])

    def test_bad_shapes(self):
        self.assertEqual(self._bulk(["x"]).status_code, 400)
        self.assertEqual(self._bulk({"nope": "x"}).status_code, 400)


class VersionShapeTests(_TwoPeople):
    def test_every_editable_type_has_a_version(self):
        """The routed viewsets that answer without one, by name: a new type
        must be covered or added here (and to docs/reference/api.md)."""
        from api.api_urls import router

        missing = set()
        for prefix, viewset, _ in router.registry:
            if not hasattr(viewset, "partial_update") \
                    or "patch" not in viewset.http_method_names:
                continue
            cls = getattr(viewset, "version_serializer_class", None) \
                or getattr(viewset, "serializer_class", None)
            model = getattr(getattr(cls, "Meta", None), "model", None)
            if not hasattr(viewset, "_check_version") or model is None \
                    or not tracked_fields(cls):
                missing.add(prefix)
        self.assertEqual(missing, {
            "panel-layouts", "bookmarks", "bookmark-folders", "saved-filters",
            "dashboards", "ldap-group-mappings", "tenant-ldap-group-mappings",
        })

    def test_same_value_reads_differently_on_two_objects(self):
        from api.serializers import DeviceSerializer

        twin = Device.objects.create(tenant=self.tenant, name="sw-01b", serial_number="S1")
        a, b = (State(d, DeviceSerializer).etag().split(".")[1] for d in (self.device, twin))
        self.assertNotEqual(a, b)

    def test_header_stays_small(self):
        for n in range(80):
            self.device.tags.add(Tag.objects.create(tenant=self.tenant, name=f"t{n}", slug=f"t{n}"))
        self.assertLess(len(self.tag()), 1000)

    def test_a_failing_save_notice_does_not_fail_the_save(self):
        with mock.patch("core.presence._conn", side_effect=OSError):
            self.assertEqual(self.patch(self.b, {"description": "x"}, self.tag()).status_code, 200)


class RaceTests(TransactionTestCase):
    """Two saves at the same moment, from the same version."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # The final flush takes the seeded groups along; see tests_presence_ws.
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def test_one_of_two_simultaneous_saves_is_refused(self):
        tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        user = User.objects.create_superuser("root", password="x")
        device = Device.objects.create(tenant=tenant, name="sw-01")
        url = f"/api/devices/{device.pk}/"

        def client():
            c = APIClient()
            c.force_login(user)
            s = c.session
            s["current_tenant_id"] = str(tenant.pk)
            s.save()
            return c

        clients = [client(), client()]
        fields = ("serial_number", "asset_tag")
        for n in range(5):
            tag = clients[0].get(url)["ETag"]
            start, codes = threading.Barrier(2), []

            def save(i, tag=tag, start=start, codes=codes, n=n):
                try:
                    start.wait()
                    r = clients[i].patch(url, {fields[i]: f"v{n}"}, format="json",
                                         HTTP_IF_MATCH=tag)
                    codes.append(r.status_code)
                finally:
                    connection.close()

            threads = [threading.Thread(target=save, args=(i,)) for i in (0, 1)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(codes), [200, 412])
