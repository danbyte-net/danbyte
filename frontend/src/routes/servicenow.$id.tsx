import { useMemo, useState } from "react"
import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { FileCode, Plug } from "lucide-react"

import { api } from "@/lib/api"
import type { ServiceNowConnection } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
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
import { useServiceNowTest } from "@/components/servicenow/use-connection-test"

const OBJECT_TYPE = "integrations.servicenowconnection"

type Tab = "overview" | "columns" | "journal" | "history"
const TABS: readonly Tab[] = ["overview", "columns", "journal", "history"]

export const Route = createFileRoute("/servicenow/$id")({
  component: ServiceNowConnectionPage,
})

function ServiceNowConnectionPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["servicenow-connection", id],
    queryFn: () =>
      api<ServiceNowConnection>(`/api/servicenow-connections/${id}/`),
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
  const test = useServiceNowTest()

  return (
    <DetailShell
      backTo="/servicenow"
      backLabel="ServiceNow"
      title={conn.name}
      edit={canChange && <EditButton onClick={() => setEditing(true)} />}
      actions={
        canChange && (
          <>
            <Button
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
              <ServiceNowTestBadge conn={conn} />
            </>
          }
          subtitle={
            <span className="font-mono text-[12px]">{conn.instance}</span>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        // Reading columns uses the stored login, so it takes change.
        ...(canChange ? [{ value: "columns", label: "Columns" }] : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <Overview conn={conn} />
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
      {editing && (
        <ServiceNowConnectionDialog
          connection={conn}
          onOpenChange={setEditing}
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

function Overview({ conn }: { conn: ServiceNowConnection }) {
  const columns = useMemo(() => buildServiceNowTableColumns(), [])
  const rows: KvRow[] = [
    { label: "Instance", value: mono(conn.instance), copy: conn.instance },
    { label: "Sign-in", value: conn.auth_kind_display },
    { label: "Login", value: conn.credentials_set ? "Set" : "Not set" },
    { label: "Verify TLS", value: conn.verify_ssl ? "Yes" : "No" },
    {
      label: "Last test",
      value: conn.last_test_at ? <TimeCell iso={conn.last_test_at} /> : dash,
    },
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
      <div className="grid gap-4 lg:grid-cols-2">
        <KvCard title="Connection" rows={rows} />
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
