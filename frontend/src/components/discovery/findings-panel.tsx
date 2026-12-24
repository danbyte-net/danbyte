import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import type { DiscoveryFinding, FindingsPage, ObservedService } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { FilterPanelScope } from "@/components/filter-panel"
import { Switch } from "@/components/ui/switch"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useUrlTab } from "@/lib/use-url-tab"
import { AcceptedPanel } from "@/components/discovery/accepted-panel"
import { useCount } from "@/components/discovery/status"
import { LoginQuestion } from "@/components/discovery/login-question"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useUrlTableFilters } from "@/components/table-filters"
import {
  buildFindingColumns,
  buildObservedServiceColumns,
} from "@/components/columns/service-scan-columns"
import {
  FindingRowActions,
  ReasonButton,
  useFindingActions,
} from "@/components/discovery/finding-actions"

// The review queue (#451 B3): proposals from service-scan observations -
// add a service, add installed software, map a product to a CPE - and from
// the package inventory - set a host's platform, add an application for
// well-known packages, link packages to an application - each with its
// evidence. Nothing is created until someone accepts it; Ignore hides a
// finding until the observation changes.

type Scope = { run?: string; profile?: string }

function qs(scope: Scope, extra: Record<string, string> = {}) {
  const p = new URLSearchParams()
  if (scope.run) p.set("run", scope.run)
  if (scope.profile) p.set("profile", scope.profile)
  for (const [k, v] of Object.entries(extra)) p.set(k, v)
  return p.toString()
}

type View = "review" | "accepted"
const VIEWS: readonly View[] = ["review", "accepted"]

/** What waits for a decision, and what was accepted, to take back. */
export function FindingsPanel({ scope = {} }: { scope?: Scope }) {
  const [view, setView] = useUrlTab<View>("review", "view", VIEWS)
  return (
    <div className="space-y-3">
      <SegmentedTabs
        label="Findings"
        items={[
          { value: "review", label: "To review" },
          { value: "accepted", label: "Accepted" },
        ]}
        value={view}
        onValueChange={setView}
      />
      {view === "accepted" ? (
        <AcceptedPanel query={qs(scope)} />
      ) : (
        <ReviewPanel scope={scope} />
      )}
    </div>
  )
}

