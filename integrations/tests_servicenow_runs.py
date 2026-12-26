"""ServiceNow run history, identity doubles, and what the setup steps read:
location counts, site matches by name or code, suggested columns, the
preview's records without a site."""
from __future__ import annotations

from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Device, Site
from core.models import Tag

from . import servicenow_runs as runs_
from . import tests_servicenow_import as imp
from .models import ServiceNowChange, ServiceNowConnection, ServiceNowLocationMap, ServiceNowRun
from .servicenow_custom import suggestions
from .tests_servicenow import PUBLIC_IP, resolves_to
from .tests_servicenow_import import CITY, IN_ROOM, NETGEAR, ROOM, ci, sid

# Test classes are reached through the module: one bound to a name here
# would be collected, and run, a second time.


class IdentityTests(imp.Base):
    """Serial number, then the ServiceNow link, then name: two ServiceNow
    records with one identity are never told apart by guessing."""

    def test_same_serial_twice_waits_for_a_person(self):
        rows = [ci(1, "a", serial="S7"), ci(2, "b", serial="s7")]
        self.run_sync(*rows)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        self.assertIn("same serial number", self.change(1).detail["reason"])
        ServiceNowChange.objects.all().delete()
        with mock.patch("integrations.servicenow_client.PAGE_SIZE", 1):
            self.run_sync(*rows)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        self.assertEqual(self.conn.last_sync_counts["ambiguous"], 2)
        self.assertEqual(self.conn.last_sync_counts.get("new", 0), 0)

    def test_same_serial_in_a_later_incremental_run(self):
        self.run_sync(ci(1, "a", serial="S7", updated="2020-01-01 00:00:00"))
        self.run_sync(ci(1, "a", serial="S7", updated="2020-01-01 00:00:00"),
                      ci(2, "b", serial="S7", updated="2099-01-01 00:00:00"), full=False)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)

    def test_a_name_on_two_devices_is_not_picked(self):
        self.device("sw")
        self.device("SW", site=Site.objects.create(tenant=self.tenant, name="Aarhus"))
        self.run_sync(ci(1, "sw", location=IN_ROOM))
        self.assertEqual(self.change().kind, "ambiguous")
        self.assertEqual(len(self.change().detail["candidates"]), 2)

    def test_the_link_holds_and_serial_comes_before_name(self):
        a, b = self.device("sw-1", serial_number="S1"), self.device("sw-2")
        self.linked(1, b)
        self.run_sync(ci(1, "sw-2", serial="", location=IN_ROOM),
                      ci(2, "sw-2", serial="S1", location=IN_ROOM))
        self.assertFalse(ServiceNowChange.objects.filter(sys_id=sid(1)).exists())
        self.assertEqual((self.change(2).device, self.change(2).detail["matched_by"]),
                         (a, "serial"))


class RunHistoryTests(imp.Base):
    def test_a_run_writes_its_record(self):
        self.run_sync(ci(1, "a", location=IN_ROOM), ci(2, "b", serial="S7"),
                      ci(3, "c", serial="S7"), ci(4, ""))
        run = ServiceNowRun.objects.get()
        self.assertEqual((run.state, run.full, run.tenant), ("ok", True, self.tenant))
        self.assertIsNotNone(run.finished_at)
        self.assertEqual((run.created, run.updated, run.skipped, run.waiting), (0, 0, 1, 3))
        self.assertEqual({u["name"] for u in run.unmatched}, {"b", "c"})
        self.assertTrue(all(u["reason"] for u in run.unmatched))

    def test_automatic_runs_list_what_they_made(self):
        self.run_sync()  # the first run only proposes
        ServiceNowConnection.objects.update(sync_mode="auto")
        self.conn.refresh_from_db()
        ServiceNowLocationMap.objects.create(
            tenant=self.tenant, connection=self.conn, sys_id=sid(ROOM), name="Room 4",
            create=True)
        self.run_sync(ci(1, "a", location=IN_ROOM))
        run = ServiceNowRun.objects.order_by("-started_at").first()
        room = Site.objects.get(name="Room 4")
        self.assertEqual(run.made["sites"], [{"id": str(room.pk), "name": "Room 4"}])
        self.assertEqual((run.created, run.waiting), (1, 0))
        self.assertEqual(Device.objects.get().site, room)

    def test_a_failed_run_says_why(self):
        answers = {f"/api/now/table/{NETGEAR}": (500, {}, {"error": {"message": "x"}})}
        self.run_sync(answers=answers)
        run = ServiceNowRun.objects.get()
        self.assertEqual(run.state, "failed")
        self.assertIn("HTTP 500", run.error)

    def test_a_run_that_died_is_closed_by_the_next(self):
        dead = ServiceNowRun.objects.create(
            tenant=self.tenant, connection=self.conn, started_at=timezone.now())
        self.run_sync()
        dead.refresh_from_db()
        self.assertEqual(dead.state, "failed")

    def test_old_runs_are_dropped(self):
        with mock.patch.object(runs_, "KEEP", 2):
            for _ in range(3):
                self.run_sync()
        self.assertEqual(ServiceNowRun.objects.count(), 2)

    def test_what_an_accept_made_counts_only_if_it_held(self):
        tag = Tag.objects.create(tenant=self.tenant, name="t")
        with runs_.collecting() as made:
            with runs_.tentative():
                runs_.note("tags", tag)
            try:
                with runs_.tentative():
                    runs_.note("sites", self.site)
                    raise ValueError
            except ValueError:
                pass
        self.assertEqual(made["tags"], [{"id": str(tag.pk), "name": "t"}])
        self.assertEqual(made["sites"], [])
        runs_.note("tags", tag)  # outside a run: nothing


