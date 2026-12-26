"""Site roles gain blueprint deployments, and read blueprints (#542).

A deployment is the record of a blueprint deployed at a site: a site viewer
reads the ones at their sites, a site editor's grant names the type too.
Blueprints are a catalog the deployments point at: a site viewer and a site
editor's ``- catalog view`` read them. A blueprint is global or local to a site
(``CATALOG_SITE_PATHS``), so a site editor built while separation is on gets
write on its sites' local blueprints when the role is made again, as with
module types in 0060.

``deploy`` is its own verb and no role gains it here: an administrator
grants it, limited to sites or not (docs/features/blueprints.md).

A grant counts as a site role by the rules of 0028 to 0064. A hand-built
grant is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0029 = importlib.import_module("auth_api.migrations.0029_site_roles_catalog_view")
_0051 = importlib.import_module("auth_api.migrations.0051_site_roles_sensitivity_labels")
_0059 = importlib.import_module("auth_api.migrations.0059_site_roles_module_front_rear_ports")
_0067 = importlib.import_module("auth_api.migrations.0067_site_roles_local_catalogs")

NEW_TYPES = ["blueprintdeployment"]
NEW_CATALOGS = ["blueprint"]
CATALOG_TYPES = {"blueprint"}
KNOWN = _0067.KNOWN | set(NEW_TYPES) | set(NEW_CATALOGS)


def _looks_like_role(perm, suffix, actions) -> bool:
    types = perm.object_types
    if not perm.name.endswith(suffix) or not isinstance(types, list):
        return False
    if set(perm.actions or []) != actions or len(perm.actions) != len(actions):
        return False
    if perm.constraints:
        return False
    names = {t for t in types if isinstance(t, str)}
    return _0028.CORE <= names and names <= KNOWN and perm.sites.exists()


def _looks_like_catalog_view(perm) -> bool:
    """A silo editor's ``- catalog view`` grant as 0029 to 0065 left it."""
    types = perm.object_types
    if not isinstance(types, list):
        return False
    stripped = [t for t in types if t not in NEW_CATALOGS]
    if not stripped:
        return False
    return _0059._looks_like_catalog_view(_0051._View(stripped, perm))


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.VIEW_SUFFIX):
        if _looks_like_role(perm, _0028.VIEW_SUFFIX, {"view"}):
            _0028._add_types(perm, NEW_TYPES + NEW_CATALOGS)
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.EDIT_SUFFIX):
        if _looks_like_role(perm, _0028.EDIT_SUFFIX, _0028.CRUD):
            _0028._add_types(perm, NEW_TYPES)
    for perm in ObjectPermission.objects.filter(name__endswith=_0029.CATALOG_SUFFIX):
        if _looks_like_catalog_view(perm):
            _0028._add_types(perm, NEW_CATALOGS)


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0067_site_roles_local_catalogs"),
        ("blueprints", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
