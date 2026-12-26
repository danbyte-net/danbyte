import { useSwitchTenant } from "@/lib/use-switch-tenant"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { ArrowRightLeft } from "lucide-react"
import { useCallback, useMemo, useState } from "react"

import { api } from "@/lib/api"
import type { Tenant, TenantPicker } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader, selectionColumn } from "@/components/data-table"
import { ColorBadge } from "@/components/cells/color-badge"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { useUrlTableFilters } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { TenantDeleteDialog } from "@/components/tenant-delete-dialog"
import { TenantBulkBar } from "@/components/tenant-bulk-bar"
import { TenantTile } from "@/components/tenant-tile"
import { TenantGroupsSection } from "@/components/tenant-groups-section"
import { RowActions } from "@/components/row-actions"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/tenants/")({ component: TenantsPage })

function TenantsPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Tenant | null>(null)
  const [selected, setSelected] = useState<Tenant[]>([])
  const { canDo } = useMe()
  const canAdd = canDo("tenant", "add")

  const query = useQuery({
    queryKey: ["tenants", q],
    queryFn: () =>
      apiAll<Tenant>(
        `/api/tenants/?${new URLSearchParams({ search: q }).toString()}`
      ),
    refetchInterval: (now) =>
      now.state.data?.results.some((t) => t.deleting) ? 5000 : false,
  })
  const active = useQuery({
    queryKey: ["tenant-active"],
    queryFn: () => api<TenantPicker | { id: null }>("/api/tenants/active/"),
    staleTime: 60_000,
  })
  const activeId = active.data && "id" in active.data ? active.data.id : null

  const switchMutation = useSwitchTenant()

  const handleDelete = useCallback((t: Tenant) => setDeleting(t), [])
  // Depend on `mutate` (stable), never the mutation object - that object is a
  // new identity every render, which made `columns` - and everything memoised
  // from it - change every render.
  const switchTenant = switchMutation.mutate
  const handleSwitch = useCallback(
    (t: Tenant) => switchTenant({ id: t.id }),
    [switchTenant]
  )

  const pictures = !!query.data?.results.some((t) => t.picture)
  const columns = useMemo<ColumnDef<Tenant>[]>(
    () =>
      buildTenantColumns({
        activeId,
        onDelete: handleDelete,
        onSwitch: handleSwitch,
        pictures,
      }),
    [activeId, handleDelete, handleSwitch, pictures]
  )

  const allRows = query.data?.results ?? []
  // By the rights in each tenant, whichever one is open now.
  const canWrite = allRows.some(
    (t) => t.permissions?.change || t.permissions?.delete
  )
  const {
    rail,
    filteredRows,
    snapshot,
    restore,
    activeCount,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, allRows)

  return (
    <ListPageShell
      title="Tenants"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "tenant",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name or slug…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/tenants/new">Add Tenant</Link>
          </Button>
        )
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="tenants"
        onSelectedRowsChange={canWrite ? setSelected : undefined}
      />
      {canWrite && (
        <TenantBulkBar selected={selected} onCleared={() => setSelected([])} />
      )}
      <TenantGroupsSection />
      <TenantDeleteDialog
        tenant={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}

const tenantStatus = (t: Tenant) =>
  t.deleting ? "deleting" : t.is_active ? "active" : "inactive"

interface ColumnOpts {
  activeId: string | null
  onDelete: (t: Tenant) => void
  onSwitch: (t: Tenant) => void
  /** One of the tenants has a picture: each gets its tile, in line. */
  pictures?: boolean
}

