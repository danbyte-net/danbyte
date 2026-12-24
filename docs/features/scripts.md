---
icon: lucide/scroll-text
---

# Scripts

A script is Python that you write in Danbyte, to change many things at once or to make a report. It runs when you press a button or at set times, and can do only what the person may do that it runs as.

## Write one {#writing-one}

1. Open **Integrations → Scripts** and press **New script**.
2. Type a name and the code:

    ```python
    """Core devices without a serial number."""
    from danbyte_sdk import db, run

    missing = [d for d in db.list("devices", role="core") if not d["serial_number"]]
    run.log(f"{len(missing)} without a serial number")
    run.output_csv("no-serial", missing, fields=["name", "site_name"])
    ```

3. Save, and press **Run**.

`db` reads and changes data, and `run` is for parameters, the log and files. All calls are in the [Script SDK](../reference/scripts-sdk.md). The [assistant](assistant.md) can write one for you.

!!! tip "To compare with another system, use `db.each`"
    `db.list` can miss objects when others are deleted while it reads. [Why](../reference/scripts-sdk.md#each)

### Parameters {#parameters}

Add them under **How it runs**, and the script asks for them when you press **Run**. Read one with `run.param("site")`.

## See what it did {#runs-and-files}

Each run has a page with the log, the parameters, the code as it was then, and the files it made. A running one can be stopped there. **Versions** has the older code, and **Restore this version** brings it back.
{ #versions }

## Run it by itself {#schedules}

On the **Schedule** tab, choose hourly, daily, weekly or monthly. It then runs as its owner. **Keep runs** says how many old ones stay.

## Who can use it {#sharing}

A new script is only for you. On the **Sharing** tab, choose users, groups or everyone in the tenant. They also need the [permissions](#permissions).

## What it may do {#what-a-script-may-do}

| Setting | |
|---|---|
| **API access** | Change things, only [propose changes](change-sets/propose.md), or only read |
| **Runs as** | The person who runs it, or its owner |
| **Timeout** | It is stopped after this. 5 minutes at first, at most an hour |

With the owner, everybody who may run it gets the owner's view. So only the owner, or somebody with *trust*, can choose that or change such a script.

It runs in a sandbox: it reaches the Danbyte API and its own folder, but no files of the server and mostly no network. The first line of the log says how. To let scripts reach your devices, see [Script sandbox](../reference/settings.md#scripts-danbyte_script_sandbox).
{ #what-a-sandboxed-script-cannot-do }

### Trusted scripts {#trusted-scripts}

A trusted script has no sandbox and can use the database directly. That is faster for thousands of objects:

```python
from danbyte_sdk import orm, run

for device in orm.objects("device").filter(status__slug="active"):
    run.log(device.name)
```

`orm.objects()` only has what the user may see. `orm.model()` has everything.

!!! danger "Trust is as much as a login on the server"
    A trusted script can do all that Danbyte can on the server. Give *trust* only to people who may have that.

When somebody without *trust* changes the code, the script isn't trusted any more.

## Use it to deploy {#as-a-deploy-target}

An [automation target](automation-targets.md) can start a script from the **Deploy** button of a device. The script needs a parameter named `device_ids`:

```python
ids = run.param("device_ids") or []
if isinstance(ids, str):      # typed by hand
    ids = [ids]
```

It succeeds when the script ends without an error.

## Permissions {#permissions}

| To | You need |
|---|---|
| See, make, change, delete scripts | *view*, *add*, *change*, *delete* on scripts |
| Run or stop one | *run* |
| Mark one as trusted | *trust* |
| Share with everyone in the tenant | The permission to publish scripts |

If a run stays waiting, the [workers](../getting-started/run-the-server.md#background-workers) aren't running.

How it works inside: [Automation: how it works](../architecture/automation.md#scripts).
