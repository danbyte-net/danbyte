---
icon: lucide/grid-2x2
---

# Site map: map tiles {#map-tiles-read-this-before-heavy-use}

The map behind your sites is made of tiles from a tile server. The browser of each user gets them, never the Danbyte server. You change where they come from under **Settings → Devices & maps → Site map**.

Without a change, the tiles come from OpenStreetMap and the satellite pictures from Esri. OpenStreetMap is run on donations and has a [usage policy](https://operations.osmfoundation.org/policies/tiles/). It is fine for some users in a
company.

!!! warning
    For a large or public installation, use a provider that you pay for, or your own tile server. Never remove the credit on the map. It is a condition for using it.

## Use another tile server {#vector-basemap-and-label-language}

1. Under **Street map**, choose the **Map type**:
    - **Vector tiles** can show names in different languages;
    - **Raster tiles** are ready-made pictures with the local names.
2. Fill in the address:
    - Vector: a TileJSON in the [Shortbread](https://shortbread-tiles.org/) format, or a MapLibre style.
    - Raster: `https://tiles.example.com/{z}/{x}/{y}.png`, under **Raster tiles**. The satellite pictures have their own there.
3. Fill in the **Attribution** that your provider asks for.
4. [Allow the server](#allow-the-server) in nginx.

Addresses must be `https`. An empty field uses OpenStreetMap or Esri.

**Label language** is for vector tiles: English, the local names, the language of the browser, or two of them together. Users can choose their own under **Preferences → Display → Maps → Site map language**.

## Allow the server {#allow-the-server}

The browser only gets tiles from servers that nginx names in its Content-Security-Policy. The default ones are there already. For another, change `/etc/nginx/sites-available/danbyte.conf`:

| Tiles | Add the server to |
|---|---|
| Raster and satellite | `img-src` |
| Vector | `connect-src` |

```bash
sudo nginx -t && sudo systemctl reload nginx
```

A MapLibre style can also need the servers of its fonts and icons. After an upgrade, see [After an upgrade](../../getting-started/upgrading.md#after-an-upgrade).

## Without internet access

When the users have internet access and only the server has none, nothing is needed. When the users have none either, the map is grey, but sites, lines and pop-ups work. Put a tile server in your own network and fill in its address.

To [make floor plans from the map](../site-map.md#new-floor-plan-from-this-view), your tile server must send `Access-Control-Allow-Origin`.

## If the map is empty {#if-the-map-is-empty}

| You see | Do this |
|---|---|
| A message that the tiles are blocked | [Allow the server](#allow-the-server) |
| A note that raster tiles are used | The browser can't read the vector tiles, or has no WebGL |
| A vector map with nothing on it | The TileJSON isn't in the Shortbread format. Give the address of a style |
