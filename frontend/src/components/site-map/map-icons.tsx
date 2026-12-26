import { renderToStaticMarkup } from "react-dom/server"
import L from "leaflet"
import { Cloud } from "lucide-react"

import { TileBadge } from "@/components/floorplan/tile-badge"
import { DynamicIcon } from "@/components/dynamic-icon"
import { readableText } from "@/lib/color"
import type {
  RiskLevel,
  SiteMapDevice,
  SiteMapMarker,
  SiteMapProviderNetwork,
  SiteMapSite,
} from "@/lib/api"

import { CHECK_COLOR, RISK_COLOR } from "./status-colors"

// The divIcon factories for everything the map pins down - shared by the full
// /site-map route and the MiniMap so a site looks the same at every size.
// React components (TileBadge, DynamicIcon) are serialized with
// renderToStaticMarkup into the icon HTML; user strings go through escapeHtml.

export interface IconOpts {
  selected?: boolean
  /** MiniMap variant: the same full-size pin, but no label chip (a tooltip
   * stands in - a mini-map has no zoom-based label declutter). */
  mini?: boolean
  /** Sites: fill the pin by this risk instead of the site's own colour, and
   * drop the monitoring ring, whose red would read as risk. */
  risk?: RiskLevel
}

export function escapeHtml(s: string): string {
  return s
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
}

/** Status border: the pin/badge wears its health as a colored ring instead
 * of a corner dot - unmonitored markers keep the default hairline. */
function healthRingStyle(check: string | null): string {
  if (!check) return ""
  const c = CHECK_COLOR[check] ?? CHECK_COLOR.unknown
  return `box-shadow:0 0 0 2px ${c},0 1px 2px rgb(0 0 0 / 0.2);`
}

// A user-supplied color lands inside a style attribute - only let an actual
// hex color through, anything else falls back to the theme pin.
const HEX_COLOR = /^#[0-9a-fA-F]{3,8}$/

export function siteIcon(s: SiteMapSite, opts: IconOpts = {}): L.DivIcon {
  const { selected = false, mini = false, risk } = opts
  const own = s.color && HEX_COLOR.test(s.color) ? s.color : ""
  const color = risk ? RISK_COLOR[risk] : own
  // A custom pin color gets a white glyph; the default pin keeps the theme's
  // primary-foreground via CSS. Health rides the ring, not a dot.
  const styleBits =
    (color ? `background:${color};color:#fff;` : "") +
    (risk ? "" : healthRingStyle(s.check))
  const style = styleBits ? ` style="${styleBits}"` : ""
  // Every site pin carries a glyph - the custom icon, or a standard building
  // so a site reads as "a building" at a glance rather than a bare dot.
  const glyph = renderToStaticMarkup(
    <DynamicIcon name={s.icon || "building-2"} className="sm-pin-icon" />
  )
  const count =
    !mini && s.device_count > 0
      ? `<span class="sm-count">${s.device_count}</span>`
      : ""
  const label = mini
    ? ""
    : `<span class="sm-label">${escapeHtml(s.name)}${count}</span>`
  return L.divIcon({
    className: "sm-marker" + (selected ? " sm-sel" : ""),
    html: `<span class="sm-pin"${style}>${glyph}</span>` + label,
    iconSize: undefined as unknown as L.PointExpression,
    iconAnchor: [14, 14],
  })
}

export function deviceIcon(d: SiteMapDevice, opts: IconOpts = {}): L.DivIcon {
  const { selected = false, mini = false } = opts
  // The floorplan badge - a tinted square with the role's colour and icon
  // (a centred dot when the role has no icon). Same visual language as the
  // palette, the sidebar, and free markers.
  const badge = renderToStaticMarkup(
    <TileBadge color={d.role?.color} icon={d.role?.icon} />
  )
  const label = mini
    ? ""
    : `<span class="sm-devlabel" style="left:27px;top:2px">${escapeHtml(d.name)}</span>`
  const ring = healthRingStyle(d.check)
  const badgeStyle = ring ? ` style="${ring}"` : ""
  return L.divIcon({
    className: "sm-marker" + (selected ? " sm-sel" : ""),
    html: `<span class="sm-badge"${badgeStyle}>${badge}</span>` + label,
    iconAnchor: [12, 12],
  })
}

/** A provider network's marker (#466): a rounded square with a cloud, so
 * it never reads as a site; its name and circuit count in the site label
 * chip. Neutral, or filled with the network's colour - its own, else its
 * provider's (#540) - the glyph black or white to read on it. */
export function providerNetworkIcon(
  pn: Pick<SiteMapProviderNetwork, "name" | "circuits" | "color">,
  opts: IconOpts = {}
): L.DivIcon {
  const { selected = false, mini = false } = opts
  const glyph = renderToStaticMarkup(<Cloud className="sm-pin-icon" />)
  const color = pn.color && HEX_COLOR.test(pn.color) ? pn.color : ""
  const look = color
    ? `background:${color};color:${readableText(color)};border-color:${color}`
    : "background:var(--card);color:var(--foreground);border-color:var(--border)"
  const label = mini
    ? ""
    : `<span class="sm-label">${escapeHtml(pn.name)}<span class="sm-count">${pn.circuits.length}</span></span>`
  return L.divIcon({
    className: "sm-marker sm-pn" + (selected ? " sm-sel" : ""),
    html:
      `<span class="sm-pin" style="border-radius:6px;${look}">${glyph}</span>` +
      label,
    iconSize: undefined as unknown as L.PointExpression,
    iconAnchor: [14, 14],
  })
}

export function freeMarkerIcon(
  m: SiteMapMarker,
  opts: IconOpts = {}
): L.DivIcon {
  const { selected = false } = opts
  const label = m.label || m.device?.name || m.type?.name || ""
  // The same TileBadge as the palette/sidebar, rendered to static HTML for
  // the divIcon - a marker on the map looks identical to its sidebar row.
  // The .sm-badge wrapper gives the ~20% tint a solid backdrop over tiles.
  const badge = renderToStaticMarkup(
    <TileBadge color={m.type?.color} icon={m.type?.icon} />
  )
  return L.divIcon({
    className: "sm-marker" + (selected ? " sm-sel" : ""),
    html:
      `<span class="sm-badge">${badge}</span>` +
      (label
        ? `<span class="sm-devlabel" style="left:27px;top:2px">${escapeHtml(label)}</span>`
        : ""),
    iconAnchor: [12, 12],
  })
}
