"""Every RBAC object type that belongs to a site is narrowed by site scope.

A registered type with a foreign key to a Site, or to any row that is itself
site-scoped (device, VM, prefix, address, interface, cluster, …), must either
be in ``SITE_PATHS`` or be listed in ``SITE_PATH_EXEMPT`` with its reason.
Before #414 a site-limited grant silently applied tenant-wide to services,
NAT rules, VLAN groups and a dozen more types nobody had added to the map.
"""
import importlib
import uuid
from unittest import mock

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.core.exceptions import FieldError
from django.test import SimpleTestCase, TestCase
from django.urls import get_resolver
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, force_authenticate

from api.models import Site
from auth_api import rbac
from auth_api.drf import _object_type
from auth_api.models import ObjectPermission, UserProfile
from auth_api.object_types import _registry
from auth_api.site_paths import (
    CATALOG_SITE_PATHS,
    GENERIC_LINK_SCOPED,
    GENERIC_LINK_SCOPING,
    SITE_PATH_EXEMPT,
    SITE_PATH_EXEMPT_CATALOGS,
    SITE_PATHS,
    SITE_ROLE_EXCLUDED,
    SITE_ROLE_REFERENCE_EXCLUDED,
    alternatives,
    site_in_q,
    site_null_q,
    site_role_catalog_types,
    site_role_types,
)
from core.models import Organization, Tenant


def _site_links(model, owners):
    """Concrete forward FK / one-to-one fields of ``model`` that point at a
    Site or at a site-scoped type. Catalog locality (``owning_site``) is
    CATALOG_SITE_PATHS's concern, not this map's."""
    out = []
    for f in model._meta.concrete_fields:
        if not (f.is_relation and (f.many_to_one or f.one_to_one)):
            continue
        rel = f.related_model
        if rel is Site and f.name != "owning_site":
            out.append(f.name)
        elif rel is not Site and rel._meta.model_name in owners:
            out.append(f.name)
    return out


class SitePathsRegistryTests(SimpleTestCase):
    def test_every_site_bound_type_is_scoped_or_exempt(self):
        owners = set(SITE_PATHS)
        missing = {}
        for slug, entry in _registry().items():
            if (slug in SITE_PATHS or slug in CATALOG_SITE_PATHS or slug in SITE_PATH_EXEMPT
                    or slug in SITE_PATH_EXEMPT_CATALOGS):
                continue
            links = _site_links(entry["model"], owners)
            if links:
                missing[slug] = links
        self.assertEqual(
            missing, {},
            "These object types link to a site-bound row but site scope ignores "
            "them. Add each to auth_api.site_paths.SITE_PATHS, or to "
            "SITE_PATH_EXEMPT with the reason it is tenant-wide.",
        )

    def test_exemptions_are_real_and_explained(self):
        registry = _registry()
        for slug, reason in {**SITE_PATH_EXEMPT, **SITE_PATH_EXEMPT_CATALOGS}.items():
            with self.subTest(slug=slug):
                self.assertIn(slug, registry)
                self.assertNotIn(slug, SITE_PATHS)
                self.assertTrue(reason.strip())
                # An exemption that no longer links anywhere is stale.
                self.assertTrue(_site_links(registry[slug]["model"], set(SITE_PATHS)))

    def test_every_path_resolves_to_a_site(self):
        registry = _registry()
        for slug, path in SITE_PATHS.items():
            with self.subTest(slug=slug):
                self.assertIn(slug, registry)
                model = registry[slug]["model"]
                try:
                    model._default_manager.filter(site_in_q(path, []))
                    model._default_manager.filter(site_null_q(path))
                except FieldError as exc:  # pragma: no cover - the failure message
                    self.fail(f"{slug}: {path} does not resolve ({exc})")
                for alt in alternatives(path):
                    if alt == "id":
                        self.assertIs(model, Site)
                        continue
                    target = model
                    for part in alt.split("__"):
                        target = target._meta.get_field(part).related_model
                    self.assertIs(target, Site, f"{slug}: {alt}")

    def test_compliance_triage_is_tenant_wide(self):
        """A triage row names its object generically (object_type, object_id):
        no foreign key reaches a site, so it is in no site map and site roles
        do not grant it. The triage endpoint checks each object's own view."""
        registry = _registry()
        self.assertIn("compliancetriage", registry)
        self.assertEqual(_site_links(registry["compliancetriage"]["model"], set(SITE_PATHS)), [])
        for site_map in (SITE_PATHS, CATALOG_SITE_PATHS, SITE_PATH_EXEMPT):
            self.assertNotIn("compliancetriage", site_map)
        self.assertNotIn("compliancetriage", site_role_types())
        self.assertNotIn("compliancetriage", site_role_catalog_types())

    def test_role_exclusions_are_site_paths(self):
        self.assertLessEqual(SITE_ROLE_EXCLUDED, set(SITE_PATHS))
        types = site_role_types()
        self.assertNotIn("site", types)
        self.assertNotIn("sitesettings", types)
        self.assertNotIn("deviceconfigsnapshot", types)
        for slug in ("service", "natrule", "vlangroup", "iprange", "virtualchassis"):
            self.assertIn(slug, types)


def _references(model):
    """Registered types ``model`` points at by FK, one-to-one or M2M."""
    registry = _registry()
    out = {}
    for f in model._meta.get_fields():
        if f.auto_created or not f.is_relation or f.related_model is None:
            continue
        if f.one_to_many:
            continue
        slug = f.related_model._meta.model_name
        if slug in registry:
            out.setdefault(slug, []).append(f.name)
    return out


class SiteRoleCatalogsTests(SimpleTestCase):
    """#425: the site roles read every catalog their types point at."""

    def test_every_reference_is_read_or_excluded(self):
        catalogs = set(site_role_catalog_types())
        known = set(SITE_PATHS) | set(SITE_PATH_EXEMPT) | set(SITE_ROLE_REFERENCE_EXCLUDED)
        missing = {}
        registry = _registry()
        for slug in site_role_types():
            for target, fields in _references(registry[slug]["model"]).items():
                if target not in catalogs and target not in known:
                    missing[f"{slug}.{fields[0]}"] = target
        self.assertEqual(
            missing, {},
            "A site role type points at a type the role neither reads nor "
            "excludes. site_role_catalog_types should derive it; if it is not a "
            "catalog, add it to SITE_ROLE_REFERENCE_EXCLUDED with the reason.",
        )

    def test_catalogs_are_not_site_bound_or_administration(self):
        catalogs = set(site_role_catalog_types())
        self.assertFalse(catalogs & set(SITE_PATHS))
        self.assertFalse(catalogs & set(SITE_PATH_EXEMPT))
        self.assertFalse(catalogs & set(SITE_ROLE_REFERENCE_EXCLUDED))
        for slug in ("user", "group", "objectpermission", "tenant", "exporttemplate"):
            self.assertNotIn(slug, catalogs)

    def test_the_reported_catalogs_are_read(self):
        self.assertLessEqual({
            "devicetype", "devicerole", "platform", "status", "tag", "customfield",
            "customfieldgroup", "vrf", "iprole", "manufacturer", "rackrole",
            "racktype", "cabinettype", "cabinetrole", "zone",
        }, set(site_role_catalog_types()))

    def test_exclusions_are_real_and_explained(self):
        registry = _registry()
        referenced = set()
        for slug in site_role_types():
            referenced |= set(_references(registry[slug]["model"]))
        for slug, reason in SITE_ROLE_REFERENCE_EXCLUDED.items():
            with self.subTest(slug=slug):
                self.assertIn(slug, referenced)
                self.assertTrue(reason.strip())


