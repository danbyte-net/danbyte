import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  UPGRADE_STATUS,
  failedLately,
  isUpgrading,
  outcomeTitle,
  stepName,
  stepText,
} from "@/lib/upgrade-status"
import type { UpgradeProgress } from "@/lib/upgrade-status"
import { ProgressBar } from "@/components/background-run"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

/** Whether the bar has something to say about `status`. */
export const showsUpgrade = (status?: UpgradeProgress | null) =>
  isUpgrading(status) || !!failedLately(status)

/**
 * The upgrade that runs, or how it ended: on Settings → Updates and on Jobs,
 * for everybody who may see it and whoever started it. A success shows only
 * where it was seen running; after a reload the new version speaks for itself.
 */
export function UpgradeBar({
  status: st,
  restarting,
}: {
  status?: UpgradeProgress | null
  /** Danbyte does not answer: it is being restarted. */
  restarting?: boolean
}) {
  const { canManageDeployment } = useMe()
  const qc = useQueryClient()
  const running = isUpgrading(st)
  const [seen, setSeen] = useState(false)
  if (running && !seen) setSeen(true)

  const cancel = useMutation({
    mutationFn: () => api("/api/system/upgrade/cancel/", { method: "POST" }),
    onError: (e) => apiErrorToast(e, "Could not cancel"),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: UPGRADE_STATUS })
      void qc.invalidateQueries({ queryKey: ["jobs"] })
    },
  })

  if (!st) return null
  if (running) {
    const downloading = st.step === "download"
    // From the press until the process has stopped.
    const cancelling = cancel.isPending || (cancel.isSuccess && downloading)
    return (
      <section
        aria-label="Upgrade"
        className="space-y-2 rounded-lg border border-border bg-card px-4 py-3"
      >
        <div className="flex min-h-8 items-center gap-3 text-sm">
          <Badge variant="info">Running</Badge>
          <span className="font-medium">Upgrade to {st.version_to ?? "…"}</span>
          <span className="num min-w-0 flex-1 truncate text-muted-foreground">
            {restarting ? "Danbyte is restarting…" : `${stepText(st)}…`}
          </span>
          {downloading &&
            canManageDeployment &&
            (st.can_cancel || cancelling) && (
              <Button
                writes="POST /api/system/upgrade/cancel/"
                size="sm"
                variant="outline"
                disabled={cancelling}
                onClick={() => cancel.mutate()}
              >
                {cancelling ? "Cancelling…" : "Cancel"}
              </Button>
            )}
        </div>
        <ProgressBar run={{ done: st.pct ?? 0, total: 100 }} />
        <p className="text-xs text-muted-foreground">
          {downloading
            ? "You can use Danbyte during the download."
            : "Danbyte is not available for a few minutes. You can close this page."}
        </p>
      </section>
    )
  }

  if (st.state === "done" && seen)
    return (
      <section
        aria-label="Upgrade"
        className="space-y-2 rounded-lg border border-border bg-card px-4 py-3 text-sm"
      >
        <div className="flex min-h-8 items-center gap-3">
          <Badge variant="success">Done</Badge>
          <span className="min-w-0 flex-1 font-medium">{outcomeTitle(st)}</span>
          <Button size="sm" onClick={() => window.location.reload()}>
            Reload
          </Button>
        </div>
        <Warnings warnings={st.warnings} />
      </section>
    )

  if (failedLately(st) || (st.cancelled && seen))
    return (
      <section
        aria-label="Upgrade"
        className="space-y-2 rounded-lg border border-border bg-card px-4 py-3 text-sm"
      >
        <div className="flex min-h-8 items-center gap-3">
          <Badge variant={st.cancelled ? "secondary" : "destructive"}>
            {st.cancelled ? "Cancelled" : "Failed"}
          </Badge>
          <span className="min-w-0 flex-1 font-medium">{outcomeTitle(st)}</span>
        </div>
        {!st.cancelled && st.error && (
          <p className="text-[13px] break-words text-muted-foreground">
            {stepName(st.step)}: {st.error}
          </p>
        )}
        {st.error_tail && (
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">
              Output of the step
            </summary>
            <pre
              tabIndex={0}
              className="mt-1 max-h-48 overflow-auto rounded-md bg-muted/40 p-2 font-mono text-[11px] whitespace-pre-wrap"
            >
              {st.error_tail}
            </pre>
          </details>
        )}
        <Warnings warnings={st.warnings} />
      </section>
    )
  return null
}

function Warnings({ warnings }: { warnings?: string[] }) {
  if (!warnings?.length) return null
  return (
    <ul className="list-disc space-y-0.5 pl-5 text-[13px] text-amber-800 dark:text-amber-300">
      {warnings.map((w) => (
        <li key={w}>{w}</li>
      ))}
    </ul>
  )
}
