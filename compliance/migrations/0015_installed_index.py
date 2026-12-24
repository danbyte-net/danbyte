from django.db import migrations

# A rule asks for a name on every host, in any case and with "*": one index of the
# names in the form they are compared in.
CREATE = (
    'CREATE INDEX IF NOT EXISTS "compliance_package_name" ON "discovery_hostpackage" '
    'USING gin (UPPER("name"::text) gin_trgm_ops) WHERE "removed_at" IS NULL;'
)
DROP = 'DROP INDEX IF EXISTS "compliance_package_name";'


class Migration(migrations.Migration):
    dependencies = [
        ("compliance", "0014_version_only"),
        ("api", "0157_search_extensions"),
        ("discovery", "0016_windows_parts"),
    ]

    operations = [migrations.RunSQL(CREATE, DROP)]
