import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, formatBytes } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Button } from "@/components/ui/button"

interface SyncEntriesState {
  state: "unknown" | "counting" | "ready" | "removing"
  entries?: number
  bytes?: number
  kinds?: { label: string; entries: number; bytes: number }[]
  removed?: number
  total?: number
}

const URL = "/api/system/sync-entries/"

/** The change log entries of syncs, and the button that removes them. Shows
 * nothing when there are none. Superusers only, as the endpoint. */
export function SyncEntries() {
  const { me } = useMe()
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const q = useQuery({
    queryKey: ["sync-entries"],
    queryFn: () => api<SyncEntriesState>(URL),
    enabled: !!me.is_superuser,
    refetchInterval: (query) => {
      const s = query.state.data?.state
      return s && s !== "ready" ? 3000 : false
    },
  })
  const remove = useMutation({
    mutationFn: () => api<SyncEntriesState>(URL, { method: "POST" }),
    onSuccess: (d) => {
      setAsking(false)
      qc.setQueryData(["sync-entries"], d)
    },
    onError: (e) => apiErrorToast(e),
  })
  const d = q.data
  if (!d) return null
  if (d.state === "removing")
    return (
      <p className="num text-[13px] text-muted-foreground">
        {(d.removed ?? 0).toLocaleString()} of {(d.total ?? 0).toLocaleString()}{" "}
        sync entries deleted…
      </p>
    )
  if (d.state !== "ready")
    return (
      <p className="text-[13px] text-muted-foreground">
        Counting sync entries…
      </p>
    )
  if (!d.entries)
    return d.removed ? (
      <p className="num text-[13px] text-muted-foreground">
        {d.removed.toLocaleString()} sync entries deleted.
      </p>
    ) : null
  const n = d.entries.toLocaleString()
  return (
    <div className="flex items-center gap-3">
      <span className="num text-[13px]">
        {n} sync entries, {formatBytes(d.bytes)}
      </span>
      <Button
        writes="POST /api/system/sync-entries/"
        size="sm"
        variant="outline"
        onClick={() => setAsking(true)}
      >
        Delete…
      </Button>
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={`Delete ${n} sync entries?`}
        description="They only show when Danbyte read a source. Changes to objects stay."
        confirmLabel="Delete"
        pendingLabel="Deleting…"
        pending={remove.isPending}
        writes="POST /api/system/sync-entries/"
        onConfirm={() => remove.mutate()}
      >
        <ul className="num max-h-60 space-y-1 overflow-y-auto text-[13px]">
          {d.kinds?.map((k) => (
            <li key={k.label} className="flex justify-between gap-4">
              <span>{k.label}</span>
              <span className="text-muted-foreground">
                {k.entries.toLocaleString()} · {formatBytes(k.bytes)}
              </span>
            </li>
          ))}
        </ul>
      </ConfirmDialog>
    </div>
  )
}
