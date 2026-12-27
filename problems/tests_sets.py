"""Change sets that fix a problem: the rights stay apart, merging and solving
happen together or not at all, and nobody reads what they may not open."""
from __future__ import annotations

import json
from unittest import mock

from django.core import mail

from api.models import Device
from auth_api.models import ApiToken, ObjectPermission, hash_api_key
from core.models import Notification, TenantSettings
from jobs import runs
from jobs.models import BackgroundRun
from planning import change_sets as engine
from planning import merge_runs
from planning.models import ChangeSet, ChangeSetEvent

from .models import Problem, ProblemChangeSet, ProblemEvent
from .tests_base import Base, P

S = "/api/change-sets/"
SET = ("view", "add", "change", "merge")


class SetsBase(Base):
    """A problem on srv1 in the south. Fay is on the team, may change devices and
    may do everything with change sets but approve. Bo is on the team, with no
    other right. Sid may work with change sets, and is on no team."""

    def setUp(self):
        super().setUp()
        self.fay = self.person("fay", (["changeset"], SET, []),
                               (["device", "site"], ["view", "change"], []))
        self.sid = self.person("sid", (["changeset"], SET, []),
                               (["device"], ["view", "change"], []))
        self.bo_user = self.person("bo")
        for who, contact in ((self.fay, self.anna), (self.bo_user, self.bo)):
            contact.user = who
            contact.save()
        self.report(self.uma)
        self.problem = self.the_problem()
        mail.outbox.clear()

    def act(self, name, want=200, user=None, problem=None, **data):
        self.login(user or self.fay)
        return self.do(f"{P}{(problem or self.problem).pk}/{name}/", want, **data)

    def read(self, user=None, want=200):
        self.login(user or self.fay)
        return self.get(f"{P}{self.problem.pk}/", want)

    def make(self, user=None):
        made = self.act("make-change-set", user=user)["made"]
        return ChangeSet.objects.get(pk=made["id"])

    def a_set(self, name="Other fix", user=None, **kw):
        return ChangeSet.objects.create(
            tenant=self.tenant, name=name, created_by=user or self.sid, **kw)

    def link(self, cs, want=200, user=None):
        return self.act("link-change-set", want, user, change_set=str(cs.pk))

    def collect(self, cs, obj=None, user=None, **data):
        """A change of ``obj``, saved into the set."""
        self.login(user or self.fay)
        obj = obj or self.dev
        r = self.client.patch(f"/api/devices/{obj.pk}/", data or {"serial_number": "NEW"},
                              format="json",
                              HTTP_X_DANBYTE_CHANGE_SET=str(cs.pk))
        self.assertEqual(r.status_code, 202, r.content)

    def review(self, cs, user=None):
        self.login(user or self.fay)
        return self.post(f"{S}{cs.pk}/review/", 200)["review"]["token"]

    def merge(self, cs, want=200, user=None, token=None, **data):
        token = token or self.review(cs, user)
        self.login(user or self.fay)
        return self.do(f"{S}{cs.pk}/merge/", want, token=token, **data)

    def solving(self, problem=None, **said):
        return {"solve": {"problem": str((problem or self.problem).pk), "text": "Bad serial",
                          **said}}

    def undo(self, cs):
        self.login(self.admin)
        undo = ChangeSet.objects.get(pk=self.post(f"{S}{cs.pk}/undo/", 201)["id"])
        self.merge(undo, user=self.admin)
        return undo

    def kinds(self, problem=None):
        return list((problem or self.problem).events.order_by("created_at").values_list(
            "kind", flat=True))

    def lines(self, data):
        return [(e["kind"], e["text"]) for e in data["events"] if e["kind"].startswith("set_")]

    def serial(self):
        return Device.objects.get(pk=self.dev.pk).serial_number

    def nothing_happened(self, cs):
        self.assertEqual(self.serial(), "")
        self.problem.refresh_from_db()
        cs.refresh_from_db()
        self.assertTrue(self.problem.is_open)
        self.assertNotEqual(cs.state, "merged")
        self.assertNotIn("set_merged", self.kinds())
        self.assertEqual(mail.outbox, [])


