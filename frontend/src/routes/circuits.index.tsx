import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type Circuit } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { wireFacetColumns } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { SafeBulkDeleteBar } from "@/components/safe-bulk-delete-bar"
import { MiniMap } from "@/components/site-map/mini-map"
import { useState as useStripState } from "react"
import { useMe } from "@/lib/use-me"
import { CircuitDeleteDialog } from "@/components/circuit-delete-dialog"
import { buildCircuitColumns } from "@/components/columns/circuit-columns"
import {
  AvailabilityFramePicker,
  useSlaStatus,
} from "@/components/monitoring/sla-status"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/circuits/")({ component: CircuitsPage })

/** The rail's facets, counted and filtered by the server over every circuit
 * (api/list_specs.py). SLA and availability come from another request for
 * the page's rows, so they stay out of the rail and their headers don't
 * sort. */
const CIRCUIT_FACETS = ["problem", "provider", "type", "status", "tags"]
const OMIT = ["description"] as const

function CircuitsPage() {
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("circuit", "add")
  const canEdit = canDo("circuit", "change")
  const canDelete = canDo("circuit", "delete")
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Circuit | null>(null)
  const [selectedRows, setSelectedRows] = useState<Circuit[]>([])

  // One page at a time from the server (#549).
  const facetColumns = useMemo(
    () => buildCircuitColumns<Circuit>({ omit: [...OMIT] }),
    []
  )
  const list = useServerList<Circuit>({
    endpoint: "/api/circuits/",
    queryKey: "circuits",
    columns: facetColumns,
    facets: CIRCUIT_FACETS,
    savedViews: "circuit",
  })
  const { query, rows, selectedValues, toggleValue } = list

  const onDelete = useCallback((c: Circuit) => setDeleting(c), [])
  const ids = useMemo(() => rows.map((r) => r.id), [rows])
  const sla = useSlaStatus("circuit", ids)

  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<Circuit>[]>(
    () =>
      buildCircuitColumns<Circuit>({
        humanIds,
        selection: canDelete,
        sla: { entries: sla.entries, frame: sla.frame },
        omit: [...OMIT],
        actions: {
          editTo: "/circuits/$id/edit",
          editParams: (c) => ({ id: c.id }),
          canEdit: () => canEdit,
          onDelete,
          canDelete: () => canDelete,
        },
      }),
    [onDelete, canEdit, canDelete, humanIds, sla.entries, sla.frame]
  )
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )

  return (
    <ListPageShell
      title="Circuits"
      count={query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by circuit ID…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/circuits/new">Add circuit</Link>
          </Button>
        )
      }
      actions={
        <>
          <AvailabilityFramePicker value={sla.frame} onChange={sla.setFrame} />
          <TableActions ioType="circuit" />
        </>
      }
      query={query}
    >
      <CircuitsMapStrip />
      <DataTable
        data={rows}
        columns={columns}
        {...list.tableProps}
        onSelectedRowsChange={setSelectedRows}
        selectedRows={selectedRows}
        flexColumn="endpoints"
        tableId="circuits"
      />
      <CircuitDeleteDialog
        item={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <SafeBulkDeleteBar
        selected={selectedRows}
        endpoint="/api/circuits/"
        noun={["circuit", "circuits"]}
        invalidate={[["circuits"]]}
        onCleared={() => setSelectedRows([])}
      />
    </ListPageShell>
  )
}

function CircuitsMapStrip() {
  const [open, setOpen] = useStripState(
    () => localStorage.getItem("circuits:map") !== "closed"
  )
  return (
    <div className="mb-2">
      <button
        className="text-[11px] tracking-[0.08em] text-muted-foreground uppercase hover:text-foreground"
        onClick={() =>
          setOpen((v) => {
            localStorage.setItem("circuits:map", v ? "closed" : "open")
            return !v
          })
        }
      >
        {open ? "▾" : "▸"} Map
      </button>
      {open && (
        <div className="mt-1 h-44 overflow-hidden rounded-lg border border-border">
          <MiniMap className="h-full w-full" />
        </div>
      )}
    </div>
  )
}
