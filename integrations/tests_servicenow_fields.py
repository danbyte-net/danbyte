"""ServiceNow columns as device custom fields. Every read goes to the scripted
instance of ``tests_servicenow``; no test talks to ServiceNow."""
from __future__ import annotations

from django.db import connection as db
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import Device
from audit.models import ChangeLogEntry
from customization.models import CustomField

# The module, not its classes: a test case imported by name would run here too.
from . import tests_servicenow_import as imported
from .models import ServiceNowChange, ServiceNowColumnMap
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
        from core.models import Tenant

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