class SuggestedColumnTests(SimpleTestCase):
    def test_own_and_common_columns_with_values(self):
        def col(name, samples):
            return {"name": name, "label": name, "type": "string", "reference": "",
                    "choices": [], "samples": samples}

        out = suggestions([{"table": NETGEAR, "columns": [
            col("u_rack", ["R1"]), col("u_empty", []), col("environment", ["Prod"]),
            col("sys_created_by", ["admin"]), col("support_group", []),
        ]}], [], {})
        self.assertEqual({c["name"] for c in out if c["suggested"]}, {"u_rack", "environment"})


class SetupStepApiTests(APITestCase):
    setUp = imp.ImportApiTests.setUp
    as_, member = imp.ImportApiTests.as_, imp.ImportApiTests.member
    call, draft = imp.ImportApiTests.call, imp.ImportApiTests.draft
    device, fake, run_sync = imp.Base.device, imp.Base.fake, imp.Base.run_sync

    def test_locations_count_records_and_match_by_code(self):
        Site.objects.create(tenant=self.tenant, name="Kolding Room", code="room 4")
        fake = self.fake(ci(1, "a", location=IN_ROOM), ci(2, "b", location=IN_ROOM),
                         ci(3, "c", location=(sid(CITY), "Copenhagen")), ci(4, "d"))
        r = self.call(fake, "get", f"locations/?table={NETGEAR}")
        data = r.json()
        rows = {x["name"]: x for x in data["locations"]}
        self.assertEqual({k: v["records"] for k, v in rows.items()},
                         {"Denmark": 0, "Copenhagen": 1, "Room 4": 2})
        self.assertEqual((rows["Copenhagen"]["match_by"], rows["Room 4"]["match_by"]),
                         ("name", "code"))
        self.assertEqual(rows["Room 4"]["match"]["name"], "Kolding Room")
        self.assertTrue(data["counted"] and data["counts_complete"])
        read = [s for s in fake.sent if s.path.endswith(NETGEAR)]
        self.assertEqual({s.params["sysparm_fields"] for s in read}, {"location"})
        self.assertEqual(self.call(self.fake(), "get", "locations/?table=sys_user").status_code,
                         400)

    def test_matches_only_sites_the_reader_may_see(self):
        from auth_api.models import ObjectPermission

        aarhus = Site.objects.create(tenant=self.tenant, name="Room 4")
        user = self.member("local", {"view": ["servicenowconnection"],
                                     "change": ["servicenowconnection"]})
        perm = ObjectPermission.objects.create(
            name="local-sites", object_types=["site"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        perm.sites.set([self.site])
        self.as_(user)
        rows = {x["name"]: x for x in self.call(
            self.fake(), "get", "locations/").json()["locations"]}
        self.assertIsNone(rows["Room 4"]["match"])
        self.assertNotEqual(aarhus, self.site)

    def test_preview_counts_records_without_a_site(self):
        fake = self.fake(ci(1, "a"), ci(2, "b"), ci(3, "c", location=IN_ROOM),
                         ci(4, "d", serial="S7"), ci(5, "e", serial="S7"))
        data = self.call(fake, "post", "preview/", self.draft()).json()
        self.assertEqual(data["no_site"], 2)
        self.assertEqual(data["counts"]["ambiguous"], 2)
        self.assertEqual(data["counts"]["new"], 3)

    def test_runs_and_last_run(self):
        self.run_sync(ci(1, "a", serial="S7"), ci(2, "b", serial="S7"))
        r = self.client.get(self.base + "runs/").json()["results"]
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["counts"], {"created": 0, "updated": 0, "skipped": 0,
                                          "waiting": 2})
        self.assertEqual(r[0]["unmatched_count"], 2)
        self.assertEqual(len(r[0]["unmatched"]), 2)
        last = self.client.get(self.base).json()["last_run"]
        self.assertEqual((last["id"], last["state"]), (r[0]["id"], "ok"))
        self.as_(self.member("viewer", {"view": ["servicenowconnection"]}))
        r = self.client.get(self.base + "runs/").json()["results"]
        self.assertEqual((r[0]["unmatched"], r[0]["unmatched_count"]), ([], 2))

    def test_runs_of_another_tenant_stay_hidden(self):
        from core.models import Tenant
        from integrations.models import IntegrationSettings

        self.run_sync()
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        IntegrationSettings.objects.create(tenant=other, servicenow_enabled=True)
        session = self.client.session
        session["current_tenant_id"] = str(other.pk)
        session.save()
        self.assertEqual(self.client.get(self.base + "runs/").status_code, 404)

    def test_the_fields_a_setup_made_go_into_the_next_run(self):
        column = {"column": "u_env", "label": "Env",
                  "create": {"key": "env", "label": "Env", "type": "text"}}
        r = self.call(self.fake(), "put", "setup/", self.draft(columns=[column]))
        self.assertEqual(r.status_code, 200, r.content)
        self.conn.refresh_from_db()
        self.assertEqual([f["name"] for f in self.conn.setup_made], ["Env"])
        with resolves_to(PUBLIC_IP):
            self.run_sync(fake=self.fake(tables={NETGEAR: []}))
        run = ServiceNowRun.objects.get()
        self.assertEqual([f["name"] for f in run.made["custom_fields"]], ["Env"])
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.setup_made, [])

    def test_device_fields_have_plain_column_labels(self):
        fields = {f["field"]: f for f in self.client.get(self.base + "setup/").json()["fields"]}
        self.assertEqual((fields["device_type"]["column_label"],
                          fields["description"]["column_label"]), ("Model", "Description"))

