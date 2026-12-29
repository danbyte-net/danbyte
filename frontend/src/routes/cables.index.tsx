import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import type { ColumnDef } from "@tanstack/react-table"
import { Waypoints, X } from "lucide-react"
import { useCallback, useMemo, useState } from "react"

import type { Cable } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { DataTable } from "@/components/data-table"
import { buildCableColumns } from "@/components/columns/cable-columns"
import { wireFacetColumns } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { SafeBulkEditBar } from "@/components/safe-bulk-edit-bar"
import { CableDeleteDialog } from "@/components/cable-delete-dialog"
import { CableTraceDialog } from "@/components/cable-trace-dialog"
import { cableTint } from "@/components/cable-status-control"
import type { CableTraceTarget } from "@/components/cable-trace-dialog"
import { RowActions } from "@/components/row-actions"
import { useMe } from "@/lib/use-me"
import { canStartCable, proposesCable } from "@/lib/cable-rights"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/cables/")({
  component: CablesPage,
  // ?pathway= narrows to the cables with a recorded way through one rack
  // pathway - the rack's Pathways tab links here.
  validateSearch: (s: Record<string, unknown>): { pathway?: string } => ({
    pathway: typeof s.pathway === "string" ? s.pathway : undefined,
  }),
})

/** The rail's facets, counted and filtered by the server (api/list_specs.py). */
const CABLE_FACETS = ["cable_type", "type", "status", "tags"]
const NOUN: [string, string] = ["cable", "cables"]
// Strand counts only mean anything for fibre - /fiber-cables owns them.
const OMIT = ["strands", "labelled"] as const

function CablesPage() {
  const [q, setQ] = useUrlSearch()
  const { pathway } = Route.useSearch()
  const [deleting, setDeleting] = useState<Cable | null>(null)
  const [selected, setSelected] = useState<Cable[]>([])
  const clearSelected = useCallback(() => setSelected([]), [])
  const [tracing, setTracing] = useState<CableTraceTarget | null>(null)

  const { canDo, humanIds } = useMe()
  const canAdd = canStartCable(canDo)
  const proposes = proposesCable(canDo)
  const canEdit = canDo("cable", "change")
  const canDelete = canDo("cable", "delete")

  // One page at a time from the server (#482).
  const facetColumns = useMemo(() => buildCableColumns({ omit: [...OMIT] }), [])
  const list = useServerList<Cable>({
    endpoint: "/api/cables/",
    queryKey: "cables",
    columns: facetColumns,
    facets: CABLE_FACETS,
    params: { pathway },
    savedViews: "cable",
  })
  const { query, rows, selectedValues, toggleValue } = list

  const handleDelete = useCallback((c: Cable) => setDeleting(c), [])
  const handleTrace = useCallback(
    (c: Cable) =>
      setTracing({ id: c.id, label: c.label || `Cable #${c.numid}` }),
    []
  )
  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<Cable>[]>(
    () => [
      ...buildCableColumns({
        omit: [...OMIT],
        selection: canEdit || canDelete,
        humanIds,
        statusEditable: canEdit,
      }),
      // Page-specific: the trace button rides alongside Edit/Delete in
      // its own flex row, so this pane keeps its own actions column.
      {
        id: "actions",
        enableHiding: false,
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-1">
            <Button
              size="sm"
              variant="ghost"
              className="h-7"
              title="Trace this run"
              aria-label={`Trace ${row.original.label || "cable"}`}
              onClick={() => handleTrace(row.original)}
            >
              <Waypoints className="h-3.5 w-3.5" />
            </Button>
            <RowActions
              editTo={canEdit ? "/cables/$id/edit" : undefined}
              editParams={{ id: row.original.id }}
              onDelete={
                canDelete ? () => handleDelete(row.original) : undefined
              }
            />
          </div>
        ),
      },
    ],
    [handleDelete, handleTrace, canEdit, canDelete, humanIds]
  )
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  const { rail } = list

  return (
    <ListPageShell
      title="Cables"
      count={query.data ? list.total : undefined}
      rail={rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by device, port…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/cables/new">
              {proposes ? "Propose link" : "Add cable"}
            </Link>
          </Button>
        )
      }
      actions={
        <>
          {pathway && (
            <Badge variant="secondary">
              One pathway
              <Link
                to="/cables"
                search={{}}
                aria-label="Show every cable"
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="h-3 w-3" />
              </Link>
            </Badge>
          )}
          <TableActions ioType="cable" />
        </>
      }
      query={query}
    >
      <DataTable
        data={rows}
        columns={columns}
        {...list.tableProps}
        flexColumn="description"
        tableId="cables"
        rowStyle={(c) => cableTint(c.status)}
        onSelectedRowsChange={canEdit || canDelete ? setSelected : undefined}
        selectedRows={canEdit || canDelete ? selected : undefined}
      />
      <SafeBulkEditBar
        selected={selected}
        endpoint="/api/cables/"
        noun={NOUN}
        invalidate={[["cables"], ["cable"], ["cable-types"], ["cable-type"]]}
        onCleared={clearSelected}
        canEdit={canEdit}
        canDelete={canDelete}
        ioType="cable"
      />
      <CableDeleteDialog
        cable={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <CableTraceDialog
        target={tracing}
        onOpenChange={(o) => !o && setTracing(null)}
      />
    </ListPageShell>
  )
}
