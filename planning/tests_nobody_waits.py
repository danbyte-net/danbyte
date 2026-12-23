"""A review saves nothing, so nobody waits for it (#602). With real
transactions on connections of their own: one thread reviews, another saves."""
from __future__ import annotations

import threading
import time
import uuid
from contextlib import contextmanager
from unittest import mock

from django.contrib.auth.models import User
from django.db import OperationalError, connection, transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from api.models import Device, DeviceRole, DeviceType, Manufacturer, NumIdSequence, Site
from auth_api.models import UserProfile
from blueprints.models import Blueprint
from core import numbers, trial
from core.models import Organization, Tenant

from . import change_sets as engine
from .models import ChangeSet, PlannedChange, PlannedChangeKind

#: What a person puts up with. The reviews below take several seconds.
SOON = 1.5
SLOW = 0.15


class _Two(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.ann = User.objects.create_user("ann", password="x", is_superuser=True)
        UserProfile.objects.create(user=self.ann, role="custom").tenants.add(self.tenant)
        self.site = Site.objects.create(tenant=self.tenant, name="A")
        self.other = Site.objects.create(tenant=self.tenant, name="B")
        maker = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        self.type = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=maker, model="X", name="X")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="R", slug="r")
        self.here = [Device.objects.create(
            tenant=self.tenant, name=f"live-{i}", site=self.site, device_type=self.type,
            role=self.role) for i in range(3)]
        self.last = self.counter()

    def counter(self):
        return NumIdSequence.objects.get(
            tenant=self.tenant, model_label="api.device").last_value

    def set_of(self, *, new=0, edits=()):
        cs = ChangeSet.objects.create(
            tenant=self.tenant, name=f"S{uuid.uuid4().hex[:4]}", created_by=self.ann)
        rows = [PlannedChange(
            tenant=self.tenant, change_set=cs, kind=PlannedChangeKind.UPDATE,
            object_type="api.device", object_id=d.pk, title=d.name, created_by=self.ann,
            payload={"description": "from the set"}, before={"description": ""}, position=i)
            for i, d in enumerate(edits)]
        rows += [PlannedChange(
            tenant=self.tenant, change_set=cs, kind=PlannedChangeKind.CREATE,
            object_type="api.device", object_id=uuid.uuid4(), title=f"n{i}",
            created_by=self.ann, position=100 + i, payload={
                "name": f"{cs.name}-{i}", "site_id": str(self.site.pk),
                "device_type_id": str(self.type.pk), "role_id": str(self.role.pk)})
            for i in range(new)]
        PlannedChange.in_sets.bulk_create(rows)
        return cs

    def client_of(self):
        c = APIClient()
        c.force_login(self.ann)
        s = c.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        return c

    @contextmanager
    def meanwhile(self, work, slow=SLOW):
        """``work()`` in another thread and connection, every write of a change
        slowed down; the block starts once it has written some."""
        under_way, out = threading.Event(), {}
        real, wrote = engine.Run.write, []

        def write(run, pc, **kwargs):
            got = real(run, pc, **kwargs)
            wrote.append(pc)
            if len(wrote) >= 3:
                under_way.set()
            time.sleep(slow)
            return got

        def go():
            try:
                out["got"] = work()
            except Exception as exc:  # noqa: BLE001
                out["raised"] = exc
            finally:
                under_way.set()
                connection.close()

        thread = threading.Thread(target=go)
        with mock.patch.object(engine.Run, "write", write):
            thread.start()
            try:
                self.assertTrue(under_way.wait(20))
                self.assertTrue(thread.is_alive(), out)
                yield out
                out["still"] = thread.is_alive()
            finally:
                thread.join(60)
        out["writes"] = len(wrote)

    def timed(self, work):
        start = time.monotonic()
        got = work()
        self.assertLess(time.monotonic() - start, SOON, "it waited")
        return got

    def add(self, name):
        r = self.timed(lambda: self.client_of().post("/api/devices/", {
            "name": name, "site_id": str(self.other.pk), "device_type_id": str(self.type.pk),
            "role_id": str(self.role.pk)}, format="json"))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["numid"]


