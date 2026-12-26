"""Site roles gain planned changes.

A change can be planned without a task from 0.22, and staging one needs
``add`` on planned changes. A site editor plans, applies and cancels changes
on the objects at their sites; a site viewer reads them. A new site role
gets the type from ``assemble_site_role``; the roles built before it gain it
here. ``planning.access`` keeps a grant limited to sites to the changes at
those sites.

Built-in groups need nothing: Administrator and Operator hold every type
("*") with add, Read-only holds view only and keeps it.

A grant counts as a site role by the rules of 0028 to 0063. A hand-built
grant is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0063 = importlib.import_module("auth_api.migrations.0063_site_roles_deliveries")

NEW_TYPES = ["plannedchange"]
KNOWN = _0063.KNOWN | set(NEW_TYPES)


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
        ("auth_api", "0063_site_roles_deliveries"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
