import { useEffect, useMemo, useRef, useState } from "react"
import { createFileRoute, useNavigate, useSearch } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { FileCode, ListChecks, Plug, RefreshCw } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ServiceNowConnection } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useListCount } from "@/lib/use-list-count"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { useConnectionAccepting } from "@/components/integrations/accepting"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import {
  ServiceNowTestBadge,
  buildServiceNowTableColumns,
} from "@/components/columns/servicenow-columns"
import { ServiceNowColumnsPanel } from "@/components/servicenow/columns-panel"
import { ServiceNowConnectionDialog } from "@/components/servicenow/connection-dialog"
import { ServiceNowSetupScriptDialog } from "@/components/servicenow/setup-script-dialog"
import { ServiceNowDeleteDialog } from "@/components/servicenow/delete-dialog"
import { ServiceNowImportSetupDialog } from "@/components/servicenow/import-setup-dialog"
import {
  ServiceNowLinksPanel,
  ServiceNowModelsPanel,
  serviceNowModelsQuery,
} from "@/components/servicenow/import-panels"
import {
  ServiceNowReview,
  useServiceNowChangeCounts,
} from "@/components/servicenow/review"
import { refreshServiceNow } from "@/components/servicenow/change-dialog"
import {
  ServiceNowRunsPanel,
  serviceNowRunsQuery,
} from "@/components/servicenow/runs-panel"
import { useServiceNowTest } from "@/components/servicenow/use-connection-test"
import {
  ServiceNowSetupChecklist,
  ServiceNowSetupFirst,
} from "@/components/servicenow/setup-checklist"

const OBJECT_TYPE = "integrations.servicenowconnection"

type Tab =
  | "overview"
  | "review"
  | "linked"
  | "runs"
  | "models"
  | "columns"
  | "journal"
  | "history"
const TABS: readonly Tab[] = [
  "overview",
  "review",
  "linked",
  "runs",
  "models",
  "columns",
  "journal",
  "history",
]

export const Route = createFileRoute("/servicenow/$id")({
  component: ServiceNowConnectionPage,
})

function ServiceNowConnectionPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["servicenow-connection", id],
    queryFn: () =>
      api<ServiceNowConnection>(`/api/servicenow-connections/${id}/`),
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
  return <ServiceNowConnectionDetail conn={q.data} />
}

