import type { useQueryClient } from "@tanstack/react-query"

/** After a change to the review list, the links or the connection. */
export function refreshCatalyst(qc: ReturnType<typeof useQueryClient>) {
  for (const key of [
    "catalyst-changes",
    "catalyst-change",
    "catalyst-links",
    "catalyst-connection",
  ])
    void qc.invalidateQueries({ queryKey: [key] })
}