class LinkTests(SetsBase):
    def test_made_named_linked_and_the_makers_own(self):
        cs = self.make()
        self.assertEqual((cs.name, cs.state, cs.created_by), (f"{self.problem.code} srv1", "open",
                                                              self.fay))
        got = self.read()["change_sets"]
        self.assertEqual(got, {
            "sets": [{"id": str(cs.pk), "name": cs.name, "state": "open", "state_label": "Open",
                      "changes": 0, "can_merge": True}],
            "hidden": 0, "make": True, "link": True, "ask": None})
        self.assertEqual(self.lines(self.read()), [("set_made", cs.name)])
        # A second one can be told apart.
        self.assertEqual(self.make().name, f"{cs.name}, 2")

    def test_the_name_fits(self):
        Device.objects.filter(pk=self.dev.pk).update(name="x" * 200)
        self.assertLessEqual(len(self.make().name), 120)

    def test_link_and_unlink(self):
        cs = self.a_set()
        self.link(cs)
        self.link(cs)  # twice is once
        self.collect(cs)
        self.assertEqual([(s["name"], s["changes"]) for s in self.read()["change_sets"]["sets"]],
                         [("Other fix", 1)])
        self.act("unlink-change-set", change_set=str(cs.pk))
        said = self.read()
        self.assertEqual(said["change_sets"]["sets"], [])
        self.assertEqual(self.lines(said),
                         [("set_linked", "Other fix"), ("set_unlinked", "Other fix")])
        self.assertTrue(ChangeSet.objects.filter(pk=cs.pk, state="open").exists())

    def test_not_an_undo_nor_of_another_tenant(self):
        foreign = ChangeSet.objects.create(tenant=self.other, name="Theirs")
        cs = self.a_set()
        for row in (foreign, self.a_set("Undo", origin=cs, undoes=cs)):
            self.assertIn("change_set", self.link(row, 400, user=self.admin))
        self.assertFalse(ProblemChangeSet.objects.exists())

    def test_a_problem_of_another_tenant(self):
        Problem.objects.filter(pk=self.problem.pk).update(tenant=self.other)
        cs = self.a_set()
        for name in ("make-change-set", "link-change-set", "unlink-change-set"):
            self.act(name, 404, user=self.admin, change_set=str(cs.pk))

    def test_a_merged_problem_takes_its_sets_along(self):
        cs = self.make()
        self.report(self.uma, self.device("srv2"))
        other = Problem.objects.exclude(pk=self.problem.pk).get()
        self.link(cs)
        self.act("merge", into=str(other.pk))
        self.assertEqual(list(ProblemChangeSet.objects.values_list("problem", "change_set")),
                         [(other.pk, cs.pk)])

    def test_a_deleted_set_leaves_its_lines(self):
        self.make().delete()
        said = self.read()
        self.assertEqual(said["change_sets"]["sets"], [])
        self.assertEqual(self.lines(said), [("set_made", "One that you can't open")])


class RightsTests(SetsBase):
    def test_the_problem_gives_no_right_on_sets(self):
        cs = self.make()
        said = self.read(self.bo_user)
        self.assertEqual(said["change_sets"], {
            "sets": [], "hidden": 1, "make": False, "link": False, "ask": None})
        self.assertNotIn(str(cs.pk), json.dumps(said))
        self.assertEqual(self.lines(said), [("set_made", "One that you can't open")])
        self.act("make-change-set", 403, user=self.bo_user)
        for name in ("link-change-set", "unlink-change-set"):
            self.act(name, 400, user=self.bo_user, change_set=str(cs.pk))
        self.assertEqual(ChangeSet.objects.count(), 1)
        self.assertEqual(self.problem.change_sets.count(), 1)

    def test_the_set_gives_no_right_on_the_problem(self):
        cs = self.make()
        for user, name in ((self.sid, "make-change-set"), (self.sid, "unlink-change-set"),
                           (self.uma, "make-change-set")):
            self.act(name, 404, user=user, change_set=str(cs.pk))
        self.read(self.sid, 404)
        got = self.get(f"{S}{cs.pk}/changes/")["problems"]
        self.assertEqual(got, {"seen": [], "hidden": 1})
        self.login(self.fay)
        self.assertEqual(self.get(f"{S}{cs.pk}/changes/")["problems"], {
            "seen": [{"id": str(self.problem.pk), "number": self.problem.code,
                      "status": "new", "name": "srv1"}], "hidden": 0})

    def test_viewing_problems_is_not_working_on_them(self):
        viewer = self.person("vic", (["problem"], ["view"], []), (["changeset"], SET, []),
                             (["device"], ["view"], []))
        cs = self.make()
        got = self.read(viewer)["change_sets"]
        self.assertEqual((got["make"], got["link"], len(got["sets"])), (False, False, 1))
        self.act("unlink-change-set", 404, user=viewer, change_set=str(cs.pk))

    def test_a_right_on_sets_of_one_site(self):
        """Sara may work with the sets of the north only."""
        self.bo.user = sara = self.person("sara", (["changeset"], SET, [self.north]))
        self.bo.save()
        south, north = self.a_set("South fix"), self.a_set("North fix")
        far = self.device("srv9", site=self.north)
        self.collect(south)
        self.collect(north, far)
        for cs in (south, north):
            self.link(cs)
        said = self.read(sara)
        self.assertEqual([s["name"] for s in said["change_sets"]["sets"]], ["North fix"])
        self.assertEqual(said["change_sets"]["hidden"], 1)
        self.assertNotIn("South fix", json.dumps(said))
        self.act("unlink-change-set", 400, user=sara, change_set=str(south.pk))

    def test_a_reporter_reads_none_of_it(self):
        cs = self.make()
        self.collect(cs)
        self.merge(cs, **self.solving())
        self.login(self.uma)
        said = json.dumps([self.get(f"{P}mine/"), self.about(self.dev)])
        self.assertNotIn("change", said.lower())
        self.assertNotIn(str(cs.pk), said)
        self.assertNotIn(cs.name + '"', said)
        self.assertNotIn("change set", "".join(m.body.lower() for m in mail.outbox))


