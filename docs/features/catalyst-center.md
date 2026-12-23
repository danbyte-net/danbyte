---
icon: lucide/network
---

# Cisco Catalyst Center

Danbyte reads switches, routers, wireless controllers, access points and their
interfaces from Cisco Catalyst Center (earlier called DNA Center). What it finds
waits in a review list: nothing enters the inventory until someone accepts it,
unless you choose the automatic mode.

Danbyte only reads. Its one `POST` asks for a sign-in token.

!!! warning "Preview"
    This integration is written from Cisco's published API documentation and
    tested against a stand-in built from it. It has **not** been tried on a real
    Catalyst Center yet. Start with one building, look at the preview, and
    [send a diagnostics file](#send-a-report) when something is off.

It is written for releases 2.3.5, 2.3.7 and 3.1. The release number decides
nothing: where a controller lacks a newer call, Danbyte uses the older one.

## Before you start

1. A tenant admin turns on **Settings → Integrations → Integrations →
   Catalyst Center**. It is off by default.
2. Most controllers have an internal address. A deployment admin adds it under
   [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed) (or
   `DANBYTE_SSRF_ALLOWLIST`), as for
   [the other integrations](external-sync.md#internal-hosts-and-the-outbound-allowlist).
3. Danbyte must trust the controller's certificate, and the address must be the
   name in it. Turning off **Verify TLS certificate** also works, but then the
   password goes to whatever answers at that address.

### The account in Catalyst Center

Make a user for Danbyte alone under **System → Users & Roles**, with the lowest
role that can read:

- Try the built-in **Observer** role (`OBSERVER-ROLE`). Cisco describes it as
  view only.
- If the connection test answers *Role does not have valid permissions to
  access the API*, make a custom role instead. Set everything to **Read**, or
  **Deny** where Danbyte needs nothing. It needs the network hierarchy, the
  inventory and the use of the APIs.

Danbyte never needs a role that can write. A user limited to some sites works
too: Danbyte then sees only their devices.

## Connecting

**Integrations → Catalyst Center → Add connection** asks for a name, the
address, and the username and password. The address is a name or an IP, with a
port if it is not 443. The password is stored encrypted and never shown again;
when the address changes or certificate checks are turned off, Danbyte asks for
it again.

**Test connection** signs in and tries each kind of data. The overview then
shows the controller's release and what the account may read, with the
controller's own answer where it refused:

| Data | Without it |
| --- | --- |
| Version | Nothing changes. |
| Devices | Nothing can be imported. |
| Sites | Nothing can be imported. |
| Devices per site | New devices wait in review for a site. |
| Interfaces | Devices are imported without interfaces from the controller. |
| Modules | Module bays are filled from the ports and your own choice alone. |

## Import setup

| Step | What you choose |
| --- | --- |
| **Devices** | Which kinds to read, and the role new ones get. The kind is the role Catalyst Center gives a device: access, distribution, core, border router. Wireless controllers and access points are kinds of their own. Also whether to read interfaces and modules. |
| **Sites** | Which buildings are sites. A building with the name or short name of a site is matched; the other buildings with devices start as new sites. An area can be the site instead of its buildings. **Not a site** leaves a building out, with every device in it that is not linked yet. |
| **Fields** | Who is right when both sides have a value. |
| **Preview** | What a first run would do: new, matched, unclear and skipped, with the reason. Nothing is written. Interfaces and exact stack numbers are only read by the sync. |
| **Schedule** | The mode, how often, and when a device counts as missing. |

Try one building first: press **Leave all out** and pick a single site.

### Who is right

| Field | Unless you change it |
| --- | --- |
| Serial number, model, software version | Catalyst Center |
| Name, site, role, management address, stack, interfaces, modules | Danbyte |

A blank in Danbyte is filled either way. **Ask** puts the choice in front of a
person each time. Choosing Danbyte's value keeps that difference quiet until
Catalyst Center says something else.

The software version follows the
[shared rules](lifecycle.md): a value somebody typed or imported is never
replaced.

### Modes

- **Review**: each run proposes, a person accepts.
- **Automatic**: clear changes apply by themselves. Unclear ones wait, and so
  does everything the first run after a setup proposes.
- **Manual**: only on **Sync now**.

## What is read

| From Catalyst Center | Becomes |
| --- | --- |
| Hostname | Name |
| Serial number | Serial number |
| Platform ID | Device type, matched on part number, then model |
| Software version | Software version, with the source *Catalyst Center* |
| Management address | Primary IP, when a prefix contains it |
| Role, family | The kind, and through the setup the role |
| Assigned building or floor | Site |
| Stack members | One device each, in a virtual chassis |
| Interface name, description, admin state, MAC address, MTU | Interface |
| Part and serial number of modules, power supplies and fans | Module in its bay |

Not read: transceivers, speed, VLANs, addresses on interfaces, neighbours, configurations,
clients and health.

### How a device is matched

1. The link from an earlier run.
2. Serial number.
3. Management address, when something else agrees.
4. Name at the same site, with or without the domain.

An address alone proves nothing: private ones are used again at other sites, in
other VRFs and in labs. So for a match by address:

| Besides the address | Result |
| --- | --- |
| The name agrees, or a MAC address on the device's interfaces | Matched |
| Only the type agrees | Matched, as a renamed device. Not for a stack member: a whole closet has the same type. |
| Nothing agrees, or another device has the name | **Unclear match** |
| Another site, another VRF, or another name and another type together | **Unclear match**, whatever else agrees |
| Both have a serial number and they differ | No match: the address moved on |

A device with the right name at the right site is preferred over one that only
has the address.

When several devices fit, or the name fits but the serial number does not, the
row is an **Unclear match** too. Pick the device, or press **Add as new
device** when it is none of them. An unclear match is never part of **Accept …
ready** or the automatic mode.

The serial number also recognises a device that was renamed, or removed and
added again, in Catalyst Center. New hardware behind the same entry shows up as
a changed serial number.

### Stacks

Each member of a stack is a device of its own with its own serial number. New
ones are named after the stack and their number, `sw-core-2`. The first one
accepted makes the virtual chassis; the others join it. Ports go to the member
their number names, and what belongs to the whole stack, such as VLAN
interfaces, to the active member.

When the controller gives no member details, the numbers follow the order of the
serial numbers.

### Interfaces

`Gi1/0/1` and `GigabitEthernet1/0/1` are the same port. A port the device
already has, from its type or by hand, keeps its name and gets the missing
values. Only ports it lacks are added. None is ever removed.

### Modules, power supplies and fans

A device type from a [3D pack](../dcim/model-packs.md) or the device library has
module bays: a network module, power supplies, fans, line cards. The import fills
the empty ones. What it knows about a bay comes from one of these, the first that
applies:

| Shown as | Means | Installed |
| --- | --- | --- |
| **Controller** | Catalyst Center reports the part, usually with its serial number. | Always |
| **Ports** | Exactly one module that fits the bay, of the device's own family, has the ports that were read, all of them and no others. | Always |
| **Remembered** | Somebody chose it for this device model before. | When confirmed, and in Automatic |
| **Likely** | The ports fit, with a doubt: several modules have them and this one is of the device's family, or only another family's module does. | When confirmed |
| **Only fit** | A fan bay that takes one type of fan. | When confirmed |

Power supplies are never guessed. A bay nothing is known about stays empty, and
that never holds up an accept.

**Accepting asks once per device model.** The dialog lists the models in this
accept that have empty bays, those with most devices first. Each line says what
is known, such as *C9300-NM-8X on 96*, and a picker with the types that fit sets
the rest. It never changes what the controller reported or the ports proved. What
you pick is offered again next time. A single change shows the same per bay, and
there you may overrule everything.

A module goes in as on the [device page](../dcim/devices.md), and is removed
there. Its ports are the ports already there: they keep their settings, and
`Te1/1/1` takes the module's spelling, `TenGigabitEthernet1/1/1`. A module that
does not go in, because a port has another type for one, leaves its bay empty and
says why; the device is accepted.

For devices already in Danbyte the empty bays are a change called **Modules**, so
switches accepted earlier can be done in one go. A module somebody put in is
never removed or replaced. A missing serial number is filled in. Another serial
number in the same bay is a change of its own, **Swapped modules**, that asks
unless Catalyst Center owns the modules. A bay you leave empty is not offered
again until the controller names something for it.

Catalyst Center has no call for the modules of all devices, so reading them takes
one or two per device. Danbyte asks only for devices whose type has bays: first
the new and changed ones, then those not read for a week, at most 300 in one
run. The first syncs of a large network therefore bring the modules in portions.

On the device page, an empty bay that the device's own ports explain says
**Suggested**, with **Install** beside it.

## Review

Filter on the left by change, site, kind and state. **Accept … ready** accepts
everything the filters show that needs no choice, so filtering on a site accepts
that site.

More than ten changes are accepted in a
[background run](import-export.md#large-files): close the page and it goes on.
Where the button was, the page counts along, "Accepting 312 of 796…", also after a
reload and for everybody else who sees the review list. Open it for the details.
Whoever started it, or a tenant administrator, can **Stop** it; what was accepted
stays. At the end the page, and the bell of whoever started it, say how many were
accepted, need a choice or failed. **Show** lists only what was not accepted,
also when a later sync has compared it again.

A connection has one accept at a time. A sync may read Catalyst Center meanwhile,
but it compares only once the accept is through; until then its run says
**Paused**. An accept started while a sync compares waits for it.

| Change | Accepting it |
| --- | --- |
| **New site** | Makes the site. Accept it before its devices; in bulk that happens by itself. |
| **New device** | Adds the device with its interfaces, address and stack. |
| **Matched** | Links the device, fills blanks and sets the fields Catalyst Center owns. |
| **Changed** | The same, for a device that is linked. |
| **Unclear match** | Pick the device, or add it as new, first. |
| **Missing** | Sets the status you choose, *Offline* unless you change it, and unlinks. The device stays. |

**Ignore** hides a row until Catalyst Center's side changes.

A device is **Missing** after it was gone for the number of days in the schedule.
The clock only runs on a sync that got every device the controller counts.

**Unmatched models** lists each model without a device type once, and each
reported module, power supply or fan without a module type. **Find in the
library** searches the [device library](../dcim/model-packs.md#browse-the-library)
for it. After adding the type, the model leaves this list and the next sync
proposes it. A Catalyst 9000 ordering code (`C9300-48P-A`) without a type of its
own takes its hardware's (`C9300-48P`).

## Linked devices

**Linked** lists which device each record in Catalyst Center is. Filter it by
state (present or missing), site, type, role, reachability, stack and how it was
matched. Reachability is what Catalyst Center said when the last sync saw the
device. **Unlink** leaves the device as it is on both sides.

## Runs

The **Runs** tab lists each run with what it read, found and skipped. One odd
device never stops a run: it is skipped with a reason.

Cisco documents 100 calls a minute for some of the calls. Danbyte stays under
that. When the controller still answers that its limit is reached, a short wait
is sat out; otherwise the run is **Paused** and goes on from the same place by
itself, also in Manual mode. What was read is kept for 12 hours.

A refused login is not tried again before the next scheduled run, so it does not
lock the account.

## Send a report

1. Run **Test connection**, and a sync if you got that far.
2. Press **Download diagnostics** on the connection.
3. Read the file. It is plain JSON.
4. Attach it to a [GitHub issue](https://github.com/danbyte-net/danbyte/issues)
   with what you expected and what you saw.

| In the file | Not in the file |
| --- | --- |
| Danbyte's and the controller's version | The controller's address, the username and password |
| The calls made, with status and time | Tokens |
| Counts: devices, sites, new, matched, skipped and why | Device, site and interface names |
| Field names and types in the answers, and which ones were not expected | IP and MAC addresses, serial numbers |
| Words from fixed lists, such as a role or a state | Descriptions and other free text |
| Models without a device type | The controller's error texts |

The names Danbyte knows from the connection are taken out once more before the
file is written. Still read it before you share it.

## Permissions

| To | Needs |
| --- | --- |
| See connections | `view` on *Catalyst Center connections* |
| Test, set up, sync, download diagnostics | `change` on it |
| See the review list | `view` on *Catalyst Center changes*, and on the devices in it |
| Accept | `change` on it, and the right to add or change the device, site, address, virtual chassis, interface or module it touches |
| See links | `view` on *Catalyst Center linked devices* |

People limited to some sites see and accept only the rows of those sites. The
site roles do not include these types; grant them separately.

## API

| Call | Purpose |
| --- | --- |
| `/api/catalyst-connections/` | Connections. `username` and `password` are write-only. |
| `POST /api/catalyst-connections/<id>/test/` | Test. Always 200, with `status`, `version` and `checks`. |
| `GET /api/catalyst-connections/<id>/diagnostics/` | The diagnostics file. |
| `GET /api/catalyst-connections/<id>/places/` | Areas and buildings with device counts. |
| `GET, PUT /api/catalyst-connections/<id>/setup/` | The import setup. |
| `POST /api/catalyst-connections/<id>/preview/` | What a setup would propose. |
| `POST /api/catalyst-connections/<id>/sync/` | Queue a run. |
| `GET /api/catalyst-connections/<id>/runs/`, `…/models/` | Runs, and models without a type. |
| `GET /api/catalyst-connections/<id>/accepting/` | The accept going on, else the last one, as `run`. `?ids=1` adds the changes it has not come to. `?left=<run id>` answers the changes that run could not accept, for a week. |
| `/api/catalyst-changes/` | The review list: `accept`, `pick` (a null `device_id` makes it a new device), and up to 50 ids with `accept-selected`, `ignore-selected`, `restore-selected`. `accept-selected` with `"background": true` takes up to 10,000 ids of one connection: more than 10 start a background run (`202` with `run`), or answer `409` when one is going on. `module-models` answers what an accept of some ids asks about modules; `modules` on an accept is the answer. |
| `/api/catalyst-links/` | Linked devices. `DELETE` unlinks. |

Every change an accept makes is in the change log with the cause *Catalyst Center
sync*.
