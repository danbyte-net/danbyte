"""A tag that gives access is never one a rule sets, and the other way round (#616)."""
from __future__ import annotations

import ast
import re
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import ConfigContext, Device
from auth_api.models import ObjectPermission, UserProfile
from auth_api.proof_testing import ProvedClient
from core.models import Organization, Tag, Tenant
from core.tags import merge_tags
from monitoring.models import (
    AlertRule,
    CheckTemplate,
    MonitoringPolicy,
    MonitoringProfile,
    PersonalLogin,
    SharedCredential,
)
from planning.models import ApprovalRule
from prtg.models import PrtgConnection, PrtgPolicy

from . import tag_uses
from .models import AutomaticTag, ComplianceRule, TagRule, TagRuleStep


class Base(APITestCase):
    client_class = ProvedClient

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        cls.other = Tenant.objects.create(org=org, name="B", slug="b")
        cls.su = User.objects.create_superuser("root", password="x")
        cls.auto, cls.door, cls.plain = (
            Tag.objects.create(tenant=cls.tenant, name=n, slug=n.lower())
            for n in ("Auto", "Door", "Plain"))
        cls.rule = TagRule.objects.create(
            tenant=cls.tenant, name="r", object_types=["device"], condition={})
        cls.step = TagRuleStep.objects.create(rule=cls.rule)
        cls.step.tags.add(cls.auto)

    def setUp(self):
        UserProfile.objects.get_or_create(user=self.su)[0].tenants.add(self.tenant)
        self.client.force_login(self.su)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def template(self, name="c", **secret):
        return CheckTemplate.objects.create(
            tenant=self.tenant, name=name, slug=name, kind="ssh" if secret else "icmp",
            secret_params=secret)

    def login(self, *tags):
        row = SharedCredential.objects.create(tenant=self.tenant, name="Windows", kind="ssh_password")
        row.tags.add(*tags)
        return row

    def permission(self, constraints, *tenants):
        row = ObjectPermission.objects.create(
            name="p", object_types=["device"], actions=["view"], constraints=constraints)
        row.tenants.add(*tenants)
        return row

    def policy(self, tag, *templates, profile=None):
        row = MonitoringPolicy.objects.create(
            tenant=self.tenant, scope="global", match_tags=[tag.slug])
        row.templates.add(*templates)
        if profile:
            row.profiles.add(profile)
        return row

    def prtg(self, tag):
        conn, _new = PrtgConnection.objects.get_or_create(
            tenant=self.tenant, name="c", defaults={"url": "https://prtg.example"})
        return PrtgPolicy.objects.create(
            tenant=self.tenant, connection=conn, name="p", match_tags=[tag.slug])

    def personal(self, tag):
        row = PersonalLogin.objects.create(
            owner=self.su, tenant=self.tenant, name="mine", kind="ssh_password", username="x")
        row.default_tags.add(tag)
        return row

    def approval(self, tag):
        return ApprovalRule.objects.create(
            tenant=self.tenant, when="tags", match=[str(tag.pk)], technical=1)

    def doors(self):
        """What makes each door out of a tag."""
        return {
            "shared_login": self.login,
            "personal_login": self.personal,
            "permission": lambda t: self.permission({"tags__slug": t.slug}, self.tenant),
            "approval": self.approval,
            "policy_login": lambda t: self.policy(t, self.template(password="x")),
            "prtg_policy": self.prtg,
        }

    def refused(self, call, *args):
        with self.assertRaises(ValidationError) as caught, transaction.atomic():
            call(*args)
        return " ".join(caught.exception.messages)


