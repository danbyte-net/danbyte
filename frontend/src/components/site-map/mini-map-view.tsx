import { useEffect, useMemo, useRef } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import L from "leaflet"
import "leaflet/dist/leaflet.css"

import {
  api,
  type CableRoute,
  type GeoBoundary,
  type Paginated,
  type RiskLevel,
  type SiteMapCables,
  type SiteMapConnection,
  type SiteMapPayload,
} from "@/lib/api"
import { buildConnectionsLayer } from "@/components/site-map/connections-layer"
import {
  buildDrawnBundles,
  buildDrawnCables,
  buildDrawnCablesLayer,
} from "@/components/site-map/cable-geo-route"
import {
  basemapConfig,
  markerZ,
  observeMapSize,
  setBasemap,
} from "@/components/site-map/map-core"
import { useTheme } from "@/components/theme-provider"
import {
  applyDensityScaling,
  createMarkerGroup,
  stackingEnabled,
  tagMarker,
  zoomToRevealMarker,
} from "@/components/site-map/cluster"
import {
  deviceIcon,
  escapeHtml,
  siteIcon,
} from "@/components/site-map/map-icons"
import { riskText } from "@/lib/site-overview"
import { cn } from "@/lib/utils"
import { Loading } from "@/components/loading"

// A read-only OSM mini-map: real tiles, your sites/devices as the full map's
// pins (mini variant), cables + connection arcs drawn like the full Site map.
// Reused by the dashboard widget, the circuits strip, the site locator, and
// device pages. Clicking a site or device navigates to it; the surrounding
// card carries the "open the full map" affordance. Pages use the wrapper in
// mini-map.tsx, which loads this module in the browser only (Leaflet reads
// `window` as it loads).

/** The z tier of a risk, as the check status it stacks with. */
const RISK_TIER: Record<RiskLevel, string | null> = {
  high: "down",
  medium: "degraded",
  low: null,
  no_data: null,
}

export interface MiniMapProps {
  /** Emphasize + fit to one site (locator on site detail pages). */
  highlightSiteId?: string
  /** Limit arcs/cables to those touching this site id. */
  onlyConnectionsOf?: string
  /** Center + fit to one device (device detail pages). */
  focusDeviceId?: string
  /** Shade + fit to a region's OSM boundary (region detail pages). */
  boundary?: { geometry: GeoBoundary; color: string } | null
  /** Colour these sites by their risk, and say it in their tooltip. */
  siteRisk?: ReadonlyMap<string, RiskLevel>
  /** Open the map on the sites in `siteRisk`, not on everything. */
  frameRiskSites?: boolean
  className?: string
}

