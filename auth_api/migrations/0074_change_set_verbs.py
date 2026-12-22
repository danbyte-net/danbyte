"""Grants learn the change set verbs (0.22, #582).

Merging a change set is its own right. It puts live only what its holder may
save live anyway: every change in the set still needs its own right on its own
object. So each grant that may change change sets - by naming them, or through
"*" - gains ``merge``, and whoever saves things live today can also merge them.

Approving is the second person's part, which a tenant can ask for. Only the
built-in Administrator grant gains it, by the rules of 0070; administrators
give it to the people who should review.

``merge_unapproved`` is given to nobody here, and "*" never carries it
(object_types.NAMED_ONLY_VERBS).

Additive; a second run changes nothing. Reverse is a no-op.
"""
import importlib

from django.db import migrations

_0024 = importlib.import_module("auth_api.migrations.0024_wildcard_excludes_access")

# Frozen copies of auth_api.builtin_groups; a test pins them.
MERGE_VERBS = ["merge"]
APPROVE_VERBS = ["approve"]


def forwards(apps, schema_editor):
    ObjectPermission = apps.get_model("auth_api", "ObjectPermission")

    admin_gids = _0024._admin_group_ids(apps)
    for perm in ObjectPermission.objects.all():
        have = list(perm.actions or [])
        types = perm.object_types or []
        wanted = []
        if "change" in have and ("*" in types or "changeset" in types):
            wanted += MERGE_VERBS
        if perm.name in _0024.ADMIN_GRANT_NAMES and admin_gids:
            groups = set(perm.groups.values_list("pk", flat=True))
            if groups and groups <= admin_gids:
                wanted += APPROVE_VERBS
        missing = [a for a in wanted if a not in have]
        if missing:
            perm.actions = have + missing
            perm.save()


class Migration(migrations.Migration):

    dependencies = [
        ("auth_api", "0073_site_roles_io_systems"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
