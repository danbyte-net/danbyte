"""The starter building materials, seeded per tenant (#648).

A useful starting catalog (deliberate seeds in the contributor guide): what most walls and
ceilings are made of, so a wall can get one on a fresh tenant. Every row can
be renamed, changed or deleted. Migration 0341 seeds the tenants that existed
when it ran; ``bootstrap`` and ``TenantViewSet.perform_create`` call
:func:`seed_builtin_materials` for the rest. A tenant that already has
materials is left alone, so one that was deleted is not brought back.
"""
from __future__ import annotations

# (slug, name, texture, color, thickness_mm)
BUILTIN_MATERIALS = [
    ("concrete", "Concrete", "concrete", "#a3a3a0", 200),
    ("brick", "Brick", "brick", "#a65a45", 110),
    ("drywall", "Drywall", "drywall", "#e7e5e0", 100),
    ("wood", "Wood", "wood", "#b08457", 40),
    ("metal", "Metal", "metal", "#a8adb3", 50),
    ("glass", "Glass", "glass", "#a9cfd8", 12),
    ("coated-glass", "Coated glass", "glass", "#6b8f99", 24),
    ("ceiling-tiles", "Ceiling tiles", "ceiling_tiles", "#ecebe7", 20),
]


def seed_builtin_materials(tenant, *, BuildingMaterial=None) -> int:
    """Create the starter materials for ``tenant`` when it has none. Returns
    the number of new rows."""
    if BuildingMaterial is None:
        from api.models import BuildingMaterial

    if BuildingMaterial.objects.filter(tenant=tenant).exists():
        return 0
    created = 0
    for slug, name, texture, color, thickness_mm in BUILTIN_MATERIALS:
        _, was_created = BuildingMaterial.objects.get_or_create(
            tenant=tenant, slug=slug,
            defaults={"name": name, "texture": texture, "color": color,
                      "thickness_mm": thickness_mm},
        )
        created += int(was_created)
    return created
