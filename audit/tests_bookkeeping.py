"""What the system keeps for itself is no change (audit.bookkeeping), and the
entries of earlier versions can be removed, and only those (audit.cleanup)."""
from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Device, DeviceRole, DeviceType, ExportTemplate, Manufacturer, Site
from audit import bookkeeping, cleanup
from audit.apps import AUDITED_MODELS
from audit.bulk import log_bulk_update
from audit.context import clear_context, set_context
from audit.models import ChangeLogEntry
from audit.retention import prune
from core.models import DeploymentSettings, Organization, Tenant
from integrations.models import DhcpReservation, DhcpScope, WindowsServerConnection
from prtg.models import PrtgConnection

User = get_user_model()
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                      "LOCATION": "bookkeeping"}}


@override_settings(CACHES=LOCMEM)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.prtg = PrtgConnection.objects.create(
            tenant=self.tenant, name="PRTG", url="https://prtg.example.com",
            groups_cache=[{"objid": i, "name": f"Group {i}"} for i in range(400)])
        self.dep = DeploymentSettings.load()
        ChangeLogEntry.objects.all().delete()
        self.addCleanup(clear_context)

    def everything(self, on=True):
        self.dep.changelog_detail = "everything" if on else "changes"
        self.dep.save()
        ChangeLogEntry.objects.all().delete()

    def poll(self, n=0):
        self.prtg.last_status_at = timezone.now()
        self.prtg.last_status_summary = {"sensors": 1200 + n, "down": 3}
        self.prtg.save(update_fields=["last_status_at", "last_status_summary"])

    def entries(self, **kw):
        return list(ChangeLogEntry.objects.filter(**kw).order_by("timestamp"))


class PlacedTests(TestCase):
    def test_every_such_column_has_its_place(self):
        """A new ``last_*``, ``*_at`` or summary column on an audited model:
        put it in BOOKKEEPING, or in CHANGES when a person acts on it."""
        astray, unknown = [], []
        for path in AUDITED_MODELS:
            model = apps.get_model(path)
            label = model._meta.label_lower
            names = {f.name for f in model._meta.concrete_fields}
            own = bookkeeping.fields_of(label)
            kept = bookkeeping.CHANGES.get(label, frozenset())
            self.assertEqual(own & kept, set(), label)
            unknown += [f"{label}.{n}" for n in (own | kept) - names]
            astray += [f"{label}.{n}" for n in names - own - kept - {"created_at", "updated_at"}
                       if bookkeeping.LOOKS_LIKE.search(n)]
        self.assertEqual((sorted(astray), sorted(unknown)), ([], []))
        audited = {p.lower() for p in AUDITED_MODELS}
        self.assertEqual((bookkeeping.BOOKKEEPING.keys() | bookkeeping.CHANGES.keys()) - audited,
                         set())


    def test_nobody_can_write_one_through_the_api(self):
        """A column a person sets in a form is a change, whatever its name."""
        from auth_api.tests_people_sweep import api_routes

        found = set()
        for _route, callback in api_routes():
            cls = getattr(callback, "cls", None)
            ser = getattr(cls, "serializer_class", None)
            model = getattr(getattr(ser, "Meta", None), "model", None)
            if model is None:
                continue
            own = bookkeeping.fields_of(model._meta.label_lower)
            if own:
                found |= {f"{model._meta.label_lower}.{f.source}"
                          for f in ser().fields.values() if not f.read_only and f.source in own}
        # A script that reports what it found says when it saw it.
        self.assertEqual(found, {"api.installedsoftware.last_seen"})


