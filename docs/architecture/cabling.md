---
icon: lucide/cable
---

# Cabling: how it works

How [cables](../dcim/cabling.md) and [dependencies](../dcim/dependencies.md) are built, with the reasons. For developers of Danbyte. Modules are in `api/`.

## Ends of a cable

A `CableTermination` points at exactly one port. `cable_points.py` has the list of kinds once, with what each may be connected to. The traces and the topology both read it, so that they can't disagree. A kind that is missing there breaks both.

- An end has one kind of port. An interface and a power port at the same end is a mistake, because no cable is half of each.
- Cables from before a rule can still be read and changed. The check is made when the ports of an end change.
- When the last port of an end is deleted, the cable goes too. A cable with one end says nothing.

## Going through a device

| From | To | |
|---|---|---|
| Front port | Its place on the rear port, and back | One to one |
| Power outlet | The inlet that feeds it | One |
| Inlet | Nothing | One inlet feeds many outlets, and choosing one would be made up |
| Splitter | All outputs | See [Fibre strands](fiber-strands.md) |
| Console and aux ports | Nothing | The connection ends there |

## Proposing cables on a floor plan

`cable_connect.py`. A port is free when it has no cable, reservation or *Mark connected*, and is enabled. Two ports fit when their kinds, their media and, if both are known, their speeds agree. An unknown medium fits everything, because an empty field isn't a no.

Between two switches, ports marked as uplink come first, then the faster ones, then the last ones by number, where uplinks usually are. A device counts as a switch from eight physical interfaces.

## Uplinks

`is_uplink` and `never_uplink` are two fields for one choice of three. Neither means automatic. A port that a user set is never changed by discovery.

## Dependencies {#dependencies}

`dependencies.py`, `dependency_impact.py`, `dependency_suggest.py`.

- All writes go through one function, which locks the tenant's dependencies. Two users who save at the same time can't make a circle together.
- The database refuses a second row between the same two devices, in either direction. A peer is stored the same way round whichever device was picked first.
- The graph is kept in the cache with a version, and the version changes when a transaction is done.
- A device is down when every device of one of its groups is down. Less redundancy doesn't go further down, because the device still works.
- What fails is worked out over all dependencies and only then limited to what the reader may view. Otherwise the same device would be down for one user and up for another.
- The tree has at most 1,000 devices, and the list of what fails at most 5,000.
- A suggestion walks from the core outwards. A device the reader may not view is a dead end and is never walked through. Several devices above at the same distance become one group, `auto-<core>`.
- The six media are seeded once, so that the first form has something to choose. A tenant that has media never gets them again, also not one that was deleted.

## Tests

`api/tests_cable_*.py`, `api/tests_dependency_*.py` and `api/tests_device_dependencies.py`.