class ReviewTests(_Two):
    def review(self, cs):
        return lambda: engine.review(self.tenant, self.ann, cs)

    def test_others_create_the_same_type(self):
        cs = self.set_of(new=20)
        with self.meanwhile(self.review(cs)) as out:
            mine = [self.add("one"), self.add("two")]
        self.assertTrue(out["still"], "the review was over: nothing was tested")
        self.assertTrue(out["got"]["ok"])
        # The next numbers, as if there had been no review; and it left none out.
        self.assertEqual(mine, [self.last + 1, self.last + 2])
        self.assertEqual(self.counter(), self.last + 2)
        self.assertEqual(out["got"]["numbers"], {"api.device": 20})

    def test_the_first_of_a_type_waits_for_nobody_either(self):
        NumIdSequence.objects.all().delete()
        cs = self.set_of(new=20)
        with self.meanwhile(self.review(cs)) as out:
            self.assertEqual(self.add("one"), 1)
        self.assertTrue(out["got"]["ok"])

    def test_an_object_in_the_set_can_be_saved(self):
        """The review gives way, and starts over with what was saved."""
        cs = self.set_of(new=15, edits=self.here)
        with self.meanwhile(self.review(cs)) as out:
            r = self.timed(lambda: self.client_of().patch(
                f"/api/devices/{self.here[0].pk}/", {"serial_number": "S1"}, format="json"))
            self.assertEqual(r.status_code, 200, r.content)
        self.assertGreater(out["writes"], 18)  # some of it twice
        self.assertTrue(out["got"]["ok"])
        self.here[0].refresh_from_db()
        self.assertEqual((self.here[0].serial_number, self.here[0].description), ("S1", ""))

    def test_what_was_saved_meanwhile_is_in_the_review(self):
        cs = self.set_of(new=15, edits=self.here)
        with self.meanwhile(self.review(cs)) as out:
            self.timed(lambda: self.client_of().patch(
                f"/api/devices/{self.here[0].pk}/", {"description": "live"}, format="json"))
        self.assertEqual([r["status"] for r in out["got"]["rows"]][0], "conflict")

    def test_the_set_itself_takes_changes(self):
        """And the review then is of the set as it was."""
        cs = self.set_of(new=20)
        with self.meanwhile(self.review(cs)) as out:
            r = self.timed(lambda: self.client_of().patch(
                f"/api/devices/{self.here[0].pk}/", {"description": "x"}, format="json",
                HTTP_X_DANBYTE_CHANGE_SET=str(cs.pk)))
            self.assertEqual(r.status_code, 202, r.content)
        self.assertTrue(out["got"]["ok"])
        cs.refresh_from_db()
        self.assertNotEqual(cs.review_revision, cs.revision)

    def test_a_name_of_the_set_can_be_taken(self):
        """Two that insert the same unique key wait for each other."""
        cs = self.set_of(new=20)
        with self.meanwhile(self.review(cs)) as out:
            self.add(f"{cs.name}-0")
        rows = out["got"]["rows"]
        self.assertEqual(rows[0]["status"], "error")

    def test_two_reviews_of_the_same_objects_both_end(self):
        first, second = (self.set_of(new=5, edits=self.here) for _ in range(2))
        with self.meanwhile(self.review(first), slow=0.05) as out:
            self.assertTrue(engine.review(self.tenant, self.ann, second)["ok"])
        self.assertTrue(out["got"]["ok"])

    def test_a_save_that_is_never_through_ends_the_review_with_a_reason(self):
        cs = self.set_of(edits=self.here)
        held, done = threading.Event(), threading.Event()

        def hold():
            with transaction.atomic():
                Device.objects.select_for_update().get(pk=self.here[0].pk)
                held.set()
                done.wait(20)
            connection.close()

        t = threading.Thread(target=hold)
        t.start()
        held.wait(10)
        try:
            with self.assertRaises(engine.Busy):
                engine.run_undone(self.tenant, self.ann, cs, seconds=3)
        finally:
            done.set()
            t.join()

    def test_a_job_makes_it_start_over_a_few_times_only(self):
        watch = trial._Watch(for_anybody=False)
        cs = self.set_of(edits=self.here)
        with mock.patch.object(trial, "FOR_ANYBODY", 0), self.meanwhile(
                self.review(cs), slow=0.6) as out:
            Device.objects.filter(pk=self.here[0].pk).update(comments="polled")
        self.assertTrue(out["got"]["ok"])
        self.assertEqual(out["writes"], 3)
        self.assertFalse(watch.gave_way)


