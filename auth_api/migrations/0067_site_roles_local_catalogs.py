"""Device roles, platforms, device profiles and label templates gain locality
under enhanced site separation (0.22).

Each is now local to a site or global, like device types. Site viewers and a
silo editor's ``- catalog view`` already read roles, platforms and profiles
(0029, 0041). As in 0060, no role built before changes here: a site editor
role made while separation is on writes its sites' local entries of these
four catalogs only once it is made again. Writing them into an older editor
grant could not tell whether separation is still on - with it off, a site
limit does not narrow a catalog, so the grant would write the tenant's whole
catalog. This migration records the new catalog types for the frozen lists
later migrations are checked against.

Nothing is written; reverse is a no-op.
"""
import importlib

from django.db import migrations

_0064 = importlib.import_module("auth_api.migrations.0064_site_roles_planned_changes")

NEW_TYPES: list[str] = []
NEW_CATALOGS: list[str] = []
CATALOG_TYPES = {"devicerole", "platform", "deviceprofile", "labeltemplate"}
KNOWN = _0064.KNOWN | CATALOG_TYPES


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0066_userprofile_home_site"),
        ("api", "0317_labeltemplate_owning_site"),
        ("profiles", "0002_deviceprofile_owning_site"),
    ]

    operations = []