MIGRATION = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")

CATALOG_MIGRATION = importlib.import_module("auth_api.migrations.0029_site_roles_catalog_view")

# Types that joined the site roles after 0028, each with the migration that
# gives the roles built before it the type.
LATER = importlib.import_module("auth_api.migrations.0030_site_roles_support_coverage")
COOLING = importlib.import_module("auth_api.migrations.0032_site_roles_cooling")
APPLICATIONS = importlib.import_module("auth_api.migrations.0033_site_roles_applications")
COOLING_PARTS = importlib.import_module("auth_api.migrations.0034_site_roles_cooling_components")
FLOWS = importlib.import_module("auth_api.migrations.0035_site_roles_application_flows")
GROUPS = importlib.import_module("auth_api.migrations.0036_site_roles_application_groups")
PRTG = importlib.import_module("auth_api.migrations.0037_site_roles_prtg")
PINS = importlib.import_module("auth_api.migrations.0038_site_roles_prtg_pins")
PRTG_FACTS = importlib.import_module("auth_api.migrations.0039_site_roles_prtg_facts")
PRTG_OVERRIDES = importlib.import_module(
    "auth_api.migrations.0040_site_roles_prtg_overrides"
)
PROFILES = importlib.import_module("auth_api.migrations.0041_site_roles_device_profiles")
REQUIREMENTS = importlib.import_module(
    "auth_api.migrations.0042_site_roles_flow_requirements"
)
ROOMS = importlib.import_module("auth_api.migrations.0043_site_roles_rooms")
STACKS = importlib.import_module("auth_api.migrations.0044_site_roles_floor_plan_stacks")
AREAS = importlib.import_module(
    "auth_api.migrations.0045_site_roles_floor_plan_areas_labels"
)
OUTLINES = importlib.import_module(
    "auth_api.migrations.0046_site_roles_location_types_outlines"
)
PATHS = importlib.import_module(
    "auth_api.migrations.0047_site_roles_floor_plan_cable_paths"
)
AREA_TYPES = importlib.import_module("auth_api.migrations.0048_site_roles_area_types")
ROUTING_ROWS = importlib.import_module("auth_api.migrations.0049_site_roles_routing_rows")
VULN_EXCEPTIONS = importlib.import_module(
    "auth_api.migrations.0052_site_roles_vulnerability_exceptions"
)
DEPENDENCIES = importlib.import_module(
    "auth_api.migrations.0054_site_roles_device_dependencies"
)
MODULE_POWER = importlib.import_module(
    "auth_api.migrations.0055_site_roles_module_power_ports"
)
ACCESSORIES = importlib.import_module(
    "auth_api.migrations.0056_site_roles_accessory_types"
)
PATHWAYS = importlib.import_module(
    "auth_api.migrations.0057_site_roles_rack_pathways"
)
CABLE_WAYS = importlib.import_module(
    "auth_api.migrations.0058_site_roles_cable_ways"
)
MODULE_PANEL_PORTS = importlib.import_module(
    "auth_api.migrations.0059_site_roles_module_front_rear_ports"
)
MODULE_TYPE_LOCALITY = importlib.import_module(
    "auth_api.migrations.0060_site_roles_module_type_locality"
)
DELIVERIES = importlib.import_module("auth_api.migrations.0063_site_roles_deliveries")
LOCAL_CATALOGS = importlib.import_module("auth_api.migrations.0067_site_roles_local_catalogs")
BLUEPRINTS = importlib.import_module("auth_api.migrations.0068_site_roles_blueprints")
STATIONS = importlib.import_module("auth_api.migrations.0069_site_roles_stations")
CABLES = importlib.import_module("auth_api.migrations.0071_site_roles_cables")
PREFIX_ROLES = importlib.import_module("auth_api.migrations.0072_site_roles_prefix_roles")
IO_SYSTEMS = importlib.import_module("auth_api.migrations.0073_site_roles_io_systems")
ONCALL = importlib.import_module("auth_api.migrations.0083_site_roles_oncall_teams")
PROBLEMS = importlib.import_module("auth_api.migrations.0084_site_roles_problem_rules")
CABLE_TYPES = importlib.import_module("auth_api.migrations.0085_site_roles_cable_types")
TRAY_LANES = importlib.import_module("auth_api.migrations.0086_site_roles_tray_lanes")
TRAY_TYPES = importlib.import_module("auth_api.migrations.0087_site_roles_tray_types")
MATERIALS = importlib.import_module("auth_api.migrations.0088_site_roles_building_materials")


