"""ServiceNow columns as device custom fields. Every read goes to the scripted
instance of ``tests_servicenow``; no test talks to ServiceNow."""
from __future__ import annotations

from django.db import connection as db
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import Device, Site
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, Tag, Tenant
from customization.models import CustomField

# The module, not its classes: a test case imported by name would run here too.
from . import tests_servicenow_import as imported
from .models import ServiceNowChange, ServiceNowColumnMap, ServiceNowLink
from .servicenow_custom import convert, guess_type, proposed_key
from .tests_servicenow import both
from .tests_servicenow_import import IN_ROOM, NETGEAR, SERVER, ci, sid


def definitions():
    """Column definitions of network gear and servers, both below ``cmdb_ci``."""
    def col(table, element, label, kind, reference=""):
        return {"sys_id": both("1" * 32), "name": both(table), "element": both(element),
                "column_label": both(label), "internal_type": both(kind),
                "reference": both(reference)}

    return {
        "sys_db_object": [
            {"sys_id": both("b" * 32), "name": both(NETGEAR), "super_class": both("a" * 32)},
            {"sys_id": both("d" * 32), "name": both(SERVER), "super_class": both("a" * 32)},
            {"sys_id": both("a" * 32), "name": both("cmdb_ci"), "super_class": both("")},
        ],
        "sys_dictionary": [
            col("cmdb_ci", "name", "Name", "string"),
            col("cmdb_ci", "u_owner", "Owner team", "string"),
            col("cmdb_ci", "u_warranty", "Warranty end", "glide_date"),
            col("cmdb_ci", "u_ports", "Port count", "integer"),
            col("cmdb_ci", "u_secret", "Secret", "password2"),
            col("cmdb_ci", "support_group", "Support group", "reference", "sys_user_group"),
            col(NETGEAR, "u_env", "Environment", "choice"),
        ],
        "sys_choice": [
            {"sys_id": both("2" * 32), "name": both(NETGEAR), "element": both("u_env"),
             "value": both(v), "label": both(label), "language": both("en")}
            for v, label in (("prod", "Production"), ("test", "Test"))
        ],
    }


def gear(n, name, **kw):
    """A network gear row with the custom columns filled in."""
    values = {"u_owner": "Network", "u_warranty": both("2027-03-31", "31-03-2027"),
              "u_ports": "48", "u_env": both("prod", "Production"),
              "support_group": both("e" * 32, "Network Ops"), "u_secret": "enc:x"}
    return ci(n, name, location=IN_ROOM, **{**values, **kw})


class GuessTests(SimpleTestCase):
    def test_types_from_definitions(self):
        for kind, want in (("string", "text"), ("glide_date_time", "date"), ("integer", "integer"),
                           ("currency", "decimal"), ("boolean", "boolean"), ("url", "url"),
                           ("reference", "text"), ("journal", "text")):
            with self.subTest(kind=kind):
                self.assertEqual(guess_type({"type": kind, "choices": [], "samples": []}), want)
        self.assertEqual(guess_type({"type": "string", "choices": [{"value": "a"}]}), "select")

    def test_types_from_samples_when_definitions_are_closed(self):
        for samples, want in ((["true", "false"], "boolean"), (["12", "-3"], "integer"),
                              (["1.5", "2"], "decimal"), (["2026-01-02 10:00:00"], "date"),
                              (["https://x.example/a"], "url"), (["12", "a"], "text"),
                              ([], "text")):
            with self.subTest(samples=samples):
                self.assertEqual(guess_type({"type": "", "choices": [], "samples": samples}), want)

    def test_proposed_key(self):
        self.assertEqual(proposed_key("u_owner_team"), "owner_team")
        self.assertEqual(proposed_key("x_acme_app_cost"), "x_acme_app_cost")
        self.assertEqual(proposed_key("u_"), "servicenow")


