import { Link } from "@tanstack/react-router"

import type {
  DecimalValue,
  HostVulnerabilitySummary,
  VulnConfidence,
  VulnPriority,
  VulnSeverity,
} from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { dash } from "@/components/cells/dash"

// Severity, priority, KEV and confidence chips (#451). All on the squarish
// Badge, one variant per level; never a dot or a hand-rolled pill. One
// colour scale for both: solid red, soft red, yellow, green, plain.

type Variant =
  "destructive-solid" | "destructive" | "warning" | "success" | "outline"

export const PRIORITY_LABELS: Record<VulnPriority, string> = {
  fix_first: "Fix first",
  high: "High",
  medium: "Medium",
  low: "Low",
}

export const PRIORITY_ORDER: VulnPriority[] = [
  "fix_first",
  "high",
  "medium",
  "low",
]

const PRIORITY_VARIANT: Record<VulnPriority, Variant> = {
  fix_first: "destructive-solid",
  high: "destructive",
  medium: "warning",
  low: "success",
}

export type KnownSeverity = Exclude<VulnSeverity, "">

export const SEVERITY_LABELS: Record<KnownSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
  none: "None",
}

export const SEVERITY_ORDER: KnownSeverity[] = [
  "critical",
  "high",
  "medium",
  "low",
  "none",
]

const SEVERITY_VARIANT: Record<KnownSeverity, Variant> = {
  critical: "destructive-solid",
  high: "destructive",
  medium: "warning",
  low: "success",
  none: "outline",
}

export const CONFIDENCE_LABELS: Record<VulnConfidence, string> = {
  exact: "Exact",
  range: "Range",
  partial: "Partial",
  banner: "Version only",
}

/** A badge's own name ahead of its level, where nothing else names it
 * (a record header): "Priority Medium", "CVSS Medium 5.3". */
function Named({ name }: { name?: string }) {
  if (!name) return null
  return <span className="font-normal opacity-75">{name}</span>
}

export function PriorityBadge({
  value,
  name,
}: {
  value: VulnPriority | ""
  /** Shown ahead of the level, e.g. "Priority". */
  name?: string
}) {
  if (!value) return dash
  return (
    <Badge variant={PRIORITY_VARIANT[value]} className="gap-1">
      <Named name={name} />
      {PRIORITY_LABELS[value]}
    </Badge>
  )
}

export function SeverityBadge({
  value,
  name,
  score,
}: {
  value: VulnSeverity
  /** Shown ahead of the level, e.g. "CVSS". */
  name?: string
  /** The base score, shown after the level ("Medium 5.3"). */
  score?: number | null
}) {
  if (!value) return dash
  return (
    <Badge variant={SEVERITY_VARIANT[value]} className="gap-1">
      <Named name={name} />
      {SEVERITY_LABELS[value]}
      {score != null && <span className="num">{score.toFixed(1)}</span>}
    </Badge>
  )
}

/** "N open · M fix first · K KEV" - the host badge's hover. */
export function hostVulnSummaryText(s: HostVulnerabilitySummary): string {
  const more = s.version_only ? ` · ${versionOnlyText(s.version_only)}` : ""
  return `${s.open} open · ${s.fix_first} fix first · ${s.kev} KEV${more}`
}

/** What a banner's version alone suggests is not known: it stands beside the
 * open ones, never in them. */
export const versionOnlyText = (n: number) => `${n.toLocaleString()} possible`

/** The same as a link to the host's tab with only those. It stands beside a device's
 * name, where nothing else says what is counted. */
export function VersionOnlyLink({
  n,
  kind,
  id,
}: {
  n: number | undefined
  kind: "device" | "virtual_machine"
  id: string
}) {
  if (!n) return null
  const props = {
    params: { id },
    search: { tab: "vulnerabilities", vstatus: "version" } as const,
    className: "link num text-xs whitespace-nowrap text-muted-foreground",
    children: `${versionOnlyText(n)} ${n === 1 ? "vulnerability" : "vulnerabilities"}`,
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {kind === "device" ? (
          <Link to="/devices/$id" {...props} />
        ) : (
          <Link to="/virtual-machines/$id" {...props} />
        )}
      </TooltipTrigger>
      <TooltipContent>
        Found by the version a program shows on its port. It may be fixed
        already.
      </TooltipContent>
    </Tooltip>
  )
}

/** "Critical 9.8" - the worst open severity and the top score. */
export function hostVulnLabel(s: HostVulnerabilitySummary): string {
  const n = toNumber(s.max_cvss)
  const sev = s.worst_severity ? SEVERITY_LABELS[s.worst_severity] : "Unscored"
  return n === null ? sev : `${sev} ${n.toFixed(1)}`
}

/**
 * A host's open vulnerabilities as one severity badge with the top score,
 * linked to its Vulnerabilities tab; the counts on hover. What a banner's
 * version alone suggests stands beside it. Nothing while the summary is null
 * (the feature is off) or nothing was found.
 */
