import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { CatalystTestResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

/** Run a connection's test; the result lands on the connection. */
export function useCatalystTest() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      api<CatalystTestResult>(`/api/catalyst-connections/${id}/test/`, {
        method: "POST",
        body: "{}",
      }),
    onSuccess: (r) => {
      const version = r.version ? ` to ${r.version}` : ""
      if (!r.ok) toast.error(r.error)
      else if (r.status === "partial")
        toast.warning(`Connected${version}, not everything is readable`)
      else toast.success(`Connected${version}`)
      void qc.invalidateQueries({ queryKey: ["catalyst-connections"] })
      void qc.invalidateQueries({ queryKey: ["catalyst-connection"] })
    },
    onError: (e) => apiErrorToast(e),
  })
}
