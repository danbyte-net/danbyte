import { useMemo } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { PortResetPlan } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  BatchFailure,
  IDS_PER_CALL,
  batchStoppedToast,
  runBatches,
  sumOf,
} from "@/lib/bulk-batches"
import { invalidatePortCounts } from "@/lib/port-utilization"
import { DataTable } from "@/components/data-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const URL = "/api/interfaces/reset/"

interface Row {
  id: string
  port: string
  label: string
  old: string
  new: string
}

const post = <T,>(ids: readonly string[], dryRun: boolean) =>
  api<T>(URL, {
    method: "POST",
    body: JSON.stringify({ ids, dry_run: dryRun }),
  })

/** Put interfaces back to what their device type says, after a look at what
 * changes (docs/dcim/interfaces.md#reset). Mount it only while open. */
export function PortResetDialog({
  ports,
  invalidate,
  onClose,
  onDone,
}: {
  ports: { id: string; name: string }[]
  invalidate: unknown[][]
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const ids = ports.map((p) => p.id)
  const one = ports.length === 1
  const q = useQuery({
    queryKey: ["port-reset", ids],
    queryFn: async () =>
      (
        await runBatches(ids, IDS_PER_CALL, (part) =>
          post<{ ports: PortResetPlan[] }>(part, true)
        )
      ).flatMap((r) => r.ports),
    // Always what the ports are now.
    staleTime: 0,
    gcTime: 0,
    retry: false,
  })
  const plan = q.data
  const several = new Set(plan?.map((p) => p.device)).size > 1
  const rows = useMemo<Row[]>(
    () =>
      (plan ?? []).flatMap((p) =>
        p.changes.map((c) => ({
          id: `${p.id}:${c.field}`,
          port: several ? `${p.device} ${p.name}` : p.name,
          label: c.label,
          old: c.old,
          new: c.new,
        }))
      ),
    [plan, several]
  )
  const columns = useMemo<ColumnDef<Row>[]>(() => {
    const value = (v: string) => v || "—"
    return [
      ...(one
        ? []
        : [
            {
              id: "port",
              header: "Interface",
              accessorKey: "port",
              cell: ({ row }) => (
                <span className="font-mono text-xs">{row.original.port}</span>
              ),
            } satisfies ColumnDef<Row>,
          ]),
      { id: "field", header: "Field", accessorKey: "label" },
      {
        id: "old",
        header: "Now",
        accessorKey: "old",
        cell: ({ row }) => value(row.original.old),
      },
      {
        id: "new",
        header: "After",
        accessorKey: "new",
        cell: ({ row }) => value(row.original.new),
      },
    ]
  }, [one])
  const changing = (plan ?? []).filter((p) => p.changes.length > 0)
  const unknown = (plan ?? []).filter((p) => p.error)

  const run = useMutation({
    mutationFn: async () =>
      sumOf(
        await runBatches(
          changing.map((p) => p.id),
          IDS_PER_CALL,
          (part) => post<{ updated: number }>(part, false)
        ),
        (r) => r.updated
      ),
    onSuccess: (n) => {
      toast.success(
        one
          ? `Reset ${ports[0].name}`
          : `Reset ${n} interface${n === 1 ? "" : "s"}`
      )
      onDone()
    },
    onError: (e) => {
      if (!(e instanceof BatchFailure)) return void apiErrorToast(e)
      const went: { updated: number }[] = e.results
      batchStoppedToast(
        `Reset ${sumOf(went, (r) => r.updated)} of ${changing.length} interfaces.`,
        e
      )
      onClose()
    },
    onSettled: () => {
      invalidate.forEach((k) => qc.invalidateQueries({ queryKey: k }))
      invalidatePortCounts(qc)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && !run.isPending && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            Reset {one ? ports[0].name : `${ports.length} interfaces`}
          </DialogTitle>
          <DialogDescription>
            Back to the values of the device type. Cables and IP addresses stay.
            Nothing changes on the device itself.
          </DialogDescription>
        </DialogHeader>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : (
          <>
            {unknown.length > 0 && (
              <p className="text-sm text-amber-700 dark:text-amber-400">
                {one
                  ? "The device type doesn't have this interface, so it can't be reset."
                  : `Not in the device type, so they stay as they are: ${unknown
                      .slice(0, 5)
                      .map((p) => p.name)
                      .join(
                        ", "
                      )}${unknown.length > 5 ? ` and ${unknown.length - 5} more` : ""}.`}
              </p>
            )}
            {rows.length > 0 ? (
              <div className="max-h-[50vh] overflow-y-auto">
                <DataTable
                  data={rows}
                  columns={columns}
                  autoColumns={false}
                  embedded
                />
              </div>
            ) : (
              unknown.length < ports.length && (
                <p className="text-sm text-muted-foreground">
                  Nothing to change.
                </p>
              )
            )}
          </>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={run.isPending}>
            Cancel
          </Button>
          <Button
            onClick={() => run.mutate()}
            disabled={run.isPending || changing.length === 0}
          >
            {run.isPending ? "Resetting…" : "Reset"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
