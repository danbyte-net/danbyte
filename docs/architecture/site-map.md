---
icon: lucide/map
---

# Site map: how it works

How the [site map](../features/site-map.md) is built, with the reasons. For developers of Danbyte. Modules in the frontend are in `components/site-map/`.

## Lines are worked out

There is no object for a connection. A line comes from a circuit, a tunnel or cables whose ends are at two sites. A second place to write it down would sooner or later say something else.

- Cables are added up for each pair of sites. Up to ten are drawn one by one, and more are one line.
- A tunnel between more than two equal sites isn't drawn, because every site would have a line to every other.
- A provider network has no place of its own. It is put in the middle of its sites. When that is on one of them, it moves north by a quarter of the distance between its sites, at least 0.05 degrees.

## Speed {#speed}

`api/link_capacity.py`. A speed that isn't known is never guessed. A line of several links says how many are unknown.

- A cable's speed is the lower of its two interfaces. A trunk between panels has one link for each strand that is patched at both ends. The two strands of a duplex connector are one.
- A speed that comes from interfaces only counts when the reader may view the devices at both ends.
- Speed labels never cover each other: the longer line keeps its label. At most 300 are drawn.

**Utilization** uses the last two SNMP samples of each port (`monitoring/iface_live.py`). What leaves one end is used, or else what arrives at the other. It is only read while it is shown. A sample is too old after two hours, or after three intervals when polling is slower.

## Tiles {#tiles}

The browser gets the tiles and the server never does. An installation without internet access then still shows a map to users who have it, and the usage policy of OpenStreetMap is about real viewers.

- Vector tiles are drawn by MapLibre with Danbyte's own style and font. Only the tile server is contacted. The code is loaded only when a map needs it.
- A browser without WebGL uses the raster tiles.
- An installation from before vector tiles keeps raster until someone changes it.
- Addresses are looked up at Nominatim once for each action of a user, never on a schedule. Coordinates that a user typed are never replaced.

## Buildings and floor plans

- An outline that belongs to a location the reader may not view isn't sent at all, not even its shape.
- A plan from the map keeps the box it was made from, so the map can draw it. The levels of a building share one box and are drawn once.
- A region's outline from a file must be in longitude and latitude. Metres read as degrees would put it near Africa, so they are refused. A shape is simplified until it is small enough to send to a browser.

## What isn't built

Tunnels between many equal sites, wireless links, and lines over the 180th meridian.

## Tests

`api/tests_site_map*.py`, `api/tests_link_capacity.py`, and beside the modules in the frontend.
