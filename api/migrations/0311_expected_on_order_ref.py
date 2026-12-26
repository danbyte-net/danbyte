# When planned equipment should arrive, and the order it came on. A nullable
# column and one with a constant column default, so PostgreSQL adds both
# without rewriting the table. The Inventory view then gains the two columns.

from django.db import migrations, models

from api.inventory_view import CREATE_SQL, CREATE_WITH_ORDER_SQL, DROP_SQL


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0310_modelpack_auto_install'),
    ]

    operations = [
        migrations.AddField(
            model_name='device',
            name='expected_on',
            field=models.DateField(blank=True, help_text='When it should arrive, while its status is a planned one.', null=True, verbose_name='expected on'),
        ),
        migrations.AddField(
            model_name='device',
            name='order_ref',
            field=models.CharField(blank=True, db_default='', default='', help_text='The purchase order or order number it came on.', max_length=128, verbose_name='order reference'),
        ),
        migrations.AddField(
            model_name='inventoryitem',
            name='expected_on',
            field=models.DateField(blank=True, help_text='When it should arrive, while its status is a planned one.', null=True, verbose_name='expected on'),
        ),
        migrations.AddField(
            model_name='inventoryitem',
            name='order_ref',
            field=models.CharField(blank=True, db_default='', default='', help_text='The purchase order or order number it came on.', max_length=128, verbose_name='order reference'),
        ),
        migrations.RunSQL(CREATE_WITH_ORDER_SQL, [DROP_SQL, CREATE_SQL]),
    ]
