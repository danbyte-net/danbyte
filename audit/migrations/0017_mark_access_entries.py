from django.db import migrations

# The few entries about accounts there were before 0.22 (a superuser made, a
# password changed, a bulk delete) had no tenant, so nobody could read them.
SQL = """
UPDATE audit_changelogentry
   SET access = TRUE,
       about = '{}',
       about_tenants = CASE WHEN tenant_id IS NULL THEN '{}'::varchar[]
                            ELSE ARRAY[tenant_id::text]::varchar[] END
 WHERE object_type IN ('auth.user', 'auth.group', 'auth_api.objectpermission',
                       'planning.approvalrule', 'auth_api.siteaccessgroup')
"""


class Migration(migrations.Migration):

    dependencies = [("audit", "0016_access_entries")]

    operations = [migrations.RunSQL(SQL, migrations.RunSQL.noop)]
