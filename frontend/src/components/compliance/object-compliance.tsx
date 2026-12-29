import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import {
  BookOpenText,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  ShieldCheck,
} from "lucide-react"

import { type DeviceComplianceViolation } from "@/lib/api"
import { Loading } from "@/components/loading"
import { objectCompliance } from "@/components/compliance/violation-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/empty-state"
import { Markdown } from "@/components/markdown"
import { QueryError } from "@/components/query-error"
import { NotChecked } from "@/components/columns/compliance-columns"
import { SEV_VARIANT, ruleSummary } from "@/routes/compliance"
import { ConfigRuleLines } from "@/components/compliance/config-lines"
import { ViolationDetail } from "@/components/compliance/compliance-shared"
import { useMe } from "@/lib/use-me"

/** Where each type has its page, and what it is called there. */
const PAGES = {
  device: ["/devices/$id", "Device"],
  virtualmachine: ["/virtual-machines/$id", "Virtual machine"],
  prefix: ["/prefixes/$id", "Prefix"],
  ipaddress: ["/ips/$id", "IP address"],
  vlan: ["/vlans/$id", "VLAN"],
  vrf: ["/vrfs/$id", "VRF"],
  site: ["/sites/$id", "Site"],
} as const
export type CompliantType = keyof typeof PAGES
export const isCompliantType = (t: string): t is CompliantType => t in PAGES

/** The rules one object fails, and how to fix each. */
export function ObjectCompliancePage({
  type,
  id,
}: {
  type: CompliantType
  id: string
}) {
  const [to, noun] = PAGES[type]
  const q = useQuery({
    ...objectCompliance(type, id),
    refetchOnWindowFocus: false,
  })
  const d = q.data
  // A configuration nobody could read is no reason to call it compliant.
  const notKnown = d?.unknown?.filter((r) => r.check_type === "config").length

  return (
    <div className="flex h-full flex-1 flex-col">
      <header className="flex h-14 shrink-0 [scrollbar-width:none] items-center gap-1.5 overflow-x-auto border-b border-border px-4 lg:px-6 [&::-webkit-scrollbar]:hidden [&>*]:shrink-0">
        <Button variant="ghost" size="sm" asChild className="h-6 px-1">
          <Link to={to} params={{ id }}>
            <ChevronLeft className="h-3 w-3" />
            {d?.object.name ?? noun}
          </Link>
        </Button>
        <ChevronRight className="h-3 w-3 opacity-60" />
        <h1 className="flex items-center gap-2 text-base font-semibold">
          <ShieldCheck className="h-4 w-4 text-muted-foreground" />
          Compliance
        </h1>
        {d && !d.all_clear && (
          <Badge variant="destructive" className="ml-2">
            {d.total} violation{d.total === 1 ? "" : "s"}
          </Badge>
        )}
        {d &&
          d.all_clear &&
          (notKnown ? (
            <Badge variant="outline" className="ml-2">
              {notKnown} not known
            </Badge>
          ) : (
            <Badge variant="success" className="ml-2">
              Compliant
            </Badge>
          ))}
        <Button
          size="sm"
          variant="outline"
          className="ml-auto"
          onClick={() => q.refetch()}
          disabled={q.isFetching}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${q.isFetching ? "animate-spin" : ""}`}
          />
          Re-evaluate
        </Button>
      </header>

      <div className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">
        <div className="mx-auto max-w-4xl space-y-3">
          {q.isLoading && <Loading />}
          {q.isError && <QueryError error={q.error} />}

          {d && d.all_clear && (
            <EmptyState
              title={notKnown ? "No violations." : "All green - no violations."}
            >
              {d.object.name} passes every enabled compliance rule
              {d.not_checked?.length || d.unknown?.length
                ? " that could be checked"
                : ""}
              .
            </EmptyState>
          )}

          {d && !d.all_clear && (
            <>
              <p className="text-sm text-muted-foreground">
                {d.object.name} currently fails {d.total} rule
                {d.total === 1 ? "" : "s"}.
              </p>
              {d.violations.map((v) => (
                <ViolationCard key={v.rule_id} v={v} type={type} id={id} />
              ))}
            </>
          )}

          {d?.unknown?.map((r) => (
            <div
              key={r.rule_id}
              className="flex min-w-0 items-center gap-2 px-4 text-[13px]"
            >
              <Link
                to="/compliance-rules/$id"
                params={{ id: r.rule_id }}
                className="link text-muted-foreground"
              >
                {r.rule_name}
              </Link>
              <Badge variant="outline">
                {r.check_type === "config" ? "Not known" : "Unknown"}
              </Badge>
              <span className="truncate text-xs text-muted-foreground">
                {r.detail}
              </span>
            </div>
          ))}
          {d?.not_checked?.map((r) => (
            <div
              key={r.rule_id}
              className="flex min-w-0 items-center gap-2 px-4 text-[13px]"
            >
              <Link
                to="/compliance-rules/$id"
                params={{ id: r.rule_id }}
                className="link text-muted-foreground"
              >
                {r.rule_name}
              </Link>
              <NotChecked reason={r.reason} />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

/** One failed rule: severity, what the rule asserts, and (expandable) its
 * Markdown remediation guide. */
function ViolationCard({
  v,
  type,
  id,
}: {
  v: DeviceComplianceViolation
  type: CompliantType
  id: string
}) {
  const [open, setOpen] = useState(false)
  const { canDo } = useMe()
  const isDrift = v.rule_id === "config-drift"

  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <Badge variant={SEV_VARIANT[v.severity]} className="capitalize">
          {v.severity}
        </Badge>
        {isDrift ? (
          <Link to="/config-drift" className="link font-medium">
            {v.rule_name}
          </Link>
        ) : (
          <Link
            to="/compliance-rules/$id"
            params={{ id: v.rule_id }}
            className="link font-medium"
          >
            {v.rule_name}
          </Link>
        )}
        {!isDrift && (
          <span className="font-mono text-xs text-muted-foreground">
            {ruleSummary(v)}
          </span>
        )}
        {!isDrift && (v.detail || v.link) && (
          <ViolationDetail
            detail={v.detail}
            link={v.link}
            className="text-xs text-muted-foreground"
          />
        )}
        {v.remediation && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto h-7 gap-1 text-muted-foreground"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
          >
            <BookOpenText className="h-3.5 w-3.5" />
            How to fix
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`}
            />
          </Button>
        )}
      </div>
      {v.description && (
        <p className="px-4 pb-3 text-[13px] text-muted-foreground">
          {v.description}
        </p>
      )}
      {v.check_type === "config" &&
        (type === "device" || type === "virtualmachine") &&
        canDo(type, "view_config") && (
          <div className="border-t border-border px-4 py-3">
            <ConfigRuleLines
              ruleId={v.rule_id}
              type={type}
              id={id}
              patterns={v.config_regex}
            />
          </div>
        )}
      {open && v.remediation && (
        <div className="border-t border-border px-4 py-3">
          <Markdown source={v.remediation} />
        </div>
      )}
    </div>
  )
}
