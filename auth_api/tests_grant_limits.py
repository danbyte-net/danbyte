"""A grant's site and tenant limits: an id that is gone must not widen it.

No sites means every site and no tenants every tenant, so dropping an unknown
id from a save could turn a limited grant into an unlimited one.
"""
from __future__ import annotations

import uuid

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import Site
from auth_api.models import ObjectPermission
from core.models import Organization, Tenant

URL = "/api/object-permissions/"


class GrantLimitTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="Org", slug="org")
        cls.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        cls.site = Site.objects.create(tenant=cls.tenant, name="North")
        cls.admin = User.objects.create_superuser("root", password="x")

    def setUp(self):
        self.client.force_login(self.admin)
        self.grant = ObjectPermission.objects.create(
            name="p", object_types=["device"], actions=["view"])
        self.grant.sites.set([self.site])
        self.grant.tenants.set([self.tenant])

    def test_unknown_ids_are_refused_and_change_nothing(self):
        gone = str(uuid.uuid4())
        for field, known in (("site_ids", self.site), ("tenant_ids", self.tenant)):
            for ids in ([gone], [str(known.pk), gone]):
                with self.subTest(field=field, ids=len(ids)):
                    r = self.client.patch(
                        f"{URL}{self.grant.pk}/", {field: ids}, format="json")
                    self.assertEqual(r.status_code, 400, r.content)
                    self.assertIn(field, r.json())
        self.assertEqual(list(self.grant.sites.all()), [self.site])
        self.assertEqual(list(self.grant.tenants.all()), [self.tenant])

    def test_a_new_grant_with_an_unknown_site_is_not_made(self):
        r = self.client.post(URL, {
            "name": "new", "object_types": ["device"], "actions": ["view"],
            "site_ids": [str(uuid.uuid4())],
        }, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertFalse(ObjectPermission.objects.filter(name="new").exists())

    def test_known_ids_twice_and_an_empty_limit_still_save(self):
        one = str(self.site.pk)
        r = self.client.patch(
            f"{URL}{self.grant.pk}/", {"site_ids": [one, one]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.grant.sites.all()), [self.site])
        r = self.client.patch(f"{URL}{self.grant.pk}/", {"site_ids": []}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.grant.sites.exists())