class BothWaysTests(Base):
    def test_every_door_is_tested(self):
        self.assertEqual(set(self.doors()), {u.key for u in tag_uses.USES if u.door})

    def test_a_rule_can_not_set_a_tag_that_gives_access(self):
        compliance = ComplianceRule.objects.create(
            tenant=self.tenant, name="c", object_type="device", check_type="expression")
        for key, make in self.doors().items():
            with self.subTest(key), transaction.atomic():
                self.step.tags.add(self.plain)       # nothing uses it yet
                self.step.tags.remove(self.plain)
                make(self.plain)
                self.assertEqual([u["key"] for u in tag_uses.uses_of(self.plain)], [key])
                for call, given in ((self.step.tags.add, self.plain),
                                    (self.step.tags.set, [self.plain]),
                                    (compliance.fail_tags.add, self.plain),
                                    (compliance.pass_tags.add, self.plain)):
                    self.assertIn("Plain can't be set by a rule", self.refused(call, given))
                self.assertIn("Plain", self.refused(self.plain.rule_steps.add, self.step))
                transaction.set_rollback(True)

    def test_a_tag_a_rule_sets_can_not_give_access(self):
        for key, make in self.doors().items():
            with self.subTest(key):
                self.assertIn("Auto is set by a rule", self.refused(make, self.auto))

    def test_the_tag_of_a_rule_that_is_off_or_gone_but_still_there(self):
        TagRule.objects.update(enabled=False)
        self.refused(self.login, self.auto)
        pc = Device.objects.create(tenant=self.tenant, name="pc")
        rule = ComplianceRule.objects.create(
            tenant=self.tenant, name="c", object_type="device", check_type="expression")
        AutomaticTag.objects.create(tenant=self.tenant, tag=self.plain, device=pc,
                                    compliance_rule=rule, added_at=timezone.now())
        self.refused(self.login, self.plain)

    def test_a_policy_becomes_a_door_later(self):
        """By a check, by a profile of checks, or by a login in a check it has."""
        ping, ssh = self.template("ping"), self.template("ssh", password="x")
        profile = MonitoringProfile.objects.create(tenant=self.tenant, name="p", slug="p")
        policy = self.policy(self.auto, ping, profile=profile)   # no login: allowed
        self.assertEqual([u["door"] for u in tag_uses.uses_of(self.auto)], [False])
        self.refused(policy.templates.add, ssh)
        self.refused(ssh.monitoring_policies.add, policy)
        self.refused(profile.templates.add, ssh)
        ping.secret_params = {"password": "x"}
        self.refused(ping.save)
        self.assertEqual(list(policy.templates.all()), [ping])

    def test_a_permission_on_any_path(self):
        for terms in ({"tags": self.auto.pk}, {"tags__in": [self.auto.pk]},
                      {"tags__name__in": ["x", "Auto"]}, {"tags__name__istartswith": "au"},
                      {"device__tags__slug": "auto"}, {"tags__isnull": False},
                      {"tags__nonsense": 1}, {"tagged_items__tag__slug": "auto"},
                      [{"name": "x"}, {"tags__slug": "auto"}]):
            self.refused(self.permission, terms)
        self.permission({"tags__slug": "door"})
        self.permission({"name": "auto", "site__name": "tag"})
        far = self.permission({"tags__slug": "door"}, self.other)
        theirs = Tag.objects.create(tenant=self.other, name="Auto2", slug="auto2")
        TagRuleStep.objects.create(rule=TagRule.objects.create(
            tenant=self.other, name="r", object_types=["device"], condition={})).tags.add(theirs)
        ObjectPermission.objects.filter(pk=far.pk).update(constraints={"tags__slug": "auto"})
        far.refresh_from_db()
        # It reaches this tenant's tag only once it applies to this tenant.
        self.refused(far.tenants.add, self.tenant)

    def test_renaming_a_tag(self):
        self.permission({"tags__slug": "gate"}, self.tenant)
        self.auto.slug = "gate"
        self.refused(self.auto.save)
        self.auto.refresh_from_db()
        self.assertEqual(self.auto.slug, "auto")
        self.auto.color = "#ff0000"
        self.auto.save()

    def test_merging_tags(self):
        self.login(self.door)
        for a, b in ((self.auto, self.door), (self.door, self.auto)):
            self.refused(merge_tags, a, b)
        self.assertEqual(Tag.objects.filter(tenant=self.tenant).count(), 3)

    def test_a_merge_keeps_what_the_tag_picks(self):
        """A shared login for one tag must not become one for every host."""
        login, context = self.login(self.door), ConfigContext.objects.create(
            tenant=self.tenant, name="c", data={})
        context.tags.add(self.door)
        merge_tags(self.door, self.plain)
        self.assertEqual(list(login.tags.all()), [self.plain])
        self.assertEqual(list(context.tags.all()), [self.plain])

    def test_other_uses_are_only_listed(self):
        AlertRule.objects.create(tenant=self.tenant, name="a", match_tag_slugs=["auto"])
        self.policy(self.auto, self.template("ping"))
        self.assertEqual([(u["label"], u["door"]) for u in tag_uses.uses_of(self.auto)],
                         [("a monitoring policy", False), ("an alert rule", False)])