class ChangesTests(Base):
    def test_a_poll_is_no_change_by_any_path(self):
        self.poll()
        self.prtg.save()  # everything, as a careless sync does
        self.prtg.last_error = "timed out"
        self.prtg.save()
        log_bulk_update([PrtgConnection.objects.get()], {"last_error": "other"})
        user = User.objects.create_user("bob")
        ChangeLogEntry.objects.filter(access=True)._raw_delete("default")
        set_context(user, "r1", via="ui")  # whoever saves
        self.poll(1)
        self.assertEqual(self.entries(), [])

    def test_a_poll_costs_no_query(self):
        with CaptureQueriesContext(connection) as q:
            self.poll()
        self.assertEqual(len([c for c in q if "prtg_prtgconnection" in c["sql"]]), 1)

    def test_a_real_change_is_logged_without_the_rest(self):
        self.prtg.enabled = False
        self.prtg.last_error = "20 failures"
        self.prtg.save()
        e, = self.entries()
        self.assertEqual(e.changes, {"enabled": {"old": True, "new": False}})
        self.assertFalse(e.routine)
        for copy in (e.pre_change, e.post_change):
            self.assertIn("url", copy)
            self.assertEqual(copy.keys() & bookkeeping.fields_of("prtg.prtgconnection"), set())
        self.assertLess(len(json.dumps(e.post_change)), 4000)

    def test_a_reservation_that_moved(self):
        conn = WindowsServerConnection.objects.create(
            tenant=self.tenant, name="W", host="dc.example.com")
        scope = DhcpScope.objects.create(connection=conn, scope_id="10.0.0.0", name="S")
        row = DhcpReservation.objects.create(scope=scope, ip="10.0.0.5", mac="aa:bb:cc:00:00:01")
        ChangeLogEntry.objects.all().delete()
        row.last_seen_at = timezone.now()
        row.save()
        self.assertEqual(self.entries(), [])
        row.last_seen_at, row.mac = timezone.now(), "aa:bb:cc:00:00:02"
        row.save()
        e, = self.entries()
        self.assertEqual(set(e.changes), {"mac"})

    def test_one_instance_saved_twice(self):
        self.prtg.enabled = False
        self.prtg.save()
        self.poll()  # must not compare with what the first save kept
        self.assertEqual(len(self.entries()), 1)


class SizeTests(Base):
    def test_large_values_are_replaced(self):
        site = Site.objects.create(tenant=self.tenant, name="S")
        maker = Manufacturer.objects.create(tenant=self.tenant, name="M")
        d = Device.objects.create(
            tenant=self.tenant, name="d", site=site,
            role=DeviceRole.objects.create(tenant=self.tenant, name="R"),
            device_type=DeviceType.objects.create(
                tenant=self.tenant, manufacturer=maker, model="X"))
        ChangeLogEntry.objects.all().delete()
        d.local_context_data = {f"k{i}": "x" * 100 for i in range(300)}
        d.save()
        e, = self.entries()
        said = e.changes["local_context_data"]
        self.assertTrue(said["cut"])
        self.assertEqual(len(said["new"]["keys"]), 51)
        self.assertGreater(said["new"]["bytes"], 30_000)
        self.assertLess(len(json.dumps([e.changes, e.pre_change, e.post_change])), 20_000)

    def test_many_middling_values_together(self):
        kept = bookkeeping.fit_row("x.y", {f"f{i}": "é" * 1000 for i in range(200)})
        self.assertLessEqual(bookkeeping._size(kept), bookkeeping.ENTRY_LIMIT + 2000)
        self.assertEqual(bookkeeping.fit_row("x.y", {"a": 1, "b": "short"}),
                         {"a": 1, "b": "short"})

    def test_a_template_keeps_its_earlier_text(self):
        t = ExportTemplate.objects.create(
            tenant=self.tenant, name="t", object_type="api.device", template_code="a" * 90_000)
        self.assertEqual(self.entries()[0].post_change["template_code"], "a" * 90_000)
        t.template_code = "b" * 90_000
        t.save()
        self.assertEqual(self.entries()[1].changes["template_code"]["old"], "a" * 90_000)