export default function MiniMap({
  highlightSiteId,
  onlyConnectionsOf,
  focusDeviceId,
  boundary,
  siteRisk,
  frameRiskSites,
  className,
}: MiniMapProps) {
  const nav = useNavigate()
  const el = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const cleanupRef = useRef<(() => void) | null>(null)
  const layersRef = useRef<L.LayerGroup | null>(null)
  const boundaryRef = useRef<L.GeoJSON | null>(null)

  const mapQ = useQuery({
    queryKey: ["site-map"],
    queryFn: () => api<SiteMapPayload>("/api/site-map/"),
    staleTime: 60_000,
  })
  const connQ = useQuery({
    queryKey: ["site-map-connections"],
    queryFn: () =>
      api<{ connections: SiteMapConnection[] }>("/api/site-map/connections/"),
    staleTime: 60_000,
  })
  const cablesQ = useQuery({
    queryKey: ["site-map-cables"],
    queryFn: () => api<SiteMapCables>("/api/site-map/cables/"),
    staleTime: 60_000,
  })
  const routesQ = useQuery({
    queryKey: ["cable-routes"],
    queryFn: () =>
      api<Paginated<CableRoute>>("/api/cable-routes/?page_size=500"),
    staleTime: 60_000,
  })

  const data = mapQ.data
  const drawnCables = useMemo(
    () => [
      ...buildDrawnCables(
        cablesQ.data?.cables ?? [],
        routesQ.data?.results ?? []
      ),
      ...buildDrawnBundles(cablesQ.data?.bundles ?? []),
    ],
    [cablesQ.data, routesQ.data]
  )

  // Create the map once.
  useEffect(() => {
    if (!el.current || mapRef.current) return
    // maxZoom on the map itself, as the full map has: the marker clusterer
    // refuses a map without one, and with the vector basemap no tile layer
    // has set it by the time the markers go on - the dashboard crashed.
    const map = L.map(el.current, {
      zoomControl: false,
      attributionControl: true,
      worldCopyJump: true,
      maxZoom: 19,
    })
    map.setView([30, 10], 2)
    mapRef.current = map
    // Dashboard tiles resize under the grid's hands - keep Leaflet current.
    const unobserve = observeMapSize(map, el.current)
    return () => {
      unobserve()
      map.remove()
      mapRef.current = null
    }
  }, [])

  // Tiles (from the deployment config, same as the full map: raster, or
  // vector with a raster fallback). setBasemap swaps in place - keyed on the
  // settings, not the payload object, so a refetch doesn't stack another
  // layer + attribution line.
  const baseRef = useRef<L.Layer[]>([])
  const { theme } = useTheme()
  const tiles = data?.tiles
  const tilesKey = tiles
    ? [
        tiles.url,
        tiles.attribution,
        tiles.basemap,
        tiles.vector?.url,
        tiles.vector?.attribution,
        tiles.labels,
        theme,
      ].join("\n")
    : ""
  useEffect(() => {
    const map = mapRef.current
    if (!map || !tiles) return
    return setBasemap(map, baseRef, basemapConfig(tiles, "map", theme))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tilesKey])

  // Draw everything + fit.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !data) return
    layersRef.current?.remove()
    // Clustered like the full map's view mode (the MiniMap is view-only);
    // polylines added below land in the plugin's non-point group untouched.
    // Honour the shared stacking preference: stacked = cluster chips (and
    // lines into a chip hide); unstacked = density scaling shrinks crowded
    // markers instead.
    const stacking = stackingEnabled()
    const group = createMarkerGroup({
      cluster: stacking,
      mini: true,
      radius: 40,
    })

    const placedSites = data.sites.filter((s) => s.latitude !== null)
    // `onlyConnectionsOf` scopes the CONNECTIONS and the initial framing to
    // one site - never the marker set. Every placed site stays on the map,
    // so zooming out from a site page still shows the rest of the estate
    // (this once filtered the markers to just the one site, and zooming out
    // revealed an empty world).
    const sitesToShow = placedSites

    // Connection arcs: draw them ALL - like the drawn cables below, the rest
    // of the estate's circuits/tunnels stay visible when zooming out from a
    // site page (this once filtered the arcs to the scoped site, so a site
    // with no circuit of its own showed cable lines but no arcs at all).
    // `onlyConnectionsOf` scopes only the initial FRAMING to the site + its
    // direct connection peers.
    // A circuit to a provider network ends at the network's marker, which
    // only the full map draws (#466): leave those lines out here.
    const conns = (connQ.data?.connections ?? []).filter(
      (c) => !c.provider_network
    )
    const own = onlyConnectionsOf
      ? conns.filter(
          (c) =>
            c.site_a.id === onlyConnectionsOf ||
            c.site_z.id === onlyConnectionsOf
        )
      : conns
    const frameIds = onlyConnectionsOf
      ? new Set([
          onlyConnectionsOf,
          ...own.flatMap((c) => [c.site_a.id, c.site_z.id]),
        ])
      : frameRiskSites && siteRisk
        ? siteRisk
        : null
    buildConnectionsLayer(conns, () => {}).group.eachLayer((l) =>
      group.addLayer(l)
    )

    // cables (dashed/solid), un-highlighted
    buildDrawnCablesLayer(drawnCables, {
      highlightIds: new Set<string>(),
    }).eachLayer((l) => group.addLayer(l))

    const bounds: [number, number][] = []

    for (const s of sitesToShow) {
      const hl = s.id === highlightSiteId
      const risk = siteRisk?.get(s.id)
      // The full map's site pin, mini variant: site colour + icon + health
      // dot. The highlighted site gets the primary ring via sm-sel.
      const m = L.marker([s.latitude!, s.longitude!], {
        icon: siteIcon(s, { selected: hl, mini: true, risk }),
        // By risk, the riskiest lie on top as the failing ones do otherwise.
        zIndexOffset: markerZ("site", risk ? RISK_TIER[risk] : s.check, hl),
      })
      tagMarker(m, {
        kind: "site",
        check: risk ? null : s.check,
        color: s.color,
        risk,
      })
      // Leaflet writes a tooltip as HTML; names are users' text.
      m.bindTooltip(
        escapeHtml(risk ? `${s.name} · ${riskText(risk)}` : s.name),
        { direction: "top" }
      )
      m.on("click", () => nav({ to: "/sites/$id", params: { id: s.id } }))
      group.addLayer(m)
      if (!frameIds || frameIds.has(s.id))
        bounds.push([s.latitude!, s.longitude!])
    }

    let focusMarker: L.Marker | null = null
    for (const d of data.devices) {
      const focused = d.id === focusDeviceId
      // Same floor-planner badge square as the full map; the focused device
      // gets the primary ring (via sm-sel) so it's obvious which one this is.
      const m = L.marker([d.latitude, d.longitude], {
        icon: deviceIcon(d, { selected: focused, mini: true }),
        zIndexOffset: markerZ("device", d.check, focused),
      })
      tagMarker(m, { kind: "device", check: d.check })
      m.bindTooltip(escapeHtml(d.name), { direction: "top" })
      m.on("click", () => nav({ to: "/devices/$id", params: { id: d.id } }))
      group.addLayer(m)
      if (focused) focusMarker = m
      if (focusDeviceId ? focused : !(frameRiskSites && siteRisk))
        bounds.push([d.latitude, d.longitude])
    }

    // Region boundary (region locator): shaded under the pins,
    // non-interactive so pin clicks still land. Added to the map directly -
    // a polygon has no business inside the marker clusterer.
    boundaryRef.current?.remove()
    boundaryRef.current = null
    let boundaryLayer: L.GeoJSON | null = null
    if (boundary) {
      const color = boundary.color || "#71717a"
      boundaryLayer = L.geoJSON(
        boundary.geometry as unknown as GeoJSON.GeoJsonObject,
        {
          interactive: false,
          style: {
            color,
            weight: 1.5,
            opacity: 0.55,
            fillColor: color,
            fillOpacity: 0.08,
          },
        }
      ).addTo(map)
      boundaryRef.current = boundaryLayer
    }

    group.addTo(map)
    layersRef.current = group
    // Unstacked mode shrinks crowded markers instead of clustering.
    cleanupRef.current?.()
    cleanupRef.current = null
    if (!stacking) {
      const markers: L.Marker[] = []
      group.eachLayer((l) => {
        if (l instanceof L.Marker) markers.push(l)
      })
      cleanupRef.current = applyDensityScaling(map, markers)
    }

    // Fit - to the focused device, the boundary, the located site + its
    // arcs, or everything.
    if (focusDeviceId) {
      const d = data.devices.find((x) => x.id === focusDeviceId)
      if (d) map.setView([d.latitude, d.longitude], 15)
    } else if (boundaryLayer) {
      map.fitBounds(boundaryLayer.getBounds().pad(0.1), { maxZoom: 12 })
    } else if (bounds.length === 1) {
      map.setView(bounds[0], 13)
    } else if (bounds.length > 1) {
      map.fitBounds(L.latLngBounds(bounds).pad(0.3), { maxZoom: 15 })
    }
    // A tick later, in case the container just became visible. Then, if the
    // focused device sits inside a cluster (stacked coordinates), zoom or
    // spiderfy until its pin is actually the thing with the ring on it.
    const reveal = focusMarker
    // Cleared on re-run: without this the timer fired after the next draw
    // had already removed this group, and zoomToRevealMarker dereferenced a
    // detached layer (TypeError, and the reveal never happened).
    const revealTimer = window.setTimeout(() => {
      map.invalidateSize()
      if (reveal && !(reveal as unknown as { _icon?: HTMLElement })._icon)
        zoomToRevealMarker(group, reveal)
    }, 100)
    return () => window.clearTimeout(revealTimer)
  }, [
    data,
    connQ.data,
    drawnCables,
    highlightSiteId,
    onlyConnectionsOf,
    focusDeviceId,
    boundary,
    siteRisk,
    frameRiskSites,
    nav,
  ])

  const nonesPlaced =
    data &&
    !boundary &&
    data.sites.every((s) => s.latitude === null) &&
    data.devices.length === 0

  return (
    <div className={cn("relative", className)}>
      <div ref={el} className="absolute inset-0" />
      {mapQ.isLoading && <Loading className="absolute inset-0 min-h-0" />}
      {nonesPlaced && (
        <div className="absolute inset-0 flex items-center justify-center p-4 text-center text-sm text-muted-foreground">
          Nothing placed yet - open the Site map and drop your first site.
        </div>
      )}
    </div>
  )
}
