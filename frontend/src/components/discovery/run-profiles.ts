import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { InventoryProfile, InventoryRun } from "@/lib/api"
import { proven, toastUnlessCancelled } from "@/lib/prove"

type Answer = {
  started: InventoryRun[]
  refused: { id: string; name: string; reason: string }[]
}

/** Run now for ticked profiles, or one from its row: every one that may run
 * starts, the others say why not. */
export function useRunProfiles({
  onDone,
}: {
  /** The profiles that did not start. */
  onDone: (refused: ReadonlySet<string>) => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [reasons, setReasons] = useState<ReadonlyMap<string, string>>(new Map())
  const run = useMutation({
    mutationFn: (rows: InventoryProfile[]) =>
      proven(() =>
        api<Answer>("/api/discovery/profiles/bulk-run/", {
          method: "POST",
          body: JSON.stringify({ ids: rows.map((p) => p.id) }),
        })
      ),
    onSuccess: ({ started, refused }) => {
      const n = started.length
      if (n)
        toast.success(`${n} ${n === 1 ? "run" : "runs"} started`, {
          action:
            n === 1
              ? {
                  label: "Open",
                  onClick: () =>
                    nav({
                      to: "/discovery/runs/$runId",
                      params: { runId: started[0].id },
                    }),
                }
              : undefined,
        })
      if (refused.length)
        toast.warning(
          refused.length === 1
            ? `${refused[0].name}: ${refused[0].reason}`
            : `${refused.length} not started`
        )
      setReasons(new Map(refused.map((r) => [r.id, r.reason])))
      onDone(new Set(refused.map((r) => r.id)))
      void qc.invalidateQueries({ queryKey: ["discovery"] })
    },
    onError: toastUnlessCancelled,
  })
  return { run, reasons }
}
