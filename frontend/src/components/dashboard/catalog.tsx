import { lazy, type ReactNode } from "react"

import type { DashboardData } from "@/lib/api"
import {
  DistBar,
  DistDonut,
  ObjectCounts,
  RadialGauge,
  RecentActivity,
  TopPrefixes,
} from "./widget-charts-lazy"
import { RecentDevices, RecentIps, RecentPrefixes } from "./widget-tables"
import { BookmarksWidget } from "./widget-bookmarks"
import { ChangelogWidget } from "./widget-changelog"
import { ExpiredCertsWidget, ExpiringCertsWidget } from "./widget-certificates"
import { CertHealthWidget } from "./widget-cert-health"
import { FlappingWidget } from "./widget-flapping"
import { StatusHistoryWidget } from "./widget-status-history"
import type { StatusHistoryConfig } from "./widget-status-history"
import { AlertsPerDay, LatencyWeek } from "./widget-monitoring-charts"
import { MyTasksWidget } from "./widget-tasks"
import { PlannedWidget } from "./widget-planned"
import { SupportCoverageWidget } from "./widget-support-coverage"
import { VulnerabilitiesWidget } from "./widget-vulnerabilities"
import {
  SitesArrivingWidget,
  SitesAttentionWidget,
  SitesFullestWidget,
  SitesRiskWidget,
} from "./widget-sites"
import type { SupportCoverageConfig } from "./widget-support-coverage"
import {
  SensorAlarmsWidget,
  SensorWidget,
  sensorWidgetTitle,
} from "./widget-prtg"
import {
  AvailabilityByGroupWidget,
  CoverageWidget,
  SlaHeadlineWidget,
  SlaTableWidget,
  TopOffendersWidget,
  UpcomingMaintenanceWidget,
} from "./widget-sla"

// Lazy - pulls in the floor-plan canvas only when the widget is actually shown.
const FloorplanWidget = lazy(() =>
  import("./widget-floorplan").then((m) => ({ default: m.FloorplanWidget }))
)
// Lazy for the same reason: Leaflet stays out of the dashboard chunk.
const OsmMapWidget = lazy(() =>
  import("./widget-osm-map").then((m) => ({ default: m.OsmMapWidget }))
)

export type WidgetId =
  | "bookmarks"
  | "object-counts"
  | "changelog"
  | "recent-activity"
  | "recent-prefixes"
  | "recent-devices"
  | "recent-ips"
  | "reachable-gauge"
  | "ip-status"
  | "ip-role"
  | "ip-scope"
  | "prefix-family"
  | "prefix-status"
  | "top-prefixes"
  | "device-status"
  | "device-type"
  | "device-site"
  | "device-manufacturer"
  | "check-status"
  | "alerts-severity"
  | "flapping"
  | "availability"
  | "alerts-per-day"
  | "latency-week"
  | "expiring-certs"
  | "expired-certs"
  | "cert-health"
  | "my-tasks"
  | "planned"
  | "map"
  | "floorplan"
  | "status-history"
  | "sla-headline"
  | "sla-table"
  | "availability-by-group"
  | "top-offenders"
  | "coverage"
  | "upcoming-maintenance"
  | "support-coverage"
  | "vulnerabilities"
  | "sites-risk"
  | "sites-attention"
  | "sites-arriving"
  | "sites-fullest"
  | "prtg-sensor"
  | "prtg-alarms"

import type { WidgetMeta } from "@/lib/dashboard-layout"

/** How a widget's body copes with a grid-imposed height (#41):
 * `scroll` - lists/tables scroll internally; `center` - fixed-size charts sit
 * centred; `stretch` - the child fills the cell (map, floor plan). */
export type WidgetFit = "scroll" | "center" | "stretch"

/** Per-instance context handed to a widget's render - only widgets with
 * settings (the floor plan picker) use it; everyone else ignores it. */
export type WidgetCtx = {
  config?: Record<string, unknown>
  setConfig: (c: Record<string, unknown>) => void
  editing: boolean
  /** The named dashboard's scope and frame as query params ("site=…&frame=30d")
   * for widgets that fetch their own data; empty on the home dashboard. */
  scope?: string
}

