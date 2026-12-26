---
icon: lucide/folder-tree
---

# Regions and locations

A region groups [sites](../models/site.md), for example by country. A location is a place inside a site, such as a building or a floor. Both can be inside each other as deep as you want. Find them under **Organization → Sites**.

```
Region → Site → Location → Room
Denmark  dc-aar-01  Building B  Server room
```

## Add a region {#add-a-region}

1. Open **Regions** and press **Add region**.
2. Fill in **Name**. Pick a **Parent region** if it belongs in another.
3. Save. Then pick the region on the form of each site.

Tick several regions to give them another parent.

### Draw it on the map {#map-boundary-from-openstreetmap}

On the region's form, type a place under **Map boundary** and press **Search OSM**. Pick the right one, and the [site map](site-map.md) shows its outline in the region's color. Danbyte asks OpenStreetMap only when you
press the button.

You can also use a file of your own.
{ #import-geojson }

1. Export the area from your GIS as GeoJSON. In QGIS: **Export → Save Features As → GeoJSON**.
2. Choose longitude and latitude, **WGS 84 (EPSG:4326)**. A file in metres is refused.
3. Press **Import GeoJSON** and pick the file.

All areas in the file become one outline. Points and lines are refused. A very detailed outline is made simpler, and Danbyte says how many points are left.

## Add a location {#add-a-location}

1. Open **Locations** and press **Add location**.
2. Fill in **Name** and pick the **Site**.
3. Pick a **Parent location** if it is inside another, such as a floor in a building.
4. Save.

You need *add* on locations at that site.

| Field | |
|---|---|
| **Short name** | Used in names that are made for you and on the site map. Can be used once under the same parent |
| **Type** | Your own, such as *Building* or *Floor*. A location without a color or icon uses those of its type {: #location-types } |
| **Status** | *Active*, *Planned*, *Decommissioning* or *Retired* {: #location-status } |

You make types under **Organization → Sites → Location types**. When you delete a type, its locations stay.

A location can have [rooms](../dcim/rooms.md) and a [floor plan](floor-plans.md). When it is drawn on a plan, it has the tab **Floor plan** with its part.
{ #rooms }

## Move or delete

- A location's parent must be at the same site. When you change the site, the parent is removed.
- A region with sites or regions in it can't be deleted. Neither can a location with locations or rooms.

Outlines from OpenStreetMap are © OpenStreetMap contributors, under the [ODbL](https://www.openstreetmap.org/copyright).

Use the API: [Sites and places API](../reference/api/sites.md#locations).
