import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { api } from "@/lib/api"
import type { Paginated, Prefix, PrefixRole } from "@/lib/api"
import { useUrlTab } from "@/lib/use-url-tab"
import { ColorBadge } from "@/components/cells/color-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { buildPrefixColumns } from "@/components/columns/prefix-columns"
import { DataTable } from "@/components/data-table"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { LocalityBadge } from "@/components/locality-badge"
import { QueryError } from "@/components/query-error"
import { ScopeBadges, useCatalogScope } from "@/components/local-catalog"
import { PrefixRoleDeleteDialog } from "@/components/prefix-role-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { useMe } from "@/lib/use-me"

export const Route = createFileRoute("/prefix-roles/$id")({
  component: PrefixRoleDetail,
})

function PrefixRoleDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["prefix-role", id],
    queryFn: () => api<PrefixRole>(`/api/prefix-roles/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body role={q.data} />
}

type Tab = "overview" | "prefixes" | "journal" | "history"

function Body({ role: r }: { role: PrefixRole }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<PrefixRole | null>(null)
  const goBack = useCallback(() => nav({ to: "/prefix-roles" }), [nav])
  const scope = useCatalogScope(r, "prefixrole")
  const invalidate = [["prefix-roles"], ["prefix-role", r.id]] as const

  return (
    <DetailShell
      backTo="/prefix-roles"
      backLabel="Prefix roles"
      title={r.name}
      presence={{ type: "prefixrole", id: r.id }}
      edit={
        scope.canChange && (
          <EditButton to="/prefix-roles/$id/edit" params={{ id: r.id }} />
        )
      }
      remove={
        scope.canRemove && <DeleteButton onClick={() => setDeleting(r)} />
      }
      hero={
        <DetailHero
          title={<ColorBadge name={r.name} color={r.color || undefined} />}
          badges={
            <ScopeBadges
              row={r}
              slug="prefixrole"
              promoteUrl={`/api/prefix-roles/${r.id}/promote/`}
              invalidate={invalidate}
            />
          }
          description={r.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(canDo("prefix", "view")
          ? [
              {
                value: "prefixes",
                label: "Prefixes",
                count: r.usage_count || undefined,
              },
            ]
          : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <Overview role={r} />
      </DetailTab>
      <DetailTab value="prefixes">
        <RolePrefixes roleId={r.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.prefixrole" objectId={r.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.prefixrole" objectId={r.id} />
      </DetailTab>

      <PrefixRoleDeleteDialog
        role={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function Overview({ role: r }: { role: PrefixRole }) {
  const rows: KvRow[] = [
    {
      label: "Slug",
      value: <span className="font-mono text-[13px]">{r.slug}</span>,
      copy: r.slug,
    },
    {
      label: "Color",
      value: r.color ? (
        <ColorBadge name={r.color} color={r.color} className="font-mono" />
      ) : (
        dash
      ),
    },
    { label: "Weight", value: <span className="num">{r.weight}</span> },
    { label: "Scope", value: <LocalityBadge owningSite={r.owning_site} /> },
    { label: "Prefixes", value: <span className="num">{r.usage_count}</span> },
    { label: "Created", value: <TimeCell iso={r.created_at} /> },
    { label: "Updated", value: <TimeCell iso={r.updated_at} /> },
  ]
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Prefix role" rows={rows} />
    </div>
  )
}

function RolePrefixes({ roleId }: { roleId: string }) {
  const q = useQuery({
    queryKey: ["prefixes", "role", roleId],
    queryFn: () =>
      api<Paginated<Prefix>>(`/api/prefixes/?role=${roleId}&page_size=500`),
  })
  const columns = useMemo<ColumnDef<Prefix>[]>(
    () => buildPrefixColumns({ omit: ["role"] }),
    []
  )
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  return (
    <DataTable
      data={q.data?.results ?? []}
      total={q.data?.count}
      columns={columns}
      flexColumn="description"
      tableId="prefix-embedded"
      searchable
      searchPlaceholder="Search prefixes…"
    />
  )
}
