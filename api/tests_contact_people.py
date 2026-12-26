"""Danbyte accounts as contacts (``Contact.user``, api.contact_people).

Pinned here: attaching a person makes their linked contact once and reuses
it, only for members of the tenant and only for callers who may pick people;
the name and email follow the account; a deleted or deactivated account
leaves a plain contact; and plain contacts behave as before.
"""
from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from auth_api.builtin_groups import ensure_builtin_groups
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from .models import Contact, ContactAssignment, Site


class ContactPeopleTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_builtin_groups()
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="Other", slug="other")
        cls.ams = Site.objects.create(tenant=cls.tenant, name="AMS")
        cls.lon = Site.objects.create(tenant=cls.tenant, name="LON")

        cls.jane = cls._member("jdoe", first="Jane", last="Doe", email="jane@example.com")
        cls.stranger = cls._member("stranger", tenant=cls.other, first="Sam")

        # May attach contacts and pick people (task writers may).
        cls.noc = cls._member("noc")
        cls._grant(cls.noc, ["site"], ["view"])
        cls._grant(cls.noc, ["contactassignment"], ["view", "add", "change", "delete"])
        cls._grant(cls.noc, ["contact"], ["view", "add", "change"])
        cls._grant(cls.noc, ["task"], ["view", "add", "change"])

        # May attach and add contacts, but not list people.
        cls.clerk = cls._member("clerk")
        cls._grant(cls.clerk, ["site"], ["view"])
        cls._grant(cls.clerk, ["contactassignment"], ["view", "add", "change", "delete"])
        cls._grant(cls.clerk, ["contact"], ["view", "add", "change"])

        # May pick people and attach, but not add contacts.
        cls.picker = cls._member("picker")
        cls._grant(cls.picker, ["site"], ["view"])
        cls._grant(cls.picker, ["contactassignment"], ["view", "add"])
        cls._grant(cls.picker, ["contact"], ["view"])
        cls._grant(cls.picker, ["task"], ["view", "add"])

        cls.root = User.objects.create_superuser("root", "root@example.com", "x")
        UserProfile.objects.create(user=cls.root).tenants.add(cls.tenant)

    @classmethod
    def _member(cls, name, tenant=None, first="", last="", email=""):
        user = User.objects.create_user(
            name, email, "x", first_name=first, last_name=last
        )
        UserProfile.objects.create(user=user).tenants.add(tenant or cls.tenant)
        return user

    @classmethod
    def _grant(cls, user, types, actions):
        perm = ObjectPermission.objects.create(
            name=f"{user.username}-{'-'.join(types)}",
            object_types=list(types), actions=list(actions),
        )
        perm.users.add(user)
        return perm

    def _as(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()

    def _attach(self, site=None, **body):
        return self.client.post(
            "/api/contact-assignments/",
            {"object_type": "api.site", "object_id": str((site or self.ams).id),
             "priority": "primary", **body},
            format="json",
        )

    # ── linking ────────────────────────────────────────────────────────────
    def test_attaching_a_person_makes_their_contact_once(self):
        self._as(self.noc)
        r = self._attach(user_id=self.jane.id)
        self.assertEqual(r.status_code, 201, r.content)
        contact = Contact.objects.get(tenant=self.tenant, user=self.jane)
        self.assertEqual(contact.name, "Jane Doe")
        self.assertEqual(contact.email, "jane@example.com")
        self.assertEqual(r.json()["contact"]["id"], str(contact.id))
        self.assertEqual(r.json()["contact"]["user"]["id"], self.jane.id)
        self.assertEqual(r.json()["contact"]["user"]["display_name"], "Jane Doe")
        self.assertIn("color", r.json()["contact"]["user"]["avatar"])

        r = self._attach(site=self.lon, user_id=self.jane.id)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Contact.objects.filter(user=self.jane).count(), 1)
        self.assertEqual(
            ContactAssignment.objects.filter(contact=contact).count(), 2
        )

    def test_a_plain_contact_with_the_same_name_and_email_is_adopted(self):
        twin = Contact.objects.create(
            tenant=self.tenant, name="Jane Doe", email="JANE@example.com", phone="1"
        )
        self._as(self.noc)
        self.assertEqual(self._attach(user_id=self.jane.id).status_code, 201)
        twin.refresh_from_db()
        self.assertEqual(twin.user_id, self.jane.id)
        self.assertEqual(twin.phone, "1")
        self.assertEqual(Contact.objects.filter(tenant=self.tenant).count(), 1)

    def test_a_taken_name_gets_the_username(self):
        Contact.objects.create(tenant=self.tenant, name="Jane Doe", email="other@x.io")
        self._as(self.noc)
        self.assertEqual(self._attach(user_id=self.jane.id).status_code, 201)
        self.assertEqual(
            Contact.objects.get(user=self.jane).name, "Jane Doe (jdoe)"
        )

    def test_another_tenants_person_is_refused(self):
        self._as(self.noc)
        r = self._attach(user_id=self.stranger.id)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("user_id", r.json())
        self.assertFalse(Contact.objects.filter(user=self.stranger).exists())
        self.assertFalse(ContactAssignment.objects.exists())

    def test_superuser_cannot_link_a_non_member_either(self):
        self._as(self.root)
        self.assertEqual(self._attach(user_id=self.stranger.id).status_code, 400)
        # The picker's member list leaves them out too.
        ids = {p["id"] for p in self.client.get("/api/people/?members=1").json()["results"]}
        self.assertIn(self.jane.id, ids)
        self.assertNotIn(self.stranger.id, ids)
        ids = {p["id"] for p in self.client.get("/api/people/").json()["results"]}
        self.assertIn(self.stranger.id, ids)

    def test_an_unknown_or_inactive_person_is_refused(self):
        self._as(self.noc)
        self.assertEqual(self._attach(user_id=999999).status_code, 400)
        gone = self._member("gone", first="Gone")
        gone.is_active = False
        gone.save()
        self.assertEqual(self._attach(user_id=gone.id).status_code, 400)

    def test_a_caller_without_people_rights_cannot_link(self):
        self._as(self.clerk)
        self.assertEqual(self.client.get("/api/people/").status_code, 403)
        r = self._attach(user_id=self.jane.id)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Contact.objects.filter(user=self.jane).exists())
        # Plain contacts still attach.
        plain = Contact.objects.create(tenant=self.tenant, name="Ada")
        self.assertEqual(self._attach(contact_id=str(plain.id)).status_code, 201)

    def test_making_a_contact_needs_the_right_to_add_one(self):
        self._as(self.picker)
        r = self._attach(user_id=self.jane.id)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Contact.objects.filter(user=self.jane).exists())
        # Reusing an existing linked contact does not.
        Contact.objects.create(
            tenant=self.tenant, user=self.jane, name="Jane Doe", email="jane@example.com"
        )
        self.assertEqual(self._attach(user_id=self.jane.id).status_code, 201)

    def test_contact_and_person_together_or_neither_are_refused(self):
        plain = Contact.objects.create(tenant=self.tenant, name="Ada")
        self._as(self.noc)
        r = self._attach(contact_id=str(plain.id), user_id=self.jane.id)
        self.assertEqual(r.status_code, 400)
        r = self._attach()
        self.assertEqual(r.status_code, 400)
        self.assertIn("contact_id", r.json())

    def test_a_refused_assignment_leaves_no_contact(self):
        foreign = Site.objects.create(tenant=self.other, name="NYC")
        self._as(self.noc)
        r = self._attach(site=foreign, user_id=self.jane.id)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Contact.objects.filter(user=self.jane).exists())

    # ── following the account ──────────────────────────────────────────────
    def _linked(self):
        return Contact.objects.create(
            tenant=self.tenant, user=self.jane, name="Jane Doe",
            email="jane@example.com", phone="+45 1234",
        )

    def test_name_and_email_follow_the_account(self):
        contact = self._linked()
        self.jane.last_name = "Smith"
        self.jane.email = "jane.smith@example.com"
        self.jane.save()
        contact.refresh_from_db()
        self.assertEqual(contact.name, "Jane Smith")
        self.assertEqual(contact.email, "jane.smith@example.com")
        self.assertEqual(contact.phone, "+45 1234")
        self.assertEqual(contact.user_id, self.jane.id)

    def test_a_login_does_not_touch_the_contact(self):
        contact = self._linked()
        stamp = contact.updated_at
        from django.utils import timezone

        self.jane.last_login = timezone.now()
        self.jane.save(update_fields=["last_login"])
        contact.refresh_from_db()
        self.assertEqual(contact.updated_at, stamp)

    def test_the_api_refuses_a_new_name_or_email_on_a_linked_contact(self):
        contact = self._linked()
        self._as(self.noc)
        url = f"/api/contacts/{contact.id}/"
        r = self.client.patch(url, {"name": "Someone"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("name", r.json())
        r = self.client.patch(url, {"email": "x@example.com"}, format="json")
        self.assertEqual(r.status_code, 400)
        # The current values and the other fields are fine.
        r = self.client.patch(
            url, {"name": "Jane Doe", "email": "jane@example.com",
                  "phone": "+45 9999", "title": "NOC"},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        contact.refresh_from_db()
        self.assertEqual((contact.phone, contact.title), ("+45 9999", "NOC"))

    def test_deleting_the_account_leaves_a_plain_contact(self):
        contact = self._linked()
        ContactAssignment.objects.create(
            tenant=self.tenant, contact=contact,
            object_type="api.site", object_id=str(self.ams.id),
        )
        self.jane.delete()
        contact.refresh_from_db()
        self.assertIsNone(contact.user_id)
        self.assertEqual(contact.name, "Jane Doe")
        self.assertEqual(contact.email, "jane@example.com")
        self.assertEqual(contact.assignments.count(), 1)
        # Recorded in the change log, which the FK's bulk SET_NULL would not.
        from audit.models import ChangeLogEntry

        self.assertTrue(
            ChangeLogEntry.objects.filter(object_id=str(contact.id)).exists()
        )

    def test_deactivating_the_account_unlinks_the_contact(self):
        contact = self._linked()
        self.jane.is_active = False
        self.jane.save()
        contact.refresh_from_db()
        self.assertIsNone(contact.user_id)
        self.assertEqual(contact.name, "Jane Doe")

    # ── the constraint ─────────────────────────────────────────────────────
    def test_one_linked_contact_per_person_per_tenant(self):
        self._linked()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Contact.objects.create(tenant=self.tenant, user=self.jane, name="Jane 2")
        # Another tenant may have its own, and plain contacts are unlimited.
        Contact.objects.create(tenant=self.other, user=self.jane, name="Jane Doe")
        Contact.objects.create(tenant=self.tenant, name="A")
        Contact.objects.create(tenant=self.tenant, name="B")

    # ── plain contacts are unchanged ───────────────────────────────────────
    def test_plain_contacts_behave_as_before(self):
        plain = Contact.objects.create(tenant=self.tenant, name="Ada", email="ada@x.io")
        self._as(self.noc)
        r = self.client.patch(
            f"/api/contacts/{plain.id}/", {"name": "Ada L", "email": "al@x.io"},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["user"])
        r = self._attach(contact_id=str(plain.id))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["contact"]["user"])

    def test_user_is_not_settable_through_the_api_or_a_file(self):
        self._as(self.noc)
        r = self.client.post(
            "/api/contacts/", {"name": "Eve", "user": self.jane.id,
                               "user_id": self.jane.id},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(Contact.objects.get(name="Eve").user_id)

        from auth_api.object_types import slug_for_model

        from .bulk_import import importable_field_names
        from .io import io_for

        handler = io_for(slug_for_model(Contact))
        self.assertNotIn("user", handler.column_names())
        self.assertNotIn("user", [f["name"] for f in importable_field_names(Contact)])
        row = handler.to_row(self._linked())
        self.assertNotIn("user", row)