class MergeTests(SetsBase):
    def test_a_merge_alone_never_solves_but_asks(self):
        cs = self.make()
        self.collect(cs)
        self.merge(cs)
        said = self.read()
        self.assertEqual((said["status"], said["change_sets"]["ask"]), ("new", str(cs.pk)))
        self.assertEqual(self.lines(said)[-1], ("set_merged", cs.name))
        # Who can't open the set isn't asked about it.
        self.assertIsNone(self.read(self.bo_user)["change_sets"]["ask"])
        self.act("solve")
        self.assertIsNone(self.read()["change_sets"]["ask"])
        # It wasn't that: not asked again about the same merge.
        self.act("reopen")
        self.assertIsNone(self.read()["change_sets"]["ask"])

    def test_one_that_was_merged_before_asks_too(self):
        cs = self.a_set()
        self.collect(cs)
        self.merge(cs)
        self.link(cs)
        self.assertEqual(self.read()["change_sets"]["ask"], str(cs.pk))

    def test_merge_and_solve(self):
        cs = self.make()
        self.collect(cs)
        self.act("suspect", object_type="device", object_id=str(self.dev.pk))
        part = self.problem.parts.get()
        mail.outbox.clear()
        self.merge(cs, **self.solving(at_fault=[str(part.pk)]))
        self.assertEqual(self.serial(), "NEW")
        said = self.read()
        self.assertEqual((said["status"], said["solved_text"]), ("solved", "Bad serial"))
        self.assertEqual(said["suspected"]["parts"], [{"id": str(part.pk), "at_fault": True}])
        self.assertEqual(self.kinds()[-3:], ["set_merged", "at_fault", "solved"])
        self.assertEqual(self.to(), ["uma"])

    def test_undoing_writes_a_line_and_does_not_reopen(self):
        cs = self.make()
        self.collect(cs)
        self.merge(cs, **self.solving())
        self.undo(cs)
        said = self.read()
        self.assertEqual(said["status"], "solved")
        self.assertEqual([s["state"] for s in said["change_sets"]["sets"]], ["undone"])
        self.assertEqual(self.lines(said)[-1], ("set_undone", cs.name))
        self.act("reopen")
        self.assertIsNone(self.read()["change_sets"]["ask"])
        self.undo(cs)  # merges it again
        said = self.read()
        self.assertEqual(self.lines(said)[-1], ("set_merged", cs.name))
        self.assertEqual(said["change_sets"]["ask"], str(cs.pk))

    def test_all_problems_of_a_set_hear_of_it_and_one_is_solved(self):
        cs = self.make()
        self.report(self.uma, self.device("srv2"))
        other = Problem.objects.exclude(pk=self.problem.pk).get()
        self.act("link-change-set", problem=other, change_set=str(cs.pk))
        self.collect(cs)
        self.merge(cs, **self.solving())
        other.refresh_from_db()
        self.assertTrue(other.is_open)
        self.assertEqual(self.kinds(other)[-1], "set_merged")


