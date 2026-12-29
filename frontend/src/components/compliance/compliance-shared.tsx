import type { QueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { Badge } from "@/components/ui/badge"
import type {
  ComplianceExpr,
  ComplianceRef,
  ComplianceRule,
  ComplianceSeverity,
  ComplianceTriageState,
} from "@/lib/api"
import { hasText, isListExpr } from "@/lib/filter-expr"
import { cn } from "@/lib/utils"

/** A rule's severity → its Badge variant. One badge per severity. */
export const SEV_VARIANT: Record<
  ComplianceSeverity,
  "destructive" | "warning" | "secondary"
> = { critical: "destructive", warning: "warning", info: "secondary" }

export const SEVERITIES: ComplianceSeverity[] = ["critical", "warning", "info"]

export const SEVERITY_RANK: Record<ComplianceSeverity, number> = {
  critical: 3,
  warning: 2,
  info: 1,
}

export const SEVERITY_LABEL: Record<ComplianceSeverity, string> = {
  critical: "Critical",
  warning: "Warning",
  info: "Info",
}

/** The synthetic rule IaC config drift reports under. */
export const CONFIG_DRIFT_RULE_ID = "config-drift"

export const OBJ_ROUTE: Record<string, string> = {
  prefix: "/prefixes/$id",
  ipaddress: "/ips/$id",
  device: "/devices/$id",
  vlan: "/vlans/$id",
  vrf: "/vrfs/$id",
  site: "/sites/$id",
  virtualmachine: "/virtual-machines/$id",
}

const PLURAL: Record<string, [string, string]> = {
  prefix: ["prefix", "prefixes"],
  ipaddress: ["IP address", "IP addresses"],
  device: ["device", "devices"],
  vlan: ["VLAN", "VLANs"],
  vrf: ["VRF", "VRFs"],
  site: ["site", "sites"],
  virtualmachine: ["virtual machine", "virtual machines"],
}

/** "3 devices", "1 IP address" - a count of one object type. */
export function countOf(objectType: string, n: number): string {
  const [one, many] = PLURAL[objectType] ?? ["object", "objects"]
  return `${n.toLocaleString()} ${n === 1 ? one : many}`
}

/** "12 devices, 3 virtual machines" - a rule's failures per object type,
 * the types with none left out (all of them when nothing fails). */
export function countByType(byType: Record<string, number>): string {
  const entries = Object.entries(byType)
  const failing = entries.filter(([, n]) => n > 0)
  return (failing.length ? failing : entries.slice(0, 1))
    .map(([t, n]) => countOf(t, n))
    .join(", ")
}

/** The object types a rule applies to, as one line ("Device, Virtual
 * machine"). */
export function typesLabel(types: string[]): string {
  return types.map((t) => OBJECT_TYPE_LABEL[t] ?? t).join(", ")
}

/** An object type's label, or the key itself for one this page lacks. */
export function typeName(t: string): string {
  return (OBJECT_TYPE_LABEL as Record<string, string | undefined>)[t] ?? t
}

export const OBJECT_TYPE_LABEL: Record<string, string> = {
  prefix: "Prefix",
  ipaddress: "IP address",
  device: "Device",
  vlan: "VLAN",
  vrf: "VRF",
  site: "Site",
  virtualmachine: "Virtual machine",
}

export function SeverityBadge({
  severity,
  quiet,
  className,
}: {
  severity: ComplianceSeverity
  /** Without its colour: how bad a rule would be, while nothing fails it. */
  quiet?: boolean
  className?: string
}) {
  return (
    <Badge
      variant={quiet ? "secondary" : SEV_VARIANT[severity]}
      className={className}
    >
      {SEVERITY_LABEL[severity]}
    </Badge>
  )
}

/** A violation's triage state. Open is the default and carries no badge in
 * dense rows unless `showOpen` asks for one. */
export function TriageBadge({
  state,
  showOpen,
  className,
}: {
  state: ComplianceTriageState | undefined
  showOpen?: boolean
  className?: string
}) {
  if (!state || state === "open")
    return showOpen ? (
      <Badge variant="outline" className={className}>
        Open
      </Badge>
    ) : null
  return (
    <Badge variant="secondary" className={cn(className)}>
      {state === "acknowledged" ? "Acknowledged" : "Snoozed"}
    </Badge>
  )
}

const SCALAR_WORDS: Record<string, string> = {
  "=": "is",
  "!=": "is not",
  "~": "contains",
  "!~": "lacks",
  ">": ">",
  "<": "<",
  ">=": ">=",
  "<=": "<=",
}

function fieldWord(key: string): string {
  if (key.startsWith("cf.")) return key.slice(3)
  if (key === "type") return "type"
  if (key === "os_support") return "OS support"
  if (key === "extended_support") return "extended support"
  return key.replace(/_/g, " ")
}

/** The statuses of OS support, inside a sentence. */
const OS_SUPPORT: Record<string, string> = {
  supported: "supported",
  ending: "ending soon",
  eol: "ended",
  unknown: "unknown",
}

/** A scope or conditions in a few words: "role is Server and owner set".
 * Catalog rows read by name from the rule's `refs`. */
export function exprSummary(
  e: ComplianceExpr | null | undefined,
  refs: Record<string, ComplianceRef> = {},
  parent?: "and" | "or"
): string {
  if (!e) return ""
  if (e.kind === "group") {
    const inner = e.terms
      .map((t) => exprSummary(t, refs, e.op))
      .join(` ${e.op} `)
    return parent && parent !== e.op ? `(${inner})` : inner
  }
  if (e.kind === "has" && e.field === "interface") {
    const text = hasText(e, refs)
    return text.charAt(0).toLowerCase() + text.slice(1)
  }
  if (e.kind === "has") return `${e.negated ? "no " : ""}${hasText(e, refs)}`
  const label = fieldWord(e.field)
  if (e.kind === "empty") return `${label} ${e.negated ? "set" : "empty"}`
  if (isListExpr(e)) {
    const names = e.values.map((v) => {
      const ref = refs[v] as ComplianceRef | undefined
      if (e.field === "os_support") return OS_SUPPORT[v] ?? v
      if (!ref) return OBJECT_TYPE_LABEL[v] ?? v
      if (ref.hidden) return "hidden"
      if (ref.missing) return "deleted"
      return ref.name ?? v
    })
    const list = names.join(e.cmp === "in" ? " or " : " nor ")
    if (e.field === "tags")
      return `${e.cmp === "in" ? "tag" : "no tag"} ${list}`
    return `${label} ${e.cmp === "in" ? "is" : "is not"} ${list}`
  }
  const scalar = e
  if (e.field === "extended_support")
    return (e.value === "true") === (e.cmp === "=")
      ? "extended support available"
      : "no extended support"
  if (scalar.cmp === "=" && scalar.value === "true") return label
  if (scalar.cmp === "=" && scalar.value === "false") return `not ${label}`
  if (scalar.cmp === "matches") return `${label} ~ /${scalar.value}/`
  if (scalar.cmp === "not_matches") return `${label} !~ /${scalar.value}/`
  return `${label} ${SCALAR_WORDS[scalar.cmp] ?? scalar.cmp} ${scalar.value}`
}

export function ruleSummary(
  r: Pick<ComplianceRule, "field" | "pattern" | "tag" | "cf_key"> & {
    eol_fail_on?: string
    coverage_fail_on?: string
    fail_on_unknown?: boolean
    vuln_fail_on?: string
    cvss_min?: string | number | null
    vuln_version_only?: boolean
    min_count?: number | null
    uplink_roles?: string[]
    count_members?: boolean
    config_has?: string
    config_has_not?: string
    config_block?: string
    check_type: string
    check_type_display?: string
    scope?: ComplianceExpr | null
    condition?: ComplianceExpr | null
    refs?: Record<string, ComplianceRef>
  }
): string {
  const check = checkSummary(r)
  return r.scope ? `${exprSummary(r.scope, r.refs)} · ${check}` : check
}

function checkSummary(r: Parameters<typeof ruleSummary>[0]): string {
  switch (r.check_type) {
    case "expression":
      return `must: ${exprSummary(r.condition, r.refs)}`
    case "required":
      return `${r.field} must be set`
    case "forbidden":
      return `${r.field} must be empty`
    case "regex":
      return `${r.field} ~ /${r.pattern}/`
    case "required_tag":
      return `must have tag “${r.tag}”`
    case "required_cf":
      return `cf “${r.cf_key}” must be set`
    case "eol_status":
      return r.eol_fail_on === "unknown"
        ? "platform must have end-of-life data"
        : r.eol_fail_on === "ending"
          ? "platform support must not be ending"
          : "platform must not be end of life"
    case "coverage": {
      const scope = r.tag ? `devices tagged “${r.tag}”` : "devices"
      if (r.coverage_fail_on === "lapsed")
        return `${scope} must not have expired coverage`
      return r.coverage_fail_on === "expiring"
        ? `${scope} must have coverage beyond the warning window`
        : `${scope} must have active coverage`
    }
    case "software_target":
      return r.fail_on_unknown
        ? "version must be the platform target, and known"
        : "version must be the platform target"
    case "vulnerabilities":
      return (
        (r.vuln_fail_on === "fix_first"
          ? "no open vulnerability to fix first"
          : r.vuln_fail_on === "high"
            ? "no open vulnerability of high priority or above"
            : r.vuln_fail_on === "cvss"
              ? `no open vulnerability of CVSS ${Number(r.cvss_min ?? 0).toFixed(1)} or over`
              : "no open vulnerability in CISA KEV") +
        (r.vuln_version_only ? ", nor a possible one" : "")
      )
    case "uplinks": {
      const roles = (r.uplink_roles ?? [])
        .map((id) => {
          const ref = r.refs?.[id]
          return ref?.hidden ? "hidden" : (ref?.name ?? "deleted")
        })
        .join(" or ")
      const n = r.min_count ?? 2
      return `at least ${n} uplink${n === 1 ? "" : "s"} to different ${roles}${
        r.count_members ? ", stack members counted" : ""
      }`
    }
    case "power_feeds":
      return "power supplies on two feeds"
    case "single_point":
      return "no single device takes the site down"
    case "config": {
      const lines = (text: string | undefined, start: string) => {
        const n = (text ?? "").split("\n").filter((l) => l.trim()).length
        return n ? [`${start} ${n} line${n === 1 ? "" : "s"}`] : []
      }
      const what = [
        ...lines(r.config_has, "must have"),
        ...lines(r.config_has_not, "must not have"),
      ].join(", ")
      return `${r.config_block ? `each ${r.config_block}` : "configuration"} ${
        what || "is checked"
      }`
    }
    default:
      return r.check_type_display ?? r.check_type
  }
}

/** An SPA path the server hands over ("/devices/<id>?tab=vulnerabilities")
 * as a router path and its search; null for anything not a local path. */
export function splitSpaPath(
  href: string | undefined | null
): { to: string; search: Record<string, string> } | null {
  if (!href || !href.startsWith("/") || href.startsWith("//")) return null
  const [path, qs = ""] = href.split("?", 2)
  return { to: path, search: Object.fromEntries(new URLSearchParams(qs)) }
}

/** A violation's detail, linked to where it is fixed when the check says
 * (a known vulnerabilities rule links to the object's vulnerabilities). */
export function ViolationDetail({
  detail,
  link,
  className,
}: {
  detail?: string
  link?: string
  className?: string
}) {
  const target = splitSpaPath(link)
  if (!detail && !target) return null
  const text = detail || "Details"
  if (!target) return <span className={className}>{text}</span>
  return (
    <Link
      to={target.to as never}
      search={target.search as never}
      className={cn("link", className)}
    >
      {text}
    </Link>
  )
}

/** Beside every "is not installed": what it can't know. */
export function OneUserNote({ className }: { className?: string }) {
  return (
    <p className={cn("text-[12px] text-muted-foreground", className)}>
      On Windows, programs that a user installed only for themselves are not
      seen.
    </p>
  )
}

/** The checks on connections: a background run works them out. */
export const CONNECTION_CHECKS = new Set([
  "uplinks",
  "power_feeds",
  "single_point",
])

/** Every query that shows a violation's state or a rule's counts. */
export function invalidateCompliance(qc: QueryClient) {
  for (const key of [
    "compliance-eval",
    "compliance-evaluate",
    "compliance-summary",
    "compliance-rule-violations",
    "compliance-packs",
    "compliance-pack",
    "compliance-rule-results",
    "object-compliance",
  ])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** What to know of the hosts before saving, under a preview's numbers. */
export function PreviewNotes({ notes }: { notes: string[] }) {
  if (!notes.length) return null
  return (
    <ul className="mt-2 space-y-0.5 text-muted-foreground">
      {[...new Set(notes)].map((n) => (
        <li key={n}>{n}</li>
      ))}
    </ul>
  )
}
