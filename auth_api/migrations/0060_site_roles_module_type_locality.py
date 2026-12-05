"""Module types gain locality under enhanced site separation (#559).

A module type is local to a site or global like a device type, and its
interface, power, rear and front port templates take its locality. Site
viewers and an editor's ``- catalog view`` already read all of them (0029,
0055, 0059), so no role built before changes here: an editor role built while
separation is on gets write on its sites' local module types only when it is
made again, as with the device-type templates in 0034. This migration records
the new catalog types for the frozen lists the later ones are checked
against.

Nothing is written; reverse is a no-op.
"""
import importlib

from django.db import migrations

_0059 = importlib.import_module("auth_api.migrations.0059_site_roles_module_front_rear_ports")

NEW_TYPES: list[str] = []
NEW_CATALOGS: list[str] = []
CATALOG_TYPES = {
    "moduletype", "moduleinterfacetemplate", "modulepowerporttemplate",
    "modulerearporttemplate", "modulefrontporttemplate",
}
KNOWN = _0059.KNOWN | CATALOG_TYPES


class Migration(migrations.Migration):
    dependencies = [
        ("auth_api", "0059_site_roles_module_front_rear_ports"),
        ("api", "0303_moduletype_owning_site"),
    ]

    operations = []