export function ServiceNowConnectionDetail({
  conn,
}: {
  conn: ServiceNowConnection
}) {
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)
  const nav = useNavigate()
  const { canDo } = useMe()
  const canChange = canDo("servicenowconnection", "change")
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [scripting, setScripting] = useState(false)
  const [importing, setImporting] = useState(false)
  const test = useServiceNowTest()
  const qc = useQueryClient()
  const canReview = canDo("servicenowchange", "view")
  const canLinks = canDo("servicenowlink", "view")
  const counts = useServiceNowChangeCounts(conn.id, canReview)
  // Before the import is set up these tabs ask for that instead.
  const ready = !!conn.setup_at
  const linked = useListCount(
    ["servicenow-links", conn.id],
    `/api/servicenow-links/?connection=${conn.id}`,
    canLinks && ready
  )
  const runs = useQuery({
    ...serviceNowRunsQuery(conn.id, conn.last_sync_at),
    enabled: ready,
  })
  const models = useQuery({
    ...serviceNowModelsQuery(conn.id),
    enabled: ready,
  })
  const accepting = useConnectionAccepting("servicenow", conn.id, {
    enabled: canReview,
    onReview: tab === "review",
  })
  const sync = useMutation({
    mutationFn: () =>
      api<{ queued: boolean; waits: boolean }>(
        `/api/servicenow-connections/${conn.id}/sync/`,
        {
          method: "POST",
          body: "{}",
        }
      ),
    onSuccess: (r) => {
      if (r.waits) toast.info("The sync starts when the accept is through.")
      else if (r.queued) toast.success("Sync started")
      else toast.info("A sync is already running.")
      refreshServiceNow(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const syncing = sync.isPending || !!conn.queued_at
  // A connection just added arrives with ?test=1: test it once, then drop it.
  const search: Record<string, unknown> = useSearch({ strict: false })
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
  const setupFirst = !conn.setup_at && (
    <ServiceNowSetupFirst
      onSetup={canChange ? () => setImporting(true) : undefined}
    />
  )
  // A run that just ended has changed what the other tabs show.
  const lastSync = conn.last_sync_at
  const seenSync = useRef(lastSync)
  useEffect(() => {
    if (seenSync.current === lastSync) return
    seenSync.current = lastSync
    for (const key of [
      "servicenow-changes",
      "servicenow-links",
      "servicenow-models",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }, [lastSync, qc])

  return (
    <DetailShell
      backTo="/servicenow"
      backLabel="ServiceNow"
      title={conn.name}
      edit={canChange && <EditButton onClick={() => setEditing(true)} />}
      actions={
        canChange && (
          <>
            {conn.setup_at && (
              <Button
                writes="POST /api/servicenow-connections/{}/sync/"
                size="sm"
                disabled={syncing || !conn.enabled}
                onClick={() => sync.mutate()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {syncing ? "Syncing…" : "Sync now"}
              </Button>
            )}
            <Button
              writes="PUT /api/servicenow-connections/{}/setup/"
              variant={conn.setup_at ? "outline" : "default"}
              size="sm"
              onClick={() => setImporting(true)}
            >
              <ListChecks className="h-3.5 w-3.5" /> Import setup
            </Button>
            <Button
              writes="POST /api/servicenow-connections/{}/test/"
              variant="outline"
              size="sm"
              disabled={test.isPending}
              onClick={() => test.mutate(conn.id)}
            >
              <Plug className="h-3.5 w-3.5" />
              {test.isPending ? "Testing…" : "Test connection"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setScripting(true)}
            >
              <FileCode className="h-3.5 w-3.5" /> Setup script
            </Button>
          </>
        )
      }
      remove={
        canDo("servicenowconnection", "delete") && (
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
              <ServiceNowTestBadge conn={conn} detail />
              {accepting.badge}
            </>
          }
          subtitle={
            <span className="font-mono text-[12px]">{conn.instance}</span>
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
          ? [{ value: "linked", label: "Linked", count: linked }]
          : []),
        { value: "runs", label: "Runs", count: runs.data?.results.length },
        {
          value: "models",
          label: "Unmatched models",
          count: models.data?.results.length,
        },
        // Reading columns uses the stored login, so it takes change.
        ...(canChange ? [{ value: "columns", label: "Columns" }] : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <Overview
          conn={conn}
          checklist={
            <ServiceNowSetupChecklist
              conn={conn}
              testing={test.isPending}
              syncing={syncing}
              onTest={canChange ? () => test.mutate(conn.id) : undefined}
              onSetup={canChange ? () => setImporting(true) : undefined}
              onSync={canChange ? () => sync.mutate() : undefined}
            />
          }
        />
      </DetailTab>
      {canReview && (
        <DetailTab value="review">
          {setupFirst || (
            <ServiceNowReview
              id={conn.id}
              canChange={canDo("servicenowchange", "change")}
              accepting={accepting.review}
            />
          )}
        </DetailTab>
      )}
      {canLinks && (
        <DetailTab value="linked">
          {setupFirst || <ServiceNowLinksPanel id={conn.id} />}
        </DetailTab>
      )}
      <DetailTab value="runs">
        {setupFirst || (
          <ServiceNowRunsPanel id={conn.id} lastSync={conn.last_sync_at} />
        )}
      </DetailTab>
      <DetailTab value="models">
        {setupFirst || <ServiceNowModelsPanel id={conn.id} />}
      </DetailTab>
      {canChange && (
        <DetailTab value="columns">
          <ServiceNowColumnsPanel id={conn.id} />
        </DetailTab>
      )}
      <DetailTab value="journal">
        <JournalPanel objectType={OBJECT_TYPE} objectId={conn.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={conn.id} />
      </DetailTab>
      {accepting.dialog}
      {editing && (
        <ServiceNowConnectionDialog
          connection={conn}
          onOpenChange={setEditing}
        />
      )}
      {importing && (
        <ServiceNowImportSetupDialog
          id={conn.id}
          onClose={() => setImporting(false)}
        />
      )}
      {scripting && <ServiceNowSetupScriptDialog onOpenChange={setScripting} />}
      {deleting && (
        <ServiceNowDeleteDialog
          connection={conn}
          onClose={() => setDeleting(false)}
          onDeleted={() => void nav({ to: "/servicenow" })}
        />
      )}
    </DetailShell>
  )
}

function Overview({
  conn,
  checklist,
}: {
  conn: ServiceNowConnection
  checklist: React.ReactNode
}) {
  const columns = useMemo(() => buildServiceNowTableColumns(), [])
  const rows: KvRow[] = [
    { label: "Instance", value: mono(conn.instance), copy: conn.instance },
    { label: "Sign-in", value: conn.auth_kind_display },
    { label: "Login", value: conn.credentials_set ? "Set" : "Not set" },
    { label: "Verify TLS", value: conn.verify_ssl ? "Yes" : "No" },
  ]
  if (conn.last_test_error)
    rows.push({
      label: "Last error",
      value: (
        <span className="text-xs text-destructive">{conn.last_test_error}</span>
      ),
    })
  return (
    <div className="space-y-6">
      {checklist}
      <div className="grid gap-4 lg:grid-cols-2">
        <KvCard title="Connection" rows={rows} />
        <KvCard title="Import" rows={importRows(conn)} />
      </div>
      <section>
        <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
          Table access
        </h2>
        {conn.last_test_tables.length === 0 ? (
          <EmptyState title="No test result yet." />
        ) : (
          <DataTable
            data={conn.last_test_tables}
            columns={columns}
            flexColumn="table"
            tableId="servicenow-tables"
            embedded
            unpaged
          />
        )}
      </section>
    </div>
  )
}

const MODE = { review: "Review", auto: "Automatic", manual: "Manual" } as const

function importRows(conn: ServiceNowConnection): KvRow[] {
  const c = conn.last_sync_counts
  const rows: KvRow[] = [
    { label: "Mode", value: MODE[conn.sync_mode] },
    {
      label: "Interval",
      value:
        conn.sync_mode === "manual" ? (
          dash
        ) : (
          <span className="num">{conn.poll_interval_minutes} min</span>
        ),
    },
    {
      label: "Missing after",
      value: <span className="num">{conn.grace_days} days</span>,
    },
    { label: "Address VRF", value: conn.vrf_name || "Global" },
    {
      label: "Last full sync",
      value: conn.last_full_at ? <TimeCell iso={conn.last_full_at} /> : dash,
    },
  ]
  if (c.hidden)
    rows.push({
      label: "Hidden by ServiceNow",
      value: <span className="num">{c.hidden}</span>,
    })
  if (c.missing)
    rows.push({
      label: "Missing",
      value: <span className="num">{c.missing}</span>,
    })
  return rows
}
