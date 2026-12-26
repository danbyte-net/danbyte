# Blueprint version history (docs/features/blueprints.md, Versions).
# Keeps each blueprint's current body as its current version, and the body of
# every older version a deployment kept a copy of.

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


def keep_versions(apps, schema_editor):
    Blueprint = apps.get_model("blueprints", "Blueprint")
    BlueprintVersion = apps.get_model("blueprints", "BlueprintVersion")
    BlueprintDeployment = apps.get_model("blueprints", "BlueprintDeployment")
    have = set(BlueprintVersion.objects.values_list("blueprint_id", "version"))
    rows = []
    for b in Blueprint.objects.all().iterator():
        if (b.pk, b.version) not in have:
            have.add((b.pk, b.version))
            rows.append(BlueprintVersion(
                tenant_id=b.tenant_id, blueprint_id=b.pk, version=b.version,
                body=b.body, created_at=b.updated_at))
    # Older versions survive in the deployments that used them.
    for d in (BlueprintDeployment.objects.filter(blueprint__isnull=False)
              .order_by("created_at").iterator()):
        if (d.blueprint_id, d.blueprint_version) in have:
            continue
        have.add((d.blueprint_id, d.blueprint_version))
        rows.append(BlueprintVersion(
            tenant_id=d.tenant_id, blueprint_id=d.blueprint_id,
            version=d.blueprint_version, body=d.body, created_at=d.created_at,
            note="Kept from a deployment"))
    BlueprintVersion.objects.bulk_create(rows, batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('blueprints', '0004_deployment_choices_started_at'),
        ('core', '0076_delivery_mailbox_db_default'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='BlueprintVersion',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('version', models.PositiveIntegerField()),
                ('body', models.TextField(blank=True, db_default='', default='')),
                ('note', models.CharField(blank=True, db_default='', default='', max_length=200)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('blueprint', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='versions', to='blueprints.blueprint')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('tenant', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.tenant')),
            ],
            options={
                'ordering': ['-version'],
                'constraints': [models.UniqueConstraint(fields=('blueprint', 'version'), name='uniq_blueprintversion_number')],
            },
        ),
        migrations.RunPython(keep_versions, migrations.RunPython.noop),
    ]
