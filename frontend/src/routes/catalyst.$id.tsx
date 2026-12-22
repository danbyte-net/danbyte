import { useEffect, useMemo, useRef, useState } from "react"
import { createFileRoute, useNavigate, useSearch } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, ListChecks, Plug, RefreshCw } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { CatalystConnection } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import {
  AcceptingButton,
  AcceptingDialog,
  useAcceptingWatch,
  useCatalystAccepting,
} from "@/components/catalyst/accepting"
import type { CatalystRest } from "@/components/catalyst/accepting"
import { CatalystConnectionDialog } from "@/components/catalyst/connection-dialog"
import { CatalystDeleteDialog } from "@/components/catalyst/delete-dialog"
import { CatalystImportSetupDialog } from "@/components/catalyst/import-setup-dialog"
import {
  CatalystLinksPanel,
  CatalystModelsPanel,
  CatalystRunsPanel,
  useCatalystLinkCount,
  useCatalystModels,
} from "@/components/catalyst/panels"
import { refreshCatalyst } from "@/components/catalyst/refresh"
import {
  CatalystReview,
  useCatalystChangeCounts,
} from "@/components/catalyst/review"
import { useCatalystTest } from "@/components/catalyst/use-connection-test"
import { isRunActive } from "@/components/background-run"
import { TimeCell } from "@/components/cells/time-ago"
import {
  CATALYST_MODE,
  CatalystLastSync,
  CatalystTestBadge,
  buildCatalystCheckColumns,
  notReadText,
} from "@/components/columns/catalyst-columns"
import { DataTable } from "@/components/data-table"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { PreviewBadge } from "@/components/preview-badge"
import { Button } from "@/components/ui/button"

const OBJECT_TYPE = "integrations.catalystconnection"

const TABS = [
  "overview",
  "review",
  "linked",
  "runs",
  "models",
  "journal",
  "history",
] as const
type Tab = (typeof TABS)[number]

export const Route = createFileRoute("/catalyst/$id")({
  component: CatalystConnectionPage,
})

function CatalystConnectionPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["catalyst-connection", id],
    queryFn: () => api<CatalystConnection>(`/api/catalyst-connections/${id}/`),
    // While a run is queued or going, its result is worth waiting for.
    refetchInterval: (query) => (query.state.data?.queued_at ? 5000 : false),
  })
  if (q.isPending) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  return <CatalystConnectionDetail conn={q.data} />
}

