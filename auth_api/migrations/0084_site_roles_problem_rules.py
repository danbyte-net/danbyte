"""Site roles of tenants with site separation gain problem rules.

A rule is the whole tenant's or local to a site, as the on-call teams are. A role
built before it that already holds the local catalogs gains it here; see 0083 for
how a role is told from a grant made by hand. A second run changes nothing.
Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0083 = importlib.import_module("auth_api.migrations.0083_site_roles_oncall_teams")

NEW_TYPES: list[str] = []
NEW_CATALOGS: list[str] = []
CATALOG_TYPES = {"problemrule"}
KNOWN = _0083.KNOWN | CATALOG_TYPES


def _looks_like_role(perm, suffix, actions) -> bool:
    types = perm.object_types
    if not perm.name.endswith(suffix) or not isinstance(types, list):
        return False
    if set(perm.actions or []) != actions or len(perm.actions) != len(actions):
        return False
    if perm.constraints:
        return False
    names = {t for t in types if isinstance(t, str)}
    if "routetarget" not in names:
        return False
    return _0028.CORE <= names and names <= KNOWN and perm.sites.exists()


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")
    for suffix, actions in ((_0028.VIEW_SUFFIX, {"view"}), (_0028.EDIT_SUFFIX, _0028.CRUD)):
        for perm in ObjectPermission.objects.filter(name__endswith=suffix):
            if _looks_like_role(perm, suffix, actions):
                _0028._add_types(perm, sorted(CATALOG_TYPES))


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0083_site_roles_oncall_teams"),
        ("problems", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
