---
icon: lucide/list-filter
---

# Saved views

A view is a search and a set of filters with a name. Save it once, and pick it from the **Views** menu of that list.

## Save a view {#saving-one}

1. Filter the list.
2. Open **Views** and choose **Save current filters**.
3. Type a name. Tick **Share** if everyone in the tenant should have it.

Pick it in the same menu. **Clear** goes back to the whole list. When you change the filters of a view, the button says **Edited**, and **Update** saves them in it.

A view has the rows, not the columns. Those are in your [layout](table-preferences.md#customizing-a-table).

## Open a list with a view {#pinning-a-default-view}

Click the pin beside a view. The list then always opens with it. **Show all** shows the whole list once. A link with filters in it is always used first.

An administrator can choose **Pin for everyone** on a shared view. It counts for users without a pin of their own.

## Share {#sharing}

Only the owner can change or delete a shared view. Everyone sees only the rows they can view, so two users can see a different number.

**Customize → Saved filters** has all of them, yours and the shared ones.


## Filters of your own {#advanced-filter-expressions}

**Advanced** at the top of the filters can compare any field. Build it with rows of field, comparison and value, or type it:

```
status = active and (site.name ~ cph or tags ~ core)
due_date < 2026-09-01 and assignees is not empty
weight > 100 or description is empty
tags in (core, edge) and name not matches "^lab-"
```

| Write | Means |
|---|---|
| `=`, `!=` | Is, is not |
| `~`, `!~` | Contains, doesn't contain |
| `<`, `>`, `<=`, `>=` | Numbers and dates |
| `in (a, b)`, `not in (a, b)` | One of these, none of these |
| `matches`, `not matches` | A regular expression. Capital letters count here |
| `is empty`, `is not empty` | |
| `and`, `or`, `( )` | `and` counts before `or`. A new line is `and` |

- A dot goes to a related object: `site.region`, `custom_fields.owner`.
- Put a value with spaces in quotes.
- In the builder, open **Field** and type a part of the name. Enter takes it and goes on to the value.
- The builder can have groups in three levels.

[Compliance rules](compliance/checks.md#scope-and-conditions) use the same.
