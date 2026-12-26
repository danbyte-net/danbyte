---
icon: lucide/table
---

# Lists: how it works

How [lists and columns](../features/table-preferences.md) and [saved views](../features/saved-views.md) are built. For developers of Danbyte.

## Two kinds of lists

The large lists (devices, interfaces, cables, VMs, prefixes, VLANs, circuits, racks, MAC addresses, port use, lifecycle) load one page from the server (`lib/server-list.ts`). The server sorts, searches and counts the filters over all rows, so a page costs the same with 50 rows or 50,000. The count of a filter leaves out that filter's own selection. Ticking one value then never hides the others.

A column that is filled by another request for the rows on the page, such as **Monitoring** or **SLA**, can't be sorted there: the server doesn't have it when it cuts the page.

Other lists load at most 10,000 rows, and IP addresses 1,000 (`lib/list-cap.ts`). They say so when there are more.

## Columns

- The list of extra columns is made from what the rows hold (`GET /api/list-fields/`, `lib/list-fields.ts`). Nobody keeps it up by hand. It adds no data: only what the list already sends.
- A saved layout remembers which columns it knew and which were hidden. A column that is new since then gets its own default: built-in ones are shown, fields and custom fields are hidden.
- Pinned columns (`lib/column-pins.ts`) take at most 60 % of the width, so that there is always something left to scroll. Under 640 px they are ignored.
- Column widths (`lib/column-widths.ts`) are kept in the saved layout, for the resized columns only. The other columns stay automatic. Printing and downloads don't use them.
- Hidden filters are stored like a layout, as `facets-<list>`.

## Filters in the address

`lib/url-filters.ts`. One parameter for each filter, with ids or slugs and never the shown name. A comma in a value is written `\,`. A value that doesn't exist is ignored, so that an old link never shows an empty list. A change replaces the entry in the browser's history, so that Back leaves the list and doesn't undo filters one by one.

A pinned view is applied before the first request, so that a large list isn't loaded twice.

A saved view stores the same parameters. There is no language of its own for each list: the filters come from the columns.

## Filter expressions

`lib/filter-expr.ts` in the browser, and `api/list_table.py` for the lists of the server. Compliance rules use the same builder.

## Many rows

A tick belongs to the id of an object and not to its row. A row that leaves the list loses its tick, so that a bulk action never reaches something the user can't see.

More than 1,000 rows become a background run (`api/bulk_runs.py`, at most 100,000 ids, 50 at a time). What can't, goes from the page in batches, one after another.
