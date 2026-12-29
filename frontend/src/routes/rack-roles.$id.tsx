import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api, type RackRole } from "@/lib/api"
import { ColorBadge } from "@/components/cells/color-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { QueryError } from "@/components/query-error"
import { RackRoleDeleteDialog } from "@/components/rack-role-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedRackTable } from "@/components/embedded-tables"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { useMe } from "@/lib/use-me"
import { cssColor } from "@/lib/utils"

export const Route = createFileRoute("/rack-roles/$id")({
  component: RackRoleDetail,
})

function RackRoleDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["rack-role", id],
    queryFn: () => api<RackRole>(`/api/rack-roles/${id}/`),
  })
  if (q.isLoading)
    return <p className="p-6 text-sm text-muted-foreground">Loading…</p>
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body role={q.data} />
}

function Body({ role: r }: { role: RackRole }) {
  const [tab, setTab] = useUrlTab<"overview" | "racks" | "journal" | "history">(
    "overview"
  )
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<RackRole | null>(null)
  const goBack = useCallback(() => nav({ to: "/rack-roles" }), [nav])

  return (
    <DetailShell
      backTo="/rack-roles"
      backLabel="Rack roles"
      title={r.name}
      presence={{ type: "rackrole", id: r.id }}
      edit={
        canDo("rackrole", "change") && (
          <EditButton to="/rack-roles/$id/edit" params={{ id: r.id }} />
        )
      }
      remove={
        canDo("rackrole", "delete") && (
          <DeleteButton onClick={() => setDeleting(r)} />
        )
      }
      hero={
        <DetailHero
          title={<ColorBadge name={r.name} color={r.color || undefined} />}
          description={r.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "racks", label: "Racks", count: r.rack_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <RackRoleOverview role={r} />
      </DetailTab>
      <DetailTab value="racks">
        <EmbeddedRackTable filter={{ role: r.id }} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.rackrole" objectId={r.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.rackrole" objectId={r.id} />
      </DetailTab>

      <RackRoleDeleteDialog
        role={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

/** Rack-role attributes, moved out of the page header. Only the colored name
 * badge and description stay up top. */
function RackRoleOverview({ role: r }: { role: RackRole }) {
  const { humanIds } = useMe()

  const details: KvRow[] = [
    ...(humanIds && r.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{r.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Slug",
      value: <span className="font-mono text-[13px]">{r.slug}</span>,
      copy: r.slug,
    },
    {
      label: "Color",
      value: r.color ? (
        <span className="inline-flex items-center gap-1.5">
          <span
            className="h-3 w-3 rounded-sm border border-border"
            style={{ backgroundColor: cssColor(r.color) }}
          />
          <span className="font-mono">{r.color}</span>
        </span>
      ) : (
        dash
      ),
    },
    { label: "Racks", value: <span className="num">{r.rack_count}</span> },
    { label: "Created", value: <TimeCell iso={r.created_at} /> },
    { label: "Updated", value: <TimeCell iso={r.updated_at} /> },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Rack role" rows={details} />
    </div>
  )
}
