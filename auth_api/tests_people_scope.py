"""Who sees whose name (auth_api.people_scope): the rule, its few exceptions,
and what must not give a hidden name away by the back door."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import Contact, ContactAssignment, ContactRole, Device, DeviceRole, DeviceType, Site
from audit.models import ChangeLogEntry, JournalEntry
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from auth_api.people_scope import ANOTHER, People, answering, current, for_viewer
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

User = get_user_model()
WORK = ["site", "device", "task", "plannedchange", "changeset", "delivery", "contact",
        "contactassignment", "script"]


class Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="Other", slug="other")
        cls.a = Site.objects.create(tenant=cls.tenant, name="Site A")
        cls.b = Site.objects.create(tenant=cls.tenant, name="Site B")
        cls.ada = cls.person("ada", "Ada Aarup", cls.a)
        cls.zubo = cls.person("zubo", "Zubo Hiddenson", cls.b)
        cls.head = cls.person("hedda", "Hedda Office")
        # At site A through a group.
        cls.abel = cls.member("abel", "Abel Group")
        team = Group.objects.create(name="A team")
        cls.abel.groups.add(team)
        cls.grant([cls.a]).groups.add(team)
        # Works here, at no site: may only read a catalog.
        cls.nomad = cls.member("nomad", "Nomad Nowhere")
        cls.grant([], ["devicerole"]).users.add(cls.nomad)
        cls.root = User.objects.create_superuser("root", "root@example.com", "x")
        UserProfile.objects.create(user=cls.root).tenants.add(cls.tenant)
        cls.set_visibility("site")

    @classmethod
    def set_visibility(cls, value):
        TenantSettings.objects.update_or_create(
            tenant=cls.tenant,
            defaults={"override_separation": True, "people_visibility": value})

    @classmethod
    def member(cls, username, name, tenant=None):
        first, _, last = name.partition(" ")
        # A number that is not found in an answer by chance.
        pk = {"id": 918273645} if username == "zubo" else {}
        u = User.objects.create_user(username, f"{username}@example.com", "x",
                                     first_name=first, last_name=last, **pk)
        UserProfile.objects.create(user=u, role="custom").tenants.add(tenant or cls.tenant)
        return u

    @classmethod
    def grant(cls, sites, types=WORK, actions=("view", "add", "change", "delete")):
        p = ObjectPermission.objects.create(
            name=f"p{ObjectPermission.objects.count()}", object_types=list(types),
            actions=list(actions))
        p.tenants.add(cls.tenant)
        p.sites.set(sites)
        return p

    @classmethod
    def person(cls, username, name, *sites):
        u = cls.member(username, name)
        cls.grant(sites).users.add(u)
        return u

    def as_(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def sees(self, user) -> set:
        people = People(user, self.tenant)
        return {u.username for u in User.objects.all() if people.sees(u.pk)}

    def device(self, site, name="sw1"):
        from api.models import Manufacturer

        m, _ = Manufacturer.objects.get_or_create(name="M", slug="m", tenant=self.tenant)
        t, _ = DeviceType.objects.get_or_create(
            tenant=self.tenant, manufacturer=m, model="X")
        r, _ = DeviceRole.objects.get_or_create(tenant=self.tenant, name="R", slug="r")
        return Device.objects.create(
            tenant=self.tenant, site=site, name=name, device_type=t, role=r)


class RuleTests(Base):
    def test_the_default_is_everyone(self):
        self.assertEqual(TenantSettings().people_visibility, "tenant")
        self.assertEqual(DeploymentSettings().people_visibility, "tenant")
        self.set_visibility("tenant")
        self.assertIn("zubo", self.sees(self.ada))

    def test_people_at_a_shared_site_and_people_of_the_whole_tenant(self):
        self.assertEqual(self.sees(self.ada), {"ada", "abel", "hedda", "root"})
        self.assertEqual(self.sees(self.abel), {"ada", "abel", "hedda", "root"})
        self.assertEqual(self.sees(self.zubo), {"zubo", "hedda", "root"})

    def test_the_whole_tenant_sees_everyone(self):
        everyone = {"ada", "abel", "zubo", "nomad", "hedda", "root"}
        for user in (self.head, self.root):
            self.assertEqual(self.sees(user), everyone)

    def test_a_person_at_no_site(self):
        self.assertEqual(self.sees(self.nomad), {"nomad", "hedda", "root"})

    def test_view_on_users_shows_every_name(self):
        """Given to a person or to a group, at one site or not."""
        lead = Group.objects.create(name="leads")
        p = self.grant([self.a], ["user"], ["view"])
        p.groups.add(lead)
        self.ada.groups.add(lead)
        ada = User.objects.get(pk=self.ada.pk)
        self.assertIn("zubo", self.sees(ada))
        self.assertIn("nomad", self.sees(ada))

    def test_a_grant_that_is_off_or_of_another_tenant_shares_nothing(self):
        p = self.grant([self.a])
        p.users.add(self.zubo)
        self.assertIn("zubo", self.sees(self.ada))
        p.enabled = False
        p.save()
        self.assertNotIn("zubo", self.sees(self.ada))
        p.enabled = True
        p.save()
        p.tenants.set([self.other])
        self.assertNotIn("zubo", self.sees(self.ada))

    def test_the_deployment_decides_until_the_tenant_does(self):
        TenantSettings.objects.update(override_separation=False)
        self.assertIn("zubo", self.sees(self.ada))
        d = DeploymentSettings.load()
        d.people_visibility = "site"
        d.save()
        self.assertNotIn("zubo", self.sees(self.ada))

    def test_shared_work_shows_the_people_on_it(self):
        from planning.models import Board, ChangeSet, Task, TaskStatus

        cs = ChangeSet.objects.create(tenant=self.tenant, name="Move", created_by=self.ada)
        self.assertNotIn("zubo", self.sees(self.ada))
        cs.approved_by = self.zubo
        cs.save()
        self.assertIn("zubo", self.sees(self.ada))
        # The approver of somebody else's set is not made known by it.
        self.assertNotIn("zubo", self.sees(self.abel))

        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        status = TaskStatus.objects.create(tenant=self.tenant, board=board, name="Todo")
        task = Task.objects.create(tenant=self.tenant, board=board, status=status, title="T",
                                   created_by=self.zubo)
        self.assertNotIn("zubo", self.sees(self.abel))
        task.assignees.add(self.abel)
        self.assertIn("zubo", self.sees(self.abel))
        self.assertIn("abel", self.sees(self.zubo))

    def test_the_contacts_of_a_site_are_known_there(self):
        role = ContactRole.objects.create(tenant=self.tenant, name="NOC", slug="noc")
        c = Contact.objects.create(tenant=self.tenant, name="Zubo Hiddenson", user=self.zubo)
        ContactAssignment.objects.create(
            tenant=self.tenant, contact=c, role=role, object_type="api.site",
            object_id=str(self.a.pk))
        self.assertIn("zubo", self.sees(self.ada))
        self.assertNotIn("zubo", self.sees(self.nomad))

    def test_text_a_machine_wrote(self):
        p = People(self.ada, self.tenant)
        self.assertEqual(p.scrub("Merged Core by zubo."), "Merged Core by another user.")
        self.assertEqual(p.scrub("Zubo Hiddenson approved Core"), "Another user approved Core")
        self.assertEqual(p.scrub("Merged Core by abel, zubonet is up"),
                         "Merged Core by abel, zubonet is up")
        self.assertEqual(p.scrub_html('<a href="/x?u=zubo">zubo wrote</a>'),
                         '<a href="/x?u=zubo">Another user wrote</a>')
        self.assertEqual(p.stored("old-account"), ANOTHER)
        self.assertEqual(p.stored("Redfish collector"), "Redfish collector")

    def test_presence_and_the_overwrite_warning_ask_the_same_rule(self):
        from api.edit_version import person_for

        ids = [self.abel.pk, self.zubo.pk]
        self.assertEqual(set(person_for(self.ada, self.tenant, ids)), {str(self.abel.pk)})
        self.assertEqual(set(person_for(self.head, self.tenant, ids)), {str(i) for i in ids})

    def test_a_file_made_in_the_background_is_made_for_its_reader(self):
        """A run and a report job have no request; they answer to a person."""
        from types import SimpleNamespace
        from unittest import mock

        from rest_framework.response import Response

        from api import object_report
        from jobs import runs

        run = SimpleNamespace(tenant=self.tenant, request_id=None, via="web")
        handler = SimpleNamespace(cause=lambda run: "Export")
        with runs._logged_as(run, self.ada, handler):
            self.assertFalse(current().sees(self.zubo.pk))
        self.assertTrue(current().everyone)

        seen = []

        def build(*args):
            seen.append(current().sees(self.zubo.pk))
            return Response({"detail": "enough"}, status=400)

        request = SimpleNamespace(user=self.ada)
        with mock.patch.multiple(
            object_report, build_report=build, _validated=lambda rt, raw: {},
            _job_get=lambda token: {}, _job_update=lambda *a, **k: None,
            job_request=lambda *a: (request, self.tenant),
        ):
            slug = next(iter(object_report.REPORT_TYPES))
            object_report.run_report_job("t", slug, self.ada.pk, str(self.tenant.pk), None,
                                         "localhost", True, {})
        self.assertEqual(seen, [False])

    def test_outside_a_request(self):
        self.assertTrue(current().everyone)
        with answering(self.ada, self.tenant):
            self.assertFalse(current().sees(self.zubo.pk))
        self.assertTrue(current().everyone)


@override_settings(API_STRICT_QUERY_PARAMS=False)
class AnswerTests(Base):
    def entry(self, user, site=None, **kw):
        return ChangeLogEntry.objects.create(
            tenant=self.tenant, user=user, user_name=user.username, action="update",
            object_type="api.site", object_id=str((site or self.a).pk), object_repr="Site A",
            object_site_id=(site or self.a).pk, **kw)

    def test_pickers(self):
        self.as_(self.ada)
        for url in ("/api/people/", "/api/people/?members=1", "/api/people/?search=zubo",
                    "/api/people/?members=1&search=zubo",
                    "/api/planning/assignable-users/?search=zubo"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertNotIn("zubo", r.content.decode().lower(), url)
        self.as_(self.head)
        self.assertContains(self.client.get("/api/people/"), "zubo")

    def test_a_token_of_a_limited_person(self):
        self.entry(self.zubo)
        key = generate_api_key()
        ApiToken.objects.create(user=self.ada, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(key), prefix=key[:8])
        r = self.client.get("/api/changelog/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("zubo", r.content.decode())

    def test_change_log(self):
        ChangeLogEntry.objects.all().delete()
        self.entry(self.zubo, cause="Change set Core, prepared by zubo, approved by hedda")
        self.entry(self.abel)
        self.as_(self.ada)
        data = self.client.get("/api/changelog/?object_type=api.site").json()
        self.assertEqual([r["user_name"] for r in data["results"]], ["abel", ANOTHER])
        self.assertEqual(data["results"][1]["cause"],
                         "Change set Core, prepared by another user, approved by hedda")
        self.assertTrue(data["results"][1]["user_avatar"]["hidden"])
        # The filter is no way to ask who did it.
        self.assertEqual(self.client.get("/api/changelog/?user=zubo").json()["count"], 0)
        self.assertEqual(self.client.get("/api/changelog/?user=abel").json()["count"], 1)
        self.assertNotIn("zubo", self.client.get("/api/changelog/users/").json()["results"])

    def test_a_search_does_not_find_a_hidden_name(self):
        for name in ("zubo → Mail", "abel → Mail", "zubonet"):
            e = self.entry(self.head)
            ChangeLogEntry.objects.filter(pk=e.pk).update(object_repr=name)
        self.as_(self.ada)

        def found(q):
            r = self.client.get(f"/api/changelog/?search={q}").json()
            return sorted(x["object_repr"] for x in r["results"])

        self.assertEqual(found("zub"), ["zubonet"])
        self.assertEqual(found("zubo"), ["zubonet"])
        self.assertEqual(found("abel"), ["abel → Mail"])
        self.as_(self.head)
        self.assertEqual(len(found("zubo")), 2)

    def test_the_change_log_of_an_administrator_is_complete(self):
        self.entry(self.zubo, cause="Prepared by ada")
        for user in (self.root, self.head):
            self.as_(user)
            r = self.client.get("/api/changelog/?user=zubo").json()
            self.assertEqual((r["count"], r["results"][0]["user_name"]), (1, "zubo"))

    def test_a_long_change_log_asks_no_more_than_a_short_one(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.as_(self.ada)
        counts = []
        for n in (2, 60):
            for i in range(n):
                self.entry((self.zubo, self.abel, self.ada)[i % 3], cause="By zubo")
            with CaptureQueriesContext(connection, ) as q:
                self.client.get("/api/changelog/?page_size=200")
            counts.append(len(q))
        self.assertLessEqual(counts[1], counts[0] + 1)

    def test_a_mention_of_somebody_hidden(self):
        JournalEntry.objects.create(
            tenant=self.tenant, object_type="api.site", object_id=str(self.a.pk),
            object_site_id=self.a.pk, author_name="hedda", created_by=self.head,
            comments="@zubo and @abel, please look")
        self.as_(self.ada)
        r = self.client.get(
            f"/api/journal/?object_type=api.site&object_id={self.a.pk}").json()
        row = r["results"][0]
        self.assertEqual(row["author_name"], "hedda")
        self.assertEqual(row["comments"], "Another user and @abel, please look")

    def test_picture(self):
        self.zubo.profile.avatar = "avatars/zz.webp"
        self.zubo.profile.save()
        self.as_(self.ada)
        self.assertEqual(self.client.get("/media/avatars/zz.webp").status_code, 404)

    def test_contacts(self):
        c = Contact.objects.create(tenant=self.tenant, name="Zubo Hiddenson", user=self.zubo)
        plain = Contact.objects.create(tenant=self.tenant, name="Supplier desk")
        role = ContactRole.objects.create(tenant=self.tenant, name="NOC", slug="noc")
        dev = self.device(self.a)
        ContactAssignment.objects.create(
            tenant=self.tenant, contact=c, role=role, object_type="api.device",
            object_id=str(dev.pk))
        # Contacts are shared by the sites; the site limit is not on them.
        self.grant([], ["contact", "contactassignment"]).users.add(self.ada)
        self.as_(self.ada)
        r = self.client.get("/api/contacts/").json()
        self.assertEqual([(x["name"]) for x in r["results"]], [plain.name])
        self.assertEqual(r["count"], 1)
        self.assertEqual(self.client.get(f"/api/contacts/{c.pk}/").status_code, 404)
        r = self.client.get(
            f"/api/contact-assignments/?object_type=api.device&object_id={dev.pk}").json()
        self.assertEqual(r["results"][0]["contact"]["name"], ANOTHER)
        self.assertIsNone(r["results"][0]["contact"]["id"])

    def test_a_save_keeps_the_people_the_form_did_not_show(self):
        from planning.models import Board, PlannedChange, Task, TaskStatus

        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        status = TaskStatus.objects.create(tenant=self.tenant, board=board, name="Todo")
        task = Task.objects.create(tenant=self.tenant, board=board, status=status, title="T",
                                   created_by=self.head)
        task.assignees.add(self.zubo)
        self.as_(self.ada)
        url = f"/api/planning/tasks/{task.pk}/"
        r = self.client.get(url).json()
        self.assertEqual(r["assignees"], [])
        self.assertEqual([p["display_name"] for p in r["assignee_detail"]], [ANOTHER])
        r = self.client.patch(url, {"title": "T2", "assignees": [self.abel.pk]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(task.assignees.all()), {self.zubo, self.abel})
        # Nor can the id be tried.
        r = self.client.patch(url, {"assignees": [self.zubo.pk]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(
            self.client.get(f"/api/planning/tasks/?assignee={self.zubo.pk}").json()["count"], 0)

        # Planned changes are fenced by their object, not by the grant.
        self.grant([], ["plannedchange"]).users.add(self.ada)
        pc = PlannedChange.objects.create(
            tenant=self.tenant, kind="update", object_type="api.site", object_id=self.a.pk,
            title="Later", payload={}, responsible=self.zubo, created_by=self.head)
        url = f"/api/planning/planned-changes/{pc.pk}/"
        r = self.client.patch(url, {"note": "x", "responsible": None}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["responsible"])
        pc.refresh_from_db()
        self.assertEqual(pc.responsible, self.zubo)

    def person_field(self, value, device=None):
        from customization.models import CustomField

        CustomField.objects.create(tenant=self.tenant, key="buddy", label="Buddy",
                                   type="object", related_model="user",
                                   applies_to=["device"])
        dev = device or self.device(self.a)
        dev.custom_fields = {"buddy": str(value), "rackside": "left"}
        dev.save()
        return dev

    def test_a_person_in_a_custom_field(self):
        dev = self.person_field(self.zubo.pk)
        url = f"/api/devices/{dev.pk}/"
        self.as_(self.ada)
        cf = self.client.get(url).json()["custom_fields"]
        self.assertEqual(cf, {"buddy": ANOTHER, "rackside": "left"})
        r = self.client.get(
            "/api/customization/object-labels/", {"model": "user", "ids": ANOTHER}).json()
        self.assertEqual(r["results"][0]["label"], ANOTHER)
        r = self.client.get(
            "/api/customization/object-labels/", {"model": "user", "ids": self.zubo.pk}).json()
        self.assertEqual(r["results"], [])

        # The form sends back what it showed.
        r = self.client.patch(
            url, {"custom_fields": {**cf, "rackside": "right"}}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        dev.refresh_from_db()
        self.assertEqual(dev.custom_fields,
                         {"buddy": str(self.zubo.pk), "rackside": "right"})
        # Nobody hidden is picked by number.
        self.assertNotIn(str(self.zubo.pk), r.content.decode())
        mine = self.device(self.a, "sw2")
        r = self.client.patch(f"/api/devices/{mine.pk}/",
                              {"custom_fields": {"buddy": str(self.zubo.pk)}}, format="json")
        self.assertEqual(r.status_code, 400)
        # Somebody seen replaces them, and it can be emptied.
        r = self.client.patch(
            url, {"custom_fields": {"buddy": str(self.abel.pk)}}, format="json")
        self.assertEqual(r.json()["custom_fields"], {"buddy": str(self.abel.pk)})
        # Head office reads the account.
        self.as_(self.head)
        self.assertEqual(self.client.get(url).json()["custom_fields"]["buddy"],
                         str(self.abel.pk))

    def test_a_custom_field_export_reads_back(self):
        dev = self.person_field(self.zubo.pk)
        self.as_(self.ada)
        r = self.client.get("/api/io/device/export/?fmt=json")
        text = b"".join(r.streaming_content).decode() if r.streaming else r.content.decode()
        self.assertIn(ANOTHER, text)
        self.assertNotIn(str(self.zubo.pk), text)
        r = self.client.post("/api/io/device/import/", {
            "rows": [{"id": str(dev.pk),
                      "custom_fields": '{"buddy": "Another user", "rackside": "top"}'}],
            "dry_run": False}, format="json")
        self.assertEqual(r.json().get("errors"), [], r.content)
        dev.refresh_from_db()
        self.assertEqual(dev.custom_fields,
                         {"buddy": str(self.zubo.pk), "rackside": "top"})

    def test_a_plan_leaves_hidden_people_alone(self):
        from planning.diffing import diff_update

        dev = self.person_field(self.zubo.pk)
        with answering(self.ada, self.tenant):
            changed, _before, _rows = diff_update(
                dev, {"custom_fields": {"buddy": ANOTHER, "rackside": "left"}})
            self.assertEqual(changed, {})
            changed, _before, _rows = diff_update(
                dev, {"custom_fields": {"buddy": ANOTHER, "rackside": "up"}})
        self.assertEqual(changed["custom_fields"],
                         {"buddy": str(self.zubo.pk), "rackside": "up"})

    def test_the_contact_of_an_account_that_went(self):
        """Off or deleted: whoever could not see the name still can't."""
        self.grant([], ["contact", "contactassignment"]).users.add(self.ada, self.zubo)
        for user in (self.zubo, self.abel):
            Contact.objects.create(tenant=self.tenant, name=user.get_full_name(), user=user)

        def names(user):
            self.as_(user)
            return {c["name"] for c in self.client.get("/api/contacts/").json()["results"]}

        self.assertEqual(names(self.ada), {"Abel Group"})
        for user in (self.zubo, self.abel):
            user.is_active = False
            user.save()
        self.assertFalse(Contact.objects.filter(user__isnull=False).exists())
        self.assertEqual(names(self.ada), {"Abel Group"})
        self.assertEqual(names(self.head), {"Abel Group", "Zubo Hiddenson"})
        self.zubo.delete()
        self.assertEqual(names(self.ada), {"Abel Group"})
        self.assertEqual(names(self.head), {"Abel Group", "Zubo Hiddenson"})

    def test_an_export_reads_back(self):
        from planning.models import Board, Task, TaskStatus

        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        status = TaskStatus.objects.create(tenant=self.tenant, board=board, name="Todo")
        Task.objects.create(tenant=self.tenant, board=board, status=status, title="T",
                            created_by=self.zubo)
        self.as_(self.ada)
        r = self.client.get("/api/io/task/export/?fmt=csv")
        text = b"".join(r.streaming_content).decode() if r.streaming else r.content.decode()
        self.assertIn(ANOTHER, text)
        self.assertNotIn("zubo", text)

    def test_a_person_inside_a_planned_change(self):
        from planning.models import PlannedChange

        dev = self.device(self.a)
        self.grant([], ["plannedchange"]).users.add(self.ada)
        PlannedChange.objects.create(
            tenant=self.tenant, kind="update", object_type="planning.plannedchange",
            object_id=dev.pk, title="Hand over", payload={"responsible": self.zubo.pk},
            before={"responsible": self.abel.pk}, created_by=self.ada,
            display=[{"field": "responsible", "label": "Responsible", "from": "abel",
                      "to": "zubo"}])
        from planning.serializers import PlannedChangeSerializer

        pc = PlannedChange.objects.get()
        with answering(self.ada, self.tenant):
            out = PlannedChangeSerializer(pc).data
        self.assertEqual(out["payload"], {"responsible": None})
        self.assertEqual(out["before"], {"responsible": self.abel.pk})
        self.assertEqual((out["display"][0]["from"], out["display"][0]["to"]),
                         ("abel", ANOTHER))
        from api.io import io_for

        with answering(self.ada, self.tenant):
            row = io_for("plannedchange").to_row(pc, visibility=PlannedChangeSerializer())
        self.assertEqual(row["payload"], '{"responsible": null}')
        self.assertNotIn("zubo", str(row))

    def test_who_undid_a_change_set(self):
        from types import SimpleNamespace

        from planning.change_set_api import ChangeSetSerializer
        from planning.models import ChangeSet

        cs = ChangeSet.objects.create(tenant=self.tenant, name="Core", state="merged",
                                      created_by=self.head, undone_by=self.zubo)
        view = SimpleNamespace(action="list")
        with answering(self.ada, self.tenant):
            out = ChangeSetSerializer(cs, context={"view": view}).data
        self.assertEqual((out["created_by_username"], out["undone_by_username"]),
                         ("hedda", ANOTHER))

    def test_mail_to_one_person(self):
        from core.email import send_html_email

        kw = dict(html_body="<p>zubo set the date</p>", text_body="zubo set the date",
                  tenant=self.tenant)
        send_html_email("Task by zubo", [self.ada.email], reader=self.ada, **kw)
        send_html_email("Task by zubo", [self.head.email], reader=self.head, **kw)
        cut, whole = mail.outbox
        self.assertEqual(cut.subject, "Task by another user")
        self.assertNotIn("zubo", cut.body + str(cut.alternatives))
        self.assertIn("zubo", whole.body)

    def test_a_name_with_an_apostrophe_in_a_mail(self):
        """In HTML it is written "O&#x27;Brien"."""
        from django.utils.html import escape

        User.objects.filter(pk=self.zubo.pk).update(first_name="Zoe", last_name="O'Brien")
        people = People(self.ada, self.tenant)
        html = f'<p style="a">{escape("Sent by Zoe O'Brien & co.")}</p>'
        self.assertEqual(people.scrub_html(html), '<p style="a">Sent by another user &amp; co.</p>')
        same = "<p>A &rarr; B&nbsp;</p>"
        self.assertEqual(people.scrub_html(same), same)

    def test_export_template_cannot_reach_a_hidden_name(self):
        from api.models import ExportTemplate

        self.entry(self.zubo)
        dev = self.device(self.a)
        JournalEntry.objects.create(
            tenant=self.tenant, object_type="api.device", object_id=str(dev.pk),
            object_site_id=self.a.pk, author_name="zubo", created_by=self.zubo, comments="x")
        self.grant([], ["exporttemplate"]).users.add(self.ada)
        t = ExportTemplate.objects.create(
            tenant=self.tenant, name="t", object_type="api.device",
            template_code="{% for d in queryset %}{{ d.name }} {{ d.created_by.username }}"
                          "{% endfor %}")
        self.as_(self.ada)
        r = self.client.get(f"/api/export-templates/{t.pk}/render/?ids={dev.pk}")
        self.assertNotIn("zubo", r.content.decode())

    def test_the_setting_is_for_administrators(self):
        self.as_(self.ada)
        r = self.client.put("/api/tenant-settings/", {"people_visibility": "tenant"},
                              format="json")
        self.assertEqual(r.status_code, 403)
        self.as_(self.root)
        r = self.client.put("/api/tenant-settings/", {"people_visibility": "nobody"},
                              format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.put(
            "/api/tenant-settings/",
            {"override_separation": True, "people_visibility": "tenant"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.as_(self.ada)
        self.assertContains(self.client.get("/api/people/"), "zubo")

    def test_another_tenant(self):
        stranger = self.member("stranger", "Stranger Danger", tenant=self.other)
        self.assertNotIn(stranger.pk, for_viewer(self.ada, self.tenant).ids)