class ApiTests(Base):
    """Refused as a field error, and nothing left behind."""

    def test_a_shared_login(self):
        before = SharedCredential.objects.count()
        body = {"name": "W", "kind": "ssh_password", "username": "u", "password": "p"}
        store = mock.MagicMock()
        with mock.patch("monitoring.secret_store.require_secret_store", return_value=store):
            r = self.client.post("/api/monitoring/shared-credentials/", {
                **body, "tag_ids": [self.auto.pk]}, format="json")
        self.assertEqual((r.status_code, list(r.json())), (400, ["tag_ids"]), r.content)
        self.assertEqual(SharedCredential.objects.count(), before)
        store.put.assert_not_called()

    def test_a_tag_changed_on_a_shared_login(self):
        row = self.login(self.door)
        r = self.client.patch(f"/api/monitoring/shared-credentials/{row.pk}/", {
            "tag_ids": [self.auto.pk], "name": "Other"}, format="json")
        self.assertEqual((r.status_code, list(r.json())), (400, ["tag_ids"]), r.content)
        row.refresh_from_db()
        self.assertEqual((row.name, list(row.tags.all())), ("Windows", [self.door]))

    def test_a_policy(self):
        ssh = self.template("ssh", password="x")
        r = self.client.post("/api/monitoring/policies/", {
            "scope": "global", "match_tags": ["auto"], "templates": [str(ssh.pk)]},
            format="json")
        self.assertEqual((r.status_code, list(r.json()), MonitoringPolicy.objects.count()),
                         (400, ["match_tags"], 0), r.content)

    def test_a_merge(self):
        self.login(self.door)
        r = self.client.post(f"/api/tags/{self.auto.pk}/merge/", {"into": self.door.pk},
                             format="json")
        self.assertEqual((r.status_code, list(r.json())), (400, ["into"]), r.content)


# ─── nothing new reads tags unnoticed ────────────────────────────────────────

#: Fields with "tag" in their name that name no Danbyte tag.
NOT_TAGS = {
    "api.Device.asset_tag", "api.InventoryItem.asset_tag", "api.Module.asset_tag",
    "api.InventoryEntry.asset_tag", "api.PowerFeed.voltage",
    "integrations.VirtualizationSource.vnet_tag_range", "integrations.VirtNetwork.sdn_tag",
    "integrations.ServiceNowColumnMap.tag_prefix", "integrations.ServiceNowLink.tags",
    "prtg.PrtgConnection.send_tags", "prtg.PrtgConnection.tag_site_role",
    "prtg.PrtgDeviceLink.tagged", "prtg.PrtgDeviceLink.sent_tags", "prtg.PrtgSensor.tags",
    "prtg.PrtgSensorDefinition.tags", "prtg.PrtgGroupLink.tag", "prtg.PrtgRetireRule.tags",
    "monitoring.SlaAgreement.min_outage_seconds", "monitoring.SlaTemplate.min_outage_seconds",
    "routing.StaticRoute.tag",
}
#: The assignment itself, and what rules set.
RULES = {"core.TaggedItem.tag", "compliance.TagRuleStep.tags",
         "compliance.ComplianceRule.fail_tags", "compliance.ComplianceRule.pass_tags", "compliance.AutomaticTag.tag"}

#: Every place that reads the tags of an object, and what for. Only the ones under
#: ``DOOR`` decide access, and each of those is a Use in ``compliance.tag_uses``.
DOOR = {
    "monitoring/credentials.py": {
        "CredentialResolver._tag_ids", "as_set", "matching_hosts", "scope_q"},
    "monitoring/policy_scopes.py": {"filters_pass"},
    "monitoring/resolver.py": {"_policy_templates.device_tags", "policy_match.tags"},
    # Loads the tags of a page of hosts for the resolver.
    "monitoring/scheduler.py": {""},
    "monitoring/serializers.py": {"SharedCredentialSerializer.get_scope"},
    "monitoring/terminal_login.py": {"first_here"},
    "planning/approval_rules.py": {"Touched._look"},
    "prtg/provision.py": {"Context.tags", "has_work"},
}
#: Shows, exports, filters, copies or sets them.
OTHER = {
    # Which alerts a channel sends, and which team gets a reported problem.
    "monitoring/channel_filters.py", "oncall/open_work.py", "problems/kinds.py",
    "api/catalog_copies.py", "api/config_context.py", "api/dashboard_views.py",
    "api/edit_version.py", "api/floor_plan_panels.py", "api/forms.py",
    "api/inventory_views.py", "api/io.py", "api/lifecycle_list.py", "api/list_specs.py",
    "api/list_table.py", "api/local_use.py", "api/mac_views.py", "api/model_pack_bays.py",
    "api/port_state.py", "api/rack_move.py", "api/sbom.py", "api/search_index.py",
    "api/serializers.py", "api/site_map_views.py", "api/spec_sheets.py", "api/stock.py",
    "api/topology_enrich.py", "api/topology_views.py", "api/type_copies.py",
    "api/viewsets.py", "api/visible_counts.py", "audit/bulk.py", "blueprints/lookup.py",
    "compliance/api.py", "compliance/auto_tags.py", "compliance/engine.py", "compliance/fields.py",
    "compliance/ready_made_api.py",
    "api/tray_lanes.py", "compliance/tag_rules_api.py", "compliance/tag_uses.py",
    "core/admin.py", "core/apps.py", "core/models.py",
    "core/tags.py", "customization/scopes.py", "deliveries/services.py",
    "integrations/servicenow_apply.py", "integrations/servicenow_custom.py",
    "integrations/servicenow_plan.py", "integrations/virt_sync.py", "monitoring/alerts.py",
    "monitoring/history.py", "monitoring/sla.py", "monitoring/views.py",
    "profiles/engine.py", "profiles/testing.py", "prtg/reader.py", "prtg/writer.py",
}
_READS = {"all", "values", "values_list", "filter", "exists", "exclude", "names", "slugs",
          "first", "count", "get"}
