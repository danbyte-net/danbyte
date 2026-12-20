"""Planning without a task, and the Planned list (docs/features/planning.md).

* A change stands on its own: title, date, responsible person; a task is
  optional and ``task`` is null in answers.
* Deleting a task with open changes asks; kept ones lose the task.
* Who may stage: ``add`` on planned changes. Built-in Operator holds it
  through "*", Read-only does not, site roles gain it (migration 0064) and a
  site-limited grant reaches its own sites only.
* The responsible person hears: the bell, the daily mail, once when late.
* ``/api/planning/planned/``: changes, deliveries, maintenance and dated
  tasks, late first, each by the reader's own grants, paged on the server.
* Apply several: a preview, then each through its own checks.
"""

from __future__ import annotations

import importlib
from datetime import timedelta

from django.apps import apps as django_apps
from django.contrib.auth.models import Group, User
from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import Site
from api.test_utils import status_for
from audit.models import JournalEntry
from auth_api.api import assemble_site_role
from auth_api.builtin_groups import ensure_builtin_groups
from auth_api.models import ObjectPermission, UserProfile
from core.models import Notification
from deliveries.models import Delivery
from monitoring.models import EventImpact, MaintenanceEvent

from .models import PlannedChange, Task, TaskLink
from .notifications import send_due_reminders, tell_late_changes
from .tests_planned_changes import _PlanBase

UPGRADE = importlib.import_module("auth_api.migrations.0064_site_roles_planned_changes")
URL = "/api/planning/planned-changes/"
PLANNED = "/api/planning/planned/"