export function CatalystConnectionDetail({
  conn,
}: {
  conn: CatalystConnection
}) {
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)
  const nav = useNavigate()
  const qc = useQueryClient()
  const search: Record<string, unknown> = useSearch({ strict: false })
  const { canDo } = useMe()
  const canChange = canDo("catalystconnection", "change")
  const canReview = canDo("catalystchange", "view")
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [importing, setImporting] = useState(false)
  const canLinks = canDo("catalystlink", "view")
  const counts = useCatalystChangeCounts(conn.id, canReview)
  const linked = useCatalystLinkCount(conn.id, canLinks)
  const models = useCatalystModels(conn.id, !!conn.setup_at)
  const accepting = useCatalystAccepting(conn.id, canReview)
  const [details, setDetails] = useState(false)
  // What an accept left: the review list, filtered to it.
  const rest = (["choice", "failed"] as const).find((r) => r === search.state)
  const goRest = (state: CatalystRest | undefined) =>
    void nav({
      to: ".",
      search: (prev: Record<string, unknown>) => ({
        ...prev,
        ...(state && { tab: "review" }),
        state,
      }),
      replace: !state,
    })
  useAcceptingWatch(conn.id, accepting, goRest)
  const test = useCatalystTest()
  const sync = useMutation({
    mutationFn: () =>
      api<{ queued: boolean }>(`/api/catalyst-connections/${conn.id}/sync/`, {
        method: "POST",
        body: "{}",
      }),
    onSuccess: (r) => {
      if (r.queued) toast.success("Sync started")
      else toast.info("A sync is already running.")
      refreshCatalyst(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const syncing = sync.isPending || !!conn.queued_at
  // A connection just added arrives with ?test=1: test it once, then drop it.
  const testFlag = search.test
  const autoTested = useRef(false)
  const { mutate: runTest } = test
  useEffect(() => {
    if (!testFlag || autoTested.current) return
    autoTested.current = true
    if (canChange) runTest(conn.id)
    void nav({
      to: ".",
      search: (prev: Record<string, unknown>) => {
        const next = { ...prev }
        delete next.test
        return next
      },
      replace: true,
    })
  }, [testFlag, canChange, runTest, conn.id, nav])
  // A run that just ended has changed what the other tabs show.
  const lastSync = conn.last_sync_at
  const seenSync = useRef(lastSync)
  useEffect(() => {
    if (seenSync.current === lastSync) return
    seenSync.current = lastSync
    for (const key of ["catalyst-changes", "catalyst-links", "catalyst-models"])
      void qc.invalidateQueries({ queryKey: [key] })
  }, [lastSync, qc])

  const setupFirst = !conn.setup_at && (
    <EmptyState title="Set up the import first">
      {canChange && (
        <Button
          writes="PUT /api/catalyst-connections/{}/setup/"
          size="sm"
          className="mt-2"
          onClick={() => setImporting(true)}
        >
          <ListChecks className="h-3.5 w-3.5" /> Set up import
        </Button>
      )}
    </EmptyState>
  )

  return (
    <DetailShell
      backTo="/catalyst"
      backLabel="Catalyst Center"
      title={conn.name}
      edit={canChange && <EditButton onClick={() => setEditing(true)} />}
      actions={
        canChange && (
          <>
            {conn.setup_at && (
              <Button
                writes="POST /api/catalyst-connections/{}/sync/"
                size="sm"
                disabled={syncing || !conn.enabled}
                onClick={() => sync.mutate()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {syncing ? "Syncing…" : "Sync now"}
              </Button>
            )}
            <Button
              writes="PUT /api/catalyst-connections/{}/setup/"
              variant={conn.setup_at ? "outline" : "default"}
              size="sm"
              onClick={() => setImporting(true)}
            >
              <ListChecks className="h-3.5 w-3.5" /> Import setup
            </Button>
            <Button
              writes="POST /api/catalyst-connections/{}/test/"
              variant="outline"
              size="sm"
              disabled={test.isPending}
              onClick={() => test.mutate(conn.id)}
            >
              <Plug className="h-3.5 w-3.5" />
              {test.isPending ? "Testing…" : "Test connection"}
            </Button>
            <Button variant="outline" size="sm" asChild>
              <a
                href={`/api/catalyst-connections/${conn.id}/diagnostics/`}
                download
              >
                <Download className="h-3.5 w-3.5" /> Download diagnostics
              </a>
            </Button>
          </>
        )
      }
      remove={
        canDo("catalystconnection", "delete") && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={conn.name}
          badges={
            <>
              {!conn.enabled && (
                <Badge variant="secondary" className="text-[10px]">
                  Disabled
                </Badge>
              )}
              <CatalystTestBadge conn={conn} />
              <PreviewBadge product="Catalyst Center" />
              {accepting && isRunActive(accepting) && tab !== "review" && (
                <AcceptingButton
                  run={accepting}
                  size="xs"
                  onOpen={() => setDetails(true)}
                />
              )}
            </>
          }
          subtitle={
            <span className="font-mono text-[12px]">{conn.address}</span>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(canReview
          ? [
              {
                value: "review",
                label: "Review",
                count: counts.data?.open || undefined,
              },
            ]
          : []),
        ...(canLinks
          ? [
              {
                value: "linked",
                label: "Linked",
                count: linked.data || undefined,
              },
            ]
          : []),
        { value: "runs", label: "Runs" },
        {
          value: "models",
          label: "Unmatched models",
          count: models.data?.results.length || undefined,
        },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <Overview conn={conn} />
      </DetailTab>
      {canReview && (
        <DetailTab value="review">
          {setupFirst || (
            <CatalystReview
              id={conn.id}
              canChange={canDo("catalystchange", "change")}
              rest={rest}
              onRestShown={() => goRest(undefined)}
              onDetails={() => setDetails(true)}
            />
          )}
        </DetailTab>
      )}
      {canLinks && (
        <DetailTab value="linked">
          {setupFirst || <CatalystLinksPanel id={conn.id} />}
        </DetailTab>
      )}
      <DetailTab value="runs">
        {setupFirst || (
          <CatalystRunsPanel id={conn.id} lastSync={conn.last_sync_at} />
        )}
      </DetailTab>
      <DetailTab value="models">
        {setupFirst || <CatalystModelsPanel id={conn.id} />}
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType={OBJECT_TYPE} objectId={conn.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={conn.id} />
      </DetailTab>
      {details && accepting && (
        <AcceptingDialog
          run={accepting}
          onClose={() => setDetails(false)}
          onShow={goRest}
        />
      )}
      {editing && (
        <CatalystConnectionDialog connection={conn} onOpenChange={setEditing} />
      )}
      {importing && (
        <CatalystImportSetupDialog
          id={conn.id}
          onClose={() => setImporting(false)}
        />
      )}
      {deleting && (
        <CatalystDeleteDialog
          connection={conn}
          onClose={() => setDeleting(false)}
          onDeleted={() => void nav({ to: "/catalyst" })}
        />
      )}
    </DetailShell>
  )
}

function Overview({ conn }: { conn: CatalystConnection }) {
  const columns = useMemo(() => buildCatalystCheckColumns(), [])
  const connection: KvRow[] = [
    { label: "Address", value: mono(conn.address), copy: conn.address },
    { label: "Version", value: conn.version ? mono(conn.version) : dash },
    { label: "Login", value: conn.credentials_set ? "Set" : "Not set" },
    { label: "Verify TLS", value: conn.verify_ssl ? "Yes" : "No" },
    {
      label: "Last test",
      value: conn.last_test_at ? <TimeCell iso={conn.last_test_at} /> : dash,
    },
  ]
  if (conn.last_test_error)
    connection.push({
      label: "Last error",
      value: (
        <span className="text-xs text-destructive">{conn.last_test_error}</span>
      ),
    })
  return (
    <div className="space-y-6">
      <div className="grid gap-4 lg:grid-cols-2">
        <KvCard title="Connection" rows={connection} />
        <KvCard title="Import" rows={importRows(conn)} />
      </div>
      <section>
        <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
          What the account may read
        </h2>
        {conn.last_test_checks.length === 0 ? (
          <EmptyState title="No test result yet." />
        ) : (
          <DataTable
            data={conn.last_test_checks}
            columns={columns}
            flexColumn="detail"
            tableId="catalyst-checks"
            embedded
            unpaged
          />
        )}
      </section>
    </div>
  )
}

function importRows(conn: CatalystConnection): KvRow[] {
  if (!conn.setup_at)
    return [
      { label: "Setup", value: <Badge variant="secondary">Not set up</Badge> },
    ]
  const c = conn.last_sync_counts
  const num = (n: number) => <span className="num">{n.toLocaleString()}</span>
  const rows: KvRow[] = [
    { label: "Mode", value: CATALYST_MODE[conn.sync_mode] },
    {
      label: "Interval",
      value:
        conn.sync_mode === "manual" ? (
          dash
        ) : (
          <span className="num">{conn.poll_interval_minutes} min</span>
        ),
    },
    { label: "Address VRF", value: conn.vrf_name || "Global" },
    { label: "Last sync", value: <CatalystLastSync conn={conn} /> },
  ]
  if (conn.last_sync_error)
    rows.push({
      label: "Last error",
      value: (
        <span className="text-xs text-destructive">{conn.last_sync_error}</span>
      ),
    })
  if (c.devices !== undefined)
    rows.push({ label: "Devices read", value: num(c.devices) })
  if (c.hidden)
    rows.push({ label: "Counted but not shown", value: num(c.hidden) })
  if (c.missing) rows.push({ label: "Missing", value: num(c.missing) })
  const closed = Object.keys(c.not_read ?? {})
  if (closed.length)
    rows.push({
      label: "Access",
      value: <Badge variant="warning">{notReadText(closed)}</Badge>,
    })
  return rows
}
