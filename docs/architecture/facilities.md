---
icon: lucide/zap
---

# Power and cooling: how it works

How [power](../features/power.md) and [cooling](../features/cooling.md) are built, with the reasons. For developers of Danbyte. Modules are in `api/`. How a rack's figures are worked out is on [Racks and cabinets](racks.md#capacity).

## Cooling a rack takes

- Air-cooled devices go anywhere. A patch panel or switch stands in a liquid rack as in any other.
- An empty cooling method is read as air, and a rack without a capability takes everything. An installation that doesn't record cooling is then never stopped.
- The rule is checked at what changed: the rack when a device is placed, the type when the type changes. The message stands at the field the user can correct.
- Making a rack stricter is allowed and moves nothing. Its devices are counted as mismatched and judged again when they change.
- A blade is judged by the rack of its chassis, one level deep. A blade with its own rack is judged by that one only.

## Heat

- Heat is the type's own figure, or else the draw. A device with outlets gives none, as it doesn't count as load.
- Blades add their heat to the rack but not their power. The power supplies of the chassis feed them, so the draw of the chassis has them already.
- Redundant feeds are never added to the supply. The rack must run on its primary ones. A redundant feed is measured against the whole rack, because it must carry it alone.
- When intakes name a feed, its load is the heat of those devices and no longer that of the rack.

## UPS and batteries

`api/ups.py` works out what a [UPS](../dcim/ups.md) can do. Nothing of it is stored.

- What a maker states is one JSON block on the type, `ups`, as `camera` is. A device type has one for the frame, a module type for a power or battery module.
- A string is worked out from the modules that are fitted, not entered. Half a string gives no power, so it doesn't count.
- The runtime only comes from the maker's table, for exactly the number of strings there is. Batteries give less energy at a higher load, so a figure worked out from watt-hours would promise too much. Between two loads the curve is read as a power law, which lies below a straight line.
- Cabinets are found by the DC cable, because it is there anyway. There is no second link to keep right. The walk stops at another UPS.
- A panel names its UPS, as the cable from a UPS to a panel is not recorded.
- A device with outlets passes the load on, and its own draw isn't counted. This is the rule for racks too.
- `replace_by` is stored, so the [Lifecycle list](lifecycle.md#list) can sort by it. It follows the installed date until someone enters another date.

## Hoses are references

An intake points at what feeds it. There is no cable, because there is nothing to follow port by port. A path stops after 8 devices or when it comes back to one.

## What is affected

The walk goes from the unit to its feeds, the racks and their devices. It is an outage when no other feed of the same kind is left. For a device with intakes, the intakes decide and not the rack.

## Tests

`api/tests_cooling*.py`, `api/tests_power*.py`, `api/tests_ups.py`.