export interface WidgetDef {
  id: WidgetId
  title: string
  description: string
  fit?: WidgetFit
  /** May appear several times on one dashboard (each with its own config). */
  multi?: boolean
  /** A per-instance title from the widget's config (a title override);
   * undefined keeps `title`. */
  titleOf?: (config: Record<string, unknown> | undefined) => string | undefined
  /** Hide the catalog description on the tile when the content says it all. */
  hideDescription?: boolean
  render: (d: DashboardData, ctx?: WidgetCtx) => ReactNode
}

/** Layout item id → catalog id. Multi-instance items are "floorplan#2". */
export function baseWidgetId(id: string): WidgetId {
  return id.split("#")[0] as WidgetId
}

// Default span + resize bounds per widget, in 6-column grid cells (~112px
// rows). Donuts keep a small ceiling - their charts are fixed-size, so a huge
// tile is empty border. Lists grow to full width; changelog/tasks/map to
// near-full dashboard, which is the #41 request.
const D: WidgetMeta = {
  span: { w: 2, h: 2 },
  min: { w: 2, h: 2 },
  max: { w: 6, h: 4 },
}
const DONUT: WidgetMeta = {
  span: { w: 2, h: 2 },
  min: { w: 1, h: 2 },
  max: { w: 3, h: 3 },
}
const BIGGY: WidgetMeta = {
  span: { w: 3, h: 3 },
  min: { w: 2, h: 2 },
  max: { w: 6, h: 6 },
}
export const LAYOUT_META: Partial<Record<WidgetId, WidgetMeta>> = {
  "reachable-gauge": DONUT,
  "ip-status": DONUT,
  "ip-role": DONUT,
  "ip-scope": DONUT,
  "prefix-family": DONUT,
  "prefix-status": DONUT,
  "device-status": DONUT,
  "check-status": DONUT,
  "alerts-severity": DONUT,
  availability: DONUT,
  "alerts-per-day": {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 4 },
  },
  "latency-week": {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 4 },
  },
  "object-counts": {
    span: { w: 4, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 4 },
  },
  bookmarks: { span: { w: 2, h: 2 }, min: { w: 1, h: 1 }, max: { w: 4, h: 4 } },
  changelog: BIGGY,
  "my-tasks": {
    span: { w: 2, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 6 },
  },
  planned: {
    span: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 6 },
  },
  "cert-health": {
    span: { w: 2, h: 2 },
    min: { w: 2, h: 1 },
    max: { w: 6, h: 4 },
  },
  map: BIGGY,
  floorplan: BIGGY,
  "status-history": {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 1 },
    max: { w: 6, h: 4 },
  },
  "sla-headline": {
    span: { w: 2, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 3, h: 3 },
  },
  "sla-table": {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 5 },
  },
  "availability-by-group": {
    span: { w: 2, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 4, h: 6 },
  },
  "top-offenders": {
    span: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 5 },
  },
  coverage: { span: { w: 2, h: 2 }, min: { w: 2, h: 2 }, max: { w: 3, h: 4 } },
  "upcoming-maintenance": {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 5 },
  },
  "support-coverage": {
    span: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 5 },
  },
  vulnerabilities: {
    span: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 4 },
  },
  "sites-risk": {
    span: { w: 2, h: 2 },
    min: { w: 1, h: 2 },
    max: { w: 3, h: 3 },
  },
  "sites-attention": BIGGY,
  "sites-arriving": BIGGY,
  "sites-fullest": {
    span: { w: 2, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 4, h: 6 },
  },
  "prtg-sensor": {
    span: { w: 2, h: 2 },
    min: { w: 1, h: 2 },
    max: { w: 4, h: 4 },
  },
  "prtg-alarms": {
    span: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    max: { w: 6, h: 6 },
  },
}

/** The `/api/dashboard/` keys a widget reads, beyond those every payload
 * carries (counts, check and alert roll-ups, reachable share - the stat
 * band). The page asks for the keys of the widgets it shows and no more
 * (`include=`): the server computes nothing for a widget nobody placed. */
