"""Custom fields saved as something other than an object go back to empty.

Racks, clusters, VM groups and VM interfaces took any JSON value for
``custom_fields`` (#636). A list or a number has no field names in it, so no
value is lost, and what reads the fields expects an object."""
from django.db import migrations

MODELS = ("Rack", "Cluster", "VirtualMachineGroup", "VMInterface")


def repair(apps, schema_editor):
    quote = schema_editor.connection.ops.quote_name
    with schema_editor.connection.cursor() as cur:
        for name in MODELS:
            table = quote(apps.get_model("api", name)._meta.db_table)
            cur.execute(
                f"UPDATE {table} SET custom_fields = '{{}}'::jsonb "
                "WHERE jsonb_typeof(custom_fields) <> 'object'")


class Migration(migrations.Migration):

    dependencies = [
        ("customization", "0007_repair_blank_json_fields"),
        ("api", "0329_platform_versions"),
    ]

    operations = [migrations.RunPython(repair, migrations.RunPython.noop)]
