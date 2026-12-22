"""Propose only (#582): a token, a script or an assistant that may not write
live. The sweep at the end sends every write Danbyte answers and compares the
tables, not the answers."""
from __future__ import annotations

import json
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import override_settings
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response
from rest_framework.test import APIClient, APITestCase
from rest_framework.views import APIView

from api.models import Device, Rack, Site
from api.object_writes import viewset_for
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, ObjectPermission, UserProfile, hash_api_key
from auth_api.tests_people_sweep import Factory, SweepTests, api_routes
from core.models import Notification, Organization, Tenant, TenantSettings
from integrations.models import IntegrationSettings

from . import change_sets as engine
from . import proposing
from .models import ChangeSet, PlannedChange
from .tests_change_set_types import nothing_leaves

User = get_user_model()
HEADER = "HTTP_X_DANBYTE_CHANGE_SET"


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.anna = self.person("anna")
        self.bo = self.person("bo")
        self.key, self.token = self.mint("backup-sync")
        self.site = Site.objects.create(tenant=self.tenant, name="Aarhus")

    def person(self, name, types=("*", "changeset"), actions=(
            "view", "add", "change", "delete", "merge", "approve", "run")):
        user = User.objects.create_user(name, f"{name}@example.com", "x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        p = ObjectPermission.objects.create(
            name=f"p-{name}", object_types=list(types), actions=list(actions))
        p.tenants.add(self.tenant)
        p.users.add(user)
        return user

    def mint(self, name, scope="propose", user=None, tenant=None, **kw):
        key = f"dbt_{name}".ljust(52, "0")
        return key, ApiToken.objects.create(
            user=user or self.anna, tenant=tenant or self.tenant, name=name, scope=scope,
            key_hash=hash_api_key(key), prefix=key[:11], **kw)

    def send(self, method, path, body=None, *, key=None, status=202, **headers):
        r = APIClient().generic(
            method, path, json.dumps(body or {}), content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {key or self.key}", **headers)
        self.assertEqual(r.status_code, status, r.content)
        return r.json() if r.content else None

    def give(self, user, types, actions):
        p = ObjectPermission.objects.create(
            name=f"{user.username}-{types[0]}", object_types=types, actions=actions)
        p.users.add(user)

    def signed_in(self, user):
        c = APIClient()
        c.force_login(user)
        s = c.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        return c


class TokenTests(_Base):
    def test_a_write_is_proposed_and_says_so(self):
        got = self.send("POST", "/api/sites/", {"name": "Utrecht"})
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())
        self.assertIs(got["proposed"], True)
        self.assertIn("Nothing is live", got["change_set"]["detail"])
        cs = ChangeSet.objects.get()
        self.assertEqual(got["change_set"]["url"], f"/change-sets/{cs.pk}")
        self.assertEqual((cs.proposer_kind, cs.proposer_name, cs.created_by),
                         ("token", "backup-sync", self.anna))
        self.assertTrue(cs.name.startswith("backup-sync, "))
        self.assertIn("Proposed by backup-sync",
                      Notification.objects.get(user=self.anna).title)

        # The next write joins it, and may use what the first one made.
        self.send("POST", "/api/racks/", {"name": "R1", "site_id": got["id"]})
        self.send("PATCH", f"/api/sites/{self.site.pk}/", {"name": "Aarhus 2"})
        self.assertEqual(ChangeSet.objects.count(), 1)
        self.assertEqual(cs.changes().count(), 3)
        self.assertFalse(Rack.objects.exists())
        self.site.refresh_from_db()
        self.assertEqual(self.site.name, "Aarhus")
        self.assertFalse(ChangeLogEntry.objects.filter(object_repr="Utrecht").exists())
        self.assertEqual(Notification.objects.filter(user=self.anna).count(), 1)

    def test_a_person_reviews_and_merges_it(self):
        self.send("POST", "/api/sites/", {"name": "Utrecht"})
        cs = ChangeSet.objects.get()
        c = self.signed_in(self.bo)
        row = c.get("/api/change-sets/").json()["results"][0]
        self.assertEqual(row["proposer"], {"kind": "token", "name": "backup-sync"})
        token = c.post(f"/api/change-sets/{cs.pk}/review/").json()["review"]["token"]
        r = c.post(f"/api/change-sets/{cs.pk}/merge/", {"token": token}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        site = Site.objects.get(name="Utrecht")
        entry = ChangeLogEntry.objects.get(object_id=str(site.pk))
        self.assertEqual(entry.user, self.bo)
        self.assertIn("through the API token backup-sync", entry.cause)
        # That set is done: the next write starts another.
        self.send("POST", "/api/sites/", {"name": "Zwolle"})
        self.assertEqual(ChangeSet.objects.count(), 2)

    def test_the_account_behind_it_is_not_the_second_person(self):
        TenantSettings.objects.create(tenant=self.tenant, change_sets_need_approval=True)
        self.send("POST", "/api/sites/", {"name": "Utrecht"})
        cs = ChangeSet.objects.get()
        self.send("POST", f"/api/change-sets/{cs.pk}/review/", status=200)
        got = self.send("POST", f"/api/change-sets/{cs.pk}/submit/", status=200)
        self.assertEqual(got["state"], "submitted")
        token = ChangeSet.objects.get().review["token"]
        body = {"token": token}
        r = self.signed_in(self.anna).post(
            f"/api/change-sets/{cs.pk}/approve/", body, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.signed_in(self.bo).post(
            f"/api/change-sets/{cs.pk}/approve/", body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        # What was approved is left alone: a later write starts a set of its own.
        self.send("POST", "/api/sites/", {"name": "Zwolle"})
        cs.refresh_from_db()
        self.assertEqual((cs.state, cs.changes().count()), ("approved", 1))

    def test_no_token_approves(self):
        TenantSettings.objects.create(tenant=self.tenant, change_sets_need_approval=True)
        self.send("POST", "/api/sites/", {"name": "Utrecht"})
        cs = ChangeSet.objects.get()
        self.send("POST", f"/api/change-sets/{cs.pk}/review/", status=200)
        self.send("POST", f"/api/change-sets/{cs.pk}/submit/", status=200)
        body = {"token": ChangeSet.objects.get().review["token"], "reason": "because"}
        full, _t = self.mint("bo-live", "full", self.bo)
        for key in (self.key, full):
            self.send("POST", f"/api/change-sets/{cs.pk}/approve/", body, key=key, status=403)
            self.send("POST", f"/api/change-sets/{cs.pk}/send-back/",
                      {"comment": "no"}, key=key, status=403)
        # The business approval neither, whatever its account may decide.
        self.give(self.bo, ["changeset"], ["approve_business"])
        for key in (self.key, full):
            self.send("POST", f"/api/change-sets/{cs.pk}/approve-business/", body, key=key,
                      status=403)
        # Nor does a proposer change who has to.
        self.give(self.anna, ["user"], ["view", "change"])
        self.send("POST", "/api/change-sets/rules/", {"technical": 1}, status=409)
        self.send("PUT", "/api/tenant-settings/", {"change_sets_need_approval": False},
                  status=409)
        for verb in ("merge", "undo", "reopen"):
            self.send("POST", f"/api/change-sets/{cs.pk}/{verb}/", body, status=403)
        cs.refresh_from_db()
        self.assertEqual(cs.state, "submitted")
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())

    def test_only_its_own_sets(self):
        """Not a person's, not another token's of the same person."""
        theirs = ChangeSet.objects.create(tenant=self.tenant, name="Anna's", created_by=self.anna)
        other, _t = self.mint("other")
        self.send("POST", "/api/sites/", {"name": "Zwolle"}, key=other)
        others = ChangeSet.objects.get(proposer_name="other")
        for cs in (theirs, others):
            r = self.send("POST", "/api/sites/", {"name": "Utrecht"}, status=409,
                          **{HEADER: str(cs.pk)})
            self.assertIn("only proposes", r["detail"])
            for method, path in (("PATCH", ""), ("POST", "submit/"), ("POST", "close/"),
                                 ("POST", "review/")):
                self.send(method, f"/api/change-sets/{cs.pk}/{path}", {"name": "x"}, status=403)
        self.send("POST", "/api/sites/", {"name": "Utrecht"}, status=409, **{HEADER: "nonsense"})
        self.assertEqual(theirs.changes().count(), 0)
        self.assertEqual(others.changes().count(), 1)

        # One it starts by name is its own, and can be named.
        mine = self.send("POST", "/api/change-sets/", {"name": "Night run"}, status=201)
        self.assertEqual(mine["proposer"]["name"], "backup-sync")
        self.send("POST", "/api/sites/", {"name": "Utrecht"}, **{HEADER: mine["id"]})
        self.assertEqual(PlannedChange.in_sets.get(title="Utrecht").change_set_id,
                         ChangeSet.objects.get(name="Night run").pk)

    def test_what_a_set_does_not_take_is_refused(self):
        dev = Device.objects.create(tenant=self.tenant, site=self.site, name="sw1")
        for method, path, body in (
            ("POST", "/api/webhooks/", {"name": "w", "url": "https://example.com"}),
            ("POST", "/api/devices/bulk-update/", {"ids": [str(dev.pk)], "fields": {}}),
            ("POST", "/api/io/site/import/", {"rows": [{"name": "Utrecht"}], "dry_run": False}),
            ("POST", "/api/journal/", {"object_type": "api.device", "object_id": str(dev.pk),
                                       "comments": "x"}),
            ("PUT", "/api/tenant-settings/", {"max_token_mode": "full"}),
            ("POST", "/api/api-tokens/", {"name": "n", "tenant_id": str(self.tenant.pk)}),
            ("POST", "/api/users/", {"username": "eve"}),
        ):
            with self.subTest(path=path):
                r = self.send(method, path, body, status=409)
                self.assertEqual(r["code"], "propose_only")
                self.assertIn("The API token backup-sync only proposes changes", r["detail"])
                self.assertNotIn("Leave the change set", r["detail"])
        self.assertFalse(ChangeSet.objects.exists(), "a refusal leaves no empty set")
        self.assertEqual(ApiToken.objects.count(), 1)

    def test_a_mistake_reads_as_it_does_live(self):
        r = self.send("POST", "/api/sites/", {"name": ""}, status=400)
        self.assertIn("name", r)
        self.assertFalse(ChangeSet.objects.exists())

    def test_the_accounts_rights_still_count(self):
        reader = self.person("rita", types=["site", "changeset"], actions=["view", "add"])
        key, _t = self.mint("ritas", user=reader)
        r = self.send("POST", "/api/sites/", {"name": "U"}, key=key, status=403)
        self.assertIn("add and change on change sets", r["detail"])
        ObjectPermission.objects.filter(name="p-rita").update(
            object_types=["changeset"], actions=["view", "add", "change"])
        self.send("POST", "/api/sites/", {"name": "U"}, key=key, status=403)
        self.assertFalse(ChangeSet.objects.exists())

    def test_the_same_account_signed_in_is_not_limited(self):
        r = self.signed_in(self.anna).post("/api/sites/", {"name": "Utrecht"}, format="json")
        self.assertEqual(r.status_code, 201)
        # Both at once: the token speaks.
        r = self.signed_in(self.anna).post("/api/sites/", {"name": "Zwolle"}, format="json",
                                           HTTP_AUTHORIZATION=f"Token {self.key}")
        self.assertEqual(r.status_code, 202)

    def test_reads_and_questions(self):
        self.send("GET", "/api/sites/", status=200)
        self.send("POST", "/api/topology/", {}, status=200)

    def test_a_dead_token_is_refused_as_ever(self):
        self.anna.is_active = False
        self.anna.save()
        self.send("POST", "/api/sites/", {"name": "U"}, status=401)
        self.send("POST", "/api/sites/", {"name": "U"}, key="dbt_unknown", status=401)
        self.assertFalse(ChangeSet.objects.exists())

    def test_another_tenant(self):
        other = Tenant.objects.create(org=self.tenant.org, name="U", slug="u")
        theirs = Site.objects.create(tenant=other, name="Theirs")
        self.send("PATCH", f"/api/sites/{theirs.pk}/", {"name": "x"}, status=400)
        self.assertFalse(ChangeSet.objects.exists())


class TenantModeTests(_Base):
    def cap(self, **modes):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults=modes)

    def test_the_tenant_wins(self):
        full, _t = self.mint("live", "full")
        self.send("POST", "/api/sites/", {"name": "One"}, key=full, status=201)
        self.cap(max_token_mode="propose")
        self.send("POST", "/api/sites/", {"name": "Two"}, key=full, status=202)
        self.cap(max_token_mode="read")
        for key in (full, self.key):
            self.send("POST", "/api/sites/", {"name": "Three"}, key=key, status=403)
        self.assertEqual(set(Site.objects.values_list("name", flat=True)), {"Aarhus", "One"})

    def test_a_value_nobody_knows_is_read(self):
        ApiToken.objects.filter(pk=self.token.pk).update(scope="write")
        self.send("POST", "/api/sites/", {"name": "One"}, status=403)

    def test_a_new_token_does_not_go_above_it(self):
        self.cap(max_token_mode="propose")
        c = self.signed_in(self.anna)
        body = {"name": "n", "tenant_id": str(self.tenant.pk)}
        r = c.post("/api/api-tokens/", {**body, "scope": "full"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/api-tokens/", {**body, "scope": "propose"}, format="json")
        self.assertEqual((r.status_code, r.json()["mode"]), (201, "propose"))
        self.assertEqual(c.get("/api/api-tokens/modes/").json(),
                         {str(self.tenant.pk): "propose"})

    def test_a_run_in_the_background_asks_again(self):
        """Started while the token could write live, done after it can't."""
        from jobs.models import BackgroundRun
        from jobs.runs import Stop, acting

        _key, live = self.mint("live", "full")
        run = BackgroundRun.objects.create(
            tenant=self.tenant, user=self.anna, token_id=live.pk, kind="import")
        acting(run)
        self.cap(max_token_mode="propose")
        with self.assertRaises(Stop):
            acting(run)
        run.kind = "export"
        acting(run)


class ScriptTests(_Base):
    def setUp(self):
        super().setUp()
        from scripting.models import Script

        self.script = Script.objects.create(
            tenant=self.tenant, name="Nightly names", owner=self.anna, token_scope="propose",
            visibility="global", source="print(1)")

    def run_key(self, by=None):
        from scripting import tokens
        from scripting.runner import create_run

        run = create_run(self.script, user=by or self.bo)
        return run, tokens.mint(run)[1]

    def test_a_run_proposes_in_a_set_of_its_own(self):
        self.script.run_as = "owner"
        run, key = self.run_key(by=self.bo)
        self.send("POST", "/api/sites/", {"name": "Utrecht"}, key=key)
        self.send("POST", "/api/sites/", {"name": "Zwolle"}, key=key)
        cs = ChangeSet.objects.get()
        self.assertEqual((cs.proposer_kind, cs.proposer_name, cs.changes().count()),
                         ("script", "Nightly names", 2))
        self.assertEqual(cs.created_by, self.anna)
        # Whoever pressed Run can't approve what came of it either.
        from .approval import why_not

        self.assertTrue(why_not(self.bo, self.tenant, cs))
        r = self.signed_in(self.anna).get(f"/api/scripts/runs/{run.pk}/").json()
        self.assertEqual(r["change_set"], {"id": str(cs.pk), "name": cs.name})
        _run, second = self.run_key()
        self.send("POST", "/api/sites/", {"name": "Assen"}, key=second)
        self.assertEqual(ChangeSet.objects.count(), 2)

    def test_a_script_starts_no_script(self):
        """One that writes live would be the way out."""
        from scripting.models import Script, ScriptRun

        live = Script.objects.create(tenant=self.tenant, name="Live", owner=self.anna,
                                     visibility="global")
        _run, key = self.run_key()
        runs = ScriptRun.objects.count()
        self.send("POST", f"/api/scripts/{live.pk}/run/", key=key, status=409)
        self.send("PATCH", f"/api/scripts/{self.script.pk}/", {"token_scope": "full"},
                  key=key, status=409)
        self.assertEqual(ScriptRun.objects.count(), runs)

    def test_a_trusted_script_is_not_run(self):
        """It has the database, where nothing is proposed."""
        from scripting.models import Script
        from scripting.runner import create_run, run_script

        root = User.objects.create_superuser("root", "r@example.com", "x")
        UserProfile.objects.create(user=root).tenants.add(self.tenant)
        c = self.signed_in(root)
        r = c.post(f"/api/scripts/{self.script.pk}/trust/", {"trusted": True}, format="json")
        self.assertEqual(r.status_code, 400)
        Script.objects.filter(pk=self.script.pk).update(trusted=True, token_scope="full")
        r = c.patch(f"/api/scripts/{self.script.pk}/", {"token_scope": "propose"}, format="json")
        self.assertEqual(r.status_code, 400)

        TenantSettings.objects.create(tenant=self.tenant, max_script_mode="propose")
        self.script.refresh_from_db()
        run = create_run(self.script, user=root)
        with mock.patch("scripting.runner.subprocess.Popen") as started:
            done = run_script(str(run.pk))
        started.assert_not_called()
        self.assertEqual(done.status, "failed")
        self.assertIn("was not run", done.error)

    def test_the_sdk_says_it(self):
        from danbyte_sdk.client import Client

        class Answer:
            headers = {}

            def read(self):
                return json.dumps({"id": "1", "proposed": True, "change_set": {
                    "id": "2", "name": "S", "url": "/change-sets/2", "detail": "Proposed."}}
                ).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        db = Client("http://x", "t")
        with (mock.patch("urllib.request.urlopen", return_value=Answer()),
              mock.patch("builtins.print") as said):
            got = db.create("sites", {"name": "a"})
            db.create("sites", {"name": "b"})
        self.assertTrue(got.proposed)
        self.assertEqual(got.change_set["id"], "2")
        said.assert_called_once()


class AgentTests(_Base):
    def setUp(self):
        super().setUp()
        IntegrationSettings.objects.create(
            tenant=self.tenant, ai_access_enabled=True, ai_writes_enabled=True)

    def tool(self, name, key=None, **arguments):
        r = self.send("POST", "/api/mcp/", {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": arguments}}, key=key, status=200)
        out = r["result"]
        text = out["content"][0]["text"]
        return text if out["isError"] else json.loads(text)

    def test_an_outside_agent_proposes(self):
        got = self.tool("create", type="site", payload={"name": "Utrecht"})
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())
        self.assertNotIn("created", got)
        self.assertEqual((got["proposed"], got["saved"]), ("create", False))
        cs = ChangeSet.objects.get()
        self.assertIn(f"[{cs.name}](/change-sets/{cs.pk}) for review", got["tell_the_person"])
        self.assertNotIn("url", got["object"])
        # What it just proposed is found by name, marked.
        rows = self.tool("list", type="site", filters={"name": "Utrecht"})["rows"]
        self.assertIs(rows[0]["in_change_set"], True)
        got = self.tool("update", type="site", id="Aarhus", payload={"name": "Aarhus 2"})
        self.assertEqual(got["proposed"], "update")
        got = self.tool("delete", type="site", id="Aarhus", confirm="Aarhus")
        self.assertEqual(got["proposed"], "delete")
        self.assertTrue(Site.objects.filter(name="Aarhus").exists())
        self.assertIn("only proposes", self.tool("create", type="script", payload={
            "name": "x", "source": "print(1)"}))

    def test_the_tenant_keeps_agents_to_proposing(self):
        full, _t = self.mint("live", "full")
        self.assertTrue(self.tool("create", full, type="site", payload={"name": "A"})["created"])
        TenantSettings.objects.create(tenant=self.tenant, max_agent_mode="propose")
        self.assertIn("proposed", self.tool("create", full, type="site", payload={"name": "B"}))
        # The same token outside the agents' door still writes live.
        self.send("POST", "/api/sites/", {"name": "C"}, key=full, status=201)
        self.assertEqual(set(Site.objects.values_list("name", flat=True)), {"Aarhus", "A", "C"})

    def assistant(self, **kw):
        from assistant import loop

        def run(name, **arguments):
            text, _rows, error, card = loop.run_tool(
                loop.context_for(self.anna, self.tenant, **kw), name, arguments)
            return error or json.loads(text), card
        return run

    def test_the_assistant(self):
        run = self.assistant(mode="propose")
        got, card = run("create", type="site", payload={"name": "Utrecht"})
        cs = ChangeSet.objects.get()
        self.assertEqual((cs.proposer_kind, cs.created_by), ("assistant", self.anna))
        self.assertIn("for review", got["tell_the_person"])
        self.assertEqual((card["proposed"], card["change_set"]["id"], card["created"]),
                         ("create", str(cs.pk), False))
        self.assertFalse(Notification.objects.exists(), "the answer says it already")

        # Left out, the mode is the closed one.
        self.assertIn("switched off", self.assistant()("create", type="site", payload={})[0])
        got, _card = self.assistant(mode="full")("create", type="site", payload={"name": "L"})
        self.assertTrue(got["created"])

    def test_the_assistant_adds_to_the_set_somebody_works_in(self):
        cs = ChangeSet.objects.create(tenant=self.tenant, name="Office", created_by=self.anna)
        got, _card = self.assistant(mode="full", into=str(cs.pk))(
            "create", type="site", payload={"name": "Utrecht"})
        self.assertEqual(got["change_set"]["id"], str(cs.pk))
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())
        got, _card = self.assistant(mode="read", into=str(cs.pk))(
            "create", type="site", payload={"name": "Zwolle"})
        self.assertIn("switched off", got)

    def test_the_assistant_works_in_the_tenant_of_the_page(self):
        """Not in the home tenant of whoever asks."""
        other = Tenant.objects.create(org=self.tenant.org, name="A first", slug="a-first")
        self.anna.profile.tenants.add(other)
        ObjectPermission.objects.get(name="p-anna").tenants.add(other)
        Site.objects.create(tenant=other, name="Theirs")
        for tenant, name in ((self.tenant, "Aarhus"), (other, "Theirs")):
            from assistant import loop

            text, *_rest = loop.run_tool(loop.context_for(self.anna, tenant), "list",
                                         {"type": "site"})
            self.assertEqual([r["name"] for r in json.loads(text)["rows"]], [name])


# ─── every write there is ────────────────────────────────────────────────────

#: Where a proposal is kept, and what a token leaves by being used.
MAY_CHANGE = frozenset({
    "planning_changeset", "planning_changeset_editors", "planning_plannedchange",
    "planning_changesetevent", "core_notification", "auth_api_apitoken", "django_session",
})

#: The change log of the sets themselves: who started one and what they named it.
NOT_COUNTED = {"audit_changelogentry": "WHERE object_type NOT LIKE 'planning.%'"}


def tables() -> dict[str, str]:
    """A digest of every table there is."""
    with connection.cursor() as c:
        names = [n for n in connection.introspection.table_names(c) if n not in MAY_CHANGE]
        c.execute(" UNION ALL ".join(
            f"SELECT '{n}', count(*) || md5(coalesce(string_agg(md5(t::text), '' "  # noqa: S608
            f"ORDER BY md5(t::text)), '')) FROM \"{n}\" t {NOT_COUNTED.get(n, '')}"
            for n in names))
        return dict(c.fetchall())


@override_settings(API_STRICT_QUERY_PARAMS=False, DISCOVERY_ENABLED=True)
class EveryWriteTests(APITestCase):
    """A superuser's token, so that nothing is refused for want of a right."""

    maxDiff = None
    person = SweepTests.__dict__["person"]
    make_everything = SweepTests.__dict__["make_everything"]
    fill = SweepTests.fill

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.a = Site.objects.create(tenant=cls.tenant, name="Site A")
        cls.zubo = User.objects.create_superuser("root", "root@example.com", "x")
        UserProfile.objects.create(user=cls.zubo).tenants.add(cls.tenant)
        cls.factory = Factory(cls.tenant, cls.a, cls.zubo)
        cls.make_everything()
        # Made by whoever first reads what monitors a prefix, by a page too.
        from monitoring.models import MonitoringEngine

        MonitoringEngine.local_for(cls.tenant)
        on = {f.name: True for f in IntegrationSettings._meta.fields
              if f.name.endswith("_enabled")}
        IntegrationSettings.objects.update_or_create(tenant=cls.tenant, defaults=on)
        cls.keys = {}
        for scope in ("propose", "full"):
            cls.keys[scope] = f"dbt_{scope}".ljust(52, "0")
            ApiToken.objects.create(
                user=cls.zubo, tenant=cls.tenant, name=scope, scope=scope,
                key_hash=hash_api_key(cls.keys[scope]), prefix="dbt_")

    def writes(self):
        """``(method, path, view class, action, model)`` of every write."""
        for route, callback in api_routes():
            route = re.sub(r"[\^$\\]", "", route)
            cls = getattr(callback, "cls", None)
            if "format" in route or cls is None:
                continue  # a plain view knows no tokens: to it this is nobody
            model = getattr(getattr(cls, "queryset", None), "model", None)
            row = self.rows.get(model._meta.label_lower) if model is not None else None
            path = "/" + re.sub(r"\(\?P<(\w+)>[^)]*\)\+?|<(?:\w+:)?(\w+)>",
                                lambda m, row=row: self.fill(m.group(1) or m.group(2), row)
                                .replace("\0", "0"), route)
            actions = getattr(callback, "actions", None)
            for method in ("post", "put", "patch", "delete"):
                if (actions and method in actions) or (not actions and hasattr(cls, method)):
                    yield method, path, cls, (actions or {}).get(method), model

    def body(self, model, action):
        """What a form of ``model`` would send, from the row there is."""
        row = self.rows.get(model._meta.label_lower) if model is not None else None
        if row is None:
            return {"name": "Swept"}
        if action and action.startswith("bulk"):
            return {"ids": [str(row.pk)], "fields": {"description": "swept", "name": "swept"}}
        viewset = viewset_for(model)
        out = {}
        if viewset is None or viewset.serializer_class is None:
            return {"name": "Swept", "description": "swept"}
        for key, f in viewset.serializer_class().fields.items():
            if f.read_only or key in ("tenant_id", "tenant"):
                continue
            try:
                value = getattr(row, f.source, None)
            except Exception:  # noqa: BLE001 - no such row yet
                continue
            if hasattr(value, "all"):
                value = [str(v.pk) for v in value.all()]
            if hasattr(value, "pk"):
                value = str(value.pk)
            if value is not None:
                out[key] = value
        for key in ("name", "description", "comments", "label"):
            if key in out:
                out[key] = f"swept {key}"
        if "slug" in out:
            out["slug"] = "swept"
        return out

    def sweep(self, scope, only=None, each=lambda *a: None):
        client = APIClient(raise_request_exception=False)
        got = []
        for method, path, cls, action, model in self.writes():
            if only is not None and not only(cls, action, model):
                continue
            sid = transaction.savepoint()
            try:
                r = client.generic(
                    method.upper(), path,
                    json.dumps(self.body(model, action), default=str),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Token {self.keys[scope]}")
                got.append((method, path, cls, action, model, r))
                each(method, path, r)
            finally:
                if scope == "propose":
                    transaction.savepoint_commit(sid)  # what it did, stays
                else:
                    transaction.savepoint_rollback(sid)
        return got

    @staticmethod
    def allowed(view) -> bool:
        from .change_set_api import ChangeSetViewSet

        name, action = type(view).__name__, getattr(view, "action", None)
        method = view.request.method.lower() if hasattr(view, "request") else ""
        action = action or (getattr(view, "action_map", None) or {}).get(method)
        return (name in ("CollectView", "MCPView")
                or (f"{name}.{action}" if action else name) in proposing.ASKS
                or isinstance(view, ChangeSetViewSet)
                and action in proposing.ON_ITS_SETS | {"create"})

    def test_a_propose_only_token_writes_nothing_live(self):
        """Every write is collected or refused before its view runs, and at the
        end every table but the change sets' is what it was."""
        reached = []
        ordinary = APIView.dispatch

        def watched(view, request, *args, **kwargs):
            if request.method not in SAFE_METHODS:
                action = (getattr(view, "action_map", None) or {}).get(request.method.lower())
                view.action = action
                view.request = request
                if not self.allowed(view):
                    # Not run: some of these restart services.
                    reached.append(f"{type(view).__name__}.{action} {request.path}")
                    view.headers = {}
                    return Response({}, status=500)
            return ordinary(view, request, *args, **kwargs)

        was = tables()
        blame, last = {}, [was]

        def each(method, path, r):
            if (r.status_code < 300 and r.status_code != 202):
                new = tables()
                for n in new:
                    if new[n] != last[0][n]:
                        blame.setdefault(n, f"{method} {path}")
                last[0] = new

        with nothing_leaves(self), mock.patch.object(APIView, "dispatch", watched):
            got = self.sweep("propose", each=each)
        self.assertEqual(reached, [])
        now = tables()
        self.assertEqual({n for n in was if was[n] != now[n]}, set(), blame)

        answers = {}
        for method, path, cls, action, _model, r in got:
            answers.setdefault(r.status_code, []).append(f"{method} {path} {cls.__name__}")
            if r.status_code < 300 and not self.is_question(cls, action):
                self.assertTrue(r.status_code == 202 and r.json().get("proposed")
                                or cls.__name__ in ("ChangeSetViewSet", "MCPView"),
                                f"{method} {path}: {r.status_code} {r.content[:200]}")
        self.assertNotIn(500, answers, answers.get(500))
        # It did propose: the sweep is not a row of mistakes.
        self.assertGreater(len(answers[202]), 150, {k: len(v) for k, v in answers.items()})
        self.assertGreater(PlannedChange.in_sets.count(), 100)

    @staticmethod
    def is_question(cls, action) -> bool:
        return (f"{cls.__name__}.{action}" if action else cls.__name__) in proposing.ASKS

    def test_the_same_writes_live_do_change_the_tables(self):
        """The control: with a token that writes live, the types a set takes."""
        changed = set()
        was = tables()

        def each(*_a):
            now = tables()
            changed.update(n for n in was if was[n] != now[n])

        def only(cls, action, model):
            return (model is not None and model._meta.label_lower in engine.COLLECTABLE
                    and viewset_for(model) is cls
                    and action in ("create", "partial_update"))

        with mock.patch("rq.Queue.enqueue"):
            self.sweep("full", only, each)
        self.assertGreater(len(changed), 60, sorted(changed))

    def test_without_the_middleware_every_write_is_refused(self):
        """The second lock: where the token is read, whatever the view."""
        from django.conf import settings

        reached = []
        initial = APIView.initial

        def watched(view, request, *args, **kwargs):
            initial(view, request, *args, **kwargs)
            if isinstance(request.auth, ApiToken):
                reached.append(f"{type(view).__name__} {request.method} {request.path}")
            raise AssertionError("not run")

        with (override_settings(MIDDLEWARE=[
                m for m in settings.MIDDLEWARE if "ProposeMiddleware" not in m]),
              mock.patch.object(APIView, "initial", watched)):
            self.sweep("propose")
        self.assertEqual(reached, [])

    def test_the_assistants_tools_write_nothing_live(self):
        """They call the views without the middleware."""
        from agents import dispatch
        from assistant import loop

        ctx = loop.context_for(self.zubo, self.tenant, mode="propose")
        proposed = []
        was = tables()
        with nothing_leaves(self):
            for slug, (_path, viewset) in sorted(dispatch._routes().items()):
                model = viewset.queryset.model
                row = self.rows.get(model._meta.label_lower)
                body = self.body(model, None)
                calls = [lambda s=slug, b=body: dispatch.create_object(ctx.principal, s, b)]
                if row is not None:
                    calls += [
                        lambda s=slug, b=body, r=row: dispatch.update_object(
                            ctx.principal, s, str(r.pk), b),
                        lambda s=slug, r=row: dispatch.delete_object(
                            ctx.principal, s, str(r.pk), str(getattr(r, "name", ""))),
                    ]
                for call in calls:
                    try:
                        with transaction.atomic():
                            got = call()
                    except Exception:  # noqa: BLE001 - refused, which is fine
                        continue
                    self.assertIn("proposed", got, slug)
                    proposed.append(slug)
        now = tables()
        self.assertEqual({n for n in was if was[n] != now[n]}, set())
        self.assertGreater(len(set(proposed)), 60)

    def test_the_questions_exist(self):
        """A name in the list that no view answers to would be a hole waiting."""
        have = {f"{cls.__name__}.{action}" if action else cls.__name__
                for _m, _p, cls, action, _model in self.writes()}
        self.assertEqual(proposing.ASKS - have, set())
