---
icon: lucide/table
---

# Lists and columns

Every list in Danbyte works the same way. Here is how to choose the columns, filter, sort and tick rows.

| To | See |
|---|---|
| Save a set of filters under a name | [Saved views](saved-views.md) |
| Save the list as a file | [Import & export](import-export.md#download-a-table) |
| Change many rows in a spreadsheet | [Import & export](import-export.md) |
| Give your colleagues a layout | [Layouts for others](#shared-defaults-administrators) |

## Choose the columns {#customizing-a-table}

1. Press **Columns** above the table.
2. Tick the columns you want under **Available**, and untick the others under **Shown**.
3. Drag a column to move it.
4. Press **Save**.

**Reset** goes back to the layout you started with. Your layout is only for you, in all browsers.

![The Columns menu: the shown columns with a tick, a grip to drag them and a pin](../assets/lists/columns.png){ width="380" }

**Available** has every field of the object, those of related objects such as the region of a site, and your
[custom fields](tags-and-custom-fields.md).


Press the pin beside a column to keep it at the left when you scroll sideways.

### Change the width {#column-width}

Drag the right edge of a column head to make the column wider or narrower. Double-click the edge to go back to the automatic width.
**Reset** in the **Columns** menu does this for all columns.

With the keyboard: go to the edge with ++tab++, press ++left++ or ++right++ to change the width, and ++enter++ for the automatic width. ++up++ and
++down++ go to the edge of another column.


## Filter {#filter-rail}

The filters are at the left. The number beside a value is how many rows have it.

- Tick several values of one filter to find rows with one of them.
- Click a status, role or tag in the table to filter by it.
- Point at the name of a filter and click the eye to hide it. **Hidden filters** at the bottom brings it back.
- **Advanced** makes [filters of your own](saved-views.md#advanced-filter-expressions), for any field.
- The search box above the table searches the whole list.

### Hide the filters {#hide-filters}

The **Filters** button or ++shift+f++ hides the filters and shows them again. While they are hidden, its number says how many are on, and
**Clear** turns them off. To have them over the table, turn on **Show filters over the table** under
[**Preferences → Display → Tables**](../reference/app-settings.md#prefs-tables).


### Send a filtered list {#filters-and-links}

The filters are in the address of the page. Copy it to send the list, or save it as a bookmark:

```
/devices?status=active,planned&role=leaf&tag=core&q=sw-01
```

Several values have a comma between them. `util=80..` means 80 or more. Values that don't exist are ignored.

### Tags {#tags}

Click a tag in a list to filter by it. On the page of an object, it opens the list of all objects of that kind with the tag. The arrow beside a ticked tag shows
objects of every kind.

## Sort {#sorting}

Click the head of a column, and click again to turn it round. Names are sorted as you count: `Ethernet1/2` comes before `Ethernet1/10`. Columns such as
**Monitoring** and **SLA** can't be sorted in the large lists.

## Tick rows {#selecting-rows}

Tick rows to get a bar with **Edit**, **Export**, **Delete** and more. The box at the top ticks the page. **Select all** then takes everything the filters show, at
most 50,000 rows. A row that you filter out loses its tick.

### Many rows {#large-selections}

More than 1,000 rows are changed or deleted in the background. You can close the page, and the bell tells you when it is done. **Integrations → Import** lists it, with
**Cancel**. If something is refused, it stops there. What was done stays, and the rest is still ticked.

**Rename** and **Clone** for ports take at most 1,000 at a time.

## Large lists {#very-long-lists}

Most lists load one page at a time, and search all rows. Some smaller ones load at most 10,000 rows, and IP addresses 1,000. A line above the table then says *Showing the
first 1,000 of 40,960*. Filter counts and downloads have only these. Use the search to reach the others.

## Layouts for others {#shared-defaults-administrators}

You can give your colleagues a layout under **Settings → Tables & menu**.

| Card | Does |
|---|---|
| **Table layouts** | **Publish my columns** gives everyone in the tenant your columns of one table. **Lock** doesn't let them change it |
| **Layout presets** | A named set of layouts for everyone, for groups or for users |

### Add a preset

1. Set your own tables the way they should be.
2. Press **Add preset**, type a **Name** and pick the tables.
3. Choose who gets it.
4. Save.

A preset is only where someone starts. Who has saved a layout of their own keeps it. **Delete the users' own layouts** removes theirs, and first says how many.

If several layouts reach someone, the first of these is used:

1. a locked layout
2. their own
3. a preset for them
4. a preset for one of their groups, the lowest **Weight** first
5. a preset for everyone
6. a layout you published
7. the one from Danbyte

Only an administrator of all tenants can make presets. A tenant administrator can publish and lock.

Use the API: [Lists API](../reference/api/lists.md). How it works inside: [Lists: how it works](../architecture/lists.md).
