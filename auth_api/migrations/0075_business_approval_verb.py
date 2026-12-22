"""The built-in Administrator grant learns ``approve_business`` (0.22, #582).

The business approval of a change set decides whether and when it goes live. It
gives no right to edit or merge. Administrators have it until they give it to
others, as they have ``approve`` since 0074; no other grant gains it.

Additive; a second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0024 = importlib.import_module("auth_api.migrations.0024_wildcard_excludes_access")

# Frozen copy of auth_api.builtin_groups; a test pins it.
BUSINESS_VERBS = ["approve_business"]


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")

    admin_gids = _0024._admin_group_ids(apps)
    if not admin_gids:
        return
    for perm in ObjectPermission.objects.filter(name__in=_0024.ADMIN_GRANT_NAMES):
        groups = set(perm.groups.values_list("pk", flat=True))
        have = list(perm.actions or [])
        missing = [a for a in BUSINESS_VERBS if a not in have]
        if groups and groups <= admin_gids and missing:
            perm.actions = have + missing
            perm.save()


class Migration(migrations.Migration):

    dependencies = [
        ("auth_api", "0074_change_set_verbs"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
