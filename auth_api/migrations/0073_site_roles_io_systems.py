"""Site roles gain I/O systems (#570).

An I/O system is at its controller's site, so a site editor lists the I/O
devices of the PLCs at their sites and a site viewer reads them - as with
stations in 0069. Adding, changing or removing an I/O device follows the
change grant on its I/O system. A new site role gets the type from
``site_role_types``; the roles built before it that hold stations gain it
here.

A grant counts as a site role by the rules of 0028 to 0072. A hand-built
grant is left alone. A second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0028 = importlib.import_module("auth_api.migrations.0028_site_roles_site_view")
_0072 = importlib.import_module("auth_api.migrations.0072_site_roles_prefix_roles")

NEW_TYPES = ["iosystem"]
KNOWN = _0072.KNOWN | set(NEW_TYPES)


def _looks_like_role(perm, suffix, actions) -> bool:
    types = perm.object_types
    if not perm.name.endswith(suffix) or not isinstance(types, list):
        return False
    if set(perm.actions or []) != actions or len(perm.actions) != len(actions):
        return False
    if perm.constraints:
        return False
    names = {t for t in types if isinstance(t, str)}
    # Only a role that holds stations: one it was taken from stays without.
    if "station" not in names:
        return False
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
        ("auth_api", "0072_site_roles_prefix_roles"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
