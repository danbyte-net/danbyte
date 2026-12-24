import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Trash2 } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { MonitoringEngine, MonitoringGap } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { FormFromTo, FormText, useFieldErrors } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SimpleTable } from "@/components/ui/simple-table"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const ago = (minutes: number) =>
  new Date(Date.now() - minutes * 60_000).toISOString()

/** When an engine could not look, and marking such a time by hand: an Outpost
 * that ran but was cut off from its network found every host down. */
export function EngineGapsDialog({
  engine,
  onClose,
}: {
  engine: MonitoringEngine
  onClose: () => void
}) {
  const qc = useQueryClient()
  const { formatDateTime } = useDateFormat()
  const url = `/api/monitoring/engines/${engine.id}/not-measured/`
  const key = ["engine-gaps", engine.id]
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<{ results: MonitoringGap[] }>(url),
  })
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [from, setFrom] = useState(() => ago(60))
  const [to, setTo] = useState(() => ago(0))
  const [reason, setReason] = useState("")
  const add = useMutation({
    mutationFn: () => {
      reset()
      return api(url, {
        method: "POST",
        body: JSON.stringify({ starts_at: from, ends_at: to, reason }),
      })
    },
    onSuccess: () => {
      toast.success("Marked as not measured")
      setReason("")
      void qc.invalidateQueries({ queryKey: key })
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => api(`${url}${id}/`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>Not measured by {engine.name}</DialogTitle>
        </DialogHeader>
        {q.isLoading ? (
          <Loading className="min-h-24" />
        ) : !q.data ? (
          <QueryError error={q.error} />
        ) : (
          <SimpleTable<MonitoringGap>
            data={q.data.results}
            getRowKey={(g) => g.id}
            empty="Nothing in the time that is kept."
            columns={[
              {
                id: "from",
                header: "From",
                cell: (g) => formatDateTime(g.starts_at),
              },
              {
                id: "to",
                header: "To",
                cell: (g) => (g.ends_at ? formatDateTime(g.ends_at) : "Now"),
              },
              { id: "why", header: "Why", flex: true, cell: (g) => g.why },
              {
                id: "actions",
                header: "",
                cell: (g) =>
                  g.by_hand && (
                    <Button
                      writes="DELETE /api/monitoring/engines/{}/not-measured/{}/"
                      size="icon"
                      variant="ghost"
                      aria-label="Take back"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(g.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  ),
              },
            ]}
          />
        )}
        <form
          className="grid gap-3 border-t border-border pt-4"
          onSubmit={(e) => {
            e.preventDefault()
            add.mutate()
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <FormFromTo
              kind="datetime"
              from={from}
              to={to}
              onChange={(a, b) => {
                setFrom(a)
                setTo(b)
              }}
              required
              fromError={fieldErrors.starts_at}
              toError={fieldErrors.ends_at}
            />
          </div>
          <FormText
            label="Reason"
            value={reason}
            onChange={setReason}
            required
            placeholder="The Outpost was cut off from its network"
            error={fieldErrors.reason}
          />
          <Button
            type="submit"
            writes="POST /api/monitoring/engines/{}/not-measured/"
            size="sm"
            className="justify-self-end"
            disabled={add.isPending || !reason.trim()}
          >
            {add.isPending ? "Saving…" : "Mark as not measured"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  )
}
