import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { TrayType, TrayTypeUse } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { fieldsText, invalidateTrays } from "@/lib/tray-types"
import { dash } from "@/components/cells/dash"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"

const applyType = (type: string, body: object) =>
  api<TrayTypeUse>(`/api/tray-types/${type}/apply/`, {
    method: "POST",
    body: JSON.stringify(body),
  })

/** The trays that differ from their type, to give them what it has now. Those
 * somebody changed since are not ticked. */
export function TrayTypeUseDialog({
  type,
  open,
  onlyIfNeeded = false,
  onClose,
}: {
  type: TrayType
  open: boolean
  /** After a save: nothing opens when every tray has it already. */
  onlyIfNeeded?: boolean
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const q = useQuery({
    queryKey: ["tray-type-use", type.id, type.updated_at],
    queryFn: () => applyType(type.id, { dry_run: true }),
    enabled: open,
    gcTime: 0,
  })
  const rows = (q.data?.trays ?? []).filter((t) => t.changes.length)
  useEffect(() => {
    if (!q.data) return
    setTicked(
      new Set(
        q.data.trays
          .filter((t) => t.changes.length && !t.by_hand.length && t.may_change)
          .map((t) => t.id)
      )
    )
  }, [q.data])
  const nothing = onlyIfNeeded && (q.isError || (!!q.data && !rows.length))
  useEffect(() => {
    if (open && nothing) onClose()
  }, [open, nothing, onClose])

  const m = useMutation({
    mutationFn: () => applyType(type.id, { trays: [...ticked] }),
    onSuccess: (r) => {
      toast.success(
        `Changed ${r.changed} ${r.changed === 1 ? "tray" : "trays"}`
      )
      invalidateTrays(qc)
      onClose()
    },
    onError: (err) => apiErrorToast(err),
  })
  const same = (q.data?.trays.length ?? 0) - rows.length
  const notes = [
    same > 0 && `${same} ${same === 1 ? "tray has" : "trays have"} it already.`,
    q.data?.hidden_tray_count &&
      `${q.data.hidden_tray_count} more you may not view.`,
  ].filter(Boolean)

  return (
    <Dialog
      open={open && !(onlyIfNeeded && !rows.length)}
      onOpenChange={(o) => !o && onClose()}
    >
      <DialogContent size="3xl" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Use {type.name} on its trays</DialogTitle>
        </DialogHeader>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : (
          <div className="grid max-h-[60vh] gap-3 overflow-y-auto">
            <SimpleTable
              data={rows}
              getRowKey={(t) => t.id}
              empty="No tray differs from this type."
              columns={[
                {
                  id: "pick",
                  header: "",
                  cell: (t) => (
                    <Checkbox
                      aria-label={`Change ${t.name || "tray"}`}
                      checked={ticked.has(t.id)}
                      disabled={!t.may_change}
                      onCheckedChange={(on) =>
                        setTicked((was) => {
                          const next = new Set(was)
                          if (on) next.add(t.id)
                          else next.delete(t.id)
                          return next
                        })
                      }
                    />
                  ),
                },
                {
                  id: "name",
                  header: "Tray",
                  flex: true,
                  cell: (t) => (
                    <Link
                      to="/cable-trays/$id"
                      params={{ id: t.id }}
                      className="link text-[13px]"
                    >
                      {t.name || "Tray"}
                    </Link>
                  ),
                },
                {
                  id: "plan",
                  header: "Floor plan",
                  cell: (t) => (
                    <span className="text-xs">
                      {t.floor_plan?.name ?? "Hidden"}
                    </span>
                  ),
                },
                {
                  id: "changes",
                  header: "Changes",
                  cell: (t) => (
                    <span className="text-xs">{fieldsText(t.changes)}</span>
                  ),
                },
                {
                  id: "by_hand",
                  header: "Changed by hand",
                  cell: (t) =>
                    t.by_hand.length ? (
                      <span className="text-xs">{fieldsText(t.by_hand)}</span>
                    ) : (
                      dash
                    ),
                },
              ]}
            />
            {notes.length > 0 && (
              <p className="text-xs text-muted-foreground">{notes.join(" ")}</p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {rows.length ? "Not now" : "Close"}
          </Button>
          {rows.length > 0 && (
            <Button
              writes="POST /api/tray-types/{}/apply/"
              disabled={!ticked.size || m.isPending}
              onClick={() => m.mutate()}
            >
              {m.isPending
                ? "Changing…"
                : `Change ${ticked.size} ${ticked.size === 1 ? "tray" : "trays"}`}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
