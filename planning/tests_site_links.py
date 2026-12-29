"""Links between sites (docs/features/planning.md#links-between-sites).

A site editor proposes a cable whose far end is at another site; the far
site's editor or head office accepts it, and only then is the cable written.
The security shape under test:

* the proposer never writes the far end - not by cable, not by apply, not by
  accepting their own proposal;
* accepting re-checks, at that moment, the accepter's rights on the far end
  and the proposer's (or accepter's) rights on the near end;
* the far site sees the link, other sites' scoped people don't;
* every mutation leaves its change log.
"""
from __future__ import annotations

from django.contrib.auth.models import User

from api.models import Cable, CableTermination, CableType, Device, Interface
from audit.models import ChangeLogEntry, JournalEntry
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from core.models import Notification

from .models import PlannedChange, PlannedChangeState
from .tests_planned_changes import _PlanBase

URL = "/api/planning/planned-changes/"


class _LinkBase(_PlanBase):
    def setUp(self):
        super().setUp()
        self.dev_a = self._device(name="a1")
        self.dev_b = self._device(name="b1")
        self.dev_c = self._device(name="c1")
        self.site_a, self.site_b, self.site_c = (
            self.dev_a.site, self.dev_b.site, self.dev_c.site,
        )
        self.ia = Interface.objects.create(device=self.dev_a, name="xe-0", type="10gbase-x-sfpp")
        self.ib = Interface.objects.create(device=self.dev_b, name="xe-0", type="10gbase-x-sfpp")
        self.ic = Interface.objects.create(device=self.dev_c, name="xe-0", type="10gbase-x-sfpp")
        self.ed_a = self.editor("ed_a", self.site_a)
        self.ed_b = self.editor("ed_b", self.site_b)

    def editor(self, name, site, *, silo=False):
        user = User.objects.create_user(name, f"{name}@x.com", "x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        assemble_site_role(self.tenant, "editor", [site], user_ids=[user.pk],
                           group_ids=[], silo=silo, name=name)
        return user

    def body(self, a, b, **extra):
        return {"a": [{"kind": "interface", "id": str(a.id)}],
                "b": [{"kind": "interface", "id": str(b.id)}],
                "type": "smf", **extra}

    def propose(self, a=None, b=None, **extra):
        return self.client.post(f"{URL}link/", self.body(a or self.ia, b or self.ib, **extra),
                                format="json")

    def proposed(self):
        self._as(self.ed_a)
        r = self.propose(title="Fibre to B")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def post(self, pid, verb, body=None):
        return self.client.post(f"{URL}{pid}/{verb}/", body or {}, format="json")


class ProposeTests(_LinkBase):
    def test_site_editor_cannot_cable_to_another_site_directly(self):
        self._as(self.ed_a)
        r = self.client.post("/api/cables/", self.body(self.ia, self.ib), format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/cables/bulk-create/",
                             {"cables": [self.body(self.ia, self.ib)]}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Cable.objects.exists())

    def test_site_editor_cables_inside_own_site(self):
        self._as(self.ed_a)
        other = Interface.objects.create(device=self.dev_a, name="xe-1",
                                         type="10gbase-x-sfpp")
        r = self.client.post("/api/cables/", self.body(self.ia, other), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.delete(f"/api/cables/{r.json()['id']}/")
        self.assertEqual(r.status_code, 204, r.content)

    def test_propose_writes_nothing_and_waits_for_far_site(self):
        self._as(self.ed_a)
        r = self.propose(title="Fibre to B", note="Rack 4")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["state"], "planned")
        self.assertEqual(body["far_site_id"], str(self.site_b.id))
        link = body["link"]
        self.assertEqual(link["near_site"]["name"], self.site_a.name)
        self.assertEqual(link["far_site"]["name"], self.site_b.name)
        self.assertFalse(link["can_accept"])
        self.assertTrue(link["can_withdraw"])
        self.assertFalse(Cable.objects.exists())
        pc = PlannedChange.objects.get()
        self.assertEqual(pc.object_site_id, self.site_a.id)
        self.assertEqual(pc.object_type, "api.cable")
        self.assertIn("a1:xe-0", pc.display[0]["to"])
        self.assertTrue(ChangeLogEntry.objects.filter(object_id=str(pc.id)).exists())

    def test_the_cable_type_and_sizes_go_with_it(self):
        t = CableType.objects.create(tenant=self.tenant, name="Cat6A patch", medium="cat6a")
        self._as(self.ed_a)
        r = self.propose(cable_type_id=str(t.pk), type="cat6a", outer_diameter_mm=5.8)
        self.assertEqual(r.status_code, 201, r.content)
        payload = PlannedChange.objects.get().payload
        self.assertEqual((payload["cable_type_id"], payload["outer_diameter_mm"]),
                         (str(t.pk), 5.8))

    def test_proposing_from_the_b_side_is_near_b(self):
        self._as(self.ed_b)
        r = self.propose()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["far_site_id"], str(self.site_a.id))

    def test_neither_end_yours_refused(self):
        self._as(self.ed_a)
        r = self.propose(self.ib, self.ic)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(PlannedChange.objects.exists())

    def test_one_site_is_not_a_link(self):
        a2 = Device.objects.create(tenant=self.tenant, name="a2", site=self.site_a,
                                   device_type=self.dev_a.device_type, role=self.dev_a.role,
                                   status=self.dev_a.status)
        ia2 = Interface.objects.create(device=a2, name="xe-0", type="10gbase-x-sfpp")
        self._as(self.ed_a)
        self.assertEqual(self.propose(self.ia, ia2).status_code, 400)

    def test_cabled_port_refused(self):
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=self.ib)
        self._as(self.ed_a)
        self.assertEqual(self.propose().status_code, 400)

    def test_other_tenants_port_refused(self):
        theirs = self._device(tenant=self.other, name="o1")
        io = Interface.objects.create(device=theirs, name="xe-0", type="10gbase-x-sfpp")
        self._as(self.ed_a)
        self.assertEqual(self.propose(self.ia, io).status_code, 400)

    def test_far_site_is_told(self):
        self._as(self.ed_a)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.propose().status_code, 201)
        self.assertTrue(Notification.objects.filter(user=self.ed_b, kind="link_proposed").exists())
        self.assertFalse(Notification.objects.filter(user=self.ed_a).exists())