_PATH = re.compile(r"(^|__)(tags|tagged_items)__|__tags$")
HELP = ("reads the tags of an object. If they decide who gets in, which login is used or who "
        "approves, add a Use with door=True to compliance/tag_uses.py and check it both ways. "
        "Then name the place in compliance/tests_tag_uses.py.")


def readers() -> dict[str, set[str]]:
    """``{file: functions that read tags}`` of the whole backend."""
    root = Path(settings.BASE_DIR)
    own = {a.path for a in apps.get_app_configs() if str(a.path).startswith(str(root))
           and ".venv" not in a.path}
    out: dict = {}
    for folder in own:
        for path in Path(folder).rglob("*.py"):
            name = str(path.relative_to(root))
            if "migrations" in path.parts or path.name.startswith(("tests", "test_")) \
                    or "tests" in path.parts:
                continue
            _walk(ast.parse(path.read_text()), "", out.setdefault(name, set()))
    return {k: v for k, v in out.items() if v}


def _walk(node, inside, out):
    for c in ast.iter_child_nodes(node):
        named = isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        at = (f"{inside}.{c.name}" if inside else c.name) if named else inside
        if (isinstance(c, ast.Attribute) and c.attr in _READS
                and isinstance(c.value, ast.Attribute)
                and c.value.attr in ("tags", "default_tags")) \
                or (isinstance(c, ast.Name) and c.id in ("tags_of", "TaggedItem")) \
                or (isinstance(c, ast.keyword) and c.arg and (
                    _PATH.search(c.arg) or c.arg == "default_tags__in")) \
                or (isinstance(c, ast.Constant) and isinstance(c.value, str)
                    and re.fullmatch(r"[a-z_]+", c.value) and _PATH.search(c.value)):
            out.add(at)
        _walk(c, at, out)


class NothingNewTests(SimpleTestCase):
    def test_every_field_with_a_tag_is_known(self):
        known = NOT_TAGS | RULES | {f for u in tag_uses.USES for f in u.covers}
        found = set()
        for model in apps.get_models():
            if model._meta.app_label.startswith("danbyte_example"):
                continue
            for field in model._meta.get_fields():
                if field.auto_created or type(field).__name__ == "TaggableManager":
                    continue
                if field.related_model is Tag if field.is_relation else "tag" in field.name:
                    found.add(f"{model._meta.label}.{field.name}")
        self.assertEqual(sorted(found - known), [], "A new field holds a tag. Add its use to "
                         "compliance/tag_uses.py, or to NOT_TAGS when it is no Danbyte tag.")

    def test_every_place_that_reads_tags_is_known(self):
        found = readers()
        new = sorted(set(found) - set(DOOR) - OTHER)
        self.assertEqual(new, [], f"{new} {HELP}")
        for name, functions in DOOR.items():
            more = sorted(found.get(name, set()) - functions)
            self.assertEqual(more, [], f"{name}: {more} {HELP}")

    def test_the_scan_finds_a_new_one(self):
        out: set = set()
        _walk(ast.parse("def may_open(host):\n"
                        "    return Key.objects.filter(tags__in=host.tags.all())"), "", out)
        self.assertEqual(out, {"may_open"})