class ConvertTests(imported.Base):
    def field(self, kind, choices=()):
        return CustomField(tenant=self.tenant, key="k", label="K", type=kind,
                           choices=list(choices), applies_to=["device"])

    def test_values_per_type(self):
        cases = (
            ("text", "x", "<b>Ops</b> team", ("Ops team", "", "")),
            ("select", "prod", "Production", ("", "Production is no choice yet", "Production")),
            ("date", "2027-03-31 08:00:00", "31-03-2027", ("2027-03-31", "", "")),
            ("integer", "48", "48", ("48", "", "")),
            ("integer", "4.5", "4.5", ("", "must be a whole number", "")),
            ("decimal", "4.50", "4,50", ("4.5", "", "")),
            ("boolean", "true", "Yes", ("true", "", "")),
            ("url", "javascript:alert(1)", "", ("", "not a web address", "")),
            ("url", "https://x.example/a", "", ("https://x.example/a", "", "")),
            ("text", "", "", ("", "", "")),
        )
        for kind, value, shown, want in cases:
            with self.subTest(kind=kind, value=value):
                self.assertEqual(convert(self.field(kind), value, shown, self.tenant), want)
        chosen = self.field("select", ["Production"])
        self.assertEqual(convert(chosen, "prod", "Production", self.tenant),
                         ("Production", "", ""))