class ProposerCannotWriteFarEndTests(_LinkBase):
    def test_proposer_cannot_accept_or_apply(self):
        pid = self.proposed()
        self.assertEqual(self.post(pid, "accept").status_code, 403)
        self.assertEqual(self.post(pid, "apply").status_code, 403)
        r = self.client.post(f"{URL}apply-many/", {"ids": [pid]}, format="json")
        self.assertEqual(r.json()["applied"], 0)
        r = self.client.post(f"{URL}apply-many/", {"ids": [pid], "preview": True}, format="json")
        self.assertFalse(r.json()["results"][0]["ok"])
        self.assertEqual(self.post(pid, "reject", {"reason": "no"}).status_code, 403)
        self.assertFalse(Cable.objects.exists())
        self.assertEqual(PlannedChange.objects.get().state, PlannedChangeState.PLANNED)

    def test_proposer_with_both_sites_is_head_office_for_it(self):
        both = self.editor("both", self.site_a)
        assemble_site_role(self.tenant, "editor", [self.site_b], user_ids=[both.pk],
                           group_ids=[], name="both-b")
        self._as(both)
        pid = self.propose().json()["id"]
        self.assertEqual(self.post(pid, "accept").status_code, 200)
        self.assertEqual(Cable.objects.count(), 1)

    def test_payload_cannot_be_rewritten(self):
        pid = self.proposed()
        r = self.client.patch(f"{URL}{pid}/", {"payload": self.body(self.ia, self.ic)},
                              format="json")
        self.assertEqual(r.status_code, 400)

    def test_far_site_cannot_edit_or_delete_or_cancel(self):
        pid = self.proposed()
        self._as(self.ed_b)
        self.assertEqual(self.client.patch(f"{URL}{pid}/", {"title": "x"},
                                           format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"{URL}{pid}/").status_code, 403)
        self.assertEqual(self.post(pid, "cancel").status_code, 403)


