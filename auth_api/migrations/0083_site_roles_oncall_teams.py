"""Site roles of tenants with site separation gain on-call teams (#245).

An on-call team is the whole tenant's or local to a site, as the other local
catalogs are. A new site role gets the type from ``assemble_site_role`` while
separation is on: an editor writes the teams of their sites, a viewer reads
them. A role built before it that already holds the local catalogs gains it
here; ``routetarget`` tells, because a role holds that one for no other reason.

A grant counts as a site role by the rules of 0028 to 0073. A hand-built
grant is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0073 = importlib.import_module("auth_api.migrations.0073_site_roles_io_systems")

NEW_TYPES: list[str] = []
NEW_CATALOGS: list[str] = []
CATALOG_TYPES = {"oncallteam"}
KNOWN = _0073.KNOWN | CATALOG_TYPES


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
        ("auth_api", "0082_saml_proof_ticket"),
        ("oncall", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
