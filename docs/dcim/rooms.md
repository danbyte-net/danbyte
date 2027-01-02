---
icon: lucide/door-closed
---

# Rooms

A room is a place in a [location](../features/regions-locations.md#add-a-location), such as *Comms room* or *Room 210*. Devices, racks and cabinets say in which room they stand. Find rooms under
**Organization → Sites → Rooms**.

## Add a room

1. Press **Add room**, there or on the **Rooms** tab of a location.
2. Fill in **Name**, and the **Code** on the door if there is one.
3. Pick the **Site** and the **Location**.
4. Save.

You need *add* on rooms at that site. A name can be used once in a location.

## Put something in a room {#putting-a-device-rack-or-cabinet-in-a-room}

Set **Room** on the form of the device, rack or cabinet. For a rack or cabinet, pick the location first. On a device you can pick
the room right away, and its location is filled in.

- When the object gets another location, its room is removed.
- Placing something on a floor plan, in a rack or in a cabinet doesn't set its room. The floor plan can
  [do it for you](../features/floor-plans/equipment.md#rooms-are-never-set-by-placing).

## The room's page {#the-room-page}

It lists the devices, racks and cabinets in the room. When the room is [drawn on a floor plan](../features/floor-plans/rooms.md#rooms-and-areas), it also has the tab **Floor plan** with that part of
the plan, and **Show on floor plan** [opens the plan there](../features/floor-plans/equipment.md#show-on-floor-plan).
{ #floor-plan }

**Make snapshot…** on that tab makes a [copy or a live view](../features/floor-plans/export.md#snapshots) of the room.

## Move or delete a room {#deleting}

- When you delete a room, what is in it keeps its location and loses its room.
- A room with something in it can't move to another location.
- A location with rooms can't be deleted.

## Import {#import-and-export}

**Import / Export** reads and writes rooms as CSV, JSON or XLSX. A row is matched by its location and name. Files of devices, racks and cabinets have a `room` column.

## Permissions {#permissions-and-site-scope}

Rooms have their own permissions, for the sites of their locations. To set a device's room, you need *change* on the device and *view* on the room.

Use the API: [Sites and places API](../reference/api/sites.md#rooms).
