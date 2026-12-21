"""Site roles gain cables.

A grant on cables limited to sites writes a cable only when every end is at
one of its sites (api.cable_scope), so a site editor patches and cables
inside their sites; a cable to another site is still proposed and accepted
(planning.site_links). A site viewer reads the cables of their sites. A new
site role gets the type from ``assemble_site_role``; the roles built before
it gain it here, as with planned changes in 0064 and stations in 0069.

0070 changes the built-in Administrator grant, not the site roles, so the
frozen list builds on 0069. A grant counts as a site role by the rules of
0028 to 0069. A hand-built grant is left alone. A second run changes
nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0069 = importlib.import_module("auth_api.migrations.0069_site_roles_stations")

NEW_TYPES = ["cable"]
KNOWN = _0069.KNOWN | set(NEW_TYPES)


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


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.VIEW_SUFFIX):
        if _looks_like_role(perm, _0028.VIEW_SUFFIX, {"view"}):
            _0028._add_types(perm, NEW_TYPES)
    for perm in ObjectPermission.objects.filter(name__endswith=_0028.EDIT_SUFFIX):
        if _looks_like_role(perm, _0028.EDIT_SUFFIX, _0028.CRUD):
            _0028._add_types(perm, NEW_TYPES)


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0070_administrator_deploy"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
