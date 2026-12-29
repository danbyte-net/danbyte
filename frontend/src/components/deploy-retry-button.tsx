import { useMutation, useQueryClient } from "@tanstack/react-query"
import { RotateCcw } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeployRun } from "@/lib/api"
import { IconTip } from "@/components/icon-tip"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { apiErrorToast } from "@/lib/api-toast"

// Re-fire a failed deploy. POSTs /api/deploy-runs/<id>/retry/, which creates a
// fresh linked run (attempt+1, retry_of=this). Invalidates every deploy-runs
// query (list + per-device) so both views refresh. Greyed out for a run that
// can't go again.
export function DeployRetryButton({
  run,
  size = "sm",
}: {
  run: DeployRun
  size?: "sm" | "icon"
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      api<DeployRun>(`/api/deploy-runs/${run.id}/retry/`, { method: "POST" }),
    onSuccess: (r) => {
      toast.success(`Retrying - attempt ${r.attempt}`)
      qc.invalidateQueries({ queryKey: ["deploy-runs"] })
    },
    onError: (err) => apiErrorToast(err),
  })

  const icon = m.isPending ? (
    <Spinner className="size-3.5" />
  ) : (
    <RotateCcw className="size-3.5" />
  )
  const button = (
    <Button
      writes="POST /api/deploy-runs/{}/retry/"
      variant={size === "icon" ? "ghost" : "outline"}
      size={size}
      className={
        size === "icon"
          ? "h-7 w-7 text-muted-foreground hover:text-foreground"
          : undefined
      }
      disabled={!run.can_retry || m.isPending}
      onClick={() => m.mutate()}
    >
      {icon}
      {size === "icon" ? <span className="sr-only">Retry</span> : "Retry"}
    </Button>
  )
  if (run.can_retry && size !== "icon") return button
  return (
    <IconTip label={run.can_retry ? "Retry" : "Retry not possible"}>
      {/* A disabled button hears no pointer, so the wrapper does. */}
      <span className="inline-flex" tabIndex={run.can_retry ? undefined : 0}>
        {button}
      </span>
    </IconTip>
  )
}
