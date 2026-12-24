---
icon: lucide/arrow-down-up
---

# Import and export: how it works

How [import and export](../features/import-export.md) are built, and how to add a type. For developers of Danbyte and of plugins.

## The same rules as the API

A row is saved through the serializer and the viewset of its type, so that the API's checks hold: permissions, sites, uniqueness, integrations that are turned off, and who may set a field. What the API refuses, the import refuses for that row. What the API hides from a user isn't in the file, and can't be used as a filter, because a filter would tell the value.

A name is looked up where the row is: an interface on its device, a prefix in its VRF, a rack at its site. When it still fits two objects, the row is refused and not guessed. The export writes the `id` where a name wouldn't find the same object again.

An export that nobody changed imports as no change, for every type (`tests_io_roundtrip`).

## Limits and runs

| | |
|---|---|
| Rows done in the request | 200 (`DIRECT_ROWS`) |
| Rows in a file | 100,000 (`MAX_IMPORT_ROWS`) |
| Rows saved together | 50, or 0.3 seconds (`BATCH_ROWS`, `BATCH_SECONDS`) |
| Export in a request | 5,000 rows (`RUN_EXPORT_ROWS`) |
| Runs at a time | One import and one export for a tenant, two in the installation (`MAX_RUNNING`) |
| Gives its worker back | After 60 seconds when other jobs wait (`SLICE_SECONDS`) |

- Rows are saved together with the count of rows done. After a crash, the run goes on at the first row that wasn't saved. After three tries without getting further it goes row by row, and stops at the one that breaks it.
- The rights of the user are read again for each batch. A run stops when the user or the token that started it is no longer valid.
- *Only if every row is fine* is a check and then an import, and not one transaction. It would hold too many locks for too long.
- An Excel file is limited when unpacked too, because a small file can unpack to a very large one.
- The file is built completely before a download begins, so nobody gets one with rows missing.

Inside a batch, a name is looked up once (`core/batch_memo.py`). Code that is called while saving can use it: `remember(key, [Model, …], ask)`.

To set the same value on many rows outside an import, use `save_many(rows, field=value)` (`api/bulk_save.py`). It writes them with one `UPDATE`, logs each row and sends `post_save` for it, so webhooks, tag rules and the search index follow. A loop of `save()` takes about 10 ms a row. While a whole tenant is deleted, delete hooks for what goes with it should ask `core.tenant_delete.going()` and do nothing.

Other long work can use the same runs: subclass `jobs.runs.Handler`, do one batch in `step()`, and start it with `jobs.runs.create()`.

## Add a type {#extending-it-for-developers-plugins}

Every registered model with a `tenant` column works without code. One that gets its tenant from a parent needs a handler and an entry in `_PARENT_TENANT_PATH` (`api/serializers.py`).

```python
# myplugin/io.py - loaded when Danbyte starts
from api.io import ModelIOHandler, register_io
from auth_api.object_types import register_object_type
from .models import Widget

class WidgetIO(ModelIOHandler):
    model = Widget
    natural_key = ["serial"]          # used when there is no id
    list_columns = ("groups",)        # many-to-many fields, one cell each
    fk_keys = {"vendor": "name"}      # how a relation is written and found
    # override to_row and apply for more

register_object_type("myplugin.Widget", "Widgets", "Plugins")
register_io(WidgetIO())
```

A serializer that hides fields from some users uses `core.hidden_fields.PermissionHiddenFieldsMixin` and names them in `hidden_fields(obj)`. Don't remove fields in `to_representation`: the export can't see it.