class _Base(_PlanBase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()

    def stage(self, obj, payload, **extra):
        return self.client.post(
            URL,
            {
                "object_type": "api.device",
                "object_id": str(obj.id),
                "payload": payload,
                **extra,
            },
            format="json",
        )

    def person(self, name, *, types=("*",), actions=("view", "add", "change")):
        return self._member(name, types=types, actions=actions)

    def site_editor(self, name, site):
        user = User.objects.create_user(name, f"{name}@x.com", "x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        assemble_site_role(
            self.tenant, "editor", [site], user_ids=[user.pk], group_ids=[], silo=False, name=name
        )
        return user


class WithoutTaskTests(_Base):
    def test_stage_without_task(self):
        dev = self._device()
        r = self.stage(
            dev,
            self._device_payload(dev, description="new"),
            title="Swap PSU",
            planned_for=str(self.today),
            responsible=self.admin.pk,
        )
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertIsNone(body["task"])
        self.assertIsNone(body["board"])
        self.assertEqual(body["title"], "Swap PSU")
        self.assertEqual(body["effective_date"], str(self.today))
        self.assertEqual(body["responsible_detail"]["username"], "admin")

    def test_apply_without_task_writes_and_journals(self):
        dev = self._device()
        pid = self.stage(
            dev, self._device_payload(dev, description="new"), title="Swap PSU"
        ).json()["id"]
        r = self._apply(pid)
        self.assertEqual(r.status_code, 200, r.content)
        dev.refresh_from_db()
        self.assertEqual(dev.description, "new")
        note = JournalEntry.objects.get(object_id=str(dev.id))
        self.assertIn("Swap PSU", note.comments)

    def test_task_can_be_added_later(self):
        dev = self._device()
        pid = self.stage(dev, self._device_payload(dev, description="n")).json()["id"]
        task = self._task()
        r = self.client.patch(f"{URL}{pid}/", {"task": str(task.id)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(task.links.filter(object_id=dev.id).exists())

    def test_other_tenants_task_and_person_refused(self):
        dev = self._device()
        board = self._board(tenant=self.other, slug="o")
        theirs = Task.objects.create(
            tenant=self.other, board=board, title="t", status=board.statuses.get(name="To do")
        )
        r = self.stage(dev, self._device_payload(dev, description="n"), task=str(theirs.id))
        self.assertEqual(r.status_code, 400)
        outsider = User.objects.create_user("out", "o@x.com", "x")
        UserProfile.objects.get_or_create(user=outsider)[0].tenants.add(self.other)
        r = self.stage(dev, self._device_payload(dev, description="n"), responsible=outsider.pk)
        self.assertEqual(r.status_code, 400)
        self.assertIn("responsible", r.json())

    def test_other_tenants_object_refused(self):
        foreign = self._device(tenant=self.other, name="f")
        ops = self.person("ops")
        self._as(ops)
        r = self.stage(foreign, self._device_payload(foreign, description="n"))
        self.assertIn(r.status_code, (403, 404))
        self.assertFalse(PlannedChange.objects.exists())


class DeleteTaskTests(_Base):
    def _with_change(self):
        task = self._task(due_date=self.today + timedelta(days=3))
        dev = self._device()
        r = self._plan(task, "api.device", dev.id, self._device_payload(dev, description="x"))
        self.assertEqual(r.status_code, 201, r.content)
        return task, r.json()["id"]

    def test_asks_when_open_changes(self):
        task, _ = self._with_change()
        r = self.client.delete(f"/api/planning/tasks/{task.id}/")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["open_changes"], 1)
        self.assertTrue(Task.objects.filter(pk=task.pk).exists())

    def test_keep(self):
        task, pid = self._with_change()
        r = self.client.delete(f"/api/planning/tasks/{task.id}/?keep_changes=true")
        self.assertEqual(r.status_code, 204)
        pc = PlannedChange.objects.get(pk=pid)
        self.assertIsNone(pc.task_id)
        self.assertEqual(pc.title, "Replace core switch")
        self.assertEqual(pc.planned_for, self.today + timedelta(days=3))

    def test_drop(self):
        task, pid = self._with_change()
        r = self.client.delete(f"/api/planning/tasks/{task.id}/?keep_changes=false")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(PlannedChange.objects.filter(pk=pid).exists())

    def test_no_open_changes_deletes_as_before(self):
        task = self._task()
        self.assertEqual(self.client.delete(f"/api/planning/tasks/{task.id}/").status_code, 204)


class RightsTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev_a = self._device(name="a")
        self.dev_b = self._device(name="b")

    def test_tenant_wide_operator_stages(self):
        self._as(self.person("ops"))
        r = self.stage(self.dev_b, self._device_payload(self.dev_b, description="n"))
        self.assertEqual(r.status_code, 201, r.content)

    def test_view_only_cannot_stage(self):
        self._as(self.person("ro", actions=("view",)))
        r = self.stage(self.dev_a, self._device_payload(self.dev_a, description="n"))
        self.assertEqual(r.status_code, 403)

    def test_builtin_groups(self):
        ensure_builtin_groups()
        for group, ok in (("Operator", True), ("Read-only", False)):
            u = User.objects.create_user(group, f"{group}@x.com", "x")
            UserProfile.objects.get_or_create(user=u)[0].tenants.add(self.tenant)
            u.groups.add(Group.objects.get(name=group))
            self._as(u)
            r = self.stage(self.dev_a, self._device_payload(self.dev_a, description=group))
            self.assertEqual(r.status_code == 201, ok, (group, r.content))

    def test_site_editor_plans_at_own_site_only(self):
        ed = self.site_editor("ed", self.dev_a.site)
        self._as(ed)
        r = self.stage(self.dev_a, self._device_payload(self.dev_a, description="n"))
        self.assertEqual(r.status_code, 201, r.content)
        r = self.stage(self.dev_b, self._device_payload(self.dev_b, description="n"))
        self.assertEqual(r.status_code, 403)

    def test_site_editor_applies_own_site_only(self):
        a = self.stage(self.dev_a, self._device_payload(self.dev_a, description="a")).json()
        b = self.stage(self.dev_b, self._device_payload(self.dev_b, description="b")).json()
        self._as(self.site_editor("ed", self.dev_a.site))
        # Reads everything through the role's read-all grant, as it reads B's device.
        ids = {row["id"] for row in self.client.get(URL).json()["results"]}
        self.assertEqual(ids, {a["id"], b["id"]})
        self.assertEqual(self._apply(a["id"]).status_code, 200)
        self.assertEqual(self._apply(b["id"]).status_code, 403)
        self.assertEqual(self.client.post(f"{URL}{b['id']}/cancel/").status_code, 403)
        self.assertEqual(self.client.delete(f"{URL}{b['id']}/").status_code, 403)

    def test_silo_editor_sees_own_site_only(self):
        a = self.stage(self.dev_a, self._device_payload(self.dev_a, description="a")).json()
        self.stage(self.dev_b, self._device_payload(self.dev_b, description="b"))
        user = User.objects.create_user("silo", "s@x.com", "x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        assemble_site_role(
            self.tenant,
            "editor",
            [self.dev_a.site],
            user_ids=[user.pk],
            group_ids=[],
            silo=True,
            name="silo",
        )
        self._as(user)
        ids = {row["id"] for row in self.client.get(URL).json()["results"]}
        self.assertEqual(ids, {a["id"]})

    def test_site_editor_planned_create_needs_own_site(self):
        ed = self.site_editor("ed", self.dev_a.site)
        self._as(ed)
        body = self._device_payload(self.dev_a, name="new-a")
        r = self.client.post(
            URL, {"kind": "create", "object_type": "api.device", "payload": body}, format="json"
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(
            PlannedChange.objects.get(pk=r.json()["id"]).object_site_id, self.dev_a.site_id
        )
        body = self._device_payload(self.dev_b, name="new-b")
        r = self.client.post(
            URL, {"kind": "create", "object_type": "api.device", "payload": body}, format="json"
        )
        self.assertIn(r.status_code, (400, 403))

    def test_site_viewer_reads_own_site(self):
        a = self.stage(self.dev_a, self._device_payload(self.dev_a, description="a")).json()
        self.stage(self.dev_b, self._device_payload(self.dev_b, description="b"))
        viewer = User.objects.create_user("v", "v@x.com", "x")
        UserProfile.objects.get_or_create(user=viewer)[0].tenants.add(self.tenant)
        assemble_site_role(
            self.tenant,
            "viewer",
            [self.dev_a.site],
            user_ids=[viewer.pk],
            group_ids=[],
            silo=False,
            name="v",
        )
        self._as(viewer)
        ids = {row["id"] for row in self.client.get(URL).json()["results"]}
        self.assertEqual(ids, {a["id"]})
        r = self.stage(self.dev_a, self._device_payload(self.dev_a, description="v"))
        self.assertEqual(r.status_code, 403)


class UpgradeTests(_Base):
    """What changes for whom on upgrade: site roles built before 0.22 gain
    planned changes; a hand-built grant does not; built-in groups need
    nothing."""

    def _old(self, name, actions, site):
        perm = ObjectPermission.objects.create(
            name=name,
            object_types=["device", "prefix", "ipaddress", "rack", "delivery"],
            actions=actions,
        )
        perm.sites.add(site)
        return perm

    def test_roles_gain_planned_changes(self):
        site = Site.objects.create(tenant=self.tenant, name="Up")
        edit = self._old("A - site edit", ["view", "add", "change", "delete"], site)
        view = self._old("A - site view", ["view"], site)
        hand = self._old("Hand made", ["view", "add", "change", "delete"], site)
        trimmed = self._old("B - site edit", ["view", "change"], site)
        UPGRADE.forwards(django_apps, None)
        UPGRADE.forwards(django_apps, None)  # a second run changes nothing
        for perm, gains in ((edit, True), (view, True), (hand, False), (trimmed, False)):
            perm.refresh_from_db()
            self.assertEqual("plannedchange" in perm.object_types, gains, perm.name)
            self.assertEqual(perm.object_types.count("plannedchange"), int(gains))

    def test_new_roles_hold_it(self):
        site = Site.objects.create(tenant=self.tenant, name="New")
        grants = assemble_site_role(self.tenant, "editor", [site], name="N")
        edit = next(g for g in grants if g.name.endswith("site edit"))
        self.assertIn("plannedchange", edit.object_types)


class NotifyTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev = self._device()
        self.ops = self.person("ops")
        self.ops.email = "ops@x.com"
        self.ops.save()

    def test_responsible_gets_the_bell(self):
        self.stage(
            self.dev,
            self._device_payload(self.dev, description="n"),
            title="Swap",
            responsible=self.ops.pk,
        )
        bell = Notification.objects.get(user=self.ops)
        self.assertEqual(bell.kind, "change_responsible")
        self.assertIn("Swap", bell.title)

    def test_not_when_planning_for_yourself(self):
        self._as(self.ops)
        self.stage(
            self.dev, self._device_payload(self.dev, description="n"), responsible=self.ops.pk
        )
        self.assertFalse(Notification.objects.filter(user=self.ops).exists())

    def test_late_told_once_and_daily_mail(self):
        self.stage(
            self.dev,
            self._device_payload(self.dev, description="n"),
            title="Late one",
            responsible=self.ops.pk,
            planned_for=str(self.today - timedelta(days=2)),
        )
        Notification.objects.all().delete()
        mail.outbox.clear()
        self.assertEqual(tell_late_changes(self.today), 1)
        self.assertEqual(tell_late_changes(self.today), 0)
        self.assertEqual(Notification.objects.filter(user=self.ops, kind="change_late").count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        mail.outbox.clear()
        self.assertEqual(send_due_reminders(self.today), 1)
        self.assertIn("1 planned change", mail.outbox[0].subject)
        self.assertIn("Late one", mail.outbox[0].body)

    def test_changes_in_a_task_are_the_tasks(self):
        task = self._task()
        self._plan(
            task,
            "api.device",
            self.dev.id,
            self._device_payload(self.dev, description="n"),
            responsible=self.ops.pk,
            planned_for=str(self.today - timedelta(days=1)),
        )
        self.assertEqual(tell_late_changes(self.today), 0)

    def test_not_told_without_view(self):
        self.stage(
            self.dev,
            self._device_payload(self.dev, description="n"),
            responsible=self.ops.pk,
            planned_for=str(self.today - timedelta(days=1)),
        )
        Notification.objects.all().delete()
        ObjectPermission.objects.filter(users=self.ops).delete()
        tell_late_changes(self.today)
        self.assertFalse(Notification.objects.filter(user=self.ops).exists())


class AssignableTests(_Base):
    def test_planners_may_pick_a_responsible_person(self):
        self._as(self.person("planner", types=("plannedchange", "device"), actions=("view", "add")))
        r = self.client.get("/api/planning/assignable-users/")
        self.assertEqual(r.status_code, 200, r.content)
        self._as(self.person("reader", types=("plannedchange",), actions=("view",)))
        self.assertEqual(self.client.get("/api/planning/assignable-users/").status_code, 403)


class PlannedListTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev_a = self._device(name="a")
        self.dev_b = self._device(name="b")
        self.site_a, self.site_b = self.dev_a.site, self.dev_b.site
        t = self.today
        self.ch_a = self.stage(
            self.dev_a,
            self._device_payload(self.dev_a, description="a"),
            planned_for=str(t + timedelta(days=2)),
            responsible=self.admin.pk,
        ).json()["id"]
        self.ch_b_late = self.stage(
            self.dev_b,
            self._device_payload(self.dev_b, description="b"),
            planned_for=str(t - timedelta(days=1)),
        ).json()["id"]
        self.task = self._task(due_date=t + timedelta(days=5))
        self.task.assignees.add(self.admin)
        Task.objects.create(
            tenant=self.tenant, board=self.task.board, title="Undated", status=self.task.status
        )
        self.deliv = Delivery.objects.create(
            tenant=self.tenant,
            state=Delivery.SENT,
            origin=self.site_b,
            destination=self.site_a,
            expected_on=t + timedelta(days=1),
        )
        Delivery.objects.create(
            tenant=self.tenant, state=Delivery.DELIVERED, destination=self.site_a, expected_on=t
        )
        self.event = MaintenanceEvent.objects.create(
            tenant=self.tenant,
            name="Carrier works",
            status=status_for(self.tenant, "confirmed"),
            starts_at=timezone.now() + timedelta(days=3),
        )
        EventImpact.objects.create(
            tenant=self.tenant,
            event=self.event,
            object_type="api.device",
            object_id=self.dev_b.id,
            object_site_id=self.site_b.id,
            level="outage",
        )

    def get(self, **params):
        r = self.client.get(PLANNED, params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def kinds(self, body):
        return [(row["kind"], row["id"]) for row in body["results"]]

    def test_all_kinds_late_first_by_date(self):
        body = self.get()
        self.assertEqual(
            self.kinds(body),
            [
                ("change", self.ch_b_late),
                ("delivery", str(self.deliv.id)),
                ("change", self.ch_a),
                ("maintenance", str(self.event.id)),
                ("task", str(self.task.id)),
            ],
        )
        self.assertEqual(body["late"], 1)
        self.assertTrue(body["results"][0]["late"])

    def test_filters(self):
        self.assertEqual(
            {k for k, _ in self.kinds(self.get(kind="delivery,task"))}, {"delivery", "task"}
        )
        site = self.kinds(self.get(site=str(self.site_a.id)))
        self.assertEqual(set(site), {("change", self.ch_a), ("delivery", str(self.deliv.id))})
        mine = self.kinds(self.get(person="me"))
        self.assertEqual(set(mine), {("change", self.ch_a), ("task", str(self.task.id))})
        window = self.get(start=str(self.today), end=str(self.today + timedelta(days=2)))
        self.assertEqual(
            set(self.kinds(window)), {("change", self.ch_a), ("delivery", str(self.deliv.id))}
        )
        self.assertEqual(self.kinds(self.get(late="1")), [("change", self.ch_b_late)])
        obj = self.get(object_type="api.device", object_id=str(self.dev_b.id))
        self.assertEqual(
            set(self.kinds(obj)), {("change", self.ch_b_late), ("maintenance", str(self.event.id))}
        )

    def test_counts_each_kind(self):
        body = self.get(kind="change")
        self.assertEqual(body["kinds"], {"change": 2, "delivery": 1, "maintenance": 1, "task": 1})
        self.assertEqual(body["count"], 2)

    def test_object_tab_includes_undated_tasks(self):
        undated = Task.objects.get(title="Undated")
        TaskLink.objects.create(
            tenant=self.tenant, task=undated, object_type="api.device", object_id=self.dev_a.pk
        )
        obj = self.kinds(self.get(object_type="api.device", object_id=str(self.dev_a.id)))
        self.assertIn(("task", str(undated.id)), obj)
        self.assertNotIn(("task", str(undated.id)), self.kinds(self.get()))

    def test_paged(self):
        first = self.get(page_size=2)
        second = self.get(page_size=2, page=2)
        self.assertEqual(first["count"], 5)
        self.assertEqual(len(first["results"]), 2)
        self.assertNotEqual(self.kinds(first), self.kinds(second))

    def test_each_kind_by_its_own_grant(self):
        # Planned changes and tasks only: no deliveries, no maintenance.
        self._as(
            self.person("planner", types=("plannedchange", "task", "device"), actions=("view",))
        )
        self.assertEqual({k for k, _ in self.kinds(self.get())}, {"change", "task"})

    def test_site_viewer_sees_own_site_rows(self):
        viewer = User.objects.create_user("v", "v@x.com", "x")
        UserProfile.objects.get_or_create(user=viewer)[0].tenants.add(self.tenant)
        assemble_site_role(
            self.tenant,
            "viewer",
            [self.site_a],
            user_ids=[viewer.pk],
            group_ids=[],
            silo=False,
            name="v",
        )
        self._as(viewer)
        got = set(self.kinds(self.get(kind="change,delivery")))
        self.assertEqual(got, {("change", self.ch_a), ("delivery", str(self.deliv.id))})

    def test_working_site(self):
        s = self.client.session
        s["working_site_id"] = str(self.site_a.id)
        s.save()
        got = set(self.kinds(self.get()))
        self.assertIn(("change", self.ch_a), got)
        self.assertNotIn(("change", self.ch_b_late), got)
        self.assertNotIn(("maintenance", str(self.event.id)), got)
        self.assertIn(("task", str(self.task.id)), got)  # linked nowhere: shared

    def test_other_tenant_rows_never_show(self):
        dev = self._device(tenant=self.other, name="o")
        PlannedChange.objects.create(
            tenant=self.other,
            object_type="api.device",
            object_id=dev.id,
            payload={"description": "x"},
            planned_for=self.today,
        )
        Delivery.objects.create(
            tenant=self.other, state=Delivery.SENT, destination=dev.site, expected_on=self.today
        )
        self.assertEqual(self.get()["count"], 5)

    def test_bad_params(self):
        self.assertEqual(self.client.get(PLANNED, {"kind": "nope"}).status_code, 400)
        self.assertEqual(self.client.get(PLANNED, {"site": "x"}).status_code, 400)

    def test_queries_do_not_grow_with_rows(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.get(page_size=200)
            return len(ctx)

        few = count()
        for i in range(15):
            self.stage(
                self.dev_a,
                self._device_payload(self.dev_a, description=f"d{i}"),
                planned_for=str(self.today),
            )
            t = Task.objects.create(
                tenant=self.tenant,
                board=self.task.board,
                title=f"t{i}",
                status=self.task.status,
                due_date=self.today,
            )
            t.assignees.add(self.admin)
            Delivery.objects.create(
                tenant=self.tenant,
                state=Delivery.SENT,
                destination=self.site_a,
                expected_on=self.today,
            )
        self.assertEqual(count(), few)

    def test_calendar_has_deliveries_and_taskless_changes(self):
        r = self.client.get(
            "/api/planning/calendar/",
            {
                "start": str(self.today - timedelta(days=3)),
                "end": str(self.today + timedelta(days=7)),
            },
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual([d["id"] for d in body["deliveries"]], [str(self.deliv.id)])
        self.assertIn(self.ch_a, {c["id"] for c in body["changes"]})


class ApplyManyTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev_a = self._device(name="a")
        self.dev_b = self._device(name="b")

    def many(self, ids, **body):
        r = self.client.post(f"{URL}apply-many/", {"ids": ids, **body}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return {row["id"]: row for row in r.json()["results"]}

    def test_preview_then_mixed_results(self):
        ok = self.stage(self.dev_a, self._device_payload(self.dev_a, description="ok")).json()
        stale = self.stage(self.dev_a, self._device_payload(self.dev_a, serial_number="S1")).json()
        other = self.stage(self.dev_b, self._device_payload(self.dev_b, description="b")).json()
        self.dev_a.serial_number = "MOVED"
        self.dev_a.save()
        missing = "00000000-0000-0000-0000-000000000000"
        self._as(self.site_editor("ed", self.dev_a.site))

        preview = self.many([ok["id"], stale["id"], other["id"], missing], preview=True)
        self.assertTrue(preview[ok["id"]]["ok"])
        self.assertTrue(preview[stale["id"]]["stale"])
        self.assertFalse(preview[other["id"]]["ok"])  # not theirs to see
        self.assertFalse(preview[missing]["ok"])
        self.assertEqual(PlannedChange.objects.filter(state="applied").count(), 0)

        done = self.many([ok["id"], stale["id"], other["id"], missing])
        self.assertTrue(done[ok["id"]]["ok"])
        self.assertFalse(done[stale["id"]]["ok"])
        self.assertTrue(done[stale["id"]]["stale"])
        self.assertFalse(done[other["id"]]["ok"])
        self.assertEqual(
            set(PlannedChange.objects.filter(state="applied").values_list("id", flat=True)),
            {PlannedChange.objects.get(pk=ok["id"]).pk},
        )
        self.dev_a.refresh_from_db()
        self.assertEqual(self.dev_a.description, "ok")
        self.assertEqual(self.dev_a.serial_number, "MOVED")

    def test_refused_without_change(self):
        pid = self.stage(self.dev_a, self._device_payload(self.dev_a, description="x")).json()
        self._as(self.person("ro", actions=("view",)))
        r = self.client.post(f"{URL}apply-many/", {"ids": [pid["id"]]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_bad_ids(self):
        r = self.client.post(f"{URL}apply-many/", {"ids": []}, format="json")
        self.assertEqual(r.status_code, 400)
