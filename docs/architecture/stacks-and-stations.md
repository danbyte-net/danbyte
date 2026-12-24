---
icon: lucide/circuit-board
---

# Stacks and stations: how it works

How [virtual chassis](../dcim/virtual-chassis.md) and [stations](../dcim/stations.md) are built, with the reasons. For developers of Danbyte. Modules are in `api/`.

In both, the members are devices that point at the stack or station. There is no table in between, so a device can be in one only.

## Names of ports

`{position}` in a template is filled in when the port is made. When the position changes, Danbyte makes the names again and renames the ports that match, as the same rows. A name that is taken is left alone, because the port that has it may have cables. See also
[stack members](model-packs.md#stack-members) for types from a pack.

## Stack cables {#stack-cables}

`stack_links.py`, `stack_cables.py`.

- The stack ports of a member are put in natural order, and the first two are A and B. The ring goes from A of member *n* to B of member *n + 1*. No names are compared, so it works for every vendor.
- StackPower goes from B to A, in rings of at most four (`POWER_RING_MAX`), which is Cisco's limit for the C9300.
- A recorded cable replaces only its own link. A port that is cabled to something else gets none.
- A drawn cable counts for nothing: not for port use, power or whether a port is connected. It is a guess.
- **Auto-connect** runs when the transaction is done, after every change that can alter the ring. It marks its cables with `auto_source`. Any change by a user takes the mark away, and Danbyte never touches the cable again. `manage.py
  reconcile_stack_cables` does it for all stacks, for changes that send no signal.
- No cable is drawn to a member that the reader may not view.

### How a cable hangs

A cable leaves each plug straight, goes down behind the lowest member and makes a loop there, so that it never goes through a chassis. The loop hangs at least 60 mm and two bends below the lower end. Cables get lanes, one diameter and 3 mm further out each, taken from the
lowest up, so that they lie beside each other. The lanes come only from the ends of the cables. The same stack then always looks the same.

With a length, the loop is as deep as the length needs, down to 600 mm. The rest lies along the bottom.

## Stations {#stations}

`stations.py`, `io_systems.py`.

- Slots are renumbered by moving them above 10,000 first, because two devices can't have the same slot in between. The highest real slot is 999.
- A drag keeps the numbers that are in use, so that a gap stays a gap.
- The slot and the place on the rail are two facts and can differ. Danbyte shows it and lets the user choose which is right.
- A module that is moved to another site alone would tear the station apart, so a move of a rack or a delivery is refused.
- The names and numbers in an I/O system are compared without case, as the controller does.

## Tests

`api/tests_stack_*.py`, `api/tests_stations.py` and `api/tests_io_systems.py`.