class FieldsApiTests(APITestCase):
    setUp = imported.ImportApiTests.setUp
    _api = imported.ImportApiTests
    as_, member, call, draft = _api.as_, _api.member, _api.call, _api.draft
    device, fake = imported.Base.device, imported.Base.fake

    def fields_fake(self, *rows, **tables):
        return self.fake(*rows, tables={**definitions(), **tables})

    def test_columns_of_the_chosen_tables(self):
        CustomField.objects.create(tenant=self.tenant, key="owner", label="Owner", type="text",
                                   applies_to=["site"])
        fake = self.fields_fake(gear(1, "sw-1"), **{SERVER: [ci(2, "srv", u_ports="8")]})
        r = self.call(fake, "get", f"fields/?table={NETGEAR}&table={SERVER}")
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        cols = {c["name"]: c for c in data["columns"]}
        self.assertTrue(data["definitions_read"])
        # Imported already, or secret: not offered.
        for name in ("name", "serial_number", "sys_id", "u_secret"):
            self.assertNotIn(name, cols)
        self.assertEqual(list(cols)[:2], ["u_env", "u_owner"])  # own columns first
        self.assertEqual((cols["u_env"]["guess"], cols["u_env"]["choices"]),
                         ("select", ["Production", "Test"]))
        self.assertEqual((cols["u_warranty"]["guess"], cols["u_warranty"]["samples"]),
                         ("date", ["31-03-2027"]))
        self.assertEqual(cols["u_ports"]["tables"], [NETGEAR, SERVER])
        self.assertEqual(cols["support_group"]["samples"], ["Network Ops"])
        owner = cols["u_owner"]
        self.assertEqual((owner["key"], owner["match"]), ("owner", str(
            CustomField.objects.get(key="owner").pk)))
        self.assertEqual([f["key"] for f in data["custom_fields"]], ["owner"])
        self.assertEqual({s.request.method for s in fake.sent if "/table/" in s.path}, {"GET"})

    def test_closed_definitions_fall_back_to_records(self):
        refused = (403, {}, {"error": {"message": "no"}})
        fake = self.fake(gear(1, "sw-1"), answers={
            f"/api/now/table/{t}": refused
            for t in ("sys_dictionary", "sys_db_object", "sys_choice")})
        data = self.call(fake, "get", f"fields/?table={NETGEAR}").json()
        cols = {c["name"]: c for c in data["columns"]}
        self.assertFalse(data["definitions_read"])
        self.assertEqual(cols["u_owner"]["type"], "")
        self.assertEqual(cols["u_ports"]["guess"], "integer")
        self.assertEqual(cols["u_warranty"]["guess"], "text")  # shown in the user's format

    def test_fields_needs_change_and_chosen_tables(self):
        fake = self.fields_fake(gear(1, "sw-1"))
        for query in ("", "?table=sys_user", "?table=cmdb_ci_x^y"):
            with self.subTest(query=query):
                self.assertEqual(self.call(fake, "get", f"fields/{query}").status_code, 400)
        self.as_(self.member("viewer", {"view": ["servicenowconnection"]}))
        self.assertEqual(self.call(fake, "get", f"fields/?table={NETGEAR}").status_code, 403)

    # ── saving ───────────────────────────────────────────────────────

    def columns(self, *items):
        return self.draft(columns=list(items))

    @staticmethod
    def new(column, key, kind, label=None, **kw):
        return {"column": column, "label": label or key,
                "create": {"key": key, "label": label or key.title(), "type": kind}, **kw}

    def test_save_creates_and_extends_fields_never_removing(self):
        env = CustomField.objects.create(
            tenant=self.tenant, key="environment", label="Environment", type="select",
            choices=["Lab", "Test"], applies_to=["site"])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.call(self.fake(), "put", "setup/", self.columns(
                self.new("u_owner", "owner_team", "text", "Owner team"),
                self.new("u_ports", "ports", "integer", rule="servicenow"),
                {"column": "u_env", "label": "Environment", "custom_field": str(env.pk),
                 "choices": ["Production", "Test"]},
            ))
        self.assertEqual(r.status_code, 200, r.content)
        owner = CustomField.objects.get(key="owner_team")
        self.assertEqual((owner.type, owner.applies_to, owner.owning_site),
                         ("text", ["device"], None))
        env.refresh_from_db()
        self.assertEqual(env.choices, ["Lab", "Test", "Production"])
        self.assertEqual(env.applies_to, ["site", "device"])
        maps = {m.column: m for m in ServiceNowColumnMap.objects.all()}
        self.assertEqual((maps["u_ports"].rule, maps["u_env"].custom_field), ("servicenow", env))
        got = {c["column"]: c for c in self.client.get(self.base + "setup/").json()["columns"]}
        self.assertEqual(got["u_owner"]["custom_field"]["key"], "owner_team")
        for obj in (owner, env, maps["u_owner"]):
            self.assertTrue(ChangeLogEntry.objects.filter(object_id=str(obj.pk)).exists(), obj)
        # Unticking a column drops its link, never the field.
        self.call(self.fake(), "put", "setup/", self.draft(columns=[]))
        self.assertFalse(ServiceNowColumnMap.objects.exists())
        self.assertEqual(CustomField.objects.count(), 3)

    def test_save_refuses_bad_columns(self):
        theirs = CustomField.objects.create(
            tenant=Tenant.objects.create(name="U", slug="u", org=self.tenant.org),
            key="x", label="X", type="text")
        CustomField.objects.create(tenant=self.tenant, key="taken", label="T", type="text")
        for items in (
            [{"column": "u_a"}],
            [{**self.new("u_a", "a", "text"), "custom_field": str(theirs.pk)}],
            [{"column": "u_a", "custom_field": str(theirs.pk)}],
            [self.new("serial_number", "a", "text")],
            [self.new("u_a^b", "a", "text")],
            [self.new("u_a", "a b", "text")],
            [self.new("u_a", "a", "object")],
            [self.new("u_a", "a", "select")],
            [self.new("u_a", "a", "text"), self.new("u_a", "b", "text")],
            [self.new("u_a", "a", "text"), self.new("u_b", "a", "text")],
            [self.new("u_a", "taken", "text")],
        ):
            with self.subTest(items=items):
                r = self.call(self.fake(), "put", "setup/", self.columns(*items))
                self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(CustomField.objects.filter(tenant=self.tenant).count(), 1)

    def test_making_a_field_takes_the_right_to(self):
        everything = ["servicenowconnection", "servicenowchange", "device", "site"]
        self.as_(self.member("editor", {"view": everything, "change": everything}))
        r = self.call(self.fake(), "put", "setup/", self.columns(
            self.new("u_owner", "owner", "text")))
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(CustomField.objects.exists())
        self.as_(self.member("maker", {"view": everything, "change": everything,
                                       "add": ["customfield"]}))
        r = self.call(self.fake(), "put", "setup/", self.columns(
            self.new("u_owner", "owner", "text")))
        self.assertEqual(r.status_code, 200, r.content)

    def test_preview_carries_values_and_writes_nothing(self):
        env = CustomField.objects.create(
            tenant=self.tenant, key="environment", label="Environment", type="select",
            choices=["Test"], applies_to=["device"])
        self.device("sw-2", custom_fields={"ports": 24})
        fake = self.fake(gear(1, "sw-1"), gear(2, "sw-2"), gear(3, "sw-3", u_env="Staging"))
        body = self.columns(
            self.new("u_ports", "ports", "integer", rule="servicenow"),
            self.new("u_warranty", "warranty", "date"),
            {"column": "u_env", "custom_field": str(env.pk), "choices": ["Production"]})
        with CaptureQueriesContext(db) as ctx:
            r = self.call(fake, "post", "preview/", body)
        self.assertEqual(r.status_code, 200, r.content)
        wrote = [q["sql"] for q in ctx if q["sql"].split()[0] in ("INSERT", "UPDATE", "DELETE")]
        self.assertEqual(wrote, [])
        data = r.json()
        plan = {p["key"]: p for p in data["custom_fields"]}
        self.assertEqual((plan["ports"]["action"], plan["environment"]["action"]),
                         ("create", "extend"))
        self.assertEqual(plan["environment"]["choices"], ["Production"])
        rows = {x["sys_id"]: x for x in data["rows"]}
        self.assertEqual(rows[sid(1)]["custom"], [
            {"label": "Ports", "value": "48"}, {"label": "Warranty", "value": "2027-03-31"},
            {"label": "Environment", "value": "Production"}])
        self.assertIn("Ports", rows[sid(2)]["fields"])
        self.assertIn("Environment: Staging is no choice yet", rows[sid(3)]["notes"])
        self.assertEqual(data["new_choices"], {"Environment": ["Staging"]})
        self.assertFalse(CustomField.objects.exclude(pk=env.pk).exists())


