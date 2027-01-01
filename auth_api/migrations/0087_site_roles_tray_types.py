"""Site roles read tray types, and site editors write their sites' local ones.

Cable trays point at their type, which is the whole tenant's or local to a
site, so a role that reads the other catalogs of its site reads tray types,
and an editor that writes the site's local ones writes them. The rules are
those of 0072. A grant made by hand is left alone. A second run changes
nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0029 = importlib.import_module("auth_api.migrations.0029_site_roles_catalog_view")
_0051 = importlib.import_module("auth_api.migrations.0051_site_roles_sensitivity_labels")
_0072 = importlib.import_module("auth_api.migrations.0072_site_roles_prefix_roles")
_0086 = importlib.import_module("auth_api.migrations.0086_site_roles_tray_lanes")

NEW_TYPES: list[str] = []
NEW_CATALOGS = ["traytype"]
CATALOG_TYPES = {"traytype"}
KNOWN = _0086.KNOWN | set(NEW_CATALOGS)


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
    """A silo editor's ``- catalog view`` grant as 0029 to 0086 left it."""
    types = perm.object_types
    if not isinstance(types, list):
        return False
    stripped = [t for t in types if t not in NEW_CATALOGS]
    if not stripped:
        return False
    return _0072._looks_like_catalog_view(_0051._View(stripped, perm))


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.VIEW_SUFFIX):
        if _looks_like_role(perm, _0028.VIEW_SUFFIX, {"view"}) and "iprole" in perm.object_types:
            _0028._add_types(perm, NEW_CATALOGS)
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.EDIT_SUFFIX):
        if _looks_like_role(perm, _0028.EDIT_SUFFIX, _0028.CRUD) and "iprole" in perm.object_types:
            _0028._add_types(perm, NEW_CATALOGS)
    for perm in ObjectPermission.objects.filter(name__endswith=_0029.CATALOG_SUFFIX):
        if _looks_like_catalog_view(perm):
            _0028._add_types(perm, NEW_CATALOGS)


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0086_site_roles_tray_lanes"),
        ("api", "0336_tray_types"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