class NotMergedTests(SetsBase):
    """Whatever stops the merge leaves the problem open, in the merge's words."""

    def setUp(self):
        super().setUp()
        self.cs = self.make()
        self.collect(self.cs)
        self.token = self.review(self.cs)
        mail.outbox.clear()

    def refused(self, want=409, user=None, **data):
        said = self.merge(self.cs, want, user, self.token, **(data or self.solving()))
        self.nothing_happened(self.cs)
        return said

    def test_approval(self):
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        self.assertEqual(self.refused(), {
            "detail": "A second person must approve this change set first.",
            "code": "not_approved"})

    def test_changed_since_the_review(self):
        self.collect(self.cs, serial_number="NEWER")
        self.assertEqual(self.refused()["code"], "not_reviewed")

    def test_conflict(self):
        Device.objects.filter(pk=self.dev.pk).update(serial_number="LIVE")
        said = self.merge(self.cs, 409, None, self.token, **self.solving())
        self.assertEqual(said, {"detail": "Nothing was merged. 1 change can't go live.",
                                "code": "merge_failed"})
        self.assertEqual(self.serial(), "LIVE")
        self.assertTrue(self.the_problem().is_open)
        self.assertNotIn("set_merged", self.kinds())

    def test_no_right_to_merge(self):
        ObjectPermission.objects.filter(users=self.fay, object_types=["changeset"]).update(
            actions=["view", "add", "change"])
        self.refused(403)

    def test_no_right_on_the_object(self):
        """What the set changes is asked for as well."""
        ObjectPermission.objects.filter(users=self.fay, object_types=["device", "site"]).update(
            actions=["view"])
        self.assertEqual(self.refused()["code"], "merge_failed")

    def test_no_right_on_the_problem(self):
        self.assertIn("You can't solve this problem", str(self.refused(400, self.sid)))

    def test_a_viewer_of_the_problem(self):
        ObjectPermission.objects.create(
            name="sees", object_types=["problem"], actions=["view"]).users.add(self.sid)
        ObjectPermission.objects.get(name="sees").tenants.add(self.tenant)
        self.assertIn("You can't solve this problem", str(self.refused(400, self.sid)))

    def test_a_set_that_is_not_linked(self):
        self.act("unlink-change-set", change_set=str(self.cs.pk))
        self.refused(400)

    def test_what_is_sent_is_checked(self):
        for solve in ("yes", {"problem": "x"}, {}, [1]):
            if solve:
                self.refused(400, solve=solve)
        self.refused(400, **self.solving(at_fault=[str(self.cs.pk)]))

    def test_closed_while_it_merged(self):
        """Somebody closed the problem meanwhile: the merge is undone too."""
        run = engine._run_all

        def slow(*a, **kw):
            Problem.objects.filter(pk=self.problem.pk).update(status="not_a_problem")
            return run(*a, **kw)

        with mock.patch.object(engine, "_run_all", slow):
            said = self.merge(self.cs, 400, None, self.token, **self.solving())
        self.assertIn("Nothing was merged. This problem is closed.", str(said))
        self.assertEqual(self.serial(), "")
        self.cs.refresh_from_db()
        self.assertEqual(self.cs.state, "open")
        self.assertFalse(self.cs.events.filter(kind=ChangeSetEvent.Kind.MERGED).exists())

    def test_a_token_that_only_proposes(self):
        ApiToken.objects.create(
            user=self.fay, tenant=self.tenant, name="bot", prefix="bot",
            key_hash=hash_api_key("bot-key"), scope="propose")
        self.client.logout()
        for path, body in ((f"{S}{self.cs.pk}/merge/", {"token": self.token, **self.solving()}),
                           (f"{P}{self.problem.pk}/make-change-set/", {}),
                           (f"{P}{self.problem.pk}/link-change-set/",
                            {"change_set": str(self.cs.pk)})):
            r = self.client.post(path, body, format="json",
                                 HTTP_AUTHORIZATION="Token bot-key")
            self.assertIn(r.status_code, (403, 409), r.content)
        self.assertEqual(self.problem.change_sets.count(), 1)
        self.nothing_happened(self.cs)


class RunTests(SetsBase):
    """A large set merges in a job."""

    def setUp(self):
        super().setUp()
        self.cs = self.make()
        self.collect(self.cs)
        self.token = self.review(self.cs)
        mail.outbox.clear()
        for ctx in (mock.patch.object(merge_runs, "LARGE", 0),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True),
                    mock.patch.object(runs._Pulse, "SECONDS", 3600)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.run_id = self.merge(self.cs, 202, None, self.token, background=True,
                                 **self.solving())["run"]["id"]
        self.nothing_happened(self.cs)

    def work(self):
        with self.captureOnCommitCallbacks(execute=True):
            state = runs.work(self.run_id)
        return state, BackgroundRun.objects.get(pk=self.run_id).detail

    def test_both_when_it_is_through(self):
        self.assertEqual(self.work()[0], "done")
        self.assertEqual(self.serial(), "NEW")
        self.assertEqual(self.the_problem().status, "solved")
        event = self.problem.events.get(kind=ProblemEvent.SOLVED)
        self.assertEqual((event.actor, event.text), (self.fay, "Bad serial"))
        self.assertEqual(self.to(), ["uma"])
        self.assertEqual(Notification.objects.get(user=self.fay).body,
                         "1 changes, and the problem is solved")

    def test_the_right_on_the_problem_was_taken_away(self):
        self.anna.user = None
        self.anna.save()
        self.assertEqual(self.work(), (
            "stopped", "Nothing was merged. You can't solve this problem with this change set."))
        self.nothing_happened(self.cs)

    def test_a_conflict(self):
        Device.objects.filter(pk=self.dev.pk).update(serial_number="LIVE")
        self.assertEqual(self.work(), ("stopped", "Nothing was merged. 1 change can't go live."))
        self.assertTrue(self.the_problem().is_open)
