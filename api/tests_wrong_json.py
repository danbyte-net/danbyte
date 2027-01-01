"""A value of the wrong kind is a 400 for its field, never a 500 (#643)."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import SimpleTestCase
from django.urls import get_resolver
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from api.models import ASN, Device, DeviceType, Manufacturer, Prefix, Site
from auth_api.models import ObjectPermission
from core.models import Organization, Tenant
from customization.models import CustomField
from monitoring.models import CheckAssignment, CheckTemplate
from routing.models import BGPAddressFamily, BGPInstance

WRONG = ([[1]], -1, "x", {"a": [[1]]})


class WrongJsonTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        self.site = Site.objects.create(tenant=t, name="S")
        self.device = Device.objects.create(tenant=t, name="d", site=self.site)
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(t.id)
        s.save()

    def refused(self, method, url, body, *fields):
        for field in fields:
            for wrong in ([[1]], -1):
                with self.subTest(url=url, field=field, wrong=wrong):
                    r = getattr(self.client, method)(url, {**body, field: wrong}, format="json")
                    self.assertEqual(r.status_code, 400, r.content[:300])
                    self.assertIn(field, r.json())

    def test_what_was_reported(self):
        t = self.tenant
        dt = DeviceType.objects.create(
            manufacturer=Manufacturer.objects.create(name="M", slug="m", tenant=t),
            model="X", tenant=t)
        field = CustomField.objects.create(tenant=t, key="k", label="K", type="text",
                                           applies_to=["device"])
        template = CheckTemplate.objects.create(tenant=t, name="ping", kind="icmp")
        assigned = CheckAssignment.objects.create(
            tenant=t, template=template,
            prefix=Prefix.objects.create(tenant=t, cidr="192.0.2.0/24"))
        bgp = BGPInstance.objects.create(tenant=t, device=self.device, asn=ASN.objects.create(tenant=t, asn=65000))
        family = BGPAddressFamily.objects.create(instance=bgp, afi_safi="ipv4-unicast")
        here = {"device_id": str(self.device.pk), "name": "a"}
        self.refused("post", "/api/antennas/", here, "bands")
        self.refused("post", "/api/antenna-templates/",
                     {"device_type_id": str(dt.pk), "name": "a"}, "bands")
        self.refused("patch", f"/api/custom-fields/{field.pk}/", {},
                     "applies_to", "choices", "scope_rules")
        self.refused("patch", f"/api/monitoring/assignments/{assigned.pk}/", {}, "overrides")
        self.refused("patch", f"/api/monitoring/templates/{template.pk}/", {},
                     "params", "secret_params")
        for url in ("/api/monitoring/alert-rules/", "/api/monitoring/silences/"):
            self.refused("post", url, {"name": "a"},
                         "match_statuses", "match_kinds", "match_tag_slugs")
        self.refused("post", "/api/monitoring/bulk-discover/", {}, "prefix_ids")
        self.refused("post", "/api/monitoring/bulk-check-now/", {}, "ip_ids", "prefix_ids")
        self.refused("post", "/api/monitoring/flapping/clear/", {},
                     "state_ids", "ip_ids", "device_ids")
        for name in ("ips", "prefixes", "devices", "vms"):
            self.refused("post", "/api/monitoring/status/", {}, name)
        self.refused("post", "/api/monitoring/maintenance-events/ingest/", {}, "external_ref")
        for url in ("/api/netbox-import/", "/api/netbox-import/test/"):
            self.refused("post", url, {"url": "https://ipam.example.com", "token": "t"},
                         "url", "token")
        self.refused("patch", f"/api/routing/bgp-address-families/{family.pk}/", {},
                     "networks", "extra")
        self.refused("post", "/api/scripts/", {"name": "a"}, "cadence", "retention")
        self.refused("post", "/api/tenant-settings/digest/test/", {}, "to")

    def test_rights(self):
        """A row filter that isn't one would let every row through."""
        body = {"name": "p", "object_types": ["device"], "actions": ["view"]}
        self.refused("post", "/api/object-permissions/", body, "object_types", "actions", "constraints")
        self.assertFalse(ObjectPermission.objects.filter(name="p").exists())
        for right in ({"name": "a"}, [{"name": "a"}, {"name": "b"}], None):
            with self.subTest(right=right):
                r = self.client.post("/api/object-permissions/", {**body, "constraints": right},
                                     format="json")
                self.assertEqual(r.status_code, 201, r.content)
                self.assertEqual(r.json()["constraints"], right)
        self.refused("post", "/api/users/", {"username": "u", "password": "Lång-nok-1234"},
                     "site_role")
        self.refused("post", "/api/groups/", {"name": "g"}, "site_role")

    def test_checked_with_the_rest_of_the_row(self):
        """The fields the guard below leaves to ``validate``."""
        for url, body, field in (
            ("/api/compliance-rules/", {"name": "r", "object_types": ["device"],
                                        "check_type": "expression"}, "condition"),
            ("/api/compliance-rules/", {"name": "r", "object_types": ["device"],
                                        "check_type": "expression"}, "scope"),
            ("/api/tag-rules/", {"name": "r", "object_types": ["device"]}, "condition"),
            ("/api/device-types/", {"model": "m"}, "io"),
        ):
            for wrong in WRONG:
                with self.subTest(url=url, field=field, wrong=wrong):
                    r = self.client.post(url, {**body, field: wrong}, format="json")
                    self.assertEqual(r.status_code, 400, r.content[:300])

    def test_the_dashboard_for_new_people(self):
        url = "/api/tenant-settings/"
        for wrong in (-1, "x"):
            r = self.client.put(url, {"default_dashboard_widgets": wrong}, format="json")
            self.assertEqual(r.status_code, 400, r.content[:300])
        for right in ({"v": 2, "items": []}, ["a"], []):
            r = self.client.put(url, {"default_dashboard_widgets": right}, format="json")
            self.assertEqual(r.status_code, 200, r.content[:300])
            self.assertEqual(r.json()["default_dashboard_widgets"], right)

    def test_what_was_saved_wrong_still_opens(self):
        template = CheckTemplate.objects.create(tenant=self.tenant, name="ping", kind="icmp",
                                                params=[[1]])
        field = CustomField.objects.create(tenant=self.tenant, key="k", label="K", type="select",
                                           applies_to=["device"], choices=[1, 2])
        for url in (f"/api/monitoring/templates/{template.pk}/",
                    f"/api/custom-fields/{field.pk}/", "/api/monitoring/templates/",
                    "/api/custom-fields/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.patch(f"/api/custom-fields/{field.pk}/", {"choices": [1, 2]},
                              format="json")
        self.assertEqual(r.json()["choices"], ["1", "2"])


