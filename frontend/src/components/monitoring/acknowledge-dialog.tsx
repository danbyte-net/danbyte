import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { AlertsResponse, MonitoringAlert } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Loading } from "@/components/loading"
import { SeverityBadge } from "@/components/monitoring/severity-badge"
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

const isOpen = (a: MonitoringAlert) => a.status === "firing" && !a.acknowledged

const became = (a: MonitoringAlert) =>
  a.status !== "firing"
    ? "Resolved"
    : a.acknowledged_by_name
      ? `Acknowledged by ${a.acknowledged_by_name}`
      : "Acknowledged"

/** Asks before it acknowledges the alerts that a message in Teams linked to.
 * Opening the link does nothing yet: everybody in the channel has it. */
export function AcknowledgeDialog({
  ids,
  onClose,
}: {
  /** With a comma between them. */
  ids: string
  onClose: () => void
}) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["alerts", "to-acknowledge", ids],
    queryFn: () =>
      api<AlertsResponse>(
        `/api/monitoring/alerts/?${new URLSearchParams({ status: "all", ids })}`
      ),
  })
  const alerts = q.data?.results ?? []
  const todo = alerts.filter(isOpen)
  const ack = useMutation({
    mutationFn: async () => {
      for (const a of todo)
        await api(`/api/monitoring/alerts/${a.id}/ack/`, {
          method: "POST",
          body: JSON.stringify({}),
        })
    },
    onSuccess: () => {
      toast.success(
        todo.length === 1 ? "Alert acknowledged" : "Alerts acknowledged"
      )
      onClose()
    },
    onError: (err) => apiErrorToast(err),
    // Some may have gone through before one failed.
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["alerts"] })
      void qc.invalidateQueries({ queryKey: ["root-cause"] })
    },
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {todo.length > 1
              ? `Acknowledge ${todo.length} alerts`
              : "Acknowledge alert"}
          </DialogTitle>
          <DialogDescription>
            {q.data && alerts.length > 0 && todo.length === 0
              ? "Nothing to do. Somebody has it already, or it is over."
              : "The others see that you have it."}
          </DialogDescription>
        </DialogHeader>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : !q.data ? (
          <Loading className="h-24" />
        ) : !alerts.length ? (
          <p className="text-sm">
            Not found. You may be in another tenant, or you may not see these
            alerts.
          </p>
        ) : (
          <ul className="max-h-[50vh] space-y-2 overflow-y-auto text-sm">
            {alerts.map((a) => (
              <li key={a.id} className="flex items-center gap-2">
                <SeverityBadge severity={a.severity} />
                <span className="min-w-0 flex-1 truncate">
                  <span className="font-mono">{a.where}</span>{" "}
                  {a.template?.name ?? a.kind}
                </span>
                {!isOpen(a) && (
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {became(a)}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {todo.length ? "Cancel" : "Close"}
          </Button>
          {todo.length > 0 && (
            <Button
              writes="POST /api/monitoring/alerts/{}/ack/"
              disabled={ack.isPending}
              onClick={() => ack.mutate()}
            >
              {ack.isPending ? "Acknowledging…" : "Acknowledge"}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
