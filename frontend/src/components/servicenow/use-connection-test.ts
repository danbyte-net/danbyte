import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ServiceNowTestResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

/** Run a connection's test; the per-table result lands on the connection. */
export function useServiceNowTest() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      api<ServiceNowTestResult>(`/api/servicenow-connections/${id}/test/`, {
        method: "POST",
        body: "{}",
      }),
    onSuccess: (r) => {
      const readable = r.tables.filter((t) => t.status === "readable").length
      if (!r.ok) toast.error(r.error)
      else if (r.status === "partial")
        toast.warning(
          `Connected, ${readable} of ${r.tables.length} tables readable`
        )
      else toast.success("Connected, all tables readable")
      void qc.invalidateQueries({ queryKey: ["servicenow-connections"] })
      void qc.invalidateQueries({ queryKey: ["servicenow-connection"] })
    },
    onError: (e) => apiErrorToast(e),
  })
}
