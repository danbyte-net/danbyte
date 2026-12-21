"""The blueprint tools: the guide follows the schema, the check runs as the
person, and saving a blueprint goes through its viewset's permissions."""
from __future__ import annotations

import json

from django.contrib.auth import get_user_model

from api.models import Site
from assistant.loop import MAX_TOOL_CHARS, _shorten
from auth_api.models import ApiToken, UserProfile, hash_api_key
from blueprints import schema
from blueprints.examples import EXAMPLES
from blueprints.models import Blueprint
from integrations.models import IntegrationSettings

from .tests_mcp import _Base


def _saved(tenant, slug, body, **kw):
    found = schema.analyse(body)
    return Blueprint.objects.create(tenant=tenant, name=slug, slug=slug, body=body,
                                    parameters=found["parameters"],
                                    summary=found["summary"], **kw)


class BlueprintGuideTests(_Base):
    def test_facts_come_from_the_schema(self):
        guide = self.tool("blueprint_guide")
        self.assertEqual(set(guide["kinds"]), set(schema.KINDS))
        for kind, fields in schema.KINDS.items():
            self.assertEqual(guide["kinds"][kind]["fields"], fields)
            self.assertEqual(guide["kinds"][kind]["required"], list(schema.REQUIRED[kind]))
        self.assertEqual(guide["include"]["keys"], list(schema.INCLUDE_KEYS))
        self.assertEqual(guide["include"]["max_depth"], schema.MAX_DEPTH)
        self.assertEqual(guide["limits"]["objects"], schema.MAX_OBJECTS)
        self.assertEqual(guide["limits"]["expansion"], schema.MAX_EXPANSION)
        self.assertEqual(set(guide["parameters"]["type_keys"]), set(schema.PARAM_TYPES))
        self.assertEqual(guide["parameters"]["object_kinds"], list(schema.OBJECT_TYPES))
        self.assertEqual([e["body"] for e in guide["examples"]], [e[3] for e in EXAMPLES])

    def test_fits_one_tool_result(self):
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)
        guide = self.tool("blueprint_guide")
        self.assertLessEqual(len(json.dumps(guide, default=str)), MAX_TOOL_CHARS)
        self.assertNotIn("truncated to fit", _shorten(guide))

    def test_every_example_passes_the_check(self):
        # The include example names the first one by its slug.
        _saved(self.tenant, EXAMPLES[0][1], EXAMPLES[0][3])
        for title, _slug, _shows, body in EXAMPLES:
            found = self.tool("blueprint_check", {"body": body})
            self.assertTrue(found["ok"], (title, found))
            self.assertTrue(found["makes"], title)

    def test_you_may_follows_permission_and_writes(self):
        self.assertIn("paste", self.tool("blueprint_guide")["you_may"])
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)
        self.assertIn('create(type="blueprint"', self.tool("blueprint_guide")["you_may"])
        _perm, key = self._viewer()
        self.assertIn("paste", self.tool("blueprint_guide", key=key)["you_may"])

    def _viewer(self):
        """A second member who may only view blueprints."""
        user = get_user_model().objects.create_user("viewer", "v@e.com", "x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = self.grant(["view"], ["blueprint"], user=user)
        self.grant(["view"], ["site"], user=user)
        key = "dbt_" + "b" * 48
        ApiToken.objects.create(user=user, tenant=self.tenant, name="viewer",
                                key_hash=hash_api_key(key), prefix=key[:11], scope="full")
        return perm, key


class BlueprintCheckTests(_Base):
    def test_reports_errors_per_entry(self):
        found = self.tool("blueprint_check", {"body": (
            "parameters:\n  n: {type: integer, default: 2}\n"
            "objects:\n  - rack: {name: R1, colour: red}\n"
            "  - device: {name: D1}\n")})
        self.assertFalse(found["ok"])
        wheres = [e["where"] for e in found["errors"]]
        self.assertTrue(any(w.startswith("objects[1]") for w in wheres), wheres)
        self.assertTrue(any(w.startswith("objects[2]") for w in wheres), wheres)
        self.assertEqual(found["errors"][0]["line"], 4)
        self.assertIn("colour", found["errors"][0]["message"])

    def test_another_tenants_include_is_not_found(self):
        _saved(self.other_tenant, "secret-closet", "objects:\n  - rack: {name: X}\n")
        found = self.tool("blueprint_check", {"body": (
            "objects:\n  - include: {blueprint: secret-closet, as: c}\n")})
        self.assertFalse(found["ok"])
        self.assertIn("No blueprint secret-closet", found["errors"][0]["message"])
        # The same slug in this tenant is found.
        _saved(self.tenant, "secret-closet", "objects:\n  - rack: {name: X}\n")
        found = self.tool("blueprint_check", {"body": (
            "objects:\n  - include: {blueprint: secret-closet, as: c}\n")})
        self.assertTrue(found["ok"], found)

    def test_an_include_the_person_may_not_view_is_not_found(self):
        _saved(self.tenant, "closet", "objects:\n  - rack: {name: X}\n")
        perm, key = BlueprintGuideTests._viewer(self)
        # View on blueprints, but not on this one.
        perm.constraints = {"slug": "something-else"}
        perm.save(update_fields=["constraints"])
        found = self.tool("blueprint_check", {"body": (
            "objects:\n  - include: {blueprint: closet, as: c}\n")}, key=key)
        self.assertFalse(found["ok"])
        self.assertIn("No blueprint closet", found["errors"][0]["message"])

    def test_site_scope_holds_includes_to_that_site(self):
        _saved(self.tenant, "hq-only", "objects:\n  - rack: {name: X}\n",
               owning_site=self.other_site)
        body = "objects:\n  - include: {blueprint: hq-only, as: c}\n"
        self.assertTrue(self.tool("blueprint_check", {"body": body})["ok"])
        at_hq = self.tool("blueprint_check", {"body": body, "site": "HQ"})
        self.assertTrue(at_hq["ok"], at_hq)
        at_aarhus = self.tool("blueprint_check", {"body": body, "site": "Aarhus"})
        self.assertFalse(at_aarhus["ok"])
        self.assertIn("local to HQ", at_aarhus["errors"][0]["message"])

    def test_another_tenants_site_is_refused(self):
        foreign = Site.objects.create(tenant=self.other_tenant, name="Elsewhere")
        found = self.tool("blueprint_check", {
            "body": "objects:\n  - rack: {name: X}\n", "site": str(foreign.pk)})
        self.assertIn("error", found)
        self.assertNotIn("Elsewhere", found["error"])

    def test_check_is_read_only(self):
        before = Blueprint.objects.count()
        self.tool("blueprint_check", {"body": EXAMPLES[1][3]})
        self.assertEqual(Blueprint.objects.count(), before)


class BlueprintCreateTests(_Base):
    def setUp(self):
        super().setUp()
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)

    def test_create_with_permission(self):
        made = self.tool("create", {"type": "blueprint", "payload": {
            "name": "Wiring closet", "body": EXAMPLES[0][3]}})
        self.assertTrue(made["created"], made)
        bp = Blueprint.objects.get(pk=made["object"]["id"])
        self.assertEqual(bp.tenant, self.tenant)
        self.assertEqual(bp.slug, "wiring-closet")
        self.assertEqual(made["object"]["url"], f"/blueprints/{bp.pk}")
        self.assertEqual(len(bp.parameters), 4)

    def test_create_runs_the_check(self):
        refused = self.tool("create", {"type": "blueprint", "payload": {
            "name": "Broken", "body": "objects:\n  - rack: {colour: red}\n"}})
        self.assertIn("error", refused)
        self.assertFalse(Blueprint.objects.filter(name="Broken").exists())

    def test_create_refused_without_add(self):
        _perm, key = BlueprintGuideTests._viewer(self)
        refused = self.tool("create", {"type": "blueprint", "payload": {
            "name": "Wiring closet", "body": EXAMPLES[0][3]}}, key=key)
        self.assertIn("error", refused)
        self.assertFalse(Blueprint.objects.exists())

    def test_update_through_the_viewset(self):
        bp = _saved(self.tenant, "closet", EXAMPLES[0][3])
        changed = self.tool("update", {"type": "blueprint", "id": str(bp.pk),
                                       "payload": {"description": "Per floor"}})
        self.assertEqual(changed["object"]["description"], "Per floor")