function ReviewPanel({ scope }: { scope: Scope }) {
  const [showIgnored, setShowIgnored] = useState(false)
  const q = useQuery({
    queryKey: ["discovery", "findings", scope, showIgnored],
    queryFn: () =>
      apiAll<DiscoveryFinding>(
        `/api/discovery/findings/?${qs(scope, showIgnored ? { ignored: "true" } : {})}`
      ) as Promise<FindingsPage>,
  })
  const scoped = !!(scope.run || scope.profile)
  const all = useCount("/api/discovery/findings/", scoped)
  const [selected, setSelected] = useState<DiscoveryFinding[]>([])
  const [asking, setAsking] = useState<DiscoveryFinding[]>([])
  const actions = useFindingActions({
    // What was not accepted stays ticked.
    onAccepted: (refused) =>
      setSelected((now) => now.filter((f) => refused.has(f.id))),
  })
  const { accept, ignore, reasons, busy, progress } = actions

  // One question for all of them when shared logins would follow.
  const start = (chosen: DiscoveryFinding[]) =>
    chosen.some((f) => f.can_accept && f.logins?.length)
      ? setAsking(chosen)
      : accept.mutate(chosen)

  const columns = useMemo(
    () =>
      buildFindingColumns({
        reasons,
        asksLogins: true,
        actions: (f) => (
          <FindingRowActions
            finding={f}
            actions={actions}
            addHost
            onAccept={(one) => start([one])}
          />
        ),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [busy, reasons]
  )
  const rows = useMemo(() => q.data?.results ?? [], [q.data])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const loose = q.data?.without_host
  // A profile or a run shows its own. The other ones are in the whole list.
  const others = (all.data ?? 0) - rows.filter((f) => !f.ignored).length
  const elsewhere =
    scoped && others > 0 ? (
      <p className="text-xs text-muted-foreground">
        {others.toLocaleString()} more from other{" "}
        {scope.run ? "runs" : "profiles"} and sources.{" "}
        <Link
          to="/discovery/findings"
          className="text-foreground underline underline-offset-4"
        >
          Show all findings
        </Link>
      </p>
    ) : null
  const open = selected.filter((f) => !f.ignored)
  const mine = open.filter((f) => f.can_accept)
  const ignorable = selected.filter((f) => f.can_accept && !f.ignored)
  // Why the buttons are off.
  const off = !selected.length
    ? "Select findings first"
    : !open.length
      ? "The selected findings are ignored"
      : !mine.length
        ? "You may not accept the selected findings"
        : undefined
  return (
    <FilterPanelScope rail={rail} inTable>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <ReasonButton
              writes="POST /api/discovery/findings/accept/"
              size="sm"
              reason={progress ? undefined : off}
              disabled={busy}
              onClick={() => start(open)}
            >
              {progress ||
                (mine.length
                  ? `Accept ${mine.length.toLocaleString()}`
                  : "Accept")}
            </ReasonButton>
            <ReasonButton
              writes="POST /api/discovery/findings/ignore/"
              size="sm"
              variant="outline"
              reason={busy ? undefined : off}
              disabled={busy}
              onClick={() =>
                ignore.mutate(
                  { rows: ignorable, on: true },
                  { onSuccess: () => setSelected([]) }
                )
              }
            >
              {ignore.isPending
                ? "Ignoring…"
                : ignorable.length
                  ? `Ignore ${ignorable.length.toLocaleString()}`
                  : "Ignore"}
            </ReasonButton>
            <label className="ml-auto flex items-center gap-2 text-xs whitespace-nowrap">
              <Switch
                checked={showIgnored}
                onCheckedChange={setShowIgnored}
                aria-label="Show ignored"
              />
              Show ignored
            </label>
          </div>
          {rows.length > 0 && elsewhere}
          {!!loose?.ports && (
            <p className="text-xs text-muted-foreground">
              {loose.ports.toLocaleString()}{" "}
              {loose.ports === 1 ? "port is" : "ports are"} on{" "}
              {loose.addresses.toLocaleString()}{" "}
              {loose.addresses === 1 ? "address" : "addresses"} without a device
              or VM.
            </p>
          )}
          {rows.length === 0 ? (
            <EmptyState title="Nothing to review">
              {elsewhere ??
                "Findings show here after a service scan or a package inventory."}
            </EmptyState>
          ) : (
            <DataTable
              data={filteredRows}
              columns={wired}
              flexColumn="evidence"
              tableId="discovery-findings"
              searchable
              searchPlaceholder="Search findings…"
              autoColumns={false}
              selectedRows={selected}
              onSelectedRowsChange={setSelected}
            />
          )}
        </div>
      </div>
      <LoginQuestion
        rows={asking}
        onClose={() => setAsking([])}
        onAccept={(asked) => accept.mutate(asked)}
      />
    </FilterPanelScope>
  )
}

export function ObservedServicesPanel({
  scope = {},
}: {
  scope?: Scope & { device?: string; virtual_machine?: string }
}) {
  const p = new URLSearchParams(qs(scope))
  if ("device" in scope && scope.device) p.set("device", scope.device)
  if ("virtual_machine" in scope && scope.virtual_machine)
    p.set("virtual_machine", scope.virtual_machine)
  const q = useQuery({
    queryKey: ["discovery", "services", p.toString()],
    queryFn: () =>
      apiAll<ObservedService>(`/api/discovery/services/?${p.toString()}`),
  })
  const columns = useMemo(() => buildObservedServiceColumns(), [])
  const rows = useMemo(() => q.data?.results ?? [], [q.data])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (rows.length === 0)
    return (
      <EmptyState title="No open ports">
        Ports a service scan finds open show here.
      </EmptyState>
    )
  return (
    <FilterPanelScope rail={rail} inTable>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <DataTable
            data={filteredRows}
            columns={wired}
            flexColumn="banner"
            tableId="discovery-services"
            searchable
            searchPlaceholder="Search ports…"
            autoColumns={false}
          />
        </div>
      </div>
    </FilterPanelScope>
  )
}
