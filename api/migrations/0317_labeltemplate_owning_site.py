import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0316_platform_owning_site'),
    ]

    operations = [
        migrations.AddField(
            model_name='labeltemplate',
            name='owning_site',
            field=models.ForeignKey(blank=True, help_text='Set = local to that site (enhanced site separation); empty = global to the tenant.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='api.site'),
        ),
    ]
