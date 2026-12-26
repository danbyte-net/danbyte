import { Check, ListChecks, Plug, RefreshCw } from "lucide-react"

import type { ServiceNowConnection } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/empty-state"
import { Section } from "@/components/ui/section"
import { TimeCell } from "@/components/cells/time-ago"
import { ServiceNowTestBadge } from "@/components/columns/servicenow-columns"
import { ServiceNowRunBadge } from "@/components/columns/servicenow-run-columns"
import { SyncStatusBadge } from "@/components/integrations/sync-status-badge"

/** Connected - Import set up - First sync (then Last run), each with its own button. */
export function ServiceNowSetupChecklist({
  conn,
  testing,
  syncing,
  onTest,
  onSetup,
  onSync,
}: {
  conn: ServiceNowConnection
  testing: boolean
  syncing: boolean
  /** Absent: the reader may not change the connection. */
  onTest?: () => void
  onSetup?: () => void
  onSync?: () => void
}) {
  const connected =
    conn.last_test_status === "ok" || conn.last_test_status === "partial"
  const setUp = !!conn.setup_at
  const synced = !!conn.last_run || !!conn.last_sync_at
  return (
    <Section title="Setup">
      <ul className="divide-y divide-border rounded-lg border border-border">
        <Row
          done={connected}
          label="Connected"
          state={
            testing ? (
              <Badge variant="secondary">Testing…</Badge>
            ) : (
              <>
                <ServiceNowTestBadge conn={conn} />
                {conn.last_test_at && <TimeCell iso={conn.last_test_at} />}
              </>
            )
          }
          action={
            onTest && (
              <Button
                variant={connected ? "ghost" : "default"}
                size="sm"
                disabled={testing}
                onClick={onTest}
              >
                <Plug className="h-3.5 w-3.5" />
                {testing ? "Testing…" : "Test connection"}
              </Button>
            )
          }
        />
        <Row
          done={setUp}
          label="Import set up"
          state={
            setUp ? (
              <>
                <Badge variant="success">Set up</Badge>
                <span className="truncate text-xs text-muted-foreground">
                  {conn.import_tables.map((t) => t.label).join(", ")}
                </span>
              </>
            ) : (
              <Badge variant="secondary">Not set up</Badge>
            )
          }
          action={
            onSetup && (
              <Button
                variant={setUp || !connected ? "ghost" : "default"}
                size="sm"
                onClick={onSetup}
              >
                <ListChecks className="h-3.5 w-3.5" />
                {setUp ? "Change setup" : "Set up import"}
              </Button>
            )
          }
        />
        <Row
          done={synced}
          label={synced ? "Last run" : "First sync"}
          state={
            syncing ? (
              <Badge variant="secondary">Syncing…</Badge>
            ) : conn.last_run ? (
              <LastRun run={conn.last_run} />
            ) : (
              <>
                <SyncStatusBadge
                  status={conn.last_sync_status}
                  error={conn.last_sync_error}
                  skipped={conn.last_sync_skipped}
                />
                {conn.last_sync_at && <TimeCell iso={conn.last_sync_at} />}
              </>
            )
          }
          action={
            onSync && (
              <Button
                variant={synced || !setUp ? "ghost" : "default"}
                size="sm"
                disabled={!setUp || syncing || !conn.enabled}
                onClick={onSync}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {syncing ? "Syncing…" : "Sync now"}
              </Button>
            )
          }
        />
      </ul>
    </Section>
  )
}

/** The last recorded run: state, when, and what it did. */
function LastRun({
  run,
}: {
  run: NonNullable<ServiceNowConnection["last_run"]>
}) {
  const c = run.counts
  const parts = [
    c.created && `${c.created} created`,
    c.updated && `${c.updated} updated`,
    c.skipped && `${c.skipped} skipped`,
    c.waiting && `${c.waiting} in review`,
  ].filter(Boolean)
  return (
    <span className="inline-flex min-w-0 items-center gap-2 whitespace-nowrap">
      <ServiceNowRunBadge state={run.state} />
      <TimeCell iso={run.finished_at ?? run.started_at} />
      {parts.length > 0 && (
        <span className="truncate text-xs text-muted-foreground">
          {parts.join(" · ")}
        </span>
      )}
    </span>
  )
}

function Row({
  done,
  label,
  state,
  action,
}: {
  done: boolean
  label: string
  state: React.ReactNode
  action: React.ReactNode
}) {
  return (
    <li className="flex min-h-11 items-center gap-3 px-3 py-1.5 text-sm">
      <span
        className={cn(
          "flex size-5 shrink-0 items-center justify-center rounded-md border",
          done
            ? "border-primary bg-primary text-primary-foreground"
            : "border-border"
        )}
      >
        {done && <Check className="size-3" />}
      </span>
      <span className="w-28 shrink-0 font-medium whitespace-nowrap">
        {label}
      </span>
      <span className="flex min-w-0 flex-1 items-center gap-2">{state}</span>
      {action}
    </li>
  )
}

/** What Review, Linked, Runs and Unmatched models show before the import is set up. */
export function ServiceNowSetupFirst({ onSetup }: { onSetup?: () => void }) {
  return (
    <EmptyState title="Set up import first">
      {onSetup && (
        <Button size="sm" className="mt-2" onClick={onSetup}>
          <ListChecks className="h-3.5 w-3.5" /> Set up import
        </Button>
      )}
    </EmptyState>
  )
}
