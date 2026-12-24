"""The list of names the search looks in, filled from the packages read so far, and
an index to find the hosts of one name."""
import uuid

import django.contrib.postgres.indexes
import django.db.models.deletion
from django.db import migrations, models

FILL = """
INSERT INTO discovery_packagename (id, tenant_id, name, folded, windows)
SELECT gen_random_uuid(), tenant_id, name, danbyte_fold(name), bool_or(purl_type = 'generic')
FROM discovery_hostpackage WHERE removed_at IS NULL
GROUP BY tenant_id, name
"""


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0195_searchentry_folded_columns"),
        ("core", "0001_initial"),
        ("discovery", "0022_profile_two_kinds"),
    ]

    operations = [
        migrations.CreateModel(
            name="PackageName",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True,
                                        serialize=False)),
                ("name", models.CharField(max_length=128)),
                ("folded", models.TextField()),
                ("windows", models.BooleanField(db_default=False, default=False)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="+", to="core.tenant")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("tenant", "name"),
                                                        name="uniq_disc_package_name")],
            },
        ),
        migrations.RunSQL(FILL, migrations.RunSQL.noop),
        migrations.AddIndex(
            model_name="packagename",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["folded"], name="disc_package_name_trgm",
                opclasses=["gin_trgm_ops"]),
        ),
        migrations.AddIndex(
            model_name="hostpackage",
            index=models.Index(condition=models.Q(("removed_at__isnull", True)),
                               fields=["tenant", "name"], name="disc_pkg_name"),
        ),
    ]
