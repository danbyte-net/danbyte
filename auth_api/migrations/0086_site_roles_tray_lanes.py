"""Site roles gain the lanes of cable trays.

A lane set belongs to its trays' site. A new site role gets the type from
``site_role_types``; the roles built before it gain it here. A grant made by
hand is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0085 = importlib.import_module("auth_api.migrations.0085_site_roles_cable_types")

NEW_TYPES = ["traylaneset"]
KNOWN = _0085.KNOWN | set(NEW_TYPES)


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
    for suffix, actions in ((_0028.VIEW_SUFFIX, {"view"}), (_0028.EDIT_SUFFIX, _0028.CRUD)):
        for perm in ObjectPermission.objects.filter(name__endswith=suffix):
            if _looks_like_role(perm, suffix, actions):
                _0028._add_types(perm, NEW_TYPES)


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0085_site_roles_cable_types"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