class FieldSyncTests(imported.Base):
    def setUp(self):
        super().setUp()
        self.ports = self.field("u_ports", "ports", "integer")
        self.env = self.field("u_env", "environment", "select", choices=["Production"])
        self.flag = self.field("u_flag", "managed", "boolean")

    def field(self, column, key, kind, rule="danbyte", **kw):
        cf = CustomField.objects.create(tenant=self.tenant, key=key, label=key.title(),
                                        type=kind, applies_to=["device"], **kw)
        ServiceNowColumnMap.objects.create(tenant=self.tenant, connection=self.conn,
                                           column=column, custom_field=cf, rule=rule)
        return cf

    def test_a_new_device_gets_typed_values(self):
        self.run_sync(gear(1, "sw-1", u_flag="true"))
        read = next(s for s in self.sent.sent if s.path.endswith(NETGEAR))
        self.assertIn("u_ports", read.params["sysparm_fields"])
        self.accept()
        d = Device.objects.get()
        self.assertEqual(d.custom_fields,
                         {"ports": 48, "environment": "Production", "managed": True})

    def test_blank_fills_a_difference_follows_the_rule(self):
        d = self.device("sw-1", custom_fields={"ports": 24, "other": "x"})
        self.linked(1, d)
        self.run_sync(gear(1, "sw-1"))
        c = self.change()
        self.assertEqual([(e["label"], e["mode"]) for e in c.detail["entries"]],
                         [("Environment", "fill")])
        self.accept()
        d.refresh_from_db()
        self.assertEqual(d.custom_fields, {"ports": 24, "other": "x", "environment": "Production"})
        ServiceNowColumnMap.objects.filter(column="u_ports").update(rule="servicenow")
        self.run_sync(gear(1, "sw-1"))
        self.accept()
        d.refresh_from_db()
        self.assertEqual(d.custom_fields["ports"], 48)
        self.run_sync(gear(1, "sw-1"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_merge_asks_and_the_choice_is_kept(self):
        ServiceNowColumnMap.objects.filter(column="u_ports").update(rule="merge")
        d = self.device("sw-1", custom_fields={"ports": 24, "environment": "Production"})
        self.linked(1, d)
        self.run_sync(gear(1, "sw-1"))
        c = self.change()
        self.assertTrue(c.needs_choice)
        self.accept(choices={"cf:ports": "danbyte"}, shown=None)
        d.refresh_from_db()
        self.assertEqual(d.custom_fields["ports"], 24)
        self.run_sync(gear(1, "sw-1"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_a_value_that_is_no_choice_is_noted_and_remembered(self):
        self.run_sync(gear(1, "sw-1", u_env=both("stage", "Staging")))
        c = self.change()
        self.assertNotIn("cf:environment", c.detail["values"])
        self.assertIn("Environment: Staging is no choice yet", c.detail["notes"])
        self.assertEqual(ServiceNowColumnMap.objects.get(column="u_env").new_choices, ["Staging"])

    def test_a_field_changed_meanwhile_refuses_the_accept(self):
        self.run_sync(gear(1, "sw-1"))
        CustomField.objects.filter(pk=self.ports.pk).update(applies_to=["site"])
        from .servicenow_apply import Refused

        with self.assertRaises(Refused):
            self.accept()
        self.assertFalse(Device.objects.exists())


class TagColumnTests(imported.Base):
    """A column into tags: one tag per record, found by name or made, and
    only the tag a column put there is ever swapped."""

    member = imported.ImportApiTests.member

    def setUp(self):
        super().setUp()
        ServiceNowColumnMap.objects.create(
            tenant=self.tenant, connection=self.conn, column="u_env", label="Environment",
            rule="servicenow", tag_prefix="Env: ")

    def tags(self, device):
        return sorted(device.tags.values_list("name", flat=True))

    def test_a_new_device_gets_a_new_tag(self):
        self.run_sync(gear(1, "sw-1"))
        c = self.change()
        self.assertEqual(c.detail["values"]["tag:u_env"]["value"], "Env: Production")
        self.assertTrue(c.detail["values"]["tag:u_env"]["new"])
        self.assertEqual(self.accept(), "sw-1 added.")
        d = Device.objects.get()
        tag = Tag.objects.get(tenant=self.tenant)
        self.assertEqual((tag.name, tag.slug, tag.color), ("Env: Production", "env-production", ""))
        self.assertEqual(self.tags(d), ["Env: Production"])
        self.assertEqual(ServiceNowLink.objects.get().tags, {"u_env": "Env: Production"})
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(tag.pk), cause="ServiceNow sync").exists())

    def test_an_existing_tag_is_found_case_ignored(self):
        mine = Tag.objects.create(tenant=self.tenant, name="ENV: production", color="#10b981")
        d = self.device("sw-1")
        self.linked(1, d)
        self.run_sync(gear(1, "sw-1"))
        entry = self.change().detail["entries"][0]
        self.assertEqual((entry["field"], entry["mode"], entry["label"]),
                         ("tag:u_env", "fill", "Environment tag"))
        self.assertEqual(entry["servicenow"]["color"], "#10b981")
        self.accept()
        self.assertEqual(list(d.tags.all()), [mine])
        self.assertEqual(Tag.objects.count(), 1)
        self.run_sync(gear(1, "sw-1"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_blank_and_dash_are_no_tag(self):
        for value in ("", "-"):
            with self.subTest(value=value):
                ServiceNowChange.objects.all().delete()
                self.run_sync(gear(1, "sw-1", u_env=both(value, value)))
                self.assertNotIn("tag:u_env", self.change().detail["values"])

    def test_a_changed_value_swaps_only_the_columns_tag(self):
        d = self.device("sw-1")
        self.linked(1, d)
        self.run_sync(gear(1, "sw-1"))
        self.accept()
        d.tags.add(Tag.objects.create(tenant=self.tenant, name="Core"))
        self.run_sync(gear(1, "sw-1", u_env=both("test", "Test")))
        entry = self.change().detail["entries"][0]
        self.assertEqual((entry["mode"], entry["danbyte"]["value"], entry["servicenow"]["value"]),
                         ("set", "Env: Production", "Env: Test"))
        self.accept()
        self.assertEqual(self.tags(d), ["Core", "Env: Test"])
        self.assertEqual(ServiceNowLink.objects.get().tags, {"u_env": "Env: Test"})
        # The old tag stays in the tenant; only the device lost it.
        self.assertTrue(Tag.objects.filter(name="Env: Production").exists())

    def test_a_tag_added_by_hand_is_never_removed(self):
        d = self.device("sw-1")
        d.tags.add(Tag.objects.create(tenant=self.tenant, name="Env: Production"))
        self.linked(1, d)
        # On the device already by hand: nothing to do, and it is not the column's.
        self.run_sync(gear(1, "sw-1"))
        self.assertFalse(ServiceNowChange.objects.exists())
        self.run_sync(gear(1, "sw-1", u_env=both("test", "Test")))
        self.assertEqual(self.change().detail["entries"][0]["mode"], "fill")
        self.accept()
        self.assertEqual(self.tags(d), ["Env: Production", "Env: Test"])
        self.run_sync(gear(1, "sw-1", u_env=both("lab", "Lab")))
        self.accept()
        self.assertEqual(self.tags(d), ["Env: Lab", "Env: Production"])

    def test_without_the_right_to_add_tags_the_tag_is_skipped(self):
        d = self.device("sw-1")
        self.linked(1, d)
        types = ["servicenowchange", "device", "tag"]
        user = self.member("editor", {"view": types, "change": types})
        self.run_sync(gear(1, "sw-1"))
        done = self.accept(user=user)
        self.assertIn("Tag Env: Production skipped: you may not add tags.", done)
        self.assertEqual(self.tags(d), [])
        self.assertFalse(Tag.objects.exists())
        self.assertEqual(ServiceNowLink.objects.get().tags, {})
        # An existing tag needs no such right.
        Tag.objects.create(tenant=self.tenant, name="Env: Production")
        self.run_sync(gear(1, "sw-1"))
        self.accept(user=user)
        self.assertEqual(self.tags(d), ["Env: Production"])

    def test_a_site_limited_person_makes_no_tenant_wide_tag(self):
        # Under site separation tags belong to a site or the whole tenant.
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        d = self.device("sw-1")
        self.linked(1, d)
        types = ["servicenowchange", "device", "tag"]
        user = self.member("local", {"view": types, "change": types, "add": ["tag"]},
                           sites=[self.site])
        self.run_sync(gear(1, "sw-1"))
        self.assertIn("outside your permission scope", self.accept(user=user))
        self.assertFalse(Tag.objects.exists())
        self.assertEqual(self.tags(d), [])

    def test_another_tenants_tag_is_never_used(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        theirs = Tag.objects.create(tenant=other, name="Env: Production")
        elsewhere = Site.objects.create(tenant=self.tenant, name="Aarhus")
        Tag.objects.create(tenant=self.tenant, name="Env: Test", owning_site=elsewhere)
        self.run_sync(gear(1, "sw-1"), gear(2, "sw-2", u_env=both("test", "Test")))
        self.assertTrue(self.change().detail["values"]["tag:u_env"]["new"])
        self.accept()
        d = Device.objects.get()
        mine = d.tags.get()
        self.assertEqual((mine.tenant, mine.name), (self.tenant, "Env: Production"))
        self.assertNotEqual(mine.pk, theirs.pk)
        self.assertFalse(theirs.tagged_items.exists())
        # Another site's local tag is not put on this site's device.
        self.assertIn("belongs to another site", self.accept(2))
        self.assertEqual(self.tags(Device.objects.get(name="sw-2")), [])

    def test_two_columns_into_tags(self):
        ServiceNowColumnMap.objects.create(
            tenant=self.tenant, connection=self.conn, column="u_owner", label="Owner",
            rule="servicenow")
        self.run_sync(gear(1, "sw-1"))
        self.accept()
        self.assertEqual(self.tags(Device.objects.get()), ["Env: Production", "Network"])
        self.assertEqual(ServiceNowLink.objects.get().tags,
                         {"u_env": "Env: Production", "u_owner": "Network"})


class TagSetupApiTests(APITestCase):
    setUp = imported.ImportApiTests.setUp
    _api = imported.ImportApiTests
    as_, member, call, draft = _api.as_, _api.member, _api.call, _api.draft
    device, fake = imported.Base.device, imported.Base.fake

    def test_save_and_preview_a_tag_column(self):
        Tag.objects.create(tenant=self.tenant, name="env: production", color="#10b981")
        body = self.draft(columns=[
            {"column": "u_env", "label": "Environment", "tag": True, "prefix": "Env: "},
            {"column": "u_owner", "label": "Owner", "tag": True}])
        fake = self.fake(gear(1, "sw-1"), gear(2, "sw-2"),
                         gear(3, "sw-3", u_env=both("test", "Test")))
        with CaptureQueriesContext(db) as ctx:
            r = self.call(fake, "post", "preview/", body)
        self.assertEqual(r.status_code, 200, r.content)
        wrote = [q["sql"] for q in ctx if q["sql"].split()[0] in ("INSERT", "UPDATE", "DELETE")]
        self.assertEqual(wrote, [])
        data = r.json()
        plan = {p["column"]: p for p in data["custom_fields"]}
        self.assertEqual((plan["u_env"]["action"], plan["u_env"]["label"]),
                         ("tag", "Environment tag"))
        self.assertEqual(
            [(t["name"], t["count"], t["new"]) for t in plan["u_env"]["tags"]],
            [("env: production", 2, False), ("Env: Test", 1, True)])
        self.assertEqual(plan["u_owner"]["tags"][0]["count"], 3)
        self.assertTrue(data["may_add_tags"])
        rows = {x["sys_id"]: x for x in data["rows"]}
        self.assertIn({"label": "Environment tag", "value": "Env: Test"}, rows[sid(3)]["custom"])
        self.assertFalse(Tag.objects.filter(name="Env: Test").exists())

        r = self.call(self.fake(), "put", "setup/", body)
        self.assertEqual(r.status_code, 200, r.content)
        m = ServiceNowColumnMap.objects.get(column="u_env")
        self.assertEqual((m.custom_field, m.tag_prefix, m.rule), (None, "Env: ", "servicenow"))
        got = {c["column"]: c for c in self.client.get(self.base + "setup/").json()["columns"]}
        self.assertEqual((got["u_env"]["tag"], got["u_env"]["prefix"],
                          got["u_env"]["custom_field"]), (True, "Env: ", None))
        self.assertFalse(CustomField.objects.exists())

    def test_a_tag_column_takes_no_field(self):
        cf = CustomField.objects.create(tenant=self.tenant, key="env", label="Env", type="text")
        for item in ({"column": "u_env", "tag": True, "custom_field": str(cf.pk)},
                     {"column": "u_env", "tag": True, "prefix": "x" * 41}):
            with self.subTest(item=item):
                r = self.call(self.fake(), "put", "setup/", self.draft(columns=[item]))
                self.assertEqual(r.status_code, 400, r.content)
