---
icon: lucide/braces
---

# Script SDK reference

Everything a [script](../features/scripts.md) can import. The package is
`danbyte_sdk`; it needs nothing installed and works the same in a
sandboxed and a trusted run.

```python
from danbyte_sdk import db, run
```

## `db` - the data

`db` talks to the Danbyte API with the run's token, so every call is scoped
to the account the run belongs to and shows up in the change log under that
name. Object types are the API's own names; `"device"` and `"devices"` both
work.

| Call | Does |
|---|---|
| `db.list(type, **filters)` | Every matching object, in the list's own order, following pagination 1,000 rows a request, so the API's page cap never cuts it short. Filters are the query parameters the UI uses, e.g. `db.list("devices", site="aarhus", status="active")`. `limit=` caps the result. |
| `db.each(type, **filters)` | Every matching object, one at a time, in order of id. Use this for a sync. |
| `db.get(type, id)` | One object by id. |
| `db.create(type, data)` | Create, returning the new object. |
| `db.update(type, id, data, version=)` | Partial update, returning the object. |
| `db.delete(type, id, version=)` | Delete. |
| `db.search(q, type=, limit=)` | The global search, same ranking as the palette. |
| `db.request(method, path, params=, data=)` | Any other endpoint, for the things the helpers do not cover. |

### Reading everything for a sync {#each}

Use `db.each` when the script must have every object: a sync to another system,
a comparison, anything that acts on what is missing.

```python
here = {device["name"] for device in db.each("devices")}
gone = known_elsewhere - here
```

`db.list` counts pages by number. If objects are deleted while it reads, the
later ones move up a page and it misses some; if objects are added, it can
return one twice. A sync then sees a device that is there as removed. `db.each`
reads with a [cursor](api.md#cursor) and continues after the last object it got,
so every object that was there the whole time comes exactly once. It also holds
one page in memory instead of the whole list.

`db.each` returns objects in order of id and takes no `ordering`. For a report
where the order matters, use `db.list`. Against an install older than 0.22, and
on the few lists that have no cursor, `db.each` reads by page number too.

### Not overwriting someone else's change {#versions}

`db.get` and `db.update` answer a dict with a `version`. Pass it
back, and a write to an object that changed since is refused:

```python
device = db.get("devices", device_id)
try:
    db.update("devices", device_id, {"serial_number": serial}, version=device.version)
except ApiError as exc:
    if exc.status != 412:
        raise
    run.log("changed meanwhile:", [f["label"] for f in exc.detail["fields"]])
```

`exc.version` is the version the object is at now. Rows of a list have no
version. See [the API reference](api.md#edit-versions).

### Errors

A failed call raises `ApiError` with `status` and `detail`:

```python
from danbyte_sdk import ApiError, db, run

try:
    db.create("devices", {"name": "sw-01"})
except ApiError as exc:
    if exc.status == 403:
        run.fail("This script's account cannot create devices.")
    raise
```

A `429` (more large pages in flight than the run's token may have, see
[Pagination](api.md#pagination)) is retried after the server's
`Retry-After` before it reaches you as an `ApiError`.

A filter the list does not know is an error from 0.20: `db.list("ips",
device_id=…, foo=1)` raises `ApiError` with status `400`, naming `foo`, the
filters the list takes and a `hint` for the one you probably meant (in 0.19
it was ignored, and `db.list("ips", device_id=…)` once answered every
address because the filter is `device`). Pass `strict=0` to have an unknown
filter ignored instead; see [Unknown query parameters](api.md#unknown-query-parameters).

## `run` - the run

| Call | Does |
|---|---|
| `run.params` | Every parameter as a dict. |
| `run.param(name, default=None)` | One parameter. |
| `run.log(*parts)` | A timestamped line in the run log, flushed at once. Plain `print` works too. |
| `run.fail(message)` | End the run as failed with that message, no traceback. |
| `run.output(name, content)` | Write a file for download. Text or bytes. |
| `run.output_csv(name, rows, fields=None)` | A CSV from dicts or sequences. The header comes from `fields`, or the first row's keys. A cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading apostrophe, so it opens as text in a spreadsheet. |
| `run.output_json(name, data)` | A JSON file, pretty-printed. |
| `run.id` | This run's id. |

Output names are reduced to a plain filename, so a script cannot write
outside its own run directory.

## `orm` - trusted scripts only

```python
from danbyte_sdk import orm
```

Importing it in a sandboxed run raises with a message pointing back at
`db`.

| Call | Does |
|---|---|
| `orm.objects(slug)` | A queryset of that type, already restricted to what the run-as account may view, and filtered to the run's tenant. |
| `orm.model(slug)` | The model class itself. No scoping - it is the whole table. |

## Limits

| Limit | Value |
|---|---|
| Wall-clock timeout | The script's own setting, five minutes by default, an hour at most |
| Memory | 1 GB of address space |
| Log kept | 512 KB, then truncated with a note |
| Output files | 200 files, 64 MB in total |

Exceeding the log or file limits truncates rather than failing the run;
exceeding time or memory stops it.

## Running one outside Danbyte

The same package works from a terminal against any install, which is handy
while writing:

```bash
export DANBYTE_URL=https://danbyte.example.com
export DANBYTE_TOKEN=dbt_…        # a normal API token
python my_script.py
```

`run.output_*` needs a run directory, so set `DANBYTE_OUTPUT_DIR` to a
folder you can write, or leave the output calls out while testing.
