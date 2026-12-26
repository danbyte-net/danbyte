---
icon: lucide/app-window
---

# Applications: how it works

How [applications](../features/applications.md) and their [flows](../features/application-flows.md) are built, and why.
For developers of Danbyte.

| Module | What it does |
|---|---|
| `api/applications.py`, `api/application_groups_api.py` | Cycles, and what a group installs and takes away |
| `api/flow_requirements.py`, `api/flow_requirements_api.py` | Turns requirements into flows |
| `api/flow_names.py`, `core/hidden_fields.py` | Which names a reader may see |
| `frontend/src/components/application-map/` | The map |

## Groups

An install from a group is *untouched* while its version is the group's, it names no service and its cycle wasn't set by
hand. Only those follow the group. What somebody has edited is theirs, and stays when the group goes. If another group
on the host has the same application, that one takes the install over.

An application that the host already has gets no second install.

## Requirements {#requirements}

A requirement is resolved into ordinary flows, so that everything that reads flows works without knowing about it. Each
flow keeps the pair it stands for in `binding_key`: the address, range or prefix and the host behind each end, by id.

The flows follow every change that moves an end: an install, an address, a primary address, a site, a service or the
requirement itself. It happens after the commit. Up to about 250 pairs are done at once (`INLINE_PAIRS`), larger ones by
a job that reads everything again by id. A sweep each night corrects what was written without the usual save.

| Rule | Why |
|---|---|
| Only the host's own installs count, not child applications | *Hosts of Broker* has to mean what it says |
| A host is never paired with itself | |
| Edited fields are listed in `overridden_fields` | The requirement leaves exactly those alone |
| Deleting a flow leaves the pair out | Else it would be back at the next change |
| An edited flow that no longer applies becomes ordinary | Somebody put work into it |
| Too many pairs make none | A mistake in a requirement could otherwise write a million rows |

The change log has the user who made the change that caused it, and the cause: *Requirement 'WMS to Broker': WMS client
installed on wms-07*.

## Hidden names {#hidden}

A generated flow is named after its hosts. Its name would tell a user of one site about hosts at another. So the name is
masked wherever it is read: lists, search, exports, templates, the map, the change log and journal. Search matches what
the reader sees, not what is stored.

The stored history isn't changed. Saving a form that has the masked name keeps the stored one. A flow that you rename
has your name, and isn't masked.

`binding_key` is `null` for a reader who may not view what it names.

## The map

It uses the cards, lines and export of the [topology](../features/topology.md) diagram. Filters, the view and moved
cards are in the address, so that a link shares the map. An application's color is that of its first colored tag, else
one of twelve by its id, so it is the same on every load. Hidden cards are kept in the browser.