export const WIDGET_KEYS: Partial<Record<WidgetId, (keyof DashboardData)[]>> = {
  "recent-activity": ["recent_activity"],
  "recent-prefixes": ["recent_prefixes"],
  "recent-devices": ["recent_devices"],
  "recent-ips": ["recent_ips"],
  "ip-status": ["ip_by_status"],
  "ip-role": ["ip_by_role"],
  "ip-scope": ["ip_by_scope"],
  "prefix-family": ["prefix_by_family"],
  "prefix-status": ["prefix_by_status"],
  "top-prefixes": ["top_prefixes"],
  "device-status": ["device_by_status"],
  "device-type": ["device_by_type"],
  "device-site": ["device_by_site"],
  "device-manufacturer": ["device_by_manufacturer"],
  flapping: ["flapping"],
  availability: ["availability_7d"],
  "alerts-per-day": ["alerts_per_day"],
  "latency-week": ["latency_by_kind"],
}

/** What every payload carries, whatever `include` says. */
export const ALWAYS_KEYS: (keyof DashboardData)[] = [
  "counts",
  "check_by_status",
  "alerts_by_severity",
  "reachable_pct",
  "default_widgets",
  "scope",
  "frame_hours",
]

/** The payload keys a layout's widgets read, sorted - the `include` list. */
export function payloadKeys(itemIds: string[]): string[] {
  const keys = new Set<string>()
  for (const id of itemIds)
    for (const k of WIDGET_KEYS[baseWidgetId(id)] ?? []) keys.add(k)
  return [...keys].sort()
}

/** The built-in layout, hand-placed on the 6-column grid rather than flowed:
 * two big anchors up top, the status rings in a band, work queues, then the
 * tables, and the floor plan full-width at the bottom. This is also what
 * "Reset" gives you (when the tenant has no admin default). */
export const DEFAULT_GRID_LAYOUT: {
  id: WidgetId
  x: number
  y: number
  w: number
  h: number
}[] = [
  { id: "changelog", x: 0, y: 0, w: 3, h: 3 },
  { id: "map", x: 3, y: 0, w: 3, h: 3 },
  { id: "reachable-gauge", x: 0, y: 3, w: 2, h: 2 },
  { id: "check-status", x: 2, y: 3, w: 2, h: 2 },
  { id: "alerts-severity", x: 4, y: 3, w: 2, h: 2 },
  { id: "my-tasks", x: 0, y: 5, w: 2, h: 3 },
  { id: "recent-activity", x: 2, y: 5, w: 2, h: 3 },
  { id: "bookmarks", x: 4, y: 5, w: 2, h: 3 },
  { id: "ip-status", x: 0, y: 8, w: 2, h: 2 },
  { id: "device-status", x: 2, y: 8, w: 2, h: 2 },
  { id: "expiring-certs", x: 4, y: 8, w: 2, h: 2 },
  { id: "top-prefixes", x: 0, y: 10, w: 3, h: 2 },
  { id: "recent-devices", x: 3, y: 10, w: 3, h: 2 },
  { id: "recent-prefixes", x: 0, y: 12, w: 3, h: 2 },
  { id: "recent-ips", x: 3, y: 12, w: 3, h: 2 },
  { id: "device-type", x: 0, y: 14, w: 3, h: 2 },
  { id: "device-site", x: 3, y: 14, w: 3, h: 2 },
  { id: "floorplan", x: 0, y: 16, w: 6, h: 3 },
]

export function metaFor(id: string): WidgetMeta {
  return LAYOUT_META[id as WidgetId] ?? D
}

