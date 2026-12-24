"""The updates of a host as rows, and the day of the newest (#451)."""

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0326_banner_versions'),
        ('core', '0093_scheduled_job'),
        ('discovery', '0017_accept_by_itself'),
    ]

    operations = [
        migrations.CreateModel(
            name='HostUpdate',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('kb', models.CharField(blank=True, db_default='', default='', max_length=16)),
                ('build', models.CharField(blank=True, db_default='', default='', max_length=16)),
                ('kind', models.CharField(blank=True, db_default='', default='', max_length=64)),
                ('installed_on', models.DateField(blank=True, null=True)),
            ],
        ),
        migrations.AddField(
            model_name='hostosfact',
            name='last_updated_on',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='hostosfact',
            name='updates_read_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name='hostosfact',
            index=models.Index(fields=['tenant', 'last_updated_on'], name='disc_osfact_updated'),
        ),
        migrations.AddField(
            model_name='hostupdate',
            name='device',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='api.device'),
        ),
        migrations.AddField(
            model_name='hostupdate',
            name='tenant',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.tenant'),
        ),
        migrations.AddField(
            model_name='hostupdate',
            name='virtual_machine',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='api.virtualmachine'),
        ),
        migrations.AddIndex(
            model_name='hostupdate',
            index=models.Index(fields=['tenant', 'kb', 'build'], name='disc_hostupdate_kb'),
        ),
        migrations.AddConstraint(
            model_name='hostupdate',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('device__isnull', False), ('virtual_machine__isnull', True)), models.Q(('device__isnull', True), ('virtual_machine__isnull', False)), _connector='OR'), name='disc_hostupdate_one_host'),
        ),
        migrations.AddConstraint(
            model_name='hostupdate',
            constraint=models.UniqueConstraint(fields=('device', 'virtual_machine', 'kb', 'build'), name='uniq_disc_hostupdate', nulls_distinct=False),
        ),
    ]
