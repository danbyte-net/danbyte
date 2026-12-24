---
icon: lucide/boxes
---

# Inventory: how it works

How the [inventory](../dcim/stock.md) is built, with the reasons. For developers of Danbyte. Modules are in `api/`.

- **A part is one row wherever it is.** It has a device, or a site with an optional location. The database refuses both and neither. A move changes the row, so the serial number, history and tags stay.
- A transceiver is an inventory item that points at an interface, and not a model of its own. It then has a status, a journal and a change log like every other part.
- A module and the item it becomes in stock have the same id. The history of the unit is then one history.
- When the interface goes, the item stays and loses its port. The transceiver was pulled out and didn't disappear.
- A move sets the status, so that it stays right without work. When a tenant deleted that status, the part keeps the one it had.
- The list reads a database view over items and modules (`api_inventory_entry`). A migration that changes a column the view reads must drop the view and make it again. `core.tests_migration_safety` checks it.
- The report has at most 20,000 rows. The rest are counted.

## Pluggables

- A field that a user changed is listed in `hand_edited`, and an import leaves it alone. Saving the same value again marks nothing.
- Usage is worked out from ports and records, not from what is drawn. A port is then listed also when its device has no 3D model.
- A part that is in use at a port the reader can't view still can't be deleted.

## Tests

`api/tests_inventory.py`, `api/tests_stock.py`.
