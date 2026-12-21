"""Site roles read prefix roles, and site editors write their sites' local ones.

A prefix role (IT, OT, ...) labels a site's address blocks and is global or
local to a site, as IP roles are. A site viewer that reads IP roles reads
prefix roles too, and a silo editor's ``- catalog view`` reads the catalog the
prefixes point at; a viewer whose IP roles were taken out stays without. A site editor
writes local entries of the catalogs only when the role was made while
separation was on: its grant then names the local catalogs. An editor grant
that names ``iprole`` was made so, and gains ``prefixrole`` beside it - it
already writes IP roles under exactly the same rule. One that does not name
it is left as it is (see 0067).

A grant counts as a site role by the rules of 0028 to 0071. A hand-built
grant is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0029 = importlib.import_module("auth_api.migrations.0029_site_roles_catalog_view")
_0051 = importlib.import_module("auth_api.migrations.0051_site_roles_sensitivity_labels")
_0068 = importlib.import_module("auth_api.migrations.0068_site_roles_blueprints")
_0071 = importlib.import_module("auth_api.migrations.0071_site_roles_cables")

NEW_TYPES: list[str] = []
NEW_CATALOGS = ["prefixrole"]
CATALOG_TYPES = {"prefixrole"}
KNOWN = _0071.KNOWN | set(NEW_CATALOGS)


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
    """A silo editor's ``- catalog view`` grant as 0029 to 0071 left it."""
    types = perm.object_types
    if not isinstance(types, list):
        return False
    stripped = [t for t in types if t not in NEW_CATALOGS]
    if not stripped:
        return False
    return _0068._looks_like_catalog_view(_0051._View(stripped, perm))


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
        ("auth_api", "0071_site_roles_cables"),
        ("api", "0320_prefix_role"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
