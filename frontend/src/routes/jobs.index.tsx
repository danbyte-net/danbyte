import { useEffect, useMemo, useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery, keepPreviousData } from "@tanstack/react-query"
import { AlertTriangle, Cpu, Clock, RefreshCw } from "lucide-react"

import { toSetting } from "@/lib/settings-catalog"
import { api } from "@/lib/api"
import type {
  JobsResponse,
  JobBrief,
  SystemJobStatus,
  ScheduledResponse,
  ScheduledTask,
  EngineHeartbeat,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { FacetGroup, FilterRail } from "@/components/filter-rail"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { DataTable } from "@/components/data-table"
import {
  STATE_META,
  StateBadge,
  buildJobColumns,
  fmtDuration,
} from "@/components/columns/job-columns"
import { workerColumns } from "@/components/columns/worker-columns"
import { JobBulkBar } from "@/components/job-bulk-bar"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { TimeCell } from "@/components/cells/time-ago"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { useUrlText } from "@/lib/use-url-state"

export const Route = createFileRoute("/jobs/")({ component: JobsPage })

type Variant = "secondary" | "info" | "success" | "destructive" | "warning"

// The state badge and duration live with the job columns; the job page and
// the NetBox import read them from here as before.
export { STATE_META, StateBadge, fmtDuration }

// Run-log status → badge tint (Scheduled tasks section).
const RUN_VARIANT: Record<string, Variant> = {
  ok: "success",
  failed: "destructive",
  running: "info",
  skipped: "secondary",
}

function RunStatusBadge({ status }: { status: string }) {
  return <Badge variant={RUN_VARIANT[status] ?? "secondary"}>{status}</Badge>
}

// The periodic beat - systemd-timer oneshots that never touch RQ. Surfaced so
// admins can see each one ran and when (digest, discovery, Outpost driver, …).
function ScheduledTasksCard({ tasks }: { tasks: ScheduledTask[] }) {
  return (
    <section className="rounded-lg border border-border">
      <header className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <Clock className="h-3.5 w-3.5 text-muted-foreground" />
        <h2 className="text-sm font-semibold">Scheduled tasks</h2>
        <span className="text-xs text-muted-foreground">
          the periodic beat - runs on a timer, outside the queue
        </span>
      </header>
      <div className="divide-y divide-border">
        {tasks.map((t) => (
          <div
            key={t.name}
            className="flex items-center gap-3 px-3 py-2 text-[13px]"
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="font-medium">{t.label}</span>
                {t.cadence && (
                  <span className="text-[11px] text-muted-foreground">
                    {t.cadence}
                  </span>
                )}
                {t.last_run ? (
                  <RunStatusBadge status={t.last_run.status} />
                ) : (
                  <Badge variant="secondary">never run</Badge>
                )}
              </div>
              {t.last_run?.summary && (
                <div className="truncate text-xs text-muted-foreground">
                  {t.last_run.summary}
                </div>
              )}
            </div>
            <div className="shrink-0 text-right text-xs whitespace-nowrap text-muted-foreground">
              {t.last_run ? <TimeCell iso={t.last_run.started_at} /> : "-"}
              {t.last_run?.duration_seconds != null && (
                <div className="text-[11px]">
                  {fmtDuration(t.last_run.duration_seconds)}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

// Where checks actually run - the local engine + any Outposts - with heartbeats.
function EnginesCard({ engines }: { engines: EngineHeartbeat[] }) {
  if (engines.length === 0) return null
  return (
    <section className="rounded-lg border border-border">
      <header className="flex items-center gap-2 border-b border-border px-3 py-2">
        <Cpu className="h-3.5 w-3.5 text-muted-foreground" />
        <h2 className="text-sm font-semibold">Engines &amp; Outposts</h2>
        <span className="text-xs text-muted-foreground">
          check-run locations and their last heartbeat
        </span>
      </header>
      <div className="divide-y divide-border">
        {engines.map((e) => (
          <div
            key={e.id}
            className="flex items-center gap-2 px-3 py-2 text-[13px]"
          >
            <span className="font-medium">{e.name}</span>
            <Badge variant={e.kind === "local" ? "secondary" : "info"}>
              {e.kind === "local"
                ? "Local"
                : e.kind === "remote"
                  ? "Outpost"
                  : e.kind}
            </Badge>
            {!e.enabled ? (
              <Badge variant="secondary">disabled</Badge>
            ) : e.stale_since ? (
              <Badge variant="destructive">stale</Badge>
            ) : e.last_seen_at ? (
              <Badge variant="success">online</Badge>
            ) : null}
            <span className="ml-auto text-xs whitespace-nowrap text-muted-foreground">
              {e.last_seen_at ? (
                <>
                  last seen <TimeCell iso={e.last_seen_at} />
                </>
              ) : (
                "never seen"
              )}
            </span>
          </div>
        ))}
      </div>
    </section>
  )
}

// Countdown formatting: whole seconds → "3m 20s" / "45s" / "any moment".
function fmtCountdown(sec: number): string {
  if (sec <= 0) return "any moment"
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return m > 0 ? `${m}m ${s}s` : `${s}s`
}

// The self-upgrade can't be an RQ job (it restarts the workers), so it's shown
// here as a system entry: live progress while upgrading, otherwise the next
// auto-update countdown. Ticks locally every second for a smooth countdown.
function SystemUpgradeCard({ system }: { system: SystemJobStatus }) {
  const [, tick] = useState(0)
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 1000)
    return () => clearInterval(id)
  }, [])

  const up = system.upgrade
  const au = system.auto_update

  if (up.active) {
    const pct = up.pct ?? 0
    return (
      <div className="rounded-lg border border-primary/30 bg-primary/5 px-3 py-2.5">
        <div className="flex items-center gap-2 text-[13px]">
          <RefreshCw className="h-4 w-4 animate-spin text-primary" />
          <span className="font-medium">
            Upgrading Danbyte{up.version_to ? ` to ${up.version_to}` : ""}
          </span>
          <span className="text-muted-foreground">· {up.step ?? "…"}</span>
          <span className="ml-auto text-muted-foreground tabular-nums">
            {pct}%
          </span>
        </div>
        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full bg-primary transition-all"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
    )
  }

  if (up.state === "failed") {
    return (
      <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          Last upgrade failed
          {up.error ? `: ${up.error}` : ""}. Danbyte was rolled back.
        </span>
      </div>
    )
  }

  if (au.enabled) {
    const remaining =
      au.next_check != null ? au.next_check - Date.now() / 1000 : null
    return (
      <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-[13px]">
        <Clock className="h-4 w-4 text-muted-foreground" />
        <span className="font-medium">Automatic updates on</span>
        {remaining != null && (
          <span className="ml-auto text-muted-foreground">
            Next check in{" "}
            <span className="text-foreground tabular-nums">
              {fmtCountdown(remaining)}
            </span>
          </span>
        )}
      </div>
    )
  }

  return null
}

const PAGE_SIZE = 50

// Stable empty selection for the single-select rail facets below.
const EMPTY_FACET: Set<string> = new Set()

function JobsPage() {
  const { can, me } = useMe()
  const [tab, setTab] = useState<"scheduled" | "engines" | "workers" | "queue">(
    "scheduled"
  )
  // Status + queue filters live in the URL (`?state=failed&queue=default`).
  const [state, setState] = useUrlText("state", "all", { replace: true })
  const [queue, setQueue] = useUrlText("queue", "all", { replace: true })
  const [offset, setOffset] = useState(0)
  // Ticked jobs, for Requeue and Cancel. The page polls, so the selection is
  // kept by id across refreshes rather than by row object.
  const [selected, setSelected] = useState<JobBrief[]>([])
  const columns = useMemo(() => buildJobColumns({ selection: true }), [])

  const params = new URLSearchParams({
    state,
    queue,
    limit: String(PAGE_SIZE),
    offset: String(offset),
  })

  const q = useQuery({
    queryKey: ["jobs", state, queue, offset],
    queryFn: () => api<JobsResponse>(`/api/jobs/?${params}`),
    placeholderData: keepPreviousData,
    // Live view: poll while the page is open so running/queued counts move.
    refetchInterval: 2500,
    enabled: can("jobs.manage"),
  })

  // The periodic beat (scheduled tasks) + engine/Outpost heartbeats.
  const sched = useQuery({
    queryKey: ["jobs", "scheduled"],
    queryFn: () => api<ScheduledResponse>("/api/jobs/scheduled/"),
    refetchInterval: 5000,
    enabled: can("jobs.manage"),
  })

  if (!can("jobs.manage")) {
    return (
      <ListPageShell title="Jobs">
        <EmptyState title="You don't have permission to view background jobs.">
          Ask an administrator for the{" "}
          <span className="font-mono">jobs.manage</span> permission.
        </EmptyState>
      </ListPageShell>
    )
  }

  const data = q.data
  // Indexed access may miss a key at runtime; type it honestly so the `?? 0`
  // fallbacks below are meaningful (Record<string, number> would lie).
  const counts: Record<string, number | undefined> = data?.counts.by_state ?? {}
  const workers = data?.workers ?? []
  const busyWorkers = workers.filter((w) => w.state === "busy").length
  const queued = counts.queued ?? 0
  const open = queued + (counts.rate_limited ?? 0) + (counts.started ?? 0)

  // Only surface deferred/scheduled facets when there's something in them.
  // Counts come from the server's aggregates, not the visible page - no "All"
  // row is needed: the rail's own "clear" is what resets to every state.
  const baseStates = ["queued", "started", "finished", "failed"]
  const extraStates = ["rate_limited", "deferred", "scheduled"].filter(
    (s) => (counts[s] ?? 0) > 0
  )
  const statusFacets = [...baseStates, ...extraStates].map((s) => ({
    value: s,
    label: STATE_META[s]?.label ?? s,
    count: counts[s] ?? 0,
  }))
  // Indexed access may miss a key at runtime; type it honestly (as with
  // `counts` above) so the fallbacks below are meaningful.
  const byQueue: Record<string, Record<string, number> | undefined> =
    data?.counts.by_queue ?? {}
  const queues = data?.queues ?? []
  const queueFacets = queues.map((qn) => ({
    value: qn,
    label: qn,
    // Honour the active state filter so the two facet groups agree.
    count:
      state === "all"
        ? Object.values(byQueue[qn] ?? {}).reduce((a, b) => a + b, 0)
        : (byQueue[qn]?.[state] ?? 0),
  }))

  const rows = data?.jobs ?? []
  const filteredTotal = data?.total ?? 0
  const pages = Math.max(1, Math.ceil(filteredTotal / PAGE_SIZE))
  const page = Math.floor(offset / PAGE_SIZE) + 1

  const noWorkers = workers.length === 0
  const stalled = noWorkers && queued > 0

  // Worker roll-up - the same readout on every tab, in the shell's action slot.
  const workerReadout = (
    <span className="flex items-center gap-2 text-xs text-muted-foreground">
      <Cpu className="h-3.5 w-3.5" />
      <span>
        <span
          className={
            workers.length > 0
              ? "font-medium text-foreground"
              : "font-medium text-destructive"
          }
        >
          {workers.length}
        </span>{" "}
        worker{workers.length === 1 ? "" : "s"}
        {workers.length > 0 && ` · ${busyWorkers} busy`}
      </span>
    </span>
  )

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex h-10 shrink-0 items-center border-b border-border px-4 lg:px-6">
        <SegmentedTabs
          value={tab}
          onValueChange={setTab}
          items={[
            {
              value: "scheduled",
              label: "Scheduled",
              count: sched.data?.tasks.length ?? null,
            },
            {
              value: "engines",
              label: "Engines & Outposts",
              count: sched.data?.engines.length ?? null,
            },
            {
              value: "workers",
              label: "Workers",
              count: workers.length || null,
            },
            // What waits or runs; the list below also keeps finished ones.
            { value: "queue", label: "Queue", count: open || null },
          ]}
        />
      </div>

      {tab === "scheduled" && (
        <ListPageShell
          title="Jobs"
          count={sched.data?.tasks.length}
          actions={workerReadout}
          query={sched}
        >
          <ScheduledTasksCard tasks={sched.data?.tasks ?? []} />
        </ListPageShell>
      )}

      {tab === "engines" && (
        <ListPageShell
          title="Jobs"
          count={sched.data?.engines.length}
          actions={workerReadout}
          query={sched}
        >
          {sched.data && sched.data.engines.length === 0 ? (
            <EmptyState title="No monitoring engines yet.">
              None are configured for this tenant - the local engine appears
              here once checks run.
            </EmptyState>
          ) : (
            <EnginesCard engines={sched.data?.engines ?? []} />
          )}
        </ListPageShell>
      )}

      {tab === "workers" && (
        <ListPageShell
          title="Jobs"
          count={q.data ? workers.length : undefined}
          actions={
            <>
              {workerReadout}
              {me?.is_superuser && (
                <Button size="sm" variant="outline" asChild>
                  <Link {...toSetting("install.services")}>Change number</Link>
                </Button>
              )}
            </>
          }
          query={q}
        >
          <DataTable
            data={workers}
            columns={workerColumns}
            flexColumn="job"
            stickyHeader
            tableId="job-workers"
            enableExport={false}
          />
        </ListPageShell>
      )}

      {tab === "queue" && (
        <ListPageShell
          title="Jobs"
          count={q.data ? filteredTotal : undefined}
          actions={workerReadout}
          /* State + queue are single-select and *server-side* (query params →
             paginated API), so the facets are driven from the server's own
             aggregates rather than the visible page; clearing a group is what
             widens it back to "any". */
          rail={
            <FilterRail
              active={[state, queue].filter((v) => v !== "all").length}
              onClear={() => {
                setState("all")
                setQueue("all")
                setOffset(0)
              }}
            >
              <FacetGroup
                label="Status"
                options={statusFacets}
                selected={state === "all" ? EMPTY_FACET : new Set([state])}
                onToggle={(v) => {
                  setState(v === state ? "all" : v)
                  setOffset(0)
                }}
              />
              <FacetGroup
                label="Queue"
                options={queueFacets}
                selected={queue === "all" ? EMPTY_FACET : new Set([queue])}
                onToggle={(v) => {
                  setQueue(v === queue ? "all" : v)
                  setOffset(0)
                }}
              />
            </FilterRail>
          }
          query={q}
        >
          <div className="space-y-3">
            {/* Self-upgrade progress / next auto-update countdown. */}
            {data?.system && <SystemUpgradeCard system={data.system} />}

            {/* No-workers diagnostic - the exact failure mode this page exists for. */}
            {stalled && (
              <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2.5 text-[13px] text-destructive">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <span className="font-medium">No workers are running.</span>{" "}
                  {queued.toLocaleString()} job{queued === 1 ? "" : "s"} are
                  queued and won't be processed until a worker comes online (
                  <code className="font-mono">
                    systemctl --user start danbyte-workers
                  </code>
                  ).
                </div>
              </div>
            )}

            {data?.truncated && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[13px] text-amber-800 dark:text-amber-300">
                Showing the first {data.total.toLocaleString()} jobs - narrow by
                state or queue to see the rest.
              </div>
            )}

            <DataTable
              data={rows}
              columns={columns}
              onSelectedRowsChange={setSelected}
              selectedRows={selected}
              flexColumn="job"
              stickyHeader
              tableId="jobs"
              enableExport={false}
              serverPagination={{
                page,
                pageCount: pages,
                totalRows: filteredTotal,
                onPageChange: (p) => setOffset((p - 1) * PAGE_SIZE),
              }}
            />
            <JobBulkBar
              ids={selected.map((j) => j.id)}
              onCleared={() => setSelected([])}
            />
          </div>
        </ListPageShell>
      )}
    </div>
  )
}