class EverythingTests(Base):
    def test_a_poll_is_a_small_marked_entry(self):
        self.everything()
        self.poll()
        e, = self.entries()
        self.assertTrue(e.routine)
        self.assertEqual(set(e.changes), {"last_status_at", "last_status_summary"})
        self.assertEqual((e.pre_change, e.post_change), (None, None))
        self.prtg.groups_cache = [{"objid": i} for i in range(900)]
        self.prtg.last_error = "x" * 5000
        self.prtg.save()
        e = self.entries()[-1]
        self.assertEqual(e.changes["last_error"]["new"], "5,000 characters")
        self.assertEqual(set(e.changes["groups_cache"]["new"]), {"keys", "bytes"})
        self.assertLess(len(json.dumps(e.changes)), 2000)

    def test_a_real_change_beside_it_is_an_entry_of_its_own(self):
        self.everything()
        self.prtg.enabled = False
        self.prtg.last_error = "x"
        self.prtg.save()
        self.assertEqual(sorted((e.routine, *e.changes) for e in self.entries()),
                         [(False, "enabled"), (True, "last_error")])
        self.assertNotIn("last_error", self.entries(routine=False)[0].post_change)

    def test_hidden_unless_asked_for(self):
        self.everything()
        self.poll()
        root = User.objects.create_superuser("root", password="x")
        c = APIClient()
        c.force_login(root)
        s = c.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        one = f"/api/changelog/?object_type=prtg.prtgconnection&object_id={self.prtg.pk}"
        for url in ("/api/changelog/?page_size=50", one):
            n = c.get(url).json()["count"]
            rows = c.get(f"{url}&routine=1").json()
            self.assertEqual(rows["count"], n + 1, url)
        self.assertTrue(rows["results"][0]["routine"])

    def test_kept_for_their_own_time(self):
        self.everything()
        self.poll()
        Site.objects.create(tenant=self.tenant, name="S")
        ChangeLogEntry.objects.update(timestamp=timezone.now() - timedelta(days=40))
        self.dep.routine_log_retention_days = 60
        self.dep.save()
        self.assertEqual(prune()["deleted"], 0)
        self.dep.routine_log_retention_days = 30
        self.dep.save()
        self.assertEqual(prune()["routine_deleted"], 1)
        self.assertEqual(self.entries(object_type="api.site")[0].routine, False)

    def test_a_superuser_switches_and_it_is_logged(self):
        root = User.objects.create_superuser("root", password="x")
        admin = User.objects.create_user("adam", password="x")
        from auth_api.models import ObjectPermission

        ObjectPermission.objects.create(
            name="p", object_types=["*", "user"], actions=["view", "change"]).users.add(admin)
        c = APIClient()
        c.force_login(admin)
        url = "/api/deployment/email/"
        r = c.put(url, {"changelog_detail": "everything"}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(c.put(url, {"changelog_detail": "changes", "deployment_name": "X"},
                                 format="json").status_code, 200)
        c.force_login(root)
        self.assertEqual(
            c.put(url, {"changelog_detail": "everything"}, format="json").status_code, 200)
        self.assertTrue(bookkeeping.everything())
        e = self.entries(object_type="core.deploymentsettings")[-1]
        self.assertEqual((e.user, e.access, e.changes["changelog_detail"]),
                         (root, True, {"old": "changes", "new": "everything"}))


class CleanupTests(Base):
    def old(self, changes, **kw):
        """An entry as 0.21 wrote it."""
        return ChangeLogEntry.objects.create(**{
            "tenant": self.tenant, "action": "update", "object_type": "prtg.prtgconnection",
            "object_label": "Prtg Connection", "object_id": str(self.prtg.pk),
            "object_repr": "PRTG", "via": "system", "changes": changes,
            "pre_change": {"url": "x", "last_error": ""}, "post_change": {"url": "x"}, **kw})

    def test_only_what_is_surely_a_poll(self):
        poll = {"last_status_at": {"old": "a", "new": "b"}}
        user = User.objects.create_user("bob")
        ChangeLogEntry.objects.filter(access=True)._raw_delete("default")
        gone = [self.old(poll), self.old(poll, via=""),
                self.old({**poll, "last_error": {"old": "", "new": "x"}}),
                self.old({"last_seen_at": {"old": 1, "new": 2}},
                         object_type="integrations.dhcpreservation"),
                self.old({"whatever": {}}, routine=True)]
        kept = [
            self.old(poll, user=user, user_name="bob"),
            self.old(poll, user_name="somebody deleted"),
            self.old(poll, via="ui"),
            self.old(poll, cause="Requirement"),
            self.old({**poll, "enabled": {"old": True, "new": False}}),
            self.old({"mac": {"old": 1, "new": 2}, "last_seen_at": {"old": 1, "new": 2}},
                     object_type="integrations.dhcpreservation"),
            self.old({}),
            self.old([]),
            self.old(poll, object_type="api.site"),
            self.old(poll, object_type="gone.model"),
            self.old(poll, action="create"),
            self.old(poll, action="delete"),
            self.old(poll, access=True),
            self.old({"last_status": {"old": 1, "new": 2}}),  # not a column of PRTG
        ]
        found = cleanup.count()
        self.assertEqual(found["entries"], len(gone))
        self.assertGreater(found["bytes"], 0)
        seen = []
        with mock.patch.object(cleanup, "BLOCK", 3):
            out = cleanup.remove(lambda o: seen.append(o["entries"]))
        self.assertEqual(out["entries"], len(gone))
        self.assertGreater(len(seen), 4)
        left = set(ChangeLogEntry.objects.values_list("pk", flat=True))
        said = ChangeLogEntry.objects.get(object_type="audit.changelogentry")
        self.assertEqual(left, {e.pk for e in kept} | {said.pk})
        self.assertEqual((said.access, said.changes["entries"]["old"]), (True, len(gone)))
        self.assertEqual(cleanup.count()["entries"], 0)
        self.assertEqual(cleanup.remove()["entries"], 0)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="audit.changelogentry").count(), 1)

    def test_same_moment(self):
        now = timezone.now()
        for _ in range(7):
            self.old({"last_error": {"old": 1, "new": 2}})
        ChangeLogEntry.objects.update(timestamp=now)
        with mock.patch.object(cleanup, "BLOCK", 2):
            self.assertEqual(cleanup.remove()["entries"], 7)

    def test_everything_keeps_the_last_days(self):
        self.everything()
        a, b = (self.old({"last_error": {"old": 1, "new": 2}}) for _ in range(2))
        ChangeLogEntry.objects.filter(pk=a.pk).update(timestamp=timezone.now() - timedelta(days=31))
        self.assertEqual(cleanup.count()["entries"], 1)
        cleanup.remove()
        self.assertTrue(ChangeLogEntry.objects.filter(pk=b.pk).exists())
        self.assertFalse(ChangeLogEntry.objects.filter(pk=a.pk).exists())
        self.dep.routine_log_retention_days = 0
        self.dep.save()
        self.assertEqual((cleanup.count()["entries"], cleanup.remove()["entries"]), (0, 0))

    def test_the_command_shows_first(self):
        self.old({"last_error": {"old": 1, "new": 2}})
        out = StringIO()
        call_command("remove_sync_entries", stdout=out)
        self.assertIn("Nothing removed", out.getvalue())
        self.assertEqual(ChangeLogEntry.objects.count(), 1)
        call_command("remove_sync_entries", "--delete", stdout=out)
        self.assertIn("Removed 1 entries", out.getvalue())

    def test_the_page(self):
        self.old({"last_error": {"old": 1, "new": 2}})
        url = "/api/system/sync-entries/"
        c = APIClient()
        c.force_login(User.objects.create_user("bob"))
        self.assertEqual(c.get(url).status_code, 403)
        root = User.objects.create_superuser("root", password="x")
        c.force_login(root)
        ChangeLogEntry.objects.filter(access=True)._raw_delete("default")
        with mock.patch("django_rq.get_queue") as q:
            self.assertEqual(c.post(url).status_code, 409)
            self.assertEqual(c.get(url).json()["state"], "counting")
            c.get(url)
            self.assertEqual(q.return_value.enqueue.call_count, 1)
            cleanup.run_job("count")
            r = c.get(url).json()
            self.assertEqual((r["state"], r["entries"]), ("ready", 1))
            self.assertEqual(c.post(url).status_code, 202)
            self.assertEqual(c.post(url).status_code, 409)
        cleanup.run_job("remove", root.pk)
        r = c.get(url).json()
        self.assertEqual((r["state"], r["entries"], r["removed"]), ("ready", 0, 1))
        self.assertEqual(ChangeLogEntry.objects.get(
            object_type="audit.changelogentry").user, root)