class SiteRoleUpgradeTests(TestCase):
    """0028 gives the site roles built before 0.18 what a new one gets."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.site_a = Site.objects.create(tenant=self.tenant, name="A")
        self.site_b = Site.objects.create(tenant=self.tenant, name="B")
        self.user = User.objects.create_user("u", password="x")
        UserProfile.objects.create(user=self.user).tenants.add(self.tenant)

    def _old(self, name, actions, types=None):
        perm = ObjectPermission.objects.create(
            name=name, object_types=sorted(types or MIGRATION.OLD_ROLE_TYPES),
            actions=actions,
        )
        perm.tenants.set([self.tenant])
        perm.sites.set([self.site_a])
        perm.users.set([self.user])
        return perm

    def _run(self):
        MIGRATION.forwards(django_apps, None)

    def test_viewer_gains_site_and_new_types(self):
        perm = self._old("A - site view", ["view"])
        self._run()
        perm.refresh_from_db()
        self.assertIn("site", perm.object_types)
        self.assertIn("service", perm.object_types)
        self.assertNotIn("deviceconfigsnapshot", perm.object_types)
        self.assertTrue(rbac.can_act_on(self.user, self.tenant, "site", "view", self.site_a))
        self.assertFalse(rbac.can_act_on(self.user, self.tenant, "site", "view", self.site_b))

    def test_silo_editor_gains_a_site_record_grant(self):
        perm = self._old("A - site edit", ["view", "add", "change", "delete"])
        self._run()
        perm.refresh_from_db()
        self.assertNotIn("site", perm.object_types)
        self.assertIn("natrule", perm.object_types)
        record = ObjectPermission.objects.get(name="A - site record")
        self.assertEqual((record.object_types, record.actions), (["site"], ["view"]))
        self.assertEqual(list(record.sites.all()), [self.site_a])
        self.assertEqual(list(record.users.all()), [self.user])
        self.assertEqual(list(record.tenants.all()), [self.tenant])
        self.assertTrue(rbac.can_act_on(self.user, self.tenant, "site", "view", self.site_a))
        self.assertFalse(rbac.can_act_on(self.user, self.tenant, "site", "change", self.site_a))

    def test_reading_editor_gets_no_extra_grant(self):
        self._old("A - site edit", ["view", "add", "change", "delete"])
        read_all = ObjectPermission.objects.create(
            name="A - read all", object_types=["*"], actions=["view"]
        )
        read_all.users.set([self.user])
        self._run()
        self.assertFalse(ObjectPermission.objects.filter(name="A - site record").exists())

    def test_second_run_changes_nothing(self):
        view = self._old("A - site view", ["view"])
        self._old("B - site edit", ["view", "add", "change", "delete"])
        self._run()
        view.refresh_from_db()
        before = (sorted(view.object_types), ObjectPermission.objects.count())
        self._run()
        view.refresh_from_db()
        self.assertEqual((sorted(view.object_types), ObjectPermission.objects.count()), before)

    def test_hand_built_grants_are_left_alone(self):
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        unscoped = self._old("X - site view", ["view"])
        unscoped.sites.clear()
        constrained = self._old("Y - site view", ["view"])
        constrained.constraints = {"name__startswith": "a"}
        constrained.save()
        trimmed = self._old("Z - site edit", ["view", "change"])
        self._run()
        for perm in (custom, unscoped, constrained, trimmed):
            before = list(perm.object_types)
            perm.refresh_from_db()
            self.assertEqual(perm.object_types, before, perm.name)
        self.assertFalse(ObjectPermission.objects.filter(name="Z - site record").exists())

    def test_types_removed_earlier_are_not_restored(self):
        perm = self._old(
            "A - site view", ["view"],
            types=sorted(MIGRATION.OLD_ROLE_TYPES - {"devicecredential"}),
        )
        self._run()
        perm.refresh_from_db()
        self.assertNotIn("devicecredential", perm.object_types)

    def test_frozen_lists_match_the_role(self):
        self.assertEqual(
            MIGRATION.OLD_ROLE_TYPES
            | set(MIGRATION.NEW_ROLE_TYPES)
            | set(LATER.NEW_TYPES)
            | set(COOLING.NEW_TYPES)
            | set(APPLICATIONS.NEW_TYPES)
            | set(COOLING_PARTS.NEW_TYPES)
            | set(FLOWS.NEW_TYPES)
            | set(GROUPS.NEW_TYPES)
            | set(PRTG.NEW_TYPES)
            | set(PINS.NEW_TYPES)
            | set(PRTG_FACTS.NEW_TYPES)
            | set(PRTG_OVERRIDES.NEW_TYPES)
            | set(PROFILES.NEW_TYPES)
            | set(ROOMS.NEW_TYPES)
            | set(STACKS.NEW_TYPES)
            | set(AREAS.NEW_TYPES)
            | set(OUTLINES.NEW_TYPES)
            | set(PATHS.NEW_TYPES)
            | set(ROUTING_ROWS.NEW_TYPES)
            | set(VULN_EXCEPTIONS.NEW_TYPES)
            | set(DEPENDENCIES.NEW_TYPES)
            | set(PATHWAYS.NEW_TYPES)
            | set(CABLE_WAYS.NEW_TYPES)
            | set(DELIVERIES.NEW_TYPES)
            | set(BLUEPRINTS.NEW_TYPES)
            | set(STATIONS.NEW_TYPES)
            | set(IO_SYSTEMS.NEW_TYPES)
            | set(TRAY_LANES.NEW_TYPES),
            set(site_role_types()),
        )
        self.assertEqual(
            MIGRATION.CATALOG_TYPES | COOLING_PARTS.CATALOG_TYPES | DEPENDENCIES.CATALOG_TYPES
            | MODULE_TYPE_LOCALITY.CATALOG_TYPES | LOCAL_CATALOGS.CATALOG_TYPES
            | BLUEPRINTS.CATALOG_TYPES | PREFIX_ROLES.CATALOG_TYPES | ONCALL.CATALOG_TYPES
            | PROBLEMS.CATALOG_TYPES | CABLE_TYPES.CATALOG_TYPES | TRAY_TYPES.CATALOG_TYPES,
            set(CATALOG_SITE_PATHS),
        )


class SiteRoleCatalogUpgradeTests(SiteRoleUpgradeTests):
    """0029 gives the site roles built before #425 their catalog view."""

    def _run(self):
        MIGRATION.forwards(django_apps, None)
        CATALOG_MIGRATION.forwards(django_apps, None)

    def test_silo_editor_gains_a_catalog_view_grant(self):
        self._old("A - site edit", ["view", "add", "change", "delete"])
        self._run()
        grant = ObjectPermission.objects.get(name="A - catalog view")
        self.assertEqual(grant.actions, ["view"])
        self.assertEqual(grant.object_types, CATALOG_MIGRATION.ROLE_CATALOGS)
        self.assertEqual(list(grant.sites.all()), [self.site_a])
        self.assertEqual(list(grant.users.all()), [self.user])
        self.assertEqual(list(grant.tenants.all()), [self.tenant])
        self.assertTrue(rbac.has_action(self.user, self.tenant, "devicetype", "view"))
        self.assertFalse(rbac.has_action(self.user, self.tenant, "devicetype", "add"))
        self.assertFalse(rbac.has_action(self.user, self.tenant, "devicerole", "change"))

    def test_viewer_gains_the_catalogs(self):
        perm = self._old("A - site view", ["view"])
        self._run()
        perm.refresh_from_db()
        self.assertLessEqual(set(CATALOG_MIGRATION.ROLE_CATALOGS), set(perm.object_types))
        self.assertFalse(ObjectPermission.objects.filter(name="A - catalog view").exists())

    def test_reading_editor_gets_no_catalog_grant(self):
        self._old("A - site edit", ["view", "add", "change", "delete"])
        read_all = ObjectPermission.objects.create(
            name="A - read all", object_types=["*"], actions=["view"]
        )
        read_all.users.set([self.user])
        self._run()
        self.assertFalse(ObjectPermission.objects.filter(name="A - catalog view").exists())

    def test_hand_built_editor_is_left_alone(self):
        self._old("Z - site edit", ["view", "change"])
        self._old("Ops - site edit", ["view", "add", "change", "delete"],
                  types=["device", "prefix", "ipaddress", "circuit"])
        self._run()
        self.assertFalse(ObjectPermission.objects.filter(name__endswith="catalog view").exists())

    def test_second_catalog_run_changes_nothing(self):
        self._old("A - site edit", ["view", "add", "change", "delete"])
        view = self._old("B - site view", ["view"])
        self._run()
        view.refresh_from_db()
        before = (sorted(view.object_types), ObjectPermission.objects.count())
        self._run()
        view.refresh_from_db()
        self.assertEqual((sorted(view.object_types), ObjectPermission.objects.count()), before)

    def test_frozen_catalogs_match_the_role(self):
        self.assertEqual(
            sorted(
                CATALOG_MIGRATION.ROLE_CATALOGS + LATER.NEW_CATALOGS + COOLING.NEW_CATALOGS
                + APPLICATIONS.NEW_CATALOGS + FLOWS.NEW_CATALOGS + GROUPS.NEW_CATALOGS
                + PRTG.NEW_CATALOGS + PINS.NEW_CATALOGS + PRTG_FACTS.NEW_CATALOGS
                + PRTG_OVERRIDES.NEW_CATALOGS
                + PROFILES.NEW_CATALOGS + REQUIREMENTS.NEW_CATALOGS
                + OUTLINES.NEW_CATALOGS + AREA_TYPES.NEW_CATALOGS
                + ROUTING_ROWS.NEW_CATALOGS + RPKI.NEW_CATALOGS
                + SENSITIVITY.NEW_CATALOGS + DEPENDENCIES.NEW_CATALOGS
                + MODULE_POWER.NEW_CATALOGS + ACCESSORIES.NEW_CATALOGS
                + MODULE_PANEL_PORTS.NEW_CATALOGS + BLUEPRINTS.NEW_CATALOGS
                + PREFIX_ROLES.NEW_CATALOGS + TRAY_TYPES.NEW_CATALOGS
                + MATERIALS.NEW_CATALOGS
            ),
            sorted(site_role_catalog_types()),
        )


