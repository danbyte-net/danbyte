"""A configuration rule's own fields: who may write them, what is refused, and that nobody
is offered the check before it works (#464)."""
from __future__ import annotations

from unittest import mock

from auth_api.models import ObjectPermission
from core.models import Tenant

from . import drafts, packs
from .engine import config_not_known_for, evaluate, evaluate_for_object, preview_rule
from .models import CONFIG_FIELDS, ComplianceRule
from .tests_overview import SUMMARY, _Base

RULES = "/api/compliance-rules/"
OFFERED = mock.patch("compliance.models.NOT_OFFERED", frozenset())
SECRET = "Zq8-example"


class _ConfigBase(_Base):
    def setUp(self):
        super().setUp()
        self.rule = ComplianceRule.objects.create(
            tenant=self.tenant, name="NTP", object_types=["device"], check_type="config",
            config_has="ntp server 192.0.2.1")

    def writer(self, name="writer", types=("device", "virtualmachine"), sites=(), **kw):
        """Somebody who may write rules, and read the configurations of ``types``."""
        user = self.login_as(name, ["compliancerule", "device", "virtualmachine"],
                             ["view", "add", "change"])
        if types:
            perm = ObjectPermission.objects.create(
                name=f"{name}-config", object_types=list(types), actions=["view_config"], **kw)
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            perm.sites.set(sites)
        return user

    def body(self, **kw):
        return {"name": "Access ports", "object_types": ["device"], "check_type": "config",
                "config_has": "spanning-tree portfast", **kw}

    def post(self, **kw):
        return self.client.post(RULES, self.body(**kw), format="json")

    def patch(self, **kw):
        return self.client.patch(f"{RULES}{self.rule.id}/", kw, format="json")


class NotOfferedTests(_ConfigBase):
    def test_nobody_can_choose_it(self):
        self.writer()
        r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertIn("check_type", r.json())
        options = self.client.options(RULES).json()["actions"]["POST"]
        self.assertNotIn("config", [c["value"] for c in options["check_type"]["choices"]])
        self.assertIn({"value": "single_point", "display_name": "Single point of failure"},
                      options["check_type"]["choices"])
        for shown in (options, self.client.get(f"{RULES}{self.serial.id}/").json()):
            self.assertFalse(set(CONFIG_FIELDS) & set(shown))
        self.assertFalse(set(CONFIG_FIELDS) & set(drafts.keys_of(drafts.COMPLIANCE)))
        with OFFERED:
            self.assertTrue(set(CONFIG_FIELDS) <= set(drafts.keys_of(drafts.COMPLIANCE)))

    def test_one_that_is_there_all_the_same_never_passes(self):
        """Nothing was read: both devices are unknown."""
        row = evaluate(self.tenant, rules=[self.rule])["rules"][0]
        self.assertEqual((row["violations"], row["unknown"]), (0, 2))
        self.assertNotIn(self.rule, evaluate_for_object(self.tenant, "device", self.sw1))
        self.assertEqual(config_not_known_for(self.tenant, "device", self.sw1),
                         [(self.rule, "Waiting to be checked")])
        shown = preview_rule(self.tenant, self.rule, lambda _t, qs: qs)["by_type"]["device"]
        self.assertEqual((shown["failing"], shown["unknown"]), (0, 2))
        before = self.client.get(SUMMARY).json()["totals"]
        self.rule.delete()
        after = self.client.get(SUMMARY).json()["totals"]
        self.assertEqual(before["unknown"], after["unknown"] + 1)
        self.assertEqual(before["passing"], after["passing"])


@OFFERED
class SaveTests(_ConfigBase):
    def refused(self, field, **kw):
        r = self.post(**kw)
        self.assertEqual(r.status_code, 400, r.json())
        self.assertEqual(list(r.json()), [field])
        self.assertNotIn(SECRET, r.content.decode())
        return str(r.json()[field])

    def setUp(self):
        super().setUp()
        self.writer()

    def test_saved_as_written(self):
        lines = "  line vty 0 4\n    transport input ssh\n"
        r = self.post(config_has=lines, config_has_not="ip http server",
                      object_types=["device", "virtualmachine"])
        self.assertEqual(r.status_code, 201, r.json())
        rule = ComplianceRule.objects.get(pk=r.json()["id"])
        self.assertEqual((rule.config_has, rule.config_has_not), (lines, "ip http server"))
        self.assertEqual(r.json()["config_has"], lines)
        self.assertIs(r.json()["config_regex"], False)

    def test_what_is_refused(self):
        self.refused("config_has", config_has=" \n! x")
        self.refused("object_types", object_types=["device", "prefix"])
        self.refused("config_block_if", config_block_if="switchport mode access")
        self.refused("config_has", config_has="interface *\n mtu 9000")
        self.refused("config_has", config_has="(a", config_regex=True)
        self.refused("blocks", blocks=True)
        self.refused("config_has", config_has="x\n" * 201)

    def test_a_secret_is_refused_without_repeating_it(self):
        for field in ("config_has", "config_has_not", "config_block"):
            said = self.refused(field, **{field: f"snmp-server community {SECRET} RO"})
            self.assertIn("password or key", said)
        r = self.post(config_has="", config_has_not="snmp-server community public*")
        self.assertEqual(r.status_code, 201, r.json())

    def test_another_check_keeps_none_of_it(self):
        r = self.client.post(RULES, self.body(check_type="required", field="serial_number",
                                              config_block="interface *"), format="json")
        self.assertEqual(r.status_code, 201, r.json())
        self.assertEqual((r.json()["config_has"], r.json()["config_block"]), ("", ""))
        r = self.patch(check_type="required", field="serial_number")
        self.assertEqual((r.status_code, r.json()["config_has"]), (200, ""))

    def test_a_tag_for_passing(self):
        from core.models import Tag

        tag = Tag.objects.create(tenant=self.tenant, name="ok", slug="ok")
        r = self.post(pass_tag_ids=[tag.pk])
        self.assertNotIn("This check also passes hosts", r.content.decode())

    def test_a_draft(self):
        def draft(**kw):
            return self.client.post(f"{RULES}draft/", {"rule": self.body(**kw)}, format="json")

        good = draft().json()
        self.assertEqual((good["ok"], good["body"]["config_has"]), (True, "spanning-tree portfast"))
        self.assertTrue(good["preview"]["not_checked"])
        bad = draft(config_has=f"enable secret {SECRET}").json()
        self.assertEqual((bad["ok"], bad["problems"][0]["path"]), (False, "config_has"))