#: JSON fields whose serializer takes any value here, and why that is right.
CHECKED_ELSEWHERE = {
    # Read only: they are inside other rows, never written.
    "DeviceTypeMiniSerializer.din_profiles", "DeviceTypeMiniSerializer.rack_mount",
    "ServiceTemplateMiniSerializer.ports", "StatusPickerSerializer.available_to",
    "StatusPickerSerializer.default_for", "ChangeLogDetailSerializer.pre_change",
    "ChangeLogDetailSerializer.post_change", "TaskAssigneeSerializer.avatar",
    # Checked in validate, with the rest of the row.
    "DeviceTypeSerializer.io", "FloorPlanAreaSerializer.points", "FloorPlanWallSerializer.openings",
    "FloorPlanTraySerializer.lanes", "CableTraySerializer.lanes",
    "ComplianceRuleSerializer.scope", "ComplianceRuleSerializer.condition",
    "TagRuleSerializer.condition", "TunnelTerminationSerializer.allowed_ips",
    # An old list of ids, or an object. The page leaves out what it doesn't know.
    "TenantSettingsSerializer.default_dashboard_widgets",
    # A text is a list with commas.
    "ModuleBayTemplateSerializer.suggested_modules",
}


class JsonFieldGuardTests(SimpleTestCase):
    def test_every_json_field_knows_what_it_holds(self):
        """No JSON field takes both a list and an object, or fails on one.

        A new one: a model column with ``default=dict`` or ``default=list`` is
        checked by itself, and ``json_texts`` names the lists of texts. For the
        others write a ``validate_<field>``."""
        list(get_resolver().url_patterns)  # imports every serializer module

        def classes(cls):
            for sub in cls.__subclasses__():
                yield sub
                yield from classes(sub)

        loose, seen = {}, 0
        for cls in set(classes(serializers.Serializer)):
            if cls.__module__.startswith(("rest_framework", "drf_")) or ".tests" in cls.__module__:
                continue
            try:
                ser = cls()
                fields = ser.fields
            except Exception:  # noqa: BLE001 - a base class, or one that needs its context
                continue
            for name, field in fields.items():
                if field.read_only or not isinstance(field, serializers.JSONField):
                    continue
                seen += 1
                took = []
                for wrong in WRONG:
                    try:
                        value = field.run_validation(wrong)
                        check = getattr(ser, f"validate_{name}", None)
                        if check is not None:
                            check(value)
                        took.append(wrong)
                    except (ValidationError, DjangoValidationError):
                        pass
                    except Exception as exc:  # noqa: BLE001 - the 500 this is about
                        took.append(repr(exc))
                if took not in ([], [{"a": [[1]]}]):  # an object may be right
                    loose[f"{cls.__name__}.{name}"] = took
        self.assertGreater(seen, 150)
        self.assertEqual({k: v for k, v in loose.items() if k not in CHECKED_ELSEWHERE}, {})
        self.assertEqual(sorted(CHECKED_ELSEWHERE - set(loose)), [], "No longer needed here.")