class SiteRolePrtgUpgradeTests(SiteRoleUpgradeTests):
    """0037 gives the site roles built before it the PRTG rows."""

    def _role(self, name, actions):
        """A role as 0036 left it: every type up to the application groups."""
        types = (
            MIGRATION.OLD_ROLE_TYPES | set(MIGRATION.NEW_ROLE_TYPES) | set(LATER.NEW_TYPES)
            | set(COOLING.NEW_TYPES) | set(APPLICATIONS.NEW_TYPES)
            | set(COOLING_PARTS.NEW_TYPES) | set(FLOWS.NEW_TYPES) | set(GROUPS.NEW_TYPES)
        )
        if actions == ["view"]:
            types = types | {"site"}
        return self._old(name, actions, types=sorted(types))

    def test_viewer_and_editor_gain_the_prtg_rows(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        PRTG.forwards(django_apps, None)
        for perm in (view, edit):
            perm.refresh_from_db()
            self.assertLessEqual(set(PRTG.NEW_TYPES), set(perm.object_types), perm.name)
            self.assertNotIn("prtgconnection", perm.object_types)

    def test_prtg_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        PRTG.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        PRTG.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRolePrtgPinUpgradeTests(SiteRoleUpgradeTests):
    """0038 gives the site roles built before it the PRTG sensor pins."""

    def _role(self, name, actions):
        """A role as 0037 left it."""
        types = (
            MIGRATION.OLD_ROLE_TYPES | set(MIGRATION.NEW_ROLE_TYPES) | set(LATER.NEW_TYPES)
            | set(COOLING.NEW_TYPES) | set(APPLICATIONS.NEW_TYPES)
            | set(COOLING_PARTS.NEW_TYPES) | set(FLOWS.NEW_TYPES) | set(GROUPS.NEW_TYPES)
            | set(PRTG.NEW_TYPES)
        )
        if actions == ["view"]:
            types = types | {"site"}
        return self._old(name, actions, types=sorted(types))

    def test_viewer_and_editor_gain_the_pins(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        PINS.forwards(django_apps, None)
        for perm in (view, edit):
            perm.refresh_from_db()
            self.assertIn("prtgsensorpin", perm.object_types, perm.name)

    def test_pins_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        PINS.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        PINS.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])

    def test_0039_adds_the_system_information_after_0038(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        PINS.forwards(django_apps, None)
        PRTG_FACTS.forwards(django_apps, None)
        for perm in (view, edit):
            perm.refresh_from_db()
            self.assertIn("prtghostfacts", perm.object_types, perm.name)
        before = sorted(view.object_types)
        PRTG_FACTS.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])

    def test_0040_adds_the_overrides_after_0039(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for step in (PINS, PRTG_FACTS, PRTG_OVERRIDES):
            step.forwards(django_apps, None)
        for perm in (view, edit):
            perm.refresh_from_db()
            self.assertIn("prtgsensoroverride", perm.object_types, perm.name)
        before = sorted(view.object_types)
        PRTG_OVERRIDES.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleDeviceProfileUpgradeTests(SiteRoleUpgradeTests):
    """0040 gives the site roles built before it the device profile
    assignments, and their catalog view the profiles."""

    def _role(self, name, actions):
        """A role as 0039 left it."""
        types = (
            MIGRATION.OLD_ROLE_TYPES | set(MIGRATION.NEW_ROLE_TYPES) | set(LATER.NEW_TYPES)
            | set(COOLING.NEW_TYPES) | set(APPLICATIONS.NEW_TYPES)
            | set(COOLING_PARTS.NEW_TYPES) | set(FLOWS.NEW_TYPES) | set(GROUPS.NEW_TYPES)
            | set(PRTG.NEW_TYPES) | set(PINS.NEW_TYPES) | set(PRTG_FACTS.NEW_TYPES)
        )
        if actions == ["view"]:
            types = types | {"site"} | set(CATALOG_MIGRATION.ROLE_CATALOGS) | {
                "supportcontract", "application", "applicationgroup"}
        return self._old(name, actions, types=sorted(types))

    def test_viewer_editor_and_catalog_view_gain_the_profiles(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + ["applicationgroup"]),
        )
        catalog.sites.set([self.site_a])
        PROFILES.forwards(django_apps, None)
        view.refresh_from_db()
        edit.refresh_from_db()
        catalog.refresh_from_db()
        self.assertLessEqual({"deviceprofileassignment", "deviceprofile"},
                             set(view.object_types))
        self.assertIn("deviceprofileassignment", edit.object_types)
        self.assertNotIn("deviceprofile", edit.object_types)
        self.assertIn("deviceprofile", catalog.object_types)

    def test_profiles_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        PROFILES.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        PROFILES.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleFlowRequirementUpgradeTests(SiteRoleUpgradeTests):
    """0042 gives the site viewers built before it, and the editors' catalog
    view, the application flow requirements; an editor's own grant gains no
    write on them."""

    def _role(self, name, actions):
        """A role as 0041 left it."""
        types = (
            MIGRATION.OLD_ROLE_TYPES | set(MIGRATION.NEW_ROLE_TYPES) | set(LATER.NEW_TYPES)
            | set(COOLING.NEW_TYPES) | set(APPLICATIONS.NEW_TYPES)
            | set(COOLING_PARTS.NEW_TYPES) | set(FLOWS.NEW_TYPES) | set(GROUPS.NEW_TYPES)
            | set(PRTG.NEW_TYPES) | set(PINS.NEW_TYPES) | set(PRTG_FACTS.NEW_TYPES)
            | set(PRTG_OVERRIDES.NEW_TYPES) | set(PROFILES.NEW_TYPES)
        )
        if actions == ["view"]:
            types = types | {"site"} | set(CATALOG_MIGRATION.ROLE_CATALOGS) | {
                "supportcontract", "application", "applicationgroup", "deviceprofile"}
        return self._old(name, actions, types=sorted(types))

    def test_viewer_and_catalog_view_gain_the_requirements(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + ["deviceprofile"]),
        )
        catalog.sites.set([self.site_a])
        REQUIREMENTS.forwards(django_apps, None)
        view.refresh_from_db()
        edit.refresh_from_db()
        catalog.refresh_from_db()
        self.assertIn("applicationflowrequirement", view.object_types)
        self.assertNotIn("applicationflowrequirement", edit.object_types)
        self.assertIn("applicationflowrequirement", catalog.object_types)

    def test_requirements_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        REQUIREMENTS.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        REQUIREMENTS.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleOutlineUpgradeTests(SiteRoleUpgradeTests):
    """0046 gives the site roles built before it the site-map outlines, and
    their viewers and the editors' catalog view the location types; an
    editor's own grant gains no write on the types."""

    def _role(self, name, actions):
        """A role as 0045 left it."""
        types = set(OUTLINES._0045.KNOWN) - set(CATALOG_MIGRATION.ROLE_CATALOGS) - {
            "supportcontract", "application", "applicationgroup", "deviceprofile",
            "applicationflowrequirement", "site"}
        if actions == ["view"]:
            types = types | {"site"} | set(CATALOG_MIGRATION.ROLE_CATALOGS)
        return self._old(name, actions, types=sorted(types))

    def test_roles_gain_outlines_and_types(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        OUTLINES.forwards(django_apps, None)
        for perm in (view, edit, catalog):
            perm.refresh_from_db()
        self.assertIn("sitemapoutline", view.object_types)
        self.assertIn("locationtype", view.object_types)
        self.assertIn("sitemapoutline", edit.object_types)
        self.assertNotIn("locationtype", edit.object_types)
        self.assertIn("locationtype", catalog.object_types)
        self.assertNotIn("sitemapoutline", catalog.object_types)

    def test_outlines_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        OUTLINES.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        OUTLINES.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleAreaTypeUpgradeTests(SiteRoleUpgradeTests):
    """0048 gives the site viewers built before it, and the editors' catalog
    view, the area types; an editor's own grant gains no write on them."""

    def _role(self, name, actions):
        """A role as 0047 left it."""
        types = set(PATHS.KNOWN) - set(CATALOG_MIGRATION.ROLE_CATALOGS) - {
            "supportcontract", "application", "applicationgroup", "deviceprofile",
            "applicationflowrequirement", "site", "locationtype"}
        if actions == ["view"]:
            types = types | {"site", "locationtype"} | set(CATALOG_MIGRATION.ROLE_CATALOGS)
        return self._old(name, actions, types=sorted(types))

    def test_roles_gain_area_types(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        AREA_TYPES.forwards(django_apps, None)
        for perm in (view, edit, catalog):
            perm.refresh_from_db()
        self.assertIn("areatype", view.object_types)
        self.assertNotIn("areatype", edit.object_types)
        self.assertIn("areatype", catalog.object_types)

    def test_area_types_second_run_and_hand_built(self):
        view = self._role("A - site view", ["view"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        AREA_TYPES.forwards(django_apps, None)
        view.refresh_from_db()
        before = sorted(view.object_types)
        AREA_TYPES.forwards(django_apps, None)
        view.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(sorted(view.object_types), before)
        self.assertEqual(custom.object_types, ["device", "prefix"])


def _routed_viewsets():
    """Every DRF viewset class mounted anywhere in the URLconf."""
    out = set()

    def walk(patterns):
        for p in patterns:
            if hasattr(p, "url_patterns"):
                walk(p.url_patterns)
            elif getattr(getattr(p, "callback", None), "cls", None) is not None:
                out.add(p.callback.cls)

    walk(get_resolver().url_patterns)
    return out


class _RoutedViewBase(TestCase):
    """A site-A-limited user, and a routed viewset set up for one action."""

    ACTIONS = (
        ("list", "get", "view"),
        ("retrieve", "get", "view"),
        ("partial_update", "patch", "change"),
        ("destroy", "delete", "delete"),
    )

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.site_a = Site.objects.create(tenant=self.tenant, name="A")
        self.user = User.objects.create_user("u", password="x")
        UserProfile.objects.create(user=self.user).tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="A", object_types=["*"], actions=["view", "add", "change", "delete"],
        )
        perm.tenants.set([self.tenant])
        perm.sites.set([self.site_a])
        perm.users.set([self.user])

    def _view(self, cls, action, method):
        raw = getattr(APIRequestFactory(), method)("/")
        force_authenticate(raw, user=self.user)
        view = cls()
        view.action = action
        view.args = ()
        view.kwargs = {} if action == "list" else {"pk": str(uuid.uuid4())}
        view.format_kwarg = None
        view.request = Request(raw)
        view.request.user = self.user
        return view


class RoutedViewsetsRestrictTests(_RoutedViewBase):
    """#426: every routed viewset of a site-scoped type runs its queryset
    through the RBAC row restriction for each action. A viewset that built
    its own queryset and returned it unrestricted ignored site limits and row
    constraints - circuit, tunnel and L2VPN terminations and redistributions
    listed, read and deleted another site's rows."""

    maxDiff = None
    #: Cut by what may be viewed; a change asks for every host the row reaches
    #: (compliance.tests_auto_tags).
    BY_THEIR_HOSTS = {"TagRuleViewSet"}

    def test_every_site_scoped_viewset_restricts_its_queryset(self):
        scoped = set(SITE_PATHS) | set(CATALOG_SITE_PATHS)
        real = rbac.restrict_queryset
        checked, bypass = set(), []
        for cls in sorted(_routed_viewsets(), key=lambda c: (c.__module__, c.__name__)):
            if not hasattr(cls, "get_queryset"):
                continue
            slug = _object_type(cls())
            if slug not in scoped:
                continue
            for action, method, verb in self.ACTIONS:
                # A viewset's declared map is the verb both gates use.
                verb = getattr(cls, "rbac_action_map", {}).get(action, verb)
                seen = []

                def record(qs, user, tenant, s, a, _seen=seen):
                    _seen.append((s, a))
                    return real(qs, user, tenant, s, a)

                view = self._view(cls, action, method)
                with mock.patch.object(rbac, "restrict_queryset", side_effect=record):
                    view.get_queryset()
                if cls.__name__ in self.BY_THEIR_HOSTS and (slug, "view") in seen:
                    continue
                if (slug, verb) not in seen:
                    bypass.append(f"{cls.__module__}.{cls.__name__}.{action} ({slug})")
            checked.add(slug)
        self.assertEqual(
            bypass, [],
            "These viewsets return a queryset the RBAC row restriction never saw, "
            "so site limits and constraints do not apply. End get_queryset with "
            "restrict_for_view(self, qs) or chain to super().get_queryset().",
        )
        self.assertLessEqual(
            {"circuittermination", "tunneltermination", "l2vpntermination",
             "redistribution", "device", "interface", "tag"},
            checked,
        )


class SiteRoleRoutingRowsUpgradeTests(SiteRoleUpgradeTests):
    """0049 gives the site roles built before it the new routing rows, and
    the viewers and the editors' catalog view their catalogs."""

    def _role(self, name, actions):
        """A role as 0048 left it."""
        types = set(PATHS.KNOWN) - set(CATALOG_MIGRATION.ROLE_CATALOGS) - {
            "supportcontract", "application", "applicationgroup", "deviceprofile",
            "applicationflowrequirement", "site", "locationtype", "areatype"}
        if actions == ["view"]:
            types = types | {"site", "locationtype", "areatype"} | set(
                CATALOG_MIGRATION.ROLE_CATALOGS
            )
        return self._old(name, actions, types=sorted(types))

    def test_roles_gain_the_routing_rows(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        ROUTING_ROWS.forwards(django_apps, None)
        ROUTING_ROWS.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        for slug in ("policyrule", "ethernetsegmentmember", "bgpneighboraf"):
            self.assertIn(slug, view.object_types)
            self.assertIn(slug, edit.object_types)
            self.assertNotIn(slug, catalog.object_types)
        for slug in ("ethernetsegment", "prefixlist"):
            self.assertIn(slug, view.object_types)
            self.assertNotIn(slug, edit.object_types)
            self.assertIn(slug, catalog.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


RPKI = importlib.import_module("auth_api.migrations.0050_site_roles_rpki_caches")
SENSITIVITY = importlib.import_module(
    "auth_api.migrations.0051_site_roles_sensitivity_labels"
)


class SiteRoleRPKIUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0050 gives the viewers and the editors' catalog view RPKI caches, the
    catalog BGP instances point at; editors do not write them."""

    def test_roles_gain_rpki_caches(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        ROUTING_ROWS.forwards(django_apps, None)
        RPKI.forwards(django_apps, None)
        RPKI.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        self.assertIn("rpkicache", view.object_types)
        self.assertNotIn("rpkicache", edit.object_types)
        self.assertIn("rpkicache", catalog.object_types)
        self.assertNotIn("roa", view.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleDependencyUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0054 gives the viewers and editors device dependencies, and the
    viewers and the editors' catalog view their media; editors do not
    write the media."""

    def test_roles_gain_dependencies_and_media(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS):
            mod.forwards(django_apps, None)
        DEPENDENCIES.forwards(django_apps, None)
        DEPENDENCIES.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        self.assertIn("devicedependency", view.object_types)
        self.assertIn("dependencymedium", view.object_types)
        self.assertIn("devicedependency", edit.object_types)
        self.assertNotIn("dependencymedium", edit.object_types)
        self.assertIn("dependencymedium", catalog.object_types)
        self.assertNotIn("devicedependency", catalog.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleModulePowerUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0055 gives the viewers and the editors' catalog view module power
    port templates; editors do not write them."""

    def test_roles_gain_module_power_port_templates(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES):
            mod.forwards(django_apps, None)
        MODULE_POWER.forwards(django_apps, None)
        MODULE_POWER.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        self.assertIn("modulepowerporttemplate", view.object_types)
        self.assertNotIn("modulepowerporttemplate", edit.object_types)
        self.assertIn("modulepowerporttemplate", catalog.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleAccessoryUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0056 gives the viewers and the editors' catalog view accessory
    types; editors do not write them."""

    def test_roles_gain_accessory_types(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER):
            mod.forwards(django_apps, None)
        ACCESSORIES.forwards(django_apps, None)
        ACCESSORIES.forwards(django_apps, None)
        for perm in (view, edit, catalog):
            perm.refresh_from_db()
        self.assertIn("accessorytype", view.object_types)
        self.assertNotIn("accessorytype", edit.object_types)
        self.assertIn("accessorytype", catalog.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))


class SiteRolePathwayUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0057 gives the site viewers and editors rack pathways."""

    def test_roles_gain_rack_pathways(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES):
            mod.forwards(django_apps, None)
        PATHWAYS.forwards(django_apps, None)
        PATHWAYS.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("rackpathway", view.object_types)
        self.assertIn("rackpathway", edit.object_types)
        self.assertEqual(len(edit.object_types), len(set(edit.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleCableWayUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0058 gives the site viewers and editors cable ways."""

    def test_roles_gain_cable_ways(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS):
            mod.forwards(django_apps, None)
        CABLE_WAYS.forwards(django_apps, None)
        CABLE_WAYS.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("cableway", view.object_types)
        self.assertIn("cableway", edit.object_types)
        self.assertEqual(len(edit.object_types), len(set(edit.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleModulePanelPortUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0059 gives the viewers and the editors' catalog view module front and
    rear port templates (#544); editors do not write them."""

    def test_roles_gain_module_front_rear_port_templates(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS):
            mod.forwards(django_apps, None)
        MODULE_PANEL_PORTS.forwards(django_apps, None)
        MODULE_PANEL_PORTS.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        for slug in ("modulefrontporttemplate", "modulerearporttemplate"):
            self.assertIn(slug, view.object_types)
            self.assertNotIn(slug, edit.object_types)
            self.assertIn(slug, catalog.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleDeliveryUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0063 gives the site viewers and editors deliveries, so a site role
    sends and confirms without being set up again."""

    def test_roles_gain_deliveries(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS):
            mod.forwards(django_apps, None)
        # 0060 to 0062 write nothing to the roles.
        DELIVERIES.forwards(django_apps, None)
        DELIVERIES.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("delivery", view.object_types)
        self.assertIn("delivery", edit.object_types)
        self.assertEqual(len(edit.object_types), len(set(edit.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])
        self.assertTrue(rbac.has_action(self.user, self.tenant, "delivery", "change"))



class SiteRoleBlueprintUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0066 gives the site roles blueprint deployments, and the viewers and the
    editors' catalog view blueprints. No role gains deploy."""

    def test_roles_gain_blueprints(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        catalog = ObjectPermission.objects.create(
            name="B - catalog view", actions=["view"],
            object_types=sorted(CATALOG_MIGRATION.ROLE_CATALOGS + OUTLINES.NEW_CATALOGS
                                + AREA_TYPES.NEW_CATALOGS),
        )
        catalog.sites.set([self.site_a])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS,
                    DELIVERIES):
            mod.forwards(django_apps, None)
        BLUEPRINTS.forwards(django_apps, None)
        BLUEPRINTS.forwards(django_apps, None)
        for perm in (view, edit, catalog, custom):
            perm.refresh_from_db()
        self.assertIn("blueprintdeployment", view.object_types)
        self.assertIn("blueprint", view.object_types)
        self.assertIn("blueprintdeployment", edit.object_types)
        self.assertNotIn("blueprint", edit.object_types)
        self.assertIn("blueprint", catalog.object_types)
        self.assertNotIn("blueprintdeployment", catalog.object_types)
        for perm in (view, edit, catalog):
            self.assertEqual(len(perm.object_types), len(set(perm.object_types)))
            self.assertNotIn("deploy", perm.actions)
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRoleStationUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0069 gives the site roles PLC stations, after every role migration
    before it - blueprints included - has run."""

    def test_roles_gain_stations(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS,
                    DELIVERIES, BLUEPRINTS):
            mod.forwards(django_apps, None)
        STATIONS.forwards(django_apps, None)
        STATIONS.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("station", view.object_types)
        self.assertIn("station", edit.object_types)
        for perm in (view, edit):
            self.assertEqual(len(perm.object_types), len(set(perm.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])

    def test_known_builds_on_the_newest_chain(self):
        self.assertLessEqual(BLUEPRINTS.KNOWN, STATIONS.KNOWN)
        self.assertIn("station", STATIONS.KNOWN)


class SiteRoleCableUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0071 gives the site roles cables, after every role migration before it
    - stations included - has run. 0070 is not a site-role migration."""

    def test_roles_gain_cables(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS,
                    DELIVERIES, BLUEPRINTS, STATIONS):
            mod.forwards(django_apps, None)
        CABLES.forwards(django_apps, None)
        CABLES.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("cable", view.object_types)
        self.assertIn("cable", edit.object_types)
        for perm in (view, edit):
            self.assertEqual(len(perm.object_types), len(set(perm.object_types)))
        self.assertEqual(custom.object_types, ["device", "prefix"])
        self.assertTrue(rbac.has_action(self.user, self.tenant, "cable", "add"))
        self.assertEqual(rbac.site_scope(self.user, self.tenant, "cable", "add"),
                         {self.site_a.pk})

    def test_known_builds_on_the_newest_chain(self):
        self.assertLessEqual(STATIONS.KNOWN, CABLES.KNOWN)
        self.assertIn("cable", CABLES.KNOWN)

    def test_roles_made_now_hold_cables(self):
        from auth_api.api import assemble_site_role

        made = assemble_site_role(self.tenant, "editor", [self.site_a], name="N")
        edit = next(p for p in made if p.name == "N - site edit")
        self.assertIn("cable", edit.object_types)
        self.assertLessEqual(set(edit.object_types), MATERIALS.KNOWN | {"site"})
        made = assemble_site_role(self.tenant, "viewer", [self.site_a], name="V")
        self.assertIn("cable", made[0].object_types)


class SiteRoleBuildingMaterialUpgradeTests(SiteRoleUpgradeTests):
    """0088 lets site viewers, and silo editors' catalog view, read building
    materials; an editor's own grant gains no write on them."""

    def test_roles_gain_building_materials(self):
        from auth_api.api import assemble_site_role

        perms = [*assemble_site_role(self.tenant, "viewer", [self.site_a], name="V"),
                 *assemble_site_role(
                     self.tenant, "editor", [self.site_a], silo=True, name="N")]
        before = {}
        for p in perms:
            p.object_types = [t for t in p.object_types if t != "buildingmaterial"]
            p.save()
            before[p.name] = set(p.object_types)
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        MATERIALS.forwards(django_apps, None)
        MATERIALS.forwards(django_apps, None)
        for p in perms:
            p.refresh_from_db()
            gained = set(p.object_types) - before[p.name]
            reads = p.name in ("V - site view", "N - catalog view")
            self.assertEqual(gained, {"buildingmaterial"} if reads else set(), p.name)
            self.assertEqual(len(p.object_types), len(set(p.object_types)))
        custom.refresh_from_db()
        self.assertEqual(custom.object_types, ["device", "prefix"])


class SiteRolePrefixRoleUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0072 gives the site viewers and silo editors' catalog view prefix
    roles, and an editor that already writes IP roles writes prefix roles,
    after every role migration before it has run."""

    def _chain(self):
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS,
                    DELIVERIES, BLUEPRINTS, STATIONS, CABLES):
            mod.forwards(django_apps, None)

    def test_roles_gain_prefix_roles(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "prefix"])
        self._chain()
        PREFIX_ROLES.forwards(django_apps, None)
        PREFIX_ROLES.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        self.assertIn("prefixrole", view.object_types)
        self.assertEqual(len(view.object_types), len(set(view.object_types)))
        self.assertEqual("iprole" in edit.object_types, "prefixrole" in edit.object_types)
        self.assertEqual(custom.object_types, ["device", "prefix"])

    def test_viewer_without_ip_roles_gains_nothing(self):
        view = self._role("A - site view", ["view"])
        self._chain()
        view.refresh_from_db()
        self.assertIn("iprole", view.object_types)
        view.object_types = [t for t in view.object_types if t != "iprole"]
        view.save()
        PREFIX_ROLES.forwards(django_apps, None)
        view.refresh_from_db()
        self.assertNotIn("prefixrole", view.object_types)

    def test_editor_that_writes_ip_roles_writes_prefix_roles(self):
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        edit.object_types = sorted({*edit.object_types, "iprole", "status"})
        edit.save()
        plain = self._role("C - site edit", ["view", "add", "change", "delete"])
        plain.object_types = sorted(set(plain.object_types) - {"iprole"})
        plain.save()
        self._chain()
        PREFIX_ROLES.forwards(django_apps, None)
        edit.refresh_from_db()
        plain.refresh_from_db()
        self.assertIn("prefixrole", edit.object_types)
        self.assertNotIn("prefixrole", plain.object_types)

    def test_known_builds_on_the_newest_chain(self):
        self.assertLessEqual(CABLES.KNOWN, PREFIX_ROLES.KNOWN)
        self.assertIn("prefixrole", PREFIX_ROLES.KNOWN)

    def test_roles_made_now_hold_prefix_roles(self):
        from auth_api.api import assemble_site_role

        made = assemble_site_role(self.tenant, "viewer", [self.site_a], name="V")
        self.assertIn("prefixrole", made[0].object_types)
        made = assemble_site_role(self.tenant, "editor", [self.site_a], name="S", silo=True)
        catalog = next(p for p in made if p.name == "S - catalog view")
        self.assertIn("prefixrole", catalog.object_types)


class SiteRoleIoSystemUpgradeTests(SiteRoleRoutingRowsUpgradeTests):
    """0073 gives the site roles I/O systems, after every role migration
    before it - prefix roles included - has run."""

    def test_roles_gain_io_systems(self):
        view = self._role("A - site view", ["view"])
        edit = self._role("B - site edit", ["view", "add", "change", "delete"])
        custom = self._old("Ops - site view", ["view"], types=["device", "station"])
        for mod in (ROUTING_ROWS, RPKI, SENSITIVITY, VULN_EXCEPTIONS, DEPENDENCIES,
                    MODULE_POWER, ACCESSORIES, PATHWAYS, CABLE_WAYS, MODULE_PANEL_PORTS,
                    DELIVERIES, BLUEPRINTS, STATIONS, CABLES, PREFIX_ROLES):
            mod.forwards(django_apps, None)
        IO_SYSTEMS.forwards(django_apps, None)
        IO_SYSTEMS.forwards(django_apps, None)
        for perm in (view, edit, custom):
            perm.refresh_from_db()
        for perm in (view, edit):
            self.assertEqual(perm.object_types.count("iosystem"), 1)
        self.assertEqual(custom.object_types, ["device", "station"])
        self.assertEqual(rbac.site_scope(self.user, self.tenant, "iosystem", "change"),
                         {self.site_a.pk})

    def test_a_role_without_stations_gains_nothing(self):
        view = self._role("A - site view", ["view"])
        STATIONS.forwards(django_apps, None)
        view.refresh_from_db()
        view.object_types = sorted(set(view.object_types) - {"station"})
        view.save()
        IO_SYSTEMS.forwards(django_apps, None)
        view.refresh_from_db()
        self.assertNotIn("iosystem", view.object_types)

    def test_known_builds_on_the_newest_chain(self):
        self.assertLessEqual(PREFIX_ROLES.KNOWN, IO_SYSTEMS.KNOWN)
        self.assertIn("iosystem", IO_SYSTEMS.KNOWN)


class SiteRoleOnCallUpgradeTests(TestCase):
    """0083 gives the site roles made while separation was on the on-call teams,
    0084 the problem rules, 0085 the cable types."""

    #: ``(migration, type)``, newest last.
    STEPS = ((ONCALL, "oncallteam"), (PROBLEMS, "problemrule"), (CABLE_TYPES, "cabletype"))

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.site = Site.objects.create(tenant=self.tenant, name="A")

    def _made(self, separation, name):
        """Both roles as a release before this one made them."""
        from auth_api.api import assemble_site_role
        from core.models import TenantSettings

        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": separation})
        out = [next(p for p in assemble_site_role(self.tenant, role, [self.site], name=name)
                    if p.name.endswith((" - site edit", " - site view")))
               for role in ("editor", "viewer")]
        for perm in out:
            self.assertIn("traylaneset", perm.object_types)
            perm.object_types = [
                t for t in perm.object_types
                if t not in ("traylaneset", "traytype", "buildingmaterial")]
            for _step, slug in self.STEPS:
                self.assertEqual(slug in perm.object_types, separation)
                perm.object_types = [t for t in perm.object_types if t != slug]
            perm.save()
        return out

    def test_roles_with_local_catalogs_gain_the_teams(self):
        kept = self._made(False, "off")
        gained = self._made(True, "on")
        for step, _slug in (*self.STEPS, *self.STEPS):
            step.forwards(django_apps, None)
        for perm in (*gained, *kept):
            perm.refresh_from_db()
        for _step, slug in self.STEPS:
            self.assertEqual([p.object_types.count(slug) for p in gained], [1, 1])
            self.assertEqual([p.object_types.count(slug) for p in kept], [0, 0])

    def test_every_site_role_gains_the_tray_lanes(self):
        roles = [*self._made(False, "off"), *self._made(True, "on")]
        custom = ObjectPermission.objects.create(
            name="Ops - site view", object_types=["device"], actions=["view"])
        for step, _slug in self.STEPS:
            step.forwards(django_apps, None)
        TRAY_LANES.forwards(django_apps, None)
        TRAY_LANES.forwards(django_apps, None)
        for perm in (*roles, custom):
            perm.refresh_from_db()
        self.assertEqual([p.object_types.count("traylaneset") for p in roles], [1] * 4)
        self.assertEqual(custom.object_types, ["device"])

    def test_tray_types_as_the_other_catalogs(self):
        from auth_api.api import assemble_site_role
        from core.models import TenantSettings

        def silo():
            return assemble_site_role(self.tenant, "editor", [self.site], silo=True, name="S")

        off = [*silo(), *assemble_site_role(self.tenant, "viewer", [self.site], name="V")]
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        on = silo()
        want = {}
        for perm in (*off, *on):
            want[perm.pk] = "traytype" in perm.object_types
            self.assertEqual(want[perm.pk], "iprole" in perm.object_types, perm.name)
            perm.object_types = [
                t for t in perm.object_types if t not in ("traytype", "buildingmaterial")]
            perm.save()
        custom = ObjectPermission.objects.create(
            name="Ops - site view", object_types=["iprole"], actions=["view"])
        for _ in range(2):
            TRAY_TYPES.forwards(django_apps, None)
        for perm in (*off, *on):
            perm.refresh_from_db()
            self.assertEqual(perm.object_types.count("traytype"), int(want[perm.pk]), perm.name)
        custom.refresh_from_db()
        self.assertEqual(custom.object_types, ["iprole"])


def _generic_link_models():
    """Every model that names its object generically by ``object_id``."""
    return {
        m._meta.label_lower: m
        for m in django_apps.get_models()
        if any(f.name == "object_id" for f in m._meta.concrete_fields)
    }


class GenericLinkScopingTests(_RoutedViewBase):
    """A row that points at its object through ``(object_type, object_id)``
    has no foreign key for SITE_PATHS to follow, so the FK checks above miss
    it: documents, contact and certificate assignments, maintenance impacts,
    planned changes and task links all listed, read, edited and deleted
    other sites' rows for a site-limited user. Every such model declares how
    it is scoped, and the ones scoped by their viewset are checked here."""

    def test_every_generic_link_model_declares_its_scoping(self):
        models = _generic_link_models()
        self.assertEqual(
            sorted(set(models) - set(GENERIC_LINK_SCOPING)), [],
            "These models name an object by object_id but say nothing about "
            "site scope. Cut their viewsets with audit.api.scope_generic_links "
            "and add them to auth_api.site_paths.GENERIC_LINK_SCOPING.",
        )
        self.assertEqual(sorted(set(GENERIC_LINK_SCOPING) - set(models)), [])
        for label, how in GENERIC_LINK_SCOPING.items():
            self.assertTrue(how.strip(), label)

    def test_scoped_generic_links_run_the_scope_on_every_action(self):
        from audit import api as audit_api

        scoped = {k for k, v in GENERIC_LINK_SCOPING.items() if v == GENERIC_LINK_SCOPED}
        real = audit_api.scope_generic_links
        checked, bypass = set(), []
        for cls in sorted(_routed_viewsets(), key=lambda c: (c.__module__, c.__name__)):
            queryset = getattr(cls, "queryset", None)
            if queryset is None or queryset.model._meta.label_lower not in scoped:
                continue
            label = queryset.model._meta.label_lower
            for action, method, _verb in self.ACTIONS:
                seen = []

                def record(request, qs, *a, _seen=seen, **kw):
                    _seen.append(qs.model._meta.label_lower)
                    return real(request, qs, *a, **kw)

                view = self._view(cls, action, method)
                with mock.patch.object(audit_api, "scope_generic_links", side_effect=record):
                    view.get_queryset()
                if label not in seen:
                    bypass.append(f"{cls.__module__}.{cls.__name__}.{action} ({label})")
            checked.add(label)
        self.assertEqual(bypass, [])
        self.assertEqual(sorted(scoped - checked), [], "a scoped model with no routed viewset")