class AcceptTests(_LinkBase):
    def test_far_editor_accepts_and_the_cable_is_written(self):
        pid = self.proposed()
        self._as(self.ed_b)
        listed = self.client.get(URL).json()
        rows = listed["results"] if isinstance(listed, dict) else listed
        self.assertEqual([r["id"] for r in rows], [pid])
        self.assertTrue(rows[0]["link"]["can_accept"])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(pid, "accept")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["state"], "applied")
        cable = Cable.objects.get()
        self.assertEqual(cable.tenant, self.tenant)
        self.assertEqual(cable.type, "smf")
        ends = {(t.end, t.interface_id) for t in cable.terminations.all()}
        self.assertEqual(ends, {("A", self.ia.id), ("B", self.ib.id)})
        pc = PlannedChange.objects.get()
        self.assertEqual(pc.object_id, cable.id)
        self.assertEqual(pc.applied_by, self.ed_b)
        self.assertEqual(pc.object_site_id, self.site_a.id)
        self.assertTrue(ChangeLogEntry.objects.filter(object_id=str(cable.id)).exists())
        self.assertTrue(JournalEntry.objects.filter(object_id=str(cable.id)).exists())
        self.assertTrue(Notification.objects.filter(user=self.ed_a, kind="link_accepted").exists())
        # Done is done.
        self.assertEqual(self.post(pid, "accept").status_code, 400)

    def test_far_editor_applies_through_apply(self):
        pid = self.proposed()
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "apply").status_code, 200)
        self.assertEqual(Cable.objects.count(), 1)

    def test_head_office_accepts(self):
        pid = self.proposed()
        self.client.force_login(self.admin)
        self.assertEqual(self.post(pid, "accept").status_code, 200)

    def test_third_site_cannot_accept(self):
        pid = self.proposed()
        ed_c = self.editor("ed_c", self.site_c)
        self._as(ed_c)
        self.assertEqual(self.post(pid, "accept").status_code, 403)
        self.assertEqual(self.post(pid, "reject", {"reason": "x"}).status_code, 403)
        self.assertFalse(Cable.objects.exists())

    def test_third_site_scoped_reader_does_not_see_it(self):
        pid = self.proposed()
        viewer = User.objects.create_user("v_c", "v@x.com", "x")
        UserProfile.objects.get_or_create(user=viewer)[0].tenants.add(self.tenant)
        assemble_site_role(self.tenant, "viewer", [self.site_c], user_ids=[viewer.pk],
                           group_ids=[], name="v_c")
        self._as(viewer)
        self.assertEqual(self.client.get(f"{URL}{pid}/").status_code, 404)
        r = self.client.get("/api/planning/planned/").json()
        self.assertEqual(r["count"], 0)

    def test_far_site_sees_it_on_its_planned_list(self):
        pid = self.proposed()
        self._as(self.ed_b)
        r = self.client.get(f"/api/planning/planned/?site={self.site_b.id}").json()
        self.assertEqual([row["id"] for row in r["results"]], [pid])
        self.assertTrue(r["results"][0]["change"]["link"]["can_accept"])

    def test_accepter_rights_rechecked_at_accept(self):
        pid = self.proposed()
        ObjectPermission.objects.filter(users=self.ed_b, name__endswith="site edit").update(
            enabled=False
        )
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "accept").status_code, 403)
        self.assertFalse(Cable.objects.exists())

    def test_accepter_without_port_rights_refused(self):
        pid = self.proposed()
        perm = ObjectPermission.objects.get(users=self.ed_b, name__endswith="site edit")
        perm.object_types = [t for t in perm.object_types if t != "interface"]
        perm.save()
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "accept").status_code, 403)
        self.assertFalse(Cable.objects.exists())

    def test_proposer_rights_rechecked_at_accept(self):
        pid = self.proposed()
        ObjectPermission.objects.filter(users=self.ed_a).delete()
        self._as(self.ed_b)
        r = self.post(pid, "accept")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Propose it again", r.json()["detail"])
        # Head office covers both ends itself.
        self.client.force_login(self.admin)
        self.assertEqual(self.post(pid, "accept").status_code, 200)

    def test_inactive_proposer_does_not_count(self):
        pid = self.proposed()
        self.ed_a.is_active = False
        self.ed_a.save()
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "accept").status_code, 403)

    def test_port_cabled_since_refused(self):
        pid = self.proposed()
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=self.ib)
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "accept").status_code, 400)
        self.assertEqual(Cable.objects.count(), 1)

    def test_device_moved_since_refused(self):
        pid = self.proposed()
        self.dev_b.site = self.site_c
        self.dev_b.save()
        self.client.force_login(self.admin)
        self.assertEqual(self.post(pid, "accept").status_code, 400)
        self.assertFalse(Cable.objects.exists())


class RejectTests(_LinkBase):
    def test_reject_needs_a_reason(self):
        pid = self.proposed()
        self._as(self.ed_b)
        self.assertEqual(self.post(pid, "reject").status_code, 400)
        self.assertEqual(PlannedChange.objects.get().state, PlannedChangeState.PLANNED)

    def test_far_editor_rejects_with_reason(self):
        pid = self.proposed()
        self._as(self.ed_b)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(pid, "reject", {"reason": "Port is reserved for the core"})
        self.assertEqual(r.status_code, 200, r.content)
        pc = PlannedChange.objects.get()
        self.assertEqual(pc.state, PlannedChangeState.CANCELLED)
        self.assertEqual(pc.rejected_by, self.ed_b)
        self.assertEqual(r.json()["link"]["reject_reason"], "Port is reserved for the core")
        self.assertFalse(Cable.objects.exists())
        note = Notification.objects.get(user=self.ed_a, kind="link_rejected")
        self.assertIn("reserved", note.body)
        self.assertEqual(self.post(pid, "accept").status_code, 400)

    def test_proposer_withdraws(self):
        pid = self.proposed()
        self.assertEqual(self.post(pid, "cancel").status_code, 200)
        self.assertEqual(PlannedChange.objects.get().state, PlannedChangeState.CANCELLED)


class VisibilityTests(_LinkBase):
    def test_port_the_proposer_cannot_view_is_unknown(self):
        silo = self.editor("silo_a", self.site_a, silo=True)
        self._as(silo)
        r = self.propose()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["b"], "Unknown port.")
        self.assertFalse(PlannedChange.objects.exists())
