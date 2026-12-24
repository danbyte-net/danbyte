import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import type { DiscoveryFinding, FindingPlace } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { DataTable } from "@/components/data-table"
import { buildFindingColumns } from "@/components/columns/service-scan-columns"
import {
  FindingRowActions,
  useFindingActions,
} from "@/components/discovery/finding-actions"
import { useDiscoveryStatus } from "@/components/discovery/status"

// What discovery found on one device or VM and nobody accepted yet, on the
// page of that host: a count on the tab where it belongs, and the findings
// there. Only for users who may accept them; nobody else learns of them.

export type FindingHost = {
  kind: "device" | "virtual_machine" | "ip_address"
  id: string
}

/** Where a finding is shown, by where its result would appear: on a tab, or
 * beside its field on the Overview (`WithFound`). */
const TAB: Record<FindingPlace, "services" | "software" | "overview"> = {
  services: "services",
  software: "software",
  platform: "overview",
  software_version: "overview",
  serial_number: "overview",
  dns_name: "overview",
}

/** The findings of a host the reader may accept, read once for the page. */
export function useHostFindings(host: FindingHost | null) {
  const { canDo } = useMe()
  const status = useDiscoveryStatus()
  const q = useQuery({
    queryKey: ["discovery", "findings", "host", host?.kind, host?.id],
    queryFn: () =>
      apiAll<DiscoveryFinding>(
        `/api/discovery/findings/?${host!.kind}=${host!.id}&acceptable=true`
      ),
    enabled:
      !!host &&
      !!status.data?.active &&
      (canDo("ipaddress", "view") || canDo("installedsoftware", "view")),
  })
  const rows = q.data?.results
  return useMemo(() => {
    const all = rows ?? []
    // An address has one tab for all of it.
    if (host?.kind === "ip_address")
      return {
        rows: all,
        services: all.filter((f) => f.place !== "dns_name"),
        software: [],
        overview: all.filter((f) => f.place === "dns_name"),
      }
    const on = (tab: string) => all.filter((f) => TAB[f.place] === tab)
    return {
      rows: all,
      services: on("services"),
      software: on("software"),
      overview: on("overview"),
    }
  }, [rows, host?.kind])
}

/** "Found, not accepted yet": the findings, each with Accept and Ignore, and
 * both for all of them. Nothing when there are none. */
export function HostFindings({ findings }: { findings: DiscoveryFinding[] }) {
  const actions = useFindingActions()
  const { accept, ignore, reasons, busy, progress } = actions
  const columns = useMemo(
    () =>
      buildFindingColumns({
        reasons,
        omit: ["select", "host"],
        actions: (f) => <FindingRowActions finding={f} actions={actions} />,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [busy, reasons]
  )
  if (findings.length === 0) return null
  return (
    <Section
      title="Found, not accepted yet"
      count={findings.length}
      actions={
        findings.length > 1 && (
          <>
            <Button
              writes="POST /api/discovery/findings/ignore/"
              size="xs"
              variant="outline"
              disabled={busy}
              onClick={() => ignore.mutate({ rows: findings, on: true })}
            >
              {ignore.isPending ? "Ignoring…" : "Ignore all"}
            </Button>
            <Button
              writes="POST /api/discovery/findings/accept/"
              size="xs"
              disabled={busy}
              onClick={() => accept.mutate(findings)}
            >
              {progress || "Accept all"}
            </Button>
          </>
        )
      }
    >
      <DataTable
        data={findings}
        columns={columns}
        flexColumn="evidence"
        embedded
      />
    </Section>
  )
}

/** The one line on the Overview, over both columns: "5 findings to review",
 * with Review to the tab that has the most of them. */
export function FindingsNotice({ host }: { host: FindingHost }) {
  const { services, software } = useHostFindings(host)
  // Those about a field stand beside it, on this page.
  const n = services.length + software.length
  if (n === 0) return null
  return (
    <div className="flex items-center gap-3 rounded-md border border-border px-3 py-2 text-xs">
      <span>
        {n.toLocaleString()} {n === 1 ? "finding" : "findings"} to review
      </span>
      <Button asChild size="sm" variant="outline" className="ml-auto shrink-0">
        <FoundLink
          host={host}
          tab={services.length >= software.length ? "services" : "software"}
          plain
        >
          Review
        </FoundLink>
      </Button>
    </div>
  )
}

/** To the tab of the host where the findings stand. */
export function FoundLink({
  host,
  tab,
  plain,
  className,
  ...props
}: {
  host: FindingHost
  tab: "services" | "software"
  /** Inside a button, which has its own looks. */
  plain?: boolean
  className?: string
  children: React.ReactNode
}) {
  const to = {
    params: { id: host.id },
    search: { tab },
    className: plain ? className : "link text-foreground",
    ...props,
  }
  return host.kind === "ip_address" ? (
    <Link to="/ips/$id" {...to} />
  ) : host.kind === "device" ? (
    <Link to="/devices/$id" {...to} />
  ) : (
    <Link to="/virtual-machines/$id" {...to} />
  )
}