export function buildTenantColumns({
  activeId,
  onDelete,
  onSwitch,
  pictures = false,
}: ColumnOpts): ColumnDef<Tenant>[] {
  return [
    selectionColumn<Tenant>(),
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Tenant" />,
      cell: ({ row }) => {
        const isActive = row.original.id === activeId
        return (
          <div className="flex items-center gap-2">
            <Link
              to="/tenants/$id"
              params={{ id: row.original.id }}
              className="flex items-center gap-2 hover:opacity-90"
            >
              {pictures && <TenantTile tenant={row.original} size="sm" />}
              <ColorBadge
                name={row.original.name}
                color={row.original.color || undefined}
              />
            </Link>
            {isActive && (
              <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
                active
              </Badge>
            )}
            {!row.original.is_active && !row.original.deleting && (
              <Badge variant="outline" className="h-4 px-1.5 text-[10px]">
                inactive
              </Badge>
            )}
          </div>
        )
      },
    },
    {
      id: "slug",
      accessorKey: "slug",
      header: ({ column }) => <SortHeader column={column} label="Slug" />,
      cell: ({ row }) => (
        <span className="font-mono text-xs text-muted-foreground">
          {row.original.slug}
        </span>
      ),
    },
    {
      id: "group",
      accessorFn: (t) => t.group?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Group" />,
      cell: ({ row }) => (
        <span className="text-muted-foreground">
          {row.original.group?.name ?? "-"}
        </span>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Group",
          get: (r: Tenant) => r.group?.name ?? "",
          formatValue: (v) => ({ label: v || "No group" }),
        },
      },
    },
    {
      id: "status",
      accessorFn: tenantStatus,
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) =>
        row.original.deleting ? (
          <Badge variant="warning">Being deleted</Badge>
        ) : row.original.is_active ? (
          <Badge variant="secondary">Active</Badge>
        ) : (
          <Badge variant="outline">Inactive</Badge>
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Status",
          get: tenantStatus,
          formatValue: (v) => ({
            label:
              v === "deleting"
                ? "Being deleted"
                : v === "active"
                  ? "Active"
                  : "Inactive",
          }),
        },
      },
    },
    {
      id: "sites",
      accessorKey: "site_count",
      header: ({ column }) => <SortHeader column={column} label="Sites" />,
      cell: ({ row }) =>
        row.original.site_count > 0 ? (
          <span className="num text-xs">{row.original.site_count}</span>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "prefixes",
      accessorKey: "prefix_count",
      header: ({ column }) => <SortHeader column={column} label="Prefixes" />,
      cell: ({ row }) =>
        row.original.prefix_count > 0 ? (
          <span className="num text-xs">{row.original.prefix_count}</span>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "vlans",
      accessorKey: "vlan_count",
      header: ({ column }) => <SortHeader column={column} label="VLANs" />,
      cell: ({ row }) =>
        row.original.vlan_count > 0 ? (
          <span className="num text-xs">{row.original.vlan_count}</span>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "ips",
      accessorKey: "ip_count",
      header: ({ column }) => <SortHeader column={column} label="IPs" />,
      cell: ({ row }) =>
        row.original.ip_count > 0 ? (
          <span className="num text-xs">{row.original.ip_count}</span>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    },
    timeAgoColumn<Tenant>({
      id: "updated",
      header: "Updated",
      get: (r) => r.updated_at,
      align: "right",
    }),
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => {
        const isActive = row.original.id === activeId
        const canEdit = !!row.original.permissions?.change
        const canDelete = !!row.original.permissions?.delete
        if (row.original.deleting)
          return canDelete ? (
            <div className="flex justify-end">
              <Button
                variant="ghost"
                size="sm"
                className="h-7"
                onClick={() => onDelete(row.original)}
              >
                Progress
              </Button>
            </div>
          ) : null
        return (
          <RowActions
            editTo={canEdit ? "/tenants/$id/edit" : undefined}
            editParams={{ id: row.original.id }}
            onDelete={canDelete ? () => onDelete(row.original) : undefined}
            extra={
              !isActive && row.original.is_active ? (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  title="Switch to this tenant"
                  onClick={() => onSwitch(row.original)}
                >
                  <ArrowRightLeft className="h-3.5 w-3.5" />
                  <span className="sr-only">Switch to this tenant</span>
                </Button>
              ) : undefined
            }
          />
        )
      },
    },
  ]
}
