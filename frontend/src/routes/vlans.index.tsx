import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type VLAN } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildVlanColumns } from "@/components/columns/vlan-columns"
import { wireFacetColumns } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { VlanDeleteDialog } from "@/components/vlan-delete-dialog"
import { VlanBulkBar } from "@/components/vlan-bulk-bar"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/vlans/")({ component: VlansPage })

/** The rail's facets, counted and filtered by the server over every VLAN
 * (api/list_specs.py). */
const VLAN_FACETS = ["status", "vlan_id", "site", "vrf", "zone", "tags"]
// The Group column belongs to the compliance/affected view; this list has
// always shown Zone instead.
const OMIT = ["group"] as const

function VlansPage() {
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("vlan", "add")
  const canEdit = canDo("vlan", "change")
  const canDelete = canDo("vlan", "delete")
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<VLAN | null>(null)
  const [selectedRows, setSelectedRows] = useState<VLAN[]>([])

  // One page at a time from the server (#549).
  const facetColumns = useMemo(
    () => buildVlanColumns<VLAN>({ omit: [...OMIT] }),
    []
  )
  const list = useServerList<VLAN>({
    endpoint: "/api/vlans/",
    queryKey: "vlans",
    columns: facetColumns,
    facets: VLAN_FACETS,
    savedViews: "vlan",
  })
  const { query, rows, selectedValues, toggleValue } = list

  const handleDelete = useCallback((v: VLAN) => setDeleting(v), [])

  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<VLAN>[]>(
    () =>
      buildVlanColumns<VLAN>({
        selection: true,
        humanIds,
        omit: [...OMIT],
        violations: true,
        actions: {
          editTo: "/vlans/$id/edit",
          editParams: (v) => ({ id: v.id }),
          canEdit: () => canEdit,
          onDelete: handleDelete,
          canDelete: () => canDelete,
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds]
  )
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )

  return (
    <ListPageShell
      title="VLANs"
      count={query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by ID, name, description…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/vlans/new" search={{ vlan_id: undefined }}>
              Add VLAN
            </Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="vlan" />
        </>
      }
      query={query}
    >
      <DataTable
        data={rows}
        columns={columns}
        {...list.tableProps}
        onSelectedRowsChange={setSelectedRows}
        selectedRows={selectedRows}
        flexColumn="description"
        tableId="vlans"
      />
      <VlanDeleteDialog
        vlan={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <VlanBulkBar
        selected={selectedRows}
        onCleared={() => setSelectedRows([])}
      />
    </ListPageShell>
  )
}