export const CATALOG: WidgetDef[] = [
  {
    id: "bookmarks",
    title: "Bookmarks",
    description: "Your saved pages",
    render: () => <BookmarksWidget />,
  },
  {
    id: "object-counts",
    title: "Inventory",
    description: "Object counts across the tenant",
    render: (d) => <ObjectCounts counts={d.counts} />,
  },
  {
    id: "changelog",
    title: "Changelog",
    description: "Recent changes across the tenant - who changed what",
    render: () => <ChangelogWidget />,
  },
  {
    id: "recent-activity",
    title: "Recent activity",
    description: "Latest monitoring status changes",
    render: (d) => <RecentActivity rows={d.recent_activity} />,
  },
  {
    id: "recent-prefixes",
    title: "Recent prefixes",
    description: "Newest subnets",
    render: (d) => <RecentPrefixes rows={d.recent_prefixes} />,
  },
  {
    id: "recent-devices",
    title: "Recent devices",
    description: "Newest devices",
    render: (d) => <RecentDevices rows={d.recent_devices} />,
  },
  {
    id: "recent-ips",
    title: "Recent IP addresses",
    description: "Newest addresses",
    render: (d) => <RecentIps rows={d.recent_ips} />,
  },
  {
    id: "reachable-gauge",
    fit: "center",
    title: "Reachability",
    description: "Share of checks currently up",
    render: (d) => (
      <RadialGauge
        value={d.reachable_pct}
        label="reachable"
        link={{ to: "/monitoring/checks" }}
      />
    ),
  },
  {
    id: "ip-status",
    fit: "center",
    title: "IPs by status",
    description: "Address status breakdown",
    render: (d) => (
      <DistDonut
        data={d.ip_by_status}
        unit="IPs"
        link={(x) => ({
          to: "/ips",
          search: x.key ? { status: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "ip-role",
    fit: "center",
    title: "IPs by role",
    description: "Address role breakdown",
    render: (d) => (
      <DistDonut
        data={d.ip_by_role}
        unit="IPs"
        link={(x) => ({
          to: "/ips",
          search: x.key ? { role: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "ip-scope",
    fit: "center",
    title: "Public vs private IPs",
    description: "Address reachability split",
    // Scope is a computed classification (public/private/cgnat/special). The
    // IP list applies it server-side via ?scope= and seeds the Scope facet.
    render: (d) => (
      <DistDonut
        data={d.ip_by_scope}
        unit="IPs"
        link={(x) => ({
          to: "/ips",
          search: x.key ? { scope: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "prefix-family",
    fit: "center",
    title: "Prefixes by family",
    description: "IPv4 vs IPv6",
    render: (d) => (
      <DistDonut
        data={d.prefix_by_family}
        unit="prefixes"
        link={(x) => ({
          to: "/prefixes",
          search: x.key ? { family: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "prefix-status",
    fit: "center",
    title: "Prefixes by status",
    description: "Container / active / reserved",
    render: (d) => (
      <DistDonut
        data={d.prefix_by_status}
        unit="prefixes"
        link={(x) => ({
          to: "/prefixes",
          search: x.key ? { status: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "top-prefixes",
    title: "Top prefixes by utilization",
    description: "Busiest subnets",
    render: (d) => <TopPrefixes data={d.top_prefixes} />,
  },
  {
    id: "device-status",
    fit: "center",
    title: "Devices by status",
    description: "Operational state",
    render: (d) => (
      <DistDonut
        data={d.device_by_status}
        unit="devices"
        link={(x) => ({
          to: "/devices",
          search: x.key ? { status: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "device-type",
    title: "Devices by type",
    description: "Top device types",
    render: (d) => (
      <DistBar
        data={d.device_by_type}
        link={(x) => ({
          to: "/devices",
          search: x.key ? { type: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "device-site",
    title: "Devices by site",
    description: "Where devices live",
    render: (d) => (
      <DistBar
        data={d.device_by_site}
        link={(x) => ({
          to: "/devices",
          search: x.key ? { site: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "device-manufacturer",
    title: "Devices by manufacturer",
    description: "Vendor split",
    render: (d) => (
      <DistBar
        data={d.device_by_manufacturer}
        link={(x) => ({
          to: "/devices",
          search: x.key ? { manufacturer: x.key } : undefined,
        })}
      />
    ),
  },
  {
    id: "check-status",
    fit: "center",
    title: "Monitoring status",
    description: "Checks by current status",
    render: (d) => (
      <DistDonut
        data={d.check_by_status}
        unit="checks"
        link={(x) => ({
          to: "/monitoring/checks",
          search: x.key ? { status: x.key } : {},
        })}
      />
    ),
  },
  {
    id: "alerts-severity",
    fit: "center",
    title: "Firing alerts",
    description: "Open alerts by severity",
    render: (d) => (
      <DistDonut
        data={d.alerts_by_severity}
        unit="alerts"
        link={(x) => ({
          to: "/alerts",
          search: x.key
            ? { state: "firing", severity: x.key }
            : { state: "firing" },
        })}
      />
    ),
  },
  {
    id: "my-tasks",
    title: "My tasks",
    description: "Your open planning tasks, most urgent first",
    render: () => <MyTasksWidget />,
  },
  {
    id: "planned",
    title: "Planned at my sites",
    description: "This week and late: changes, deliveries, maintenance, tasks",
    render: (_d, ctx) => <PlannedWidget scope={ctx?.scope} />,
  },
  {
    id: "cert-health",
    title: "Certificate health",
    description: "Expiry buckets across the certificate inventory",
    render: () => <CertHealthWidget />,
  },
  {
    id: "availability",
    fit: "center",
    title: "Availability",
    description: "Seven days: time reachable over time measured",
    render: (d) => (
      <RadialGauge
        value={d.availability_7d}
        label="7-day availability"
        color="var(--color-emerald-500)"
        link={{ to: "/monitoring/performance" }}
      />
    ),
  },
  {
    id: "alerts-per-day",
    fit: "stretch",
    title: "Alerts per day",
    description: "Opened against resolved, per day over the time frame",
    render: (d) => <AlertsPerDay rows={d.alerts_per_day} />,
  },
  {
    id: "latency-week",
    fit: "stretch",
    title: "Latency",
    description:
      "Median and 95th percentile per check kind over the time frame",
    render: (d) => <LatencyWeek kinds={d.latency_by_kind ?? []} />,
  },
  {
    id: "flapping",
    fit: "scroll",
    title: "Flapping",
    description: "Checks bouncing between states, until someone confirms",
    render: (d) => <FlappingWidget rows={d.flapping} />,
  },
  {
    id: "expiring-certs",
    title: "Expiring certificates",
    description: "Certificates expired or expiring within 30 days",
    render: () => <ExpiringCertsWidget />,
  },
  {
    id: "expired-certs",
    title: "Expired certificates",
    description: "Certificates already past their expiry date",
    render: () => <ExpiredCertsWidget />,
  },
  {
    id: "map",
    fit: "stretch",
    title: "Map",
    description: "Your sites, devices, and cables on a live map",
    render: (_d, ctx) => (
      <OsmMapWidget
        config={ctx?.config}
        editing={ctx?.editing}
        setConfig={(c) => ctx?.setConfig({ ...c })}
        scope={ctx?.scope}
      />
    ),
  },
  {
    id: "floorplan",
    fit: "stretch",
    multi: true,
    title: "Floor plan",
    description: "A floor plan with live tile status",
    render: (_d, ctx) => (
      <FloorplanWidget
        planId={(ctx?.config?.plan as string) || undefined}
        editing={ctx?.editing}
        onPlanChange={(id) => ctx?.setConfig({ plan: id })}
      />
    ),
  },
  {
    id: "status-history",
    fit: "scroll",
    multi: true,
    title: "Status history",
    description: "The status strips of addresses and devices you choose",
    render: (_d, ctx) => (
      <StatusHistoryWidget
        config={ctx?.config as StatusHistoryConfig | undefined}
        editing={ctx?.editing}
        onChange={(c) => ctx?.setConfig({ ...c })}
      />
    ),
  },
  {
    id: "sla-headline",
    fit: "center",
    multi: true,
    title: "SLA",
    description: "One agreement against its target, with its error budget",
    render: (_d, ctx) => (
      <SlaHeadlineWidget
        config={ctx?.config}
        editing={!!ctx?.editing}
        setConfig={(c) => ctx?.setConfig(c)}
      />
    ),
  },
  {
    id: "sla-table",
    fit: "scroll",
    title: "SLAs",
    description: "Every agreement this period, with the budget left",
    render: () => <SlaTableWidget />,
  },
  {
    id: "availability-by-group",
    fit: "scroll",
    multi: true,
    title: "Availability by group",
    description: "Per site, role, type or check kind, worst first",
    render: (_d, ctx) => (
      <AvailabilityByGroupWidget
        config={ctx?.config}
        editing={!!ctx?.editing}
        setConfig={(c) => ctx?.setConfig(c)}
        scope={ctx?.scope}
      />
    ),
  },
  {
    id: "top-offenders",
    fit: "scroll",
    title: "Slowest against normal",
    description: "Checks furthest above their own usual latency",
    render: (_d, ctx) => <TopOffendersWidget scope={ctx?.scope} />,
  },
  {
    id: "coverage",
    fit: "center",
    title: "Coverage",
    description: "How much of the time was actually measured",
    render: (_d, ctx) => <CoverageWidget scope={ctx?.scope} />,
  },
  {
    id: "upcoming-maintenance",
    fit: "scroll",
    title: "Maintenance",
    description: "Maintenance and outages not yet closed",
    render: () => <UpcomingMaintenanceWidget />,
  },
  {
    id: "support-coverage",
    fit: "scroll",
    multi: true,
    title: "Support coverage",
    description: "Devices by support and warranty coverage",
    render: (_d, ctx) => (
      <SupportCoverageWidget
        config={ctx?.config as SupportCoverageConfig | undefined}
        editing={ctx?.editing}
        setConfig={(c) => ctx?.setConfig({ ...c })}
      />
    ),
  },
  {
    id: "vulnerabilities",
    fit: "scroll",
    title: "Vulnerabilities",
    description: "Open records by priority, known exploited and new this week",
    render: () => <VulnerabilitiesWidget />,
  },
  {
    id: "sites-risk",
    fit: "stretch",
    title: "Sites by risk",
    description: "How many sites are at each risk level",
    render: (_d, ctx) => <SitesRiskWidget scope={ctx?.scope} />,
  },
  {
    id: "sites-attention",
    title: "Needs attention",
    description: "The sites at most risk, and why",
    render: (_d, ctx) => <SitesAttentionWidget scope={ctx?.scope} />,
  },
  {
    id: "sites-arriving",
    title: "Arriving equipment",
    description: "Planned devices and parts per site, late first",
    render: (_d, ctx) => <SitesArrivingWidget scope={ctx?.scope} />,
  },
  {
    id: "sites-fullest",
    title: "Fullest sites",
    description: "Rack space used per site",
    render: (_d, ctx) => <SitesFullestWidget scope={ctx?.scope} />,
  },
  {
    id: "prtg-sensor",
    hideDescription: true,
    fit: "scroll",
    multi: true,
    title: "Sensor",
    description: "One PRTG sensor channel as a gauge, value or sparkline",
    titleOf: sensorWidgetTitle,
    render: (_d, ctx) => (
      <SensorWidget
        config={ctx?.config}
        editing={ctx?.editing}
        setConfig={(c) => ctx?.setConfig({ ...c })}
      />
    ),
  },
  {
    id: "prtg-alarms",
    hideDescription: true,
    fit: "scroll",
    multi: true,
    title: "Sensor alarms",
    description: "PRTG sensors that are down or degraded",
    render: (_d, ctx) => (
      <SensorAlarmsWidget
        config={ctx?.config}
        editing={ctx?.editing}
        setConfig={(c) => ctx?.setConfig({ ...c })}
      />
    ),
  },
]

export const CATALOG_BY_ID = Object.fromEntries(
  CATALOG.map((w) => [w.id, w])
) as Record<WidgetId, WidgetDef>

// Table-first by default; charts stay one click away in "Add".
// Counts live in the always-on stat band, so the Inventory widget is opt-in.
export const DEFAULT_LAYOUT: WidgetId[] = [
  "my-tasks",
  "bookmarks",
  "changelog",
  "recent-activity",
  "reachable-gauge",
  "check-status",
  "alerts-severity",
  "expiring-certs",
  "map",
  "top-prefixes",
  "ip-status",
  "recent-prefixes",
  "recent-ips",
  "device-status",
  "device-type",
  "device-site",
  "recent-devices",
  "floorplan",
]
