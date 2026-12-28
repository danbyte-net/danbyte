import { useCallback, useEffect, useMemo, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { toast } from "sonner"

import {
  api,
  ApiError,
  type ApplyManyRow,
  type PlannedPage,
  type PlannedRow,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { FormTextarea } from "@/components/forms"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  buildPlannedColumns,
  type PlannedColumnId,
} from "@/components/columns/planned-columns"

// The planned list (docs/features/planning.md#planned): one request per page
// to /api/planning/planned/, shared by the Planned page, the Planning tabs
// and the dashboard widget.

export type PlannedParams = Record<string, string | undefined>

function query(params: PlannedParams, page: number, pageSize: number) {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v)
  q.set("page", String(page))
  q.set("page_size", String(pageSize))
  return q.toString()
}

export function usePlanned(
  params: PlannedParams,
  page = 1,
  pageSize = 50,
  enabled = true
) {
  return useQuery({
    queryKey: ["planned", params, page, pageSize],
    queryFn: () =>
      api<PlannedPage>(
        `/api/planning/planned/?${query(params, page, pageSize)}`
      ),
    enabled,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
  })
}

/** Everything that shows planned changes reads again after a write. */
export function useInvalidatePlanned() {
  const qc = useQueryClient()
  return () => {
    for (const key of [
      "planned",
      "planning-tasks",
      "planned-changes-map",
      "planned-changes-for",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }
}

/** Apply and Cancel for one change, in place. A change whose object moved
 * since it was planned is shown in the apply dialog, where it can be forced. */
export function useChangeActions(onStale: (id: string) => void) {
  const invalidate = useInvalidatePlanned()
  const [busy, setBusy] = useState<string | null>(null)
  const apply = useMutation({
    mutationFn: (id: string) =>
      api(`/api/planning/planned-changes/${id}/apply/`, { method: "POST" }),
    onMutate: (id) => setBusy(id),
    onSuccess: () => {
      toast.success("Applied")
      invalidate()
    },
    onError: (e, id) => {
      if (e instanceof ApiError && e.status === 409) onStale(id)
      else apiErrorToast(e, "Could not apply")
    },
    onSettled: () => setBusy(null),
  })
  const cancel = useMutation({
    mutationFn: (id: string) =>
      api(`/api/planning/planned-changes/${id}/cancel/`, { method: "POST" }),
    onMutate: (id) => setBusy(id),
    onSuccess: () => {
      toast.success("Cancelled")
      invalidate()
    },
    onError: (e) => apiErrorToast(e, "Could not cancel"),
    onSettled: () => setBusy(null),
  })
  const accept = useMutation({
    mutationFn: (id: string) =>
      api(`/api/planning/planned-changes/${id}/accept/`, { method: "POST" }),
    onMutate: (id) => setBusy(id),
    onSuccess: () => {
      toast.success("Accepted. The cable is made.")
      invalidate()
    },
    onError: (e) => apiErrorToast(e, "Could not accept"),
    onSettled: () => setBusy(null),
  })
  const applyMutate = apply.mutate
  const cancelMutate = cancel.mutate
  const acceptMutate = accept.mutate
  return {
    busy,
    apply: useCallback((r: PlannedRow) => applyMutate(r.id), [applyMutate]),
    cancel: useCallback((r: PlannedRow) => cancelMutate(r.id), [cancelMutate]),
    accept: useCallback((r: PlannedRow) => acceptMutate(r.id), [acceptMutate]),
  }
}

/** Reject a link between sites, with the reason the proposer will read. */
export function RejectLinkDialog({
  row,
  onClose,
}: {
  row: PlannedRow | null
  onClose: () => void
}) {
  const invalidate = useInvalidatePlanned()
  const [reason, setReason] = useState("")
  const reject = useMutation({
    mutationFn: () =>
      api(`/api/planning/planned-changes/${row!.id}/reject/`, {
        method: "POST",
        body: JSON.stringify({ reason: reason.trim() }),
      }),
    onSuccess: () => {
      toast.success("Rejected")
      invalidate()
      setReason("")
      onClose()
    },
    onError: (e) => apiErrorToast(e, "Could not reject"),
  })
  const near = row?.change?.link?.near_site.name
  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Reject link{near ? ` from ${near}` : ""}</DialogTitle>
        </DialogHeader>
        <form
          id="reject-link"
          onSubmit={(e) => {
            e.preventDefault()
            if (reason.trim() && !reject.isPending) reject.mutate()
          }}
        >
          <FormTextarea
            label="Reason"
            required
            value={reason}
            onChange={setReason}
          />
        </form>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/planning/planned-changes/{}/reject/"
            type="submit"
            form="reject-link"
            variant="destructive"
            disabled={!reason.trim() || reject.isPending}
          >
            {reject.isPending ? "Rejecting…" : "Reject"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Apply several changes: a preview of each, then each through its normal
 * checks, with every result shown. */
export function ApplyChangesDialog({
  ids,
  onClose,
}: {
  ids: string[]
  onClose: () => void
}) {
  const invalidate = useInvalidatePlanned()
  const [force, setForce] = useState(false)
  const preview = useQuery({
    queryKey: ["apply-many-preview", ids],
    queryFn: () =>
      api<{ results: ApplyManyRow[] }>(
        "/api/planning/planned-changes/apply-many/",
        { method: "POST", body: JSON.stringify({ ids, preview: true }) }
      ),
    staleTime: 0,
    gcTime: 0,
  })
  const run = useMutation({
    mutationFn: () =>
      api<{ results: ApplyManyRow[]; applied: number }>(
        "/api/planning/planned-changes/apply-many/",
        { method: "POST", body: JSON.stringify({ ids, force }) }
      ),
    onSuccess: (r) => {
      invalidate()
      const failed = r.results.length - r.applied
      if (failed === 0) toast.success(`${r.applied} applied`)
    },
    onError: (e) => apiErrorToast(e, "Could not apply"),
  })
  const rows = run.data?.results ?? preview.data?.results ?? []
  const done = !!run.data
  const stale = rows.some((r) => r.stale)
  const ready = rows.filter((r) => r.ok && !r.rules?.blocked).length

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {done
              ? `${run.data!.applied} of ${rows.length} applied`
              : `Apply ${ids.length} ${ids.length === 1 ? "change" : "changes"}`}
          </DialogTitle>
        </DialogHeader>
        {preview.isLoading ? (
          <Loading />
        ) : preview.isError ? (
          <QueryError error={preview.error} />
        ) : (
          <ul className="max-h-[50vh] divide-y divide-border overflow-y-auto rounded-md border border-border">
            {rows.map((r) => (
              <li key={r.id} className="flex items-start gap-2 px-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-medium">
                    {r.label ?? r.id}
                  </p>
                  {(r.display ?? []).slice(0, 3).map((d) => (
                    <p
                      key={d.field}
                      className="truncate text-[12px] text-muted-foreground"
                    >
                      {d.label || d.field}: {d.from || "-"} → {d.to || "-"}
                    </p>
                  ))}
                  {r.error && (
                    <p className="text-[12px] text-destructive">{r.error}</p>
                  )}
                  {(r.rules?.failing ?? []).slice(0, 3).map((x) => (
                    <p
                      key={`${x.rule_id}:${x.object}`}
                      className="text-[12px] text-amber-700 dark:text-amber-400"
                    >
                      {x.object} would fail {x.rule}
                      {x.detail && `: ${x.detail}`}
                    </p>
                  ))}
                  {(r.rules?.failing.length ?? 0) > 3 && (
                    <p className="text-[12px] text-muted-foreground">
                      and {r.rules!.failing.length - 3} more
                    </p>
                  )}
                </div>
                {done ? (
                  <Badge variant={r.ok ? "success" : "destructive"}>
                    {r.ok ? "Applied" : "Not applied"}
                  </Badge>
                ) : r.stale ? (
                  <Badge variant="warning">Changed since</Badge>
                ) : (
                  <Badge
                    variant={
                      !r.ok || r.rules?.blocked
                        ? "destructive"
                        : r.rules?.failing.length
                          ? "warning"
                          : "secondary"
                    }
                  >
                    {!r.ok || r.rules?.blocked
                      ? "Blocked"
                      : r.rules?.failing.length
                        ? "Would fail"
                        : "Ready"}
                  </Badge>
                )}
              </li>
            ))}
          </ul>
        )}
        <DialogFooter>
          {!done && stale && (
            <label className="mr-auto flex items-center gap-2 text-[13px] whitespace-nowrap">
              <Checkbox
                checked={force}
                onCheckedChange={(v) => setForce(!!v)}
              />
              Overwrite changed values
            </label>
          )}
          <Button variant="ghost" onClick={onClose}>
            {done ? "Close" : "Cancel"}
          </Button>
          {!done && (
            <Button
              writes="POST /api/planning/planned-changes/apply-many/"
              disabled={ready === 0 || run.isPending || preview.isLoading}
              onClick={() => run.mutate()}
            >
              {run.isPending ? "Applying…" : `Apply ${ready}`}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The planned list as a table: server pages, Apply and Cancel in place, and
 * (with `selection`) Apply for the ticked changes. */
export function PlannedTable({
  params,
  omit,
  selection = false,
  toolbar,
  emptyTitle = "Nothing planned.",
  tableId,
  onPage,
}: {
  params: PlannedParams
  omit?: PlannedColumnId[]
  selection?: boolean
  toolbar?: React.ReactNode
  emptyTitle?: string
  tableId?: string
  /** The page's answer, for a count beside the list. */
  onPage?: (page: PlannedPage | undefined) => void
}) {
  const { canDo } = useMe()
  const { formatDate } = useDateFormat()
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(50)
  const [picked, setPicked] = useState<PlannedRow[]>([])
  const [applying, setApplying] = useState<string[] | null>(null)
  const [rejecting, setRejecting] = useState<PlannedRow | null>(null)
  const sig = JSON.stringify(params)
  const [lastSig, setLastSig] = useState(sig)
  if (sig !== lastSig) {
    setLastSig(sig)
    setPage(1)
  }
  const q = usePlanned(params, page, pageSize)
  useEffect(() => {
    onPage?.(q.data)
  }, [q.data, onPage])
  const canApply = canDo("plannedchange", "change")
  const actions = useChangeActions((id) => setApplying([id]))
  const columns = useMemo(
    () =>
      buildPlannedColumns({
        omit,
        selection: selection && canApply,
        formatDate,
        onApply: actions.apply,
        onCancel: actions.cancel,
        onAccept: actions.accept,
        onReject: setRejecting,
        canApply,
        busyId: actions.busy,
      }),
    [
      actions.accept,
      omit,
      selection,
      canApply,
      formatDate,
      actions.apply,
      actions.cancel,
      actions.busy,
    ]
  )
  const rows = q.data?.results ?? []
  const changeIds = picked.filter((r) => r.kind === "change").map((r) => r.id)

  return (
    <div className="space-y-3">
      {(toolbar || changeIds.length > 0) && (
        <div className="flex flex-wrap items-center gap-2">
          {toolbar}
          {changeIds.length > 0 && (
            <Button
              writes="POST /api/planning/planned-changes/apply-many/"
              size="sm"
              onClick={() => setApplying(changeIds)}
            >
              Apply {changeIds.length}
            </Button>
          )}
        </div>
      )}
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : rows.length === 0 ? (
        <EmptyState title={emptyTitle} />
      ) : (
        <DataTable
          columns={columns}
          data={rows}
          embedded
          enableExport={false}
          autoColumns={false}
          flexColumn="what"
          tableId={tableId}
          onSelectedRowsChange={selection ? setPicked : undefined}
          serverPagination={{
            page,
            pageCount: Math.max(1, Math.ceil((q.data?.count ?? 0) / pageSize)),
            totalRows: q.data?.count ?? 0,
            onPageChange: setPage,
            pageSize,
            onPageSizeChange: (n) => {
              setPageSize(n)
              setPage(1)
            },
            selectionScope: sig,
          }}
        />
      )}
      {applying && (
        <ApplyChangesDialog ids={applying} onClose={() => setApplying(null)} />
      )}
      <RejectLinkDialog row={rejecting} onClose={() => setRejecting(null)} />
    </div>
  )
}
