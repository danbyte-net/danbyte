import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { type Site } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildSiteColumns } from "@/components/columns/site-columns"
import {
  AvailabilityFramePicker,
  useSlaStatus,
} from "@/components/monitoring/sla-status"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { SitesOverview } from "@/components/sites-overview"
import { SiteDeleteDialog } from "@/components/site-delete-dialog"
import { SiteAccessDialog } from "@/components/site-access/site-access-dialog"
import { useMaySetUpSiteAccess } from "@/components/site-access/site-access"
import { SiteBulkBar } from "@/components/site-bulk-bar"
import { useMe } from "@/lib/use-me"
import { useListSearch, useSearchWriter, useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/sites/")({ component: SitesPage })

type View = "list" | "overview"

const VIEWS = [
  { value: "list", label: "List" },
  { value: "overview", label: "Overview" },
] as const

function SitesPage() {
  const search = useListSearch()
  const write = useSearchWriter()
  const view: View = search.view === "overview" ? "overview" : "list"
  // A view's filters are its own: switching starts clean.
  const viewSwitch = (
    <SegmentedTabs<View>
      label="Site views"
      value={view}
      onValueChange={(v) => write(() => (v === "list" ? {} : { view: v }))}
      items={VIEWS}
    />
  )
  return view === "overview" ? (
    <SitesOverview viewSwitch={viewSwitch} />
  ) : (
    <SitesList viewSwitch={viewSwitch} />
  )
}

function SitesList({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Site | null>(null)
  const [selectedRows, setSelectedRows] = useState<Site[]>([])
  const [localIt, setLocalIt] = useState(false)
  const maySetUp = useMaySetUpSiteAccess()
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("site", "add")
  const canEdit = canDo("site", "change")
  const canDelete = canDo("site", "delete")

  const query = useQuery({
    queryKey: ["sites", q],
    queryFn: () =>
      apiAll<Site>(
        `/api/sites/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })

  const handleDelete = useCallback((s: Site) => setDeleting(s), [])

  const ids = useMemo(
    () => (query.data?.results ?? []).map((r) => r.id),
    [query.data]
  )
  const sla = useSlaStatus("site", ids)

  // Columns declare their own filterability via meta.facet.
  const columns = useMemo<ColumnDef<Site>[]>(
    () =>
      buildSiteColumns<Site>({
        selection: true,
        humanIds,
        sla: { entries: sla.entries, frame: sla.frame },
        violations: true,
        actions: {
          editTo: "/sites/$id/edit",
          editParams: (s) => ({ id: s.id }),
          canEdit: () => canEdit,
          onDelete: handleDelete,
          canDelete: () => canDelete,
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds, sla.entries, sla.frame]
  )

  const allRows = query.data?.results ?? []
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
      title="Sites"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "site",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, short name, location…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/sites/new">Add Site</Link>
          </Button>
        )
      }
      actions={
        <>
          {viewSwitch}
          <AvailabilityFramePicker value={sla.frame} onChange={sla.setFrame} />
          {maySetUp && allRows.length > 0 && (
            <Button
              writes="POST /api/rbac/site-access/"
              size="sm"
              variant="outline"
              onClick={() => setLocalIt(true)}
            >
              Set up local IT
            </Button>
          )}
          <TableActions ioType="site" />
        </>
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        onSelectedRowsChange={setSelectedRows}
        flexColumn="description"
        tableId="sites"
      />
      <SiteDeleteDialog
        site={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <SiteAccessDialog
        open={localIt}
        onOpenChange={setLocalIt}
        siteIds={selectedRows.map((s) => s.id)}
      />
      <SiteBulkBar
        selected={selectedRows}
        onCleared={() => setSelectedRows([])}
      />
    </ListPageShell>
  )
}
