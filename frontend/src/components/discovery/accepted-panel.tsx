import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import type { AcceptedFinding } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { FilterPanelScope } from "@/components/filter-panel"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildAcceptedColumns } from "@/components/columns/service-scan-columns"
import {
  ReasonButton,
  useTakeBack,
} from "@/components/discovery/finding-actions"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"

/** Accepted findings, by a person or by a profile, to look through and to take
 * back: all of one profile or run in one go. */
export function AcceptedPanel({ query }: { query: string }) {
  const q = useQuery({
    queryKey: ["discovery", "findings", "accepted", query],
    queryFn: () =>
      apiAll<AcceptedFinding>(`/api/discovery/findings/accepted/?${query}`),
  })
  const [selected, setSelected] = useState<AcceptedFinding[]>([])
  const [asking, setAsking] = useState(false)
  const back = useTakeBack({ onDone: () => setSelected([]) })
  const columns = useMemo(() => buildAcceptedColumns(), [])
  const rows = useMemo(() => q.data?.results ?? [], [q.data])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (rows.length === 0)
    return (
      <EmptyState title="Nothing accepted yet">
        Findings you or a profile accept show here.
      </EmptyState>
    )
  const n = selected.length
  return (
    <FilterPanelScope rail={rail} inTable>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <div className="flex items-center gap-2">
            <ReasonButton
              writes="POST /api/discovery/findings/take-back/"
              size="sm"
              variant="outline"
              reason={n || back.isPending ? undefined : "Select findings first"}
              disabled={back.isPending}
              onClick={() => setAsking(true)}
            >
              {back.isPending
                ? "Taking back…"
                : n
                  ? `Take back ${n.toLocaleString()}`
                  : "Take back"}
            </ReasonButton>
          </div>
          <DataTable
            data={filteredRows}
            columns={wired}
            flexColumn="title"
            tableId="discovery-accepted"
            searchable
            searchPlaceholder="Search accepted…"
            autoColumns={false}
            selectedRows={selected}
            onSelectedRowsChange={setSelected}
          />
        </div>
      </div>
      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Take back {n.toLocaleString()} {n === 1 ? "finding" : "findings"}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              What accepting added is deleted, and the findings are ignored.
              What was changed since stays.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => back.mutate(selected.map((r) => r.id))}
            >
              Take back
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </FilterPanelScope>
  )
}
