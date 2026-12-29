import { useEffect, useRef } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ComplianceRunState } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

import { invalidateCompliance } from "./compliance-shared"

const KEY = ["compliance-run"] as const
type Answer = { run: ComplianceRunState | null }

export const runOpen = (run: ComplianceRunState | null | undefined) =>
  run?.status === "queued" || run?.status === "running"

/** The background run of the connection checks: where it stands, and a way
 * to ask for one. Pages reread their results when it ends. */
export function useConnectionRun() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: KEY,
    queryFn: () => api<Answer>("/api/compliance/run/"),
    refetchInterval: (query) => (runOpen(query.state.data?.run) ? 1500 : false),
  })
  const start = useMutation({
    mutationFn: () => api<Answer>("/api/compliance/run/", { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(KEY, d),
    onError: (e) => apiErrorToast(e),
  })
  const open = runOpen(q.data?.run)
  const was = useRef(open)
  useEffect(() => {
    if (was.current && !open) {
      invalidateCompliance(qc)
      void qc.invalidateQueries({ queryKey: ["compliance-rule"] })
    }
    was.current = open
  }, [open, qc])
  return {
    run: q.data?.run ?? null,
    checking: open || start.isPending,
    start: (then?: () => void) => start.mutate(undefined, { onSuccess: then }),
  }
}
