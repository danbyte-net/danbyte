---
icon: lucide/refresh-cw
---

# Model packs: updating a pack {#what-a-re-import-changes}

Install a newer version the same way as the first time. **Update available** in the library shows which packs have one. The check lists for each type what is added, changed, removed and kept.

Danbyte finds your type by manufacturer and part number, or by name when it has no part number.

## What changes on a type

| Your value | Then |
|---|---|
| Is what the last version of the pack set | It gets the new value |
| Is empty | It gets the pack's value |
| Was changed by you | It stays, and the check says so |

- New ports and bays are added. One that you removed doesn't come back.
- A port that the pack no longer has is removed only when it came from the pack, you didn't change it and nothing uses it.
- [Copies for a site](../device-catalog.md#local-copies) aren't changed.

The first time a pack finds a type that you already had, it adds what is missing and removes nothing.

**Overwrite with values from the pack** also replaces what you changed. Ports that you made yourself stay in any case.

## What changes on your devices {#template-fields-reach-components}

- When the pack changes a field of a port, such as its type, the port on your devices follows. A port where you had changed that field stays.
- Added and removed ports don't reach your devices. The check counts the devices that differ. Use [**Sync devices**](../device-catalog/components.md#sync-all-devices) on the type.
- Installed modules keep the ports they have. Install one again to get the new ports.

Cables, addresses and history stay. All changes are in the change log with the name of the pack.

### A port becomes a module bay {#port-to-module-bay}

Sometimes a new version turns a fixed port into a bay for a module, such as the stack ports of a Cisco C9300L. Your devices then get the bay. A port that is in use gets a module round it and keeps its cable. A port that isn't in use stays as it is,
and the check lists it. Install the module yourself and choose [**Adopt existing components**](../device-catalog/modules.md#adopting-existing-components), or delete the port.

### Older installations

Ports that didn't follow an earlier import can be updated with a command. Without `--apply` it only lists them.

```bash
.venv/bin/python manage.py sync_type_components --tenant acme --type C9300-48P --apply
```

`--field type,poe_type` limits it to some fields. `--force` also changes ports where it isn't known whether you changed them yourself.

## Stacks {#stack-members}

A pack writes the ports of member 1, such as `GigabitEthernet1/0/1`. When a type can be in a stack, the import puts the number of the member in the names. Ports on member 2 are then called
`GigabitEthernet2/0/1`. If that name is taken, the port keeps its old name and the report lists it.
