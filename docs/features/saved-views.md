---
icon: lucide/list-filter
---

# Saved views

A view is a search and a set of filters, under a name. Instead of rebuilding
"decommissioning switches in Aarhus" every morning, save it once and pick it
from the **Views** menu on that list.

A floor plan's **Filter** saves the same way, from the **Views** menu on its
bar, under the object type `floorplan` - see
[Filters and saved views](floor-plans.md#filters-and-saved-views).

## Filtering from the table

A badge in a row is a filter you can click. A status, role, family, or any
other facet badge toggles its bucket in the rail exactly like ticking it
there, and a tag chip does the same for its tag - the rail shows the
selection and the badge gains a thin ring. A badge that is a link (a device
name, a VLAN, a site) keeps navigating; only badges that are plain values
toggle. This works on every list with a filter rail, including the embedded
tables on detail pages, a prefix's IPs tab and a range's Addresses tab. The **Monitoring** rollup badge on devices and
prefixes is a facet too: the rail lists the observed states (Up, Degraded,
Down, Stale, Unknown), **Mixed** for a split badge whose checks sit in more
than one state, and **Not monitored** for rows without a rollup; the column
sorts.

## Lists paged on the server

**Devices**, **Interfaces**, **Cables** and **Virtual machines** fetch one
page at a time and leave the work to the server: the page, the sort, the
search box, the rail and the Advanced filter all go to the API, so a list of
40,000 interfaces opens as fast as a list of 40. On these lists:

- the rail's counts cover every matching row, not the page - each facet
  counts the rows the other filters leave, so ticking a value never hides its
  neighbours;
- a column header sorts the whole list, names in natural order (`eth2` before
  `eth10`); a column filled from another request for the page's rows -
  **Monitoring**, **SLA**, **Availability**, **PRTG**, **Ports** - doesn't
  sort and has no facet there;
- the header checkbox ticks the page, and **Select all N** then ticks every
  matching row on every page. Changing a filter clears the selection;
- **Download**, the **SBOM** and the **PDF report** cover every matching
  row, fetched from the server, not just the page;
- the URL keeps the page and the sort too (`?page=3&ordering=-site`), so a
  link or Back lands on the same page. The last page, or a sort by site or
  type, takes about as long as the first page sorted by name;
- the page size is your **Default page size** preference (the **Rows**
  control under the table sets it), up to 1,000.

Catalog and custom-field columns picked from **Columns** sort on the server
too, and the Advanced filter reaches their fields.

## Saving one

1. Filter the list however you like - the search box, the filter rail, or both.
2. Open **Views** in the list's toolbar and choose **Save current filters**.
3. Name it. Tick **Share** if the whole tenant should have it.

The menu then shows your views and the shared ones, with who owns each. Picking
one applies its search and filters; **Clear** puts the list back to everything.
With the [filter rail hidden](table-preferences.md#hide-filters) it stays
hidden, and the **Filters** button counts what the view set.

If you change the filters after applying a view, the button says **Edited** -
what you're looking at is no longer what the view describes. **Update** writes
the current filters back to it (your own views only).

## Pinning a default view

A pinned view is what a list opens with. Hover a view in the **Views** menu
and click its pin (**Pin as default**): from then on, opening that list with
no search and no filter in the address applies the view - on a big list, the
unfiltered first page is never fetched. One view per list is pinned; pinning
another moves the pin, and the pin again (**Unpin**) removes it.

While the list shows its pinned view, a chip next to **Views** says so, with
the pin and the view's name. **Show all** opens the list unfiltered this
once; the pin stays. A link or bookmark that carries a search or filters
always wins over the pin, and changing the filters hides the chip.

Administrators can pin a shared view for everyone in the tenant: **Pin for
everyone** in the view's **⋯** menu. It applies to everyone who has not
pinned a view of their own on that list, and the menu marks it *Default for
everyone*. Setting, moving or removing it is recorded in the change log.
Unsharing a view drops the pins other people (and the tenant) had on it;
deleting a view drops all of its pins.

Every list with a **Views** menu can be pinned.

## Sharing

Views are **private until you share them**. A shared view is visible to everyone
in the tenant, and only its author can rename, redefine or delete it - so a view
your team relies on can't be changed underneath them.

Sharing a view does not share data. Applying it re-runs *your* list request, so
you see the rows you already had access to: the same shared view can show a
site-scoped engineer fewer devices than it shows an administrator, never more.

## Which lists have them

Devices, IPs, prefixes, VLANs, racks, sites, locations, circuits, cables,
clusters, device types, certificates, tunnels, wireless LANs and power feeds.

Views are stored per tenant at `/api/saved-filters/` (`?object_type=device`
lists one list's). Each view says `is_default` (your pin) and
`is_tenant_default` (the tenant's). `POST /api/saved-filters/<id>/pin/` pins
it - `{"scope": "me"}` (the default) for you, `{"scope": "tenant"}` for
everyone, which needs administrator rights and a shared view;
`DELETE /api/saved-filters/<id>/pin/?scope=me|tenant` unpins it.

A list gets saved views by handing the control its object type and its filter
handle - the filters themselves come from the columns the list renders, so
there's no per-model filter language to learn or maintain.

## Advanced filter expressions

The **Advanced** entry at the top of every filter rail holds one expression per
list, edited two ways over the same definition:

- a **builder** - *field · operator · value* rows in groups. Each group
  matches **All** or **Any** of its rows (the toggle at its top);
  **+ Condition** adds a row and **+ Group** a nested group, up to three
  levels, so `a or (b and (c or d))` reads exactly as it looks. Fields come
  from the list's own rows - every value a row carries, two levels deep,
  including ones named like ids (`vlan_id`, `facility_id`); only raw object
  ids are left out - and the value box carries a picker (the chevron on its
  right) listing the values actually present in the loaded rows - pick one
  or type freely. **is any of** / **is none of** take several values,
  comma-separated, and **matches** / **doesn't match** a regular expression.
  The ⓘ next to the dialog title is the operator reference;
- a **typed expression** in a small grammar, for anything deeper than the
  builder shows:

```
status = active and (site.name ~ cph or tags ~ core)
due_date < 2026-09-01 and assignees is not empty
weight > 100 or description is empty
tags in (core, edge) and name not matches "^lab-"
```

`in` compares with each listed value (case-insensitive, like `=`); on a list
field such as tags it matches when any element is one of them, and `not in`
when none is. `matches` is a regular expression and is case-sensitive.
Compliance rules build their scope and conditions with this same builder
(see [Compliance](compliance.md#scope-and-conditions)).

### Managing saved filters

**Customize → Saved filters** lists every view across every list - yours and
the ones shared with this tenant - with the list it belongs to, its
visibility, and its owner. Edit (rename, description, shared) or delete your
own from there; the pencil on a view in any list's dropdown jumps straight to
its edit dialog. The dialog edits the whole view: name, description,
visibility, the search text, the ticked sidebar selections (remove values you
no longer want), and the advanced expression with the full builder. New facet
picks still come from the list itself - apply the view, adjust, **Update**.

A line break also works as `and` - one condition per line reads naturally
and shows up as one builder row each.

The grammar: `field op value`, joined with `and` / `or` (`and` binds tighter;
parentheses override). Fields are dotted paths into the row (`status.name`,
`site.name`, `tags`); a path landing on an object compares its name, and one
landing on a list matches when any element does. Operators: `=` `!=` (or
`is` / `is not`), `~` `!~` (contains), `<` `>` `<=` `>=` (numeric when both
sides are numbers, otherwise text - which orders ISO dates correctly), and
`is [not] empty`. String compares are case-insensitive; quote values with
spaces.

The expression stacks with the facet rail and the search box, counts toward
the header's filter badge, and is captured by saved views - so "core switches
in CPH due this month" can be one shared view.

!!! note "Views and column layouts are separate"
    A view remembers *which rows* you want. [Table columns](table-preferences.md)
    remember *which columns* you want, per table. The two combine.
