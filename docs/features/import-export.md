---
icon: lucide/arrow-down-up
---

# Import & export

Every list can be saved as a file, changed in a spreadsheet and imported again. You can also bring in your own lists.

| To | See |
|---|---|
| Change many objects in a spreadsheet | [Below](#import-export) |
| Save what you see, for a colleague | [Download a table](#download-a-table) |
| Import interfaces and other ports | [Ports and interfaces](#interfaces-and-other-device-components) |
| Import from NetBox | [Import from NetBox](netbox-import.md) |
| Use a script | [Import and export API](../reference/api/import-export.md) |

## Change objects in a spreadsheet {#import-export}

1. Open a list, set the filters, and choose **Import / Export → Excel (.xlsx)** or **CSV**. To take only some rows, tick them and press **Export**
   in the bar at the bottom.
2. Change the cells, and add rows for new objects. Leave the `id` column as it is. It must be empty for new rows.
3. Choose **Import / Export → Import…** and pick the file.
4. Look at the result of the check: how many are new, how many change, and which rows have errors.
5. Press **Import**.

You need *add* for new rows and *change* for the others, and only rows at your own sites can be changed.

![The import dialog after the check: four rows checked, two new, one to update and one with an error that is named](../assets/lists/import-check.png){ width="560" }

- A row with an error is left out, and the others are imported. **Only if every row is fine** imports nothing then.
- The first 200 rows are checked at once. **Check all rows** checks the rest.
- Columns that aren't in the file don't change. An empty cell empties the field.
- Nothing is deleted by an import.

!!! tip
    Start with an export, also for new objects. It has the right columns.

### Import something new {#the-import-page}

**Integrations → Import** has all types in one place. Pick the **Object type**. The columns are listed, and the required ones are marked. Then upload a
CSV, Excel or JSON file, or paste the text.

## How rows are matched

A row with an `id` changes that object. Without an `id`, Danbyte looks for the object by these columns:

| Object | Columns |
|---|---|
| Prefix | `cidr`, `vrf` |
| IP address | address, `vrf` |
| VLAN | number, `site`, `group` |
| Device | `name`, `site` |
| Rack | `name`, `site` |
| Location | slug, `site` |
| Port or interface | `device`, `name` |

If nothing matches, a new object is added. An empty `vrf` means Global. If `site` isn't in the file at all, it isn't compared. A row that fits two objects is refused.

## What to write in a cell

| Cell | Write |
|---|---|
| Another object, such as the site or VRF | Its name. It is looked up at the site, device or VRF of the row. If a name fits twice, write the `id` |
| `tags` | Names with `;` between them. A tag that doesn't exist is added |
| `custom_fields` | JSON, such as `{"owner":"infra"}` |
| A list | JSON, such as `[]` |

Other objects, such as sites and VLANs, must exist first. Unknown columns are left out.

### Prefixes {#the-prefix-spreadsheet}

| Column | Notes |
|---|---|
| `cidr` | Required, such as `10.0.10.0/24` |
| `status` | `active` unless you write `reserved`, `container` or `deprecated` |
| `site`, `vrf` | Names |
| `vlan` | The number, at the site of the prefix |
| `gateway`, `description`, `tags`, `custom_fields` | |

### IP addresses {#importing-ip-addresses}

On the page of a prefix, **Import / Export** is for the addresses in it. An address that exists elsewhere is moved into this prefix.

### Ports and interfaces {#interfaces-and-other-device-components}

```csv
device,name,type,description,mode,vlan,tagged_vlans,lag
sw-01,ge-0/0/0,1000base-t,Office,access,10,,
sw-01,ge-0/0/1,1000base-t,Trunk,tagged,10,20;30,
sw-01,ae1,lag,Uplink,,,,
sw-01,xe-0/1/0,10gbase-x-sfpp,,,,,ae1
```

- A new device already has the ports of its type. A row with such a name changes that port.
- One row is one port. A range such as `ge-0/0/[0-47]` is refused.
- Put a LAG before its members. `lag`, `parent`, `bridge`, `rear_port` and `power_port` are ports of the same device.
- `tagged_vlans` replaces the whole list.
- Spare parts in stock are found by `id` only.

### What can't be imported

- **Cables** can be changed, but not added, because a row has no place for the ends. The column `type` is the medium, and `cable_type` is the name of the cable type.
- **Cable types** come without the rows under *Sold in*.
- **Cable trays** can be changed, but not added, because a row has no place for the points of the run. A tray is found by its floor plan and name.
- **Modules**, because installing one also adds its ports.
- Fields that the system fills in, such as the number.
- Passwords and keys. They aren't exported either.

## Large files {#large-files}

More than 200 rows are imported in the background. You can close the page, and get a notification when it is done. **Integrations → Import** lists them.

- **Failed rows** saves the rows with errors, with the reason in the last column. Correct them and import that file.
- **Cancel** stops. What was imported stays, and **Continue** goes on from there.
- After a restart of the server it goes on by itself.
- It stops if you lose the permission meanwhile.
- You and the administrators of the tenant can see it. The files are kept for 7 days, the entry for 90.
- A tenant has one import and one export at a time. The next ones wait.

An export of more than 5,000 rows is made in the background too.

| Limit | |
|---|---|
| Rows in an import | 100,000 |
| CSV or JSON file | 200 MB, 500 columns |
| Excel file | 50 MB, 300 MB unpacked, 500,000 different texts |
| Rows in an Excel export | 50,000 |
| Rows you tick for an export | 50,000 |

These need the job queue. Without it, only files of up to 200 rows can be imported.

## Download a table as you see it {#download-a-table}

**Download**, beside **Columns**, saves the table as it is on the screen: the visible columns in their order, the sorting and the filters. Tick rows to take
only those.

| Format | For |
|---|---|
| **HTML page** | Sending to someone. It opens in any browser |
| **Excel**, **CSV** | Your own calculations |
| **Print / Save as PDF** | Paper. For more, see [PDF reports](reports.md) |

!!! warning
    A downloaded table can't be imported again. Use **Import / Export** for that.

## Good to know {#file-formats}

- CSV files can have commas, semicolons, tabs or `|` between the cells, and be saved as UTF-8 or as Excel does it.
- A text that begins with `=`, `+`, `-` or `@` has an apostrophe before it in CSV, so that a spreadsheet doesn't run it. The import removes it.
- Fields that you can't view aren't in the file, such as costs. Importing it leaves them as they are.
- A type of an integration that is turned off isn't offered.
- A new permission can take a minute to show here.

How it works inside: [Import and export: how it works](../architecture/import-export.md).
