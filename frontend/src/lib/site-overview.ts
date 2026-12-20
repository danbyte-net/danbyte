import type { LinkProps } from "@tanstack/react-router"

import type {
  RiskCode,
  RiskLevel,
  RiskReason,
  SiteOverview,
  SiteOverviewRow,
} from "@/lib/api"

// The Sites overview's words and links (docs/features/site-overview.md). A
// number links to the list that shows the same one: the server says which do
// (`row.linked`), this file says where.

export const RISK_LEVELS: RiskLevel[] = ["high", "medium", "low", "no_data"]

export const RISK_LABELS: Record<RiskLevel, string> = {
  high: "High",
  medium: "Medium",
  low: "Low",
  no_data: "No data",
}

/** The level where nothing beside it says "risk": a map marker. */
export const riskText = (level: RiskLevel) =>
  level === "no_data" ? RISK_LABELS[level] : `${RISK_LABELS[level]} risk`

/** What a number counts, as the server names it in `linked`. */
export type OverviewMetric =
  | "devices"
  | "racks"
  | "capacity"
  | "stock"
  | "cves"
  | "fix_first"
  | "high_cves"
  | "alerts"
  | "critical_alerts"
  | "ending"
  | "past_support"
  | "past_coverage"
  | "violations"

export interface OverviewLink {
  to: LinkProps["to"]
  params?: { id: string }
  search: Record<string, string>
}

type RackStatuses = Pick<SiteOverview, "installed_rack_statuses">

/** Where a number goes; null when no list shows the same one. */
export function overviewLink(
  row: SiteOverviewRow,
  metric: OverviewMetric,
  data: RackStatuses
): OverviewLink | null {
  if (!row.linked.includes(metric)) return null
  const site = row.id
  // The lists hold planned equipment too: leave it out where there is any.
  const installed = (planned: number): Record<string, string> =>
    planned ? { expected_on: "__none__" } : {}
  switch (metric) {
    case "devices":
      return {
        to: "/devices",
        search: { site, ...installed(row.devices_planned) },
      }
    case "racks":
      return {
        to: "/racks",
        search: {
          site,
          ...(row.racks_planned
            ? { status: data.installed_rack_statuses.join(",") }
            : {}),
        },
      }
    case "capacity":
      return {
        to: "/sites/$id",
        params: { id: site },
        search: { tab: "capacity" },
      }
    case "stock":
      return {
        to: "/inventory",
        search: { view: "stock", site, ...installed(row.stock_planned) },
      }
    case "cves":
      return { to: "/vulnerabilities", search: { site } }
    case "fix_first":
      return { to: "/vulnerabilities", search: { site, priority: "fix_first" } }
    case "high_cves":
      return { to: "/vulnerabilities", search: { site, priority: "high" } }
    case "alerts":
      return { to: "/alerts", search: { site } }
    case "critical_alerts":
      return { to: "/alerts", search: { site, severity: "critical" } }
    case "ending":
      return { to: "/lifecycle", search: { site, window: "90" } }
    case "past_support":
      return {
        to: "/lifecycle",
        search: { site, window: "past", source: "hardware,os" },
      }
    case "past_coverage":
      return {
        to: "/lifecycle",
        search: { site, window: "past", source: "coverage,software" },
      }
    case "violations":
      return {
        to: "/compliance",
        search: {
          tab: "violations",
          severity: "critical",
          state: "open",
          site,
        },
      }
  }
}

/** The Sites overview at `levels`, narrowed to the sites in `rows` when a
 * board's scope narrows them, so the page lists as many as the widget said. */
export function overviewPageSearch(
  rows: SiteOverviewRow[],
  scope: string,
  levels: RiskLevel[]
): Record<string, string> {
  const search: Record<string, string> = { view: "overview" }
  if (levels.length) search.risk = levels.join(",")
  if (!scope || !rows.length) return search
  const named = new URLSearchParams(scope)
  if (named.get("site")) search.name = rows.map((r) => r.id).join(",")
  // A region's scope holds every site of it and of those below it, so their
  // own regions name exactly them - however many sites there are.
  else
    search.region = [
      ...new Set(rows.flatMap((r) => (r.region ? [r.region.id] : []))),
    ].join(",")
  return search
}

/** The planned devices or parts on their way to a site, or the late ones. */
export function arrivingLink(
  row: SiteOverviewRow,
  what: "devices" | "parts",
  late = false
): OverviewLink {
  return {
    to: what === "devices" ? "/devices" : "/inventory",
    search: { site: row.id, expected_on: late ? "late" : "due,late" },
  }
}

const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`

const REASON_TEXT: Record<RiskCode, (n: number) => string> = {
  fix_first: (n) => plural(n, "Fix first CVE"),
  critical_alerts: (n) => plural(n, "critical alert"),
  past_support: (n) => `${n.toLocaleString()} past end of support`,
  high_cves: (n) => plural(n, "High priority CVE"),
  violations: (n) => plural(n, "critical violation"),
  ending: (n) => `${n.toLocaleString()} ending within 90 days`,
  past_coverage: (n) => `${n.toLocaleString()} out of support cover`,
  capacity: (n) => `Rack space ${n}% used`,
  few_versions: (n) => `${plural(n, "device")} without a software version`,
  vulnerabilities_off: () => "Vulnerability checking is off",
  no_devices: () => "No devices",
  not_visible: () => "You can't view its devices",
}

export function reasonText(reason: RiskReason): string {
  return REASON_TEXT[reason.code](reason.count ?? 0)
}

/** The list a reason's number comes from; null when none shows the same. */
export function reasonLink(
  row: SiteOverviewRow,
  reason: RiskReason,
  data: RackStatuses
): OverviewLink | null {
  if (!reason.linked) return null
  switch (reason.code) {
    case "few_versions":
      return {
        to: "/devices",
        search: {
          site: row.id,
          software_version: "__none__",
          ...(row.devices_planned ? { expected_on: "__none__" } : {}),
        },
      }
    case "vulnerabilities_off":
    case "no_devices":
    case "not_visible":
      return null
    default:
      return overviewLink(row, reason.code, data)
  }
}