export function HostVulnBadge({
  summary,
  kind,
  id,
  compact = false,
}: {
  summary: HostVulnerabilitySummary | null | undefined
  kind: "device" | "virtual_machine"
  id: string
  /** The score alone ("9.8"), for a column whose header names it. */
  compact?: boolean
}) {
  if (!summary) return null
  const byVersion = (
    <VersionOnlyLink n={summary.version_only} kind={kind} id={id} />
  )
  if (summary.open === 0) return summary.version_only ? byVersion : null
  const variant = summary.worst_severity
    ? SEVERITY_VARIANT[summary.worst_severity]
    : "outline"
  const top = toNumber(summary.max_cvss)
  const label =
    compact && top !== null ? top.toFixed(1) : hostVulnLabel(summary)
  const search = { tab: "vulnerabilities" as const }
  const badge = (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={variant} className="num" asChild>
          {kind === "device" ? (
            <Link to="/devices/$id" params={{ id }} search={search}>
              {label}
            </Link>
          ) : (
            <Link to="/virtual-machines/$id" params={{ id }} search={search}>
              {label}
            </Link>
          )}
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        {hostVulnSummaryText(summary)}
      </TooltipContent>
    </Tooltip>
  )
  // In a column the hover says it: the score alone fits.
  if (compact) return badge
  return (
    <>
      {badge}
      {byVersion}
    </>
  )
}

/**
 * A package's open CVEs on one host (#451): the count on the worst
 * severity's badge, linked to the host's Vulnerabilities tab narrowed to the
 * package (`?vpackage=`). A dash with none.
 */
export function PackageCveBadge({
  cves,
  kind,
  id,
  packageId,
}: {
  cves: { count: number; severity: VulnSeverity } | null | undefined
  kind: "device" | "virtual_machine"
  id: string
  packageId: string
}) {
  if (!cves || cves.count === 0) return dash
  const variant = cves.severity ? SEVERITY_VARIANT[cves.severity] : "outline"
  const search = { tab: "vulnerabilities", vpackage: packageId } as never
  const label = `${cves.count}`
  const name = cves.severity
    ? `${cves.count} open, worst ${SEVERITY_LABELS[cves.severity]}`
    : `${cves.count} open`
  return (
    <Badge variant={variant} className="num" asChild>
      {kind === "device" ? (
        <Link
          to="/devices/$id"
          params={{ id }}
          search={search}
          aria-label={name}
        >
          {label}
        </Link>
      ) : (
        <Link
          to="/virtual-machines/$id"
          params={{ id }}
          search={search}
          aria-label={name}
        >
          {label}
        </Link>
      )}
    </Badge>
  )
}

/** "KEV" when CISA lists the record as exploited; the dates on hover. */
export function KevBadge({
  added,
  due,
}: {
  added: string | null
  due: string | null
}) {
  const { formatDate } = useDateFormat()
  if (!added) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant="destructive" tabIndex={0}>
          KEV
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        Known exploited since {formatDate(added)}
        {due ? ` · due ${formatDate(due)}` : ""}
      </TooltipContent>
    </Tooltip>
  )
}

const CONFIDENCE_WHY: Partial<Record<VulnConfidence, string>> = {
  partial: "The record also names hardware or an OS that is not mapped here",
  banner: "By version from a banner, may be patched",
}

/** Exact and range read as text; the others are a chip with why on hover. */
export function ConfidenceCell({ value }: { value: VulnConfidence }) {
  const why = CONFIDENCE_WHY[value]
  if (!why) return <span className="text-sm">{CONFIDENCE_LABELS[value]}</span>
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant="warning" tabIndex={0}>
          {CONFIDENCE_LABELS[value]}
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel">{why}</TooltipContent>
    </Tooltip>
  )
}

export function toNumber(v: DecimalValue | null | undefined): number | null {
  if (v === null || v === undefined || v === "") return null
  const n = typeof v === "number" ? v : Number(v)
  return Number.isFinite(n) ? n : null
}

/** CVSS score, one decimal. */
export function ScoreCell({ value }: { value: DecimalValue | null }) {
  const n = toNumber(value)
  if (n === null) return dash
  return <span className="num">{n.toFixed(1)}</span>
}

/** EPSS as a percentage, the way FIRST shows it. */
export function formatEpss(v: DecimalValue | null | undefined): string | null {
  const n = toNumber(v)
  if (n === null) return null
  const pct = n * 100
  const digits = pct >= 10 ? 0 : pct >= 1 ? 1 : 2
  return `${pct.toFixed(digits)}%`
}

export function EpssCell({ value }: { value: DecimalValue | null }) {
  const s = formatEpss(value)
  if (s === null) return dash
  return <span className="num">{s}</span>
}