@OFFERED
class RightsTests(_ConfigBase):
    def test_view_config_on_everything_is_needed(self):
        for n, (kw, status) in enumerate((
            ({}, 201), ({"types": ()}, 400), ({"types": ("virtualmachine",)}, 400),
            ({"sites": [self.ams]}, 400), ({"sites": [self.ams, self.lon]}, 400),
            ({"constraints": [{"name__startswith": "sw"}]}, 400),
        )):
            with self.subTest(kw):
                self.writer(f"w{n}", **kw)
                self.assertEqual(self.post().status_code, status)
                preview = self.client.post(f"{RULES}preview/", self.body(), format="json")
                self.assertEqual(preview.status_code, 200 if status == 201 else 400)
                draft = self.client.post(f"{RULES}draft/", {"rule": self.body()}, format="json")
                self.assertEqual(draft.json()["ok"], status == 201)

    def test_the_form_knows_before(self):
        def needs(types):
            return self.client.get(
                f"/api/compliance/fields/?object_types={types}").json()["config_needs"]

        self.writer("one", ["device"])
        self.assertEqual(needs("device"), "")
        self.assertIn("virtual machines", needs("device,virtualmachine"))
        self.writer("two", ["device"], sites=[self.sw1.site])
        self.assertEqual(needs("device"),
                         "You need view config on all devices to write this check.")

    def test_machines_need_their_own(self):
        self.writer(types=("device",))
        self.assertEqual(self.post().status_code, 201)
        r = self.post(object_types=["device", "virtualmachine"])
        self.assertEqual(r.status_code, 400)
        self.assertIn("virtual machines", str(r.json()["check_type"]))

    def test_in_another_tenant_it_does_not_count(self):
        other = Tenant.objects.create(org=self.tenant.org, name="T2", slug="t2")
        self.writer()
        ObjectPermission.objects.get(name="writer-config").tenants.set([other])
        self.assertEqual(self.post().status_code, 400)

    def test_words_need_only_change(self):
        self.writer(sites=[self.ams])
        for kw in ({"name": "NTP servers"}, {"severity": "critical"}, {"enabled": False},
                   {"remediation": "Set both."}, {"config_has": "ntp server 192.0.2.1"},
                   {"object_types": ["device"], "scope": None}):
            with self.subTest(kw):
                r = self.patch(**kw)
                self.assertEqual(r.status_code, 200, r.json())

    def test_what_is_tried_and_on_what_needs_it(self):
        self.writer(sites=[self.ams])
        scope = {"kind": "cmp", "field": "name", "cmp": "=", "value": "sw1"}
        for kw in ({"config_has": "ntp server 192.0.2.2"}, {"config_has_not": "x"},
                   {"config_block": "y"}, {"config_regex": True}, {"scope": scope},
                   {"object_types": ["virtualmachine"]},
                   {"check_type": "required", "field": "name"}):
            with self.subTest(kw):
                self.assertEqual(self.patch(**kw).status_code, 400)
        self.rule.refresh_from_db()
        self.assertEqual((self.rule.config_has, self.rule.check_type, self.rule.scope),
                         ("ntp server 192.0.2.1", "config", None))
        r = self.client.patch(f"{RULES}{self.serial.id}/", {
            "check_type": "config", "config_has": "x"}, format="json")
        self.assertEqual(r.status_code, 400)


class PackTests(_ConfigBase):
    def test_a_copy_from_before_is_not_edited(self):
        values = {"check_type": "required", "condition": None, "field": "serial_number"}
        self.serial.pack_state = {"values": values}
        self.assertEqual(packs.edited_units(self.serial), [])
        self.serial.config_has = "x"
        self.assertEqual(packs.edited_units(self.serial), ["Check"])

    def test_every_field_is_in_a_pack(self):
        self.assertTrue(set(CONFIG_FIELDS) <= set(packs._PARAMS))
