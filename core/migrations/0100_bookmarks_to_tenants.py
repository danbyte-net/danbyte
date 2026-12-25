"""Saved pages of one object get the tenant of that object. Saved lists with
filters stay in every tenant: nothing says in which one they were saved."""
import re

from django.db import migrations

OBJECT = re.compile(
    r"/([a-z-]+)/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:[/?#]|$)")
MODELS = {
    "devices": ("api", "Device"), "racks": ("api", "Rack"), "sites": ("api", "Site"),
    "locations": ("api", "Location"), "regions": ("api", "Region"),
    "prefixes": ("api", "Prefix"), "ips": ("api", "IPAddress"), "vlans": ("api", "VLAN"),
    "vrfs": ("api", "VRF"), "clusters": ("api", "Cluster"),
    "virtual-machines": ("api", "VirtualMachine"), "circuits": ("api", "Circuit"),
    "cables": ("api", "Cable"), "contacts": ("api", "Contact"),
    "floorplans": ("api", "FloorPlan"), "aggregates": ("api", "Aggregate"),
}


def to_tenants(apps, _schema_editor):
    Bookmark = apps.get_model("core", "Bookmark")
    for row in Bookmark.objects.filter(tenant=None).iterator():
        found = OBJECT.match(row.url)
        if not found or found[1] not in MODELS:
            continue
        try:
            model = apps.get_model(*MODELS[found[1]])
        except LookupError:
            continue
        if not any(f.name == "tenant" for f in model._meta.fields):
            continue
        tenant = model.objects.filter(pk=found[2]).values_list("tenant_id", flat=True).first()
        if tenant:
            row.tenant_id = tenant
            row.save(update_fields=["tenant"])


class Migration(migrations.Migration):
    dependencies = [("core", "0099_bookmark_tenant"), ("api", "0327_software_services")]
    operations = [migrations.RunPython(to_tenants, migrations.RunPython.noop)]
