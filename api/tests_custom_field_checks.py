"""Every object with custom fields checks them the same way (#636)."""
from __future__ import annotations

import importlib

from django.apps import apps
from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase
from django.urls import get_resolver
from rest_framework import serializers
from rest_framework.test import APITestCase

from api.models import (
    Cluster,
    ClusterType,
    Device,
    Rack,
    Site,
    VirtualMachine,
    VirtualMachineGroup,
    VMInterface,
)
from core.models import Organization, Tenant
from customization.models import CustomField

MODELS = ["device", "rack", "cluster", "virtualmachinegroup", "vminterface"]


class CustomFieldCheckTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        self.site = Site.objects.create(tenant=t, name="S")
        kind = ClusterType.objects.create(tenant=t, name="K", slug="k")
        self.cluster = Cluster.objects.create(tenant=t, name="c0", type=kind, site=self.site)
        self.vm = VirtualMachine.objects.create(tenant=t, name="vm", cluster=self.cluster)
        CustomField.objects.create(tenant=t, key="audit_nr", label="Audit nr", type="integer",
                                   required=True, applies_to=MODELS)
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(t.id)
        s.save()
        self.bodies = {
            "/api/devices/": {"name": "new", "site_id": str(self.site.pk)},
            "/api/racks/": {"name": "new", "site_id": str(self.site.pk)},
            "/api/clusters/": {"name": "new", "type_id": str(kind.pk)},
            "/api/vm-groups/": {"name": "new", "cluster_id": str(self.cluster.pk)},
            "/api/vm-interfaces/": {"name": "new", "vm_id": str(self.vm.pk)},
        }

    def test_the_same_answer_everywhere(self):
        for url, body in self.bodies.items():
            for sent, said in (({"audit_nr": "abc"}, "Must be a whole number."),
                               ({}, "This field is required."),
                               ([[1]], "Must be an object."), (5, "Must be an object."),
                               ("x", "Must be an object.")):
                with self.subTest(url=url, sent=sent):
                    r = self.client.post(url, {**body, "custom_fields": sent}, format="json")
                    self.assertEqual(r.status_code, 400, r.content)
                    self.assertIn(said, str(r.json()["custom_fields"]))
            with self.subTest(url=url):
                r = self.client.post(url, {**body, "custom_fields": {"audit_nr": "7"}},
                                     format="json")
                self.assertEqual(r.status_code, 201, r.content)
                self.assertEqual(r.json()["custom_fields"], {"audit_nr": 7})

    def _rows(self):
        t = self.tenant
        rack = Rack.objects.create(tenant=t, name="old", site=self.site)
        return {
            f"/api/devices/{Device.objects.create(tenant=t, name='old', site=self.site).pk}/":
                Device,
            f"/api/racks/{rack.pk}/": Rack,
            f"/api/clusters/{self.cluster.pk}/": Cluster,
            f"/api/vm-groups/{VirtualMachineGroup.objects.create(tenant=t, name='old', cluster=self.cluster).pk}/":
                VirtualMachineGroup,
            f"/api/vm-interfaces/{VMInterface.objects.create(vm=self.vm, name='old').pk}/":
                VMInterface,
        }

    def test_what_was_saved_wrong_still_opens_and_can_be_changed(self):
        for url, model in self._rows().items():
            pk = url.rstrip("/").rsplit("/", 1)[1]
            for stored in ({"audit_nr": "abc"}, {}, [[1]], 5, "x"):
                model.objects.filter(pk=pk).update(custom_fields=stored)
                with self.subTest(url=url, stored=stored):
                    shown = stored if isinstance(stored, dict) else {}
                    r = self.client.get(url)
                    self.assertEqual(r.status_code, 200, r.content)
                    self.assertEqual(r.json()["custom_fields"], shown)
                    listed = url.rsplit("/", 2)[0] + "/"
                    self.assertEqual(self.client.get(listed).status_code, 200)
                    # Another field, as a script sends it; then the whole form.
                    r = self.client.patch(url, {"description": "d"}, format="json")
                    self.assertEqual(r.status_code, 200, r.content)
                    r = self.client.patch(
                        url, {"description": "e", "custom_fields": shown}, format="json")
                    self.assertEqual(r.status_code, 400, r.content)
                    r = self.client.patch(
                        url, {"custom_fields": {**shown, "audit_nr": 3}}, format="json")
                    self.assertEqual(r.json()["custom_fields"], {"audit_nr": 3})

    def test_the_upgrade_empties_what_is_not_an_object(self):
        rows = {(m, url.rstrip("/").rsplit("/", 1)[1]) for url, m in self._rows().items()
                if m is not Device}
        repair = importlib.import_module(
            "customization.migrations.0008_custom_fields_are_objects").repair
        for stored, after in (([[1]], {}), (5, {}), ({"audit_nr": "abc"}, {"audit_nr": "abc"})):
            for model, pk in rows:
                model.objects.filter(pk=pk).update(custom_fields=stored)
            with connection.schema_editor() as editor:
                repair(apps, editor)
            for model, pk in rows:
                self.assertEqual(model.objects.get(pk=pk).custom_fields, after)


class CustomFieldGuardTests(SimpleTestCase):
    def test_every_writable_custom_fields_is_checked(self):
        from api.serializers import CustomFieldsSerializerMixin

        list(get_resolver().url_patterns)  # imports every serializer module

        def classes(cls):
            for sub in cls.__subclasses__():
                yield sub
                yield from classes(sub)

        unchecked, seen = [], 0
        for cls in set(classes(serializers.ModelSerializer)):
            model = getattr(getattr(cls, "Meta", None), "model", None)
            if model is None or ".tests" in cls.__module__:
                continue
            field = cls().fields.get("custom_fields")
            if field is None or field.read_only:
                continue
            seen += 1
            if not issubclass(cls, CustomFieldsSerializerMixin) \
                    or cls.cf_model != model._meta.model_name:
                unchecked.append(cls.__name__)
        self.assertGreater(seen, 60)
        self.assertEqual(
            sorted(unchecked), [],
            "Add CustomFieldsSerializerMixin and cf_model = the model's name.")