class MergeTests(_Two):
    def test_others_create_the_same_type(self):
        cs = self.set_of(new=20)
        token = engine.review(self.tenant, self.ann, cs)["token"]
        with self.meanwhile(lambda: engine.merge(
                self.tenant, self.ann, cs, token=token)) as out:
            mine = self.add("one")
        self.assertTrue(out["still"])
        self.assertTrue(out["got"]["merged"], out)
        got = list(Device.objects.filter(tenant=self.tenant).values_list("numid", flat=True))
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual(mine, self.last + 21)
        self.assertEqual(sorted(got), list(range(1, self.last + 22)))

    def test_one_that_fails_gives_its_numbers_back(self):
        cs = self.set_of(new=5)
        token = engine.review(self.tenant, self.ann, cs)["token"]
        self.add(f"{cs.name}-3")
        self.assertFalse(engine.merge(self.tenant, self.ann, cs, token=token)["merged"])
        self.assertEqual(self.counter(), self.last + 1)

    def test_nothing_is_given_back_that_somebody_built_on(self):
        got = []

        def somebody():
            got.append(self.add("one"))
            connection.close()

        with numbers.reserved(self.tenant.pk, {"api.device": 5}):
            t = threading.Thread(target=somebody)
            t.start()
            t.join()
        self.assertEqual(got, [self.last + 6])
        self.assertEqual(self.counter(), self.last + 6)

    def test_more_than_reserved_come_from_the_counter(self):
        with numbers.reserved(self.tenant.pk, {"api.device": 2}) as block:
            got = [NumIdSequence.next_value(self.tenant.pk, "api.device") for _ in range(4)]
            block.saved = True
        self.assertEqual(got, [self.last + n for n in (1, 2, 3, 4)])
        self.assertEqual(self.counter(), self.last + 4)


class OthersTests(_Two):
    """The other things that are tried and undone."""

    def hold(self, ctx):
        """``ctx`` open in another thread with a number taken in it."""
        taken, done = threading.Event(), threading.Event()

        def go():
            with ctx():
                NumIdSequence.next_value(self.tenant.pk, "api.device")
                taken.set()
                done.wait(20)
            connection.close()

        t = threading.Thread(target=go)
        t.start()
        self.assertTrue(taken.wait(10))
        return lambda: (done.set(), t.join())

    def test_whatever_is_undone(self):
        for ctx in (trial.undone, engine._undone, lambda: trial.undone(gives_way=True)):
            end = self.hold(ctx)
            try:
                self.assertEqual(self.add(uuid.uuid4().hex), self.counter())
            finally:
                end()

    def test_a_blueprint_review(self):
        from blueprints import engine as blueprints
        from blueprints import schema

        body = "objects:\n" + "".join(
            f"  - device: {{name: bp-{i}, device_type: X, role: r}}\n" for i in range(20))
        doc = schema.load(body)
        self.assertTrue(doc)
        bp = Blueprint.objects.create(tenant=self.tenant, name="B", slug="b", body=body)
        real, under_way, out = blueprints.make_step, threading.Event(), {}

        def slowly(*args, **kwargs):
            got = real(*args, **kwargs)
            under_way.set()
            time.sleep(SLOW)
            return got

        def review():
            r = self.client_of().post(f"/api/blueprints/{bp.pk}/plan/", {
                "site_id": str(self.site.pk), "values": {}}, format="json")
            out["got"] = r.json()
            connection.close()

        t = threading.Thread(target=review)
        with mock.patch.object(blueprints, "make_step", slowly):
            t.start()
            self.assertTrue(under_way.wait(20), out)
            time.sleep(3 * SLOW)
            mine = self.add("one")
            still = t.is_alive()
            t.join()
        self.assertTrue(still, out)
        self.assertTrue(out["got"]["ok"], out)
        self.assertEqual((mine, self.counter()), (self.last + 1, self.last + 1))


class PlainWordsTests(_Two):
    def test_a_long_wait_is_a_message(self):
        """What a web request gets instead of hanging (settings.DATABASES)."""
        end = threading.Event()
        held = threading.Event()

        def hold():
            with transaction.atomic():
                Device.objects.select_for_update().get(pk=self.here[0].pk)
                held.set()
                end.wait(20)
            connection.close()

        t = threading.Thread(target=hold)
        t.start()
        held.wait(10)
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '300ms'")
            r = self.client_of().patch(f"/api/devices/{self.here[0].pk}/",
                                       {"description": "x"}, format="json")
        finally:
            end.set()
            t.join()
            with connection.cursor() as cur:
                cur.execute("RESET lock_timeout")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "busy"))
        self.assertNotIn(str(OperationalError.__name__), r.content.decode())
