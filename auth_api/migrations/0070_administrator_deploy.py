"""The built-in Administrator grant lists deploy (0.22).

A "*" grant carries only the verbs it lists, so administrators could not
deploy blueprints unless a grant named the verb. Administrators manage the
grants and could give themselves deploy, so withholding it protected nothing;
the built-in Administrator grant now lists it. Operator and Read-only do not.

Same rules as 0031: only the seeded grant held by the built-in Administrator
group and no other group changes; a shared grant is left alone with a note.
Additive; a second run changes nothing. Reverse is a no-op.
"""
import importlib
import sys

from django.db import migrations

_0024 = importlib.import_module("auth_api.migrations.0024_wildcard_excludes_access")

# Frozen copy of auth_api.builtin_groups.ADMIN_DEPLOY_VERBS; a test pins the two.
VERBS = ["deploy"]


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")

    admin_gids = _0024._admin_group_ids(apps)
    if not admin_gids:
        return
    shared = []
    for perm in ObjectPermission.objects.filter(name__in=_0024.ADMIN_GRANT_NAMES):
        group_ids = set(perm.groups.values_list("pk", flat=True))
        if not group_ids & admin_gids:
            continue
        if not group_ids <= admin_gids:
            shared.append(perm.name)
            continue
        have = list(perm.actions or [])
        missing = [a for a in VERBS if a not in have]
        if missing:
            perm.actions = have + missing
            perm.save()
    if shared:
        sys.stdout.write(
            "\n  NOTE: these Administrator grants are shared with other groups, so "
            "they did not gain deploy: "
            + ", ".join(sorted(shared))
            + ". Add the verbs by hand if those groups should see costs and credits.\n"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("auth_api", "0069_site_roles_stations"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
