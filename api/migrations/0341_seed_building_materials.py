"""Seed the starter building materials for every existing tenant (#648).

The rows are inline so the migration does not change with the runtime list
(``api.building_material_seeds``). A tenant that already has materials is
left alone; a second run changes nothing. Reverse is a no-op: the rows are
the tenant's to keep or delete.
"""
from django.db import migrations

# (slug, name, texture, color, thickness_mm)
MATERIALS = [
    ("concrete", "Concrete", "concrete", "#a3a3a0", 200),
    ("brick", "Brick", "brick", "#a65a45", 110),
    ("drywall", "Drywall", "drywall", "#e7e5e0", 100),
    ("wood", "Wood", "wood", "#b08457", 40),
    ("metal", "Metal", "metal", "#a8adb3", 50),
    ("glass", "Glass", "glass", "#a9cfd8", 12),
    ("coated-glass", "Coated glass", "glass", "#6b8f99", 24),
    ("ceiling-tiles", "Ceiling tiles", "ceiling_tiles", "#ecebe7", 20),
]


def forwards(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    BuildingMaterial = apps.get_model("api", "BuildingMaterial")
    for tenant in Tenant.objects.all():
        if BuildingMaterial.objects.filter(tenant=tenant).exists():
            continue
        for slug, name, texture, color, thickness_mm in MATERIALS:
            BuildingMaterial.objects.get_or_create(
                tenant=tenant, slug=slug,
                defaults={"name": name, "texture": texture, "color": color,
                          "thickness_mm": thickness_mm},
            )


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0340_building_materials"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
